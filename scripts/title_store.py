#!/usr/bin/env python3
"""Every movie and show that our lists ever named, in one file, ready for any other list.

    python3 scripts/title_store.py --catalog public/skytvplayer --out titles.sqlite3

Most titles of a list that nobody has seen before are works that stand in other lists too. This keeps what is known of
each work once (its TMDB ID, its texts, pictures and people), with every name that a list calls it by: "Der Pate",
"El padrino" and "The Godfather" are one work. ``playlist_titles.py`` asks it first, and TMDB only for the rest.

A name alone is no proof, because several works share many of them. ``choose`` says which one a title means, or nothing:
a wrong film is worse than an unknown one. Its numbers come from leaving each of our own lists out and comparing what the
others say about it with what was published (docs/ANY_PLAYLIST_TITLES.md).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
import concurrent.futures
import contextlib
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Any, NamedTuple
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_skytvplayer_catalog as app_catalog
import build_vod_catalogs as vod
from list_language import words
import title_reading
import vod_last_publish
from vod_poster_index import poster_identity
from vod_series_language import language_word

# --- Names -------------------------------------------------------------------
_ARTICLES = frozenset("the a an der die das le la les el los las il lo gli os as de het een un une".split())
_ROMAN = {letters: str(number) for number, letters in enumerate("i ii iii iv v vi vii viii ix x xi xii xiii".split(), 1)}


def article(name: str) -> str:
    """The article in front of a name, or "-"."""
    parts = words(name)
    return parts[0] if len(parts) > 1 and parts[0] in _ARTICLES else "-"


def key(name: str) -> str:
    """Names with the same key can be one: without an article in front or "and", and with "II" as "2"."""
    parts = words(name)
    if len(parts) > 1 and parts[0] in _ARTICLES:
        parts = parts[1:]
    parts = tuple(part for part in parts if part != "and") or parts
    return "".join((*parts[:1], *(_ROMAN.get(part, part) if len(part) > 1 else part for part in parts[1:])))


# --- Which work a title means --------------------------------------------------
class Work(NamedTuple):
    """What tells works of one name apart."""
    tmdb_id: str
    year: str | None
    votes: int
    language: str | None
    is_adult: bool = False
    episodes: int = 0
    is_documentary: bool = False
    stations: frozenset[str] = frozenset()  # and services that a show was made for


class Named(NamedTuple):
    """A work by one of its names."""
    work: Work
    written: frozenset[str] = frozenset("-")  # what lists write around it: the article in front or "-", and years behind


class Title(NamedTuple):
    """An entry of a list that is to be identified."""
    reading: title_reading.Reading
    folder: str = ""
    picture: str | None = None  # the path of an official poster
    tmdb_id: str | None = None  # that the list gives it
    episodes: int = 0  # that the list has of it


class Found(NamedTuple):
    work: Work
    how: str  # "picture", "number", "year", "episodes", "station", "listed year", "next year" or "name"


# So many letters make a name that hardly two works share, and so few one that many do.
LONG, SHORT = 15, 8
# So many people voted for a work that is widely known.
KNOWN_VOTES = 50
FEW_EPISODES, MANY_EPISODES = 4, 7
# TMDB has often no more than so many episodes of a show that hardly anybody knows, and a list has all.
BARELY_BEGUN = 3
# A name that several works have is taken for one if its language is at least this usual where the title stands.
USUAL = {(True, True): 0.03, (True, False): 0.1, (False, True): 0.003, (False, False): 0.01}  # is short, is widely known
# If no other work has the name at all, its year is nearly proof enough: 1 of 110 such titles was another work.
USUAL_ALONE = {(True, True): 0, (True, False): 0.003, (False, True): 0, (False, False): 0}
# So many times as usual is a show's station where the show is at home, and so many at most where it is not.
AT_HOME, ELSEWHERE = 7.5, 1.7
# A station so unusual for its folder is a sign that another show of the name is meant, if little else proves it.
STRANGE = {"name": 1 / 7.5, "episodes": 1 / 20}


class Usual:
    """In which languages and for which stations the works of a folder were made, and those with one label or code.

    "Beast (2022)" in a folder of Indian films is the Tamil one, and nothing else in the title says so. "The Visit (2015)"
    among documentaries is not the horror film, and "About Face" in "ITV Hub" is the comedy that ITV showed.
    """

    WEIGHT = 5  # what the whole list says counts like so many titles of the folder

    def __init__(self) -> None:
        self.whole: Counter[str | None] = Counter()
        self.groups: defaultdict[str, Counter[str | None]] = defaultdict(Counter)
        self.documentaries: Counter[str] = Counter()
        self.stations: defaultdict[str, Counter[str]] = defaultdict(Counter)  # of each group, and in "" of the whole list
        self.with_station: Counter[str] = Counter()

    def add(self, groups: Iterable[str], work: Work) -> None:
        self.whole[work.language] += 1
        for group in groups:
            self.groups[group][work.language] += 1
            self.documentaries[group] += work.is_documentary
        for group in ("", *groups) if work.stations else ():
            self.stations[group].update(work.stations)
            self.with_station[group] += 1

    def allows(self, groups: Iterable[str], work: Work, least: float) -> bool:
        """Whether a work can be expected there."""
        return self.share(groups, work.language) >= least and (work.is_documentary or not any(
            2 * self.documentaries[group] > self.groups[group].total() >= self.WEIGHT for group in groups if group in self.groups))

    def at_home(self, groups: Collection[str], work: Work) -> float:
        """How many times as usual its station is there as in the whole list. 1 if nobody knows the station."""
        return max((self._times(groups, station) for station in work.stations), default=1.0)

    def _times(self, groups: Collection[str], station: str) -> float:
        whole, times = (self.stations[""][station] + 0.5) / (self.with_station[""] + 20), 1.0
        for group in groups:
            if (count := self.with_station[group]) >= self.WEIGHT:
                times *= (self.stations[group][station] + self.WEIGHT * whole) / (count + self.WEIGHT) / whole
        is_proved = any(self.stations[group][station] >= self.WEIGHT for group in groups)  # Fewer can be chance, or the title itself.
        return times if is_proved else min(times, 1.0)

    def share(self, groups: Iterable[str], language: str | None) -> float:
        whole = share = (self.whole[language] + 0.5) / (self.whole.total() + 20)
        for group in groups:
            seen = self.groups.get(group)
            if seen:
                share *= (seen[language] + self.WEIGHT * whole) / (seen.total() + self.WEIGHT) / whole
        return share


@lru_cache(maxsize=65536)
def _languages(label: str) -> tuple[str, ...]:
    return tuple(sorted({code for word in re.split(r"[^\w]+|_", label) if (code := language_word(word))}))


def groups(title: Title) -> tuple[str, ...]:
    """Where a title stands: its folder, and the language or the code that its name has."""
    languages = sorted({code for label in title.reading.labels for code in _languages(label)})
    said = f"said {'+'.join(languages)}" if languages else f"code {title.reading.front}" if title.reading.front else ""
    return tuple(group for group in (title.folder and f"folder {title.folder}", said) if group)


def choose(title: Title, named: Mapping[str, Sequence[Named]], usual: Usual | None = None) -> Found | None:
    """The work that a title means by its name and year, or nothing if that proves too little.

    ``named`` has the works by the key of each name. Without ``usual`` only what needs no more proof is taken.
    """
    reading = title.reading
    best: tuple[int, int, Found] | None = None
    for position, (name, year) in enumerate(((reading.name, reading.year), *reading.others)):
        spelled = key(name)
        works = _called(name, named)
        found = _by_episodes(works, year, title.episodes) or (
            _by_year(works, year, len(spelled)) if year else _without_year(works, title, named, len(spelled)))
        if usual is not None and not year and (found is None or not found[2]):
            found = _by_station(works, title, named, usual) or found
        if found is None:
            continue
        work, how, is_certain = found
        is_whole = not year and name == f"{reading.name} {reading.year}"  # "Death Race 2000", which is of 1975
        if position and (how not in ("year", "episodes") and not is_whole or work.is_adult):
            continue  # Another way to read a title needs the better proof.
        if not is_certain:
            if usual is None:
                continue
            kind_of = len(spelled) < SHORT, work.votes >= KNOWN_VOTES
            if not usual.allows(groups(title), work, (USUAL_ALONE if how == "year" and len(works) == 1 else USUAL)[kind_of]):
                continue
        rank = (how in ("year", "episodes"), len(spelled))
        if best is None or rank > best[:2]:
            best = (*rank, Found(work, how))
    return best and best[2]


def _called(name: str, named: Mapping[str, Sequence[Named]]) -> Sequence[Named]:
    """The works of a name. "Ride" and "The Ride" are two, unless a name is so long that no other work can be meant."""
    spelled = key(name)
    works = named.get(spelled, ())
    return works if len(spelled) >= LONG else [known for known in works if article(name) in known.written]


def _by_episodes(works: Sequence[Named], year: str | None, episodes: int) -> tuple[Work, str, bool] | None:
    """The only show of a name that has as many episodes as the list. Four of them can be chance, and seven hardly."""
    if episodes < 2:
        return None
    of_year = [known.work for known in works if not year or known.work.year == year]
    same = [work for work in of_year if work.episodes == episodes]
    if len(same) != 1 or len(of_year) > 1 and episodes < FEW_EPISODES:
        return None
    return same[0], "episodes", len(of_year) == 1 or episodes >= MANY_EPISODES


def _by_station(works: Sequence[Named], title: Title, named: Mapping[str, Sequence[Named]], usual: Usual,
                ) -> tuple[Work, str, bool] | None:
    """The only show of a name that was made for the station whose shows stand in the folder."""
    where = groups(title)
    times = sorted(((usual.at_home(where, known.work), known.work) for known in works), reverse=True)
    if not title.episodes or not times or times[0][0] < AT_HOME or len(times) > 1 and times[1][0] > ELSEWHERE:
        return None
    work = times[0][1]
    if work.is_adult or not _has_second_name(work, title, named):
        return None
    return (work, "station", False) if 0.2 * work.episodes <= title.episodes <= 1.5 * work.episodes else None


def _by_year(works: Sequence[Named], year: str, length: int) -> tuple[Work, str, bool] | None:
    of_year = [known.work for known in works if known.work.year == year]
    if of_year:  # Two films of one name and year are not told apart here.
        return (of_year[0], "year", length >= LONG) if len(of_year) == 1 else None
    if length < LONG:
        return None
    listed = [known.work for known in works if year in known.written]
    if listed:
        return (listed[0], "listed year", True) if len(listed) == 1 else None
    near = [known.work for known in works if known.work.year and abs(int(known.work.year) - int(year)) == 1]
    return (near[0], "next year", True) if len(near) == 1 and near[0].votes >= KNOWN_VOTES else None


def _without_year(works: Sequence[Named], title: Title, named: Mapping[str, Sequence[Named]], length: int,
                  ) -> tuple[Work, str, bool] | None:
    """A name without a year means the only work that has it, if that is long or widely known."""
    if len(works) != 1:
        return None
    work = works[0].work
    if work.is_adult or length < SHORT and work.votes < KNOWN_VOTES:
        return None
    there_are = work.episodes if work.episodes > BARELY_BEGUN or work.votes >= KNOWN_VOTES else 0
    if title.episodes and there_are:  # A list has hardly more episodes of a show than there are, and seldom a few of many.
        least, most = (0.1, 1.5) if length >= LONG else (0.3, 1.1) if work.votes >= KNOWN_VOTES else (0.6, 1.1)
        if not least * there_are <= title.episodes <= most * there_are + 1:
            return None
    return (work, "name", length >= LONG) if _has_second_name(work, title, named) else None


def _has_second_name(work: Work, title: Title, named: Mapping[str, Sequence[Named]]) -> bool:
    """Whether a work has the second name of a title, if there is one: "Trap (Tuzak)" is none that nobody calls Tuzak."""
    second = title.reading.second
    return not second or work in {known.work for known in named.get(key(second), ())}


def identify(titles: Sequence[Title], kind: str, store: Store, usual: Usual | None = None) -> list[Found | None]:
    """The work of each title of a list, as far as the store knows it and the title proves it.

    An empty ``usual`` is filled with what the list tells about its folders.
    """
    named = store.named(kind, {key(name) for title in titles for name in _names(title)})
    pictured = store.pictured(kind, {title.picture for title in titles if title.picture})
    numbered = store.works(kind, {number for title in titles if (number := title.tmdb_id or title.reading.tmdb_id)})
    found: list[Found | None] = []
    usual = Usual() if usual is None else usual
    for title in titles:
        certain = _by_proof(title, named, pictured, numbered)
        if certain is None and not title.reading.is_part:
            certain = choose(title, named)
            by_year = certain or _only_of_its_year(title, named)
            if by_year:
                usual.add(groups(title), by_year.work)
        elif certain:
            usual.add(groups(title), certain.work)
        found.append(certain)
    for position, title in enumerate(titles):
        if found[position] is None and not title.reading.is_part:
            found[position] = choose(title, named, usual)
        known = found[position]
        if known and known.how in STRANGE and usual.at_home(groups(title), known.work) < STRANGE[known.how]:
            found[position] = None
    return found


def _names(title: Title) -> Iterator[str]:
    yield title.reading.name
    yield from (name for name, _year in title.reading.others)
    if title.reading.second:
        yield title.reading.second


def _only_of_its_year(title: Title, named: Mapping[str, Sequence[Named]]) -> Found | None:
    """Near enough to certain to learn from: a folder's languages need many titles and forgive one."""
    year = title.reading.year
    works = [known.work for known in _called(title.reading.name, named) if not year or known.work.year == year]
    return Found(works[0], "year") if len(works) == 1 and (year or works[0].votes >= KNOWN_VOTES) else None


def _by_proof(title: Title, named: Mapping[str, Sequence[Named]], pictured: Mapping[str, Work],
              numbered: Mapping[str, Work]) -> Found | None:
    """The work whose poster or TMDB number a list gives a title, if the name or the year agree."""
    number = title.tmdb_id or title.reading.tmdb_id
    for work, how in ((pictured.get(title.picture or ""), "picture"), (numbered.get(number or ""), "number")):
        if work is None:
            continue
        is_named = any(work == known.work for name in _names(title) for known in named.get(key(name), ()))
        if is_named or work.year and work.year == title.reading.year:
            return Found(work, how)
    return None


# --- The file ------------------------------------------------------------------
SCHEMA_VERSION = 1
_SCHEMA = """
CREATE TABLE title_store (schema_version INTEGER, made_at INTEGER, titles INTEGER);
CREATE TABLE works (kind TEXT, tmdb_id TEXT, year TEXT, votes INTEGER, language TEXT, adult INTEGER, episodes INTEGER,
    documentary INTEGER, stations TEXT, PRIMARY KEY (kind, tmdb_id)) WITHOUT ROWID;
CREATE TABLE facts (number INTEGER PRIMARY KEY, packed BLOB);
CREATE TABLE names (kind TEXT, key TEXT, tmdb_id TEXT, written TEXT, PRIMARY KEY (kind, key, tmdb_id)) WITHOUT ROWID;
CREATE TABLE pictures (kind TEXT, path TEXT, tmdb_id TEXT, PRIMARY KEY (kind, path, tmdb_id)) WITHOUT ROWID;
"""
_COLUMNS = "w.tmdb_id, w.year, w.votes, w.language, w.adult, w.episodes, w.documentary, w.stations"
AT_ONCE = 500  # values in one question to the database


class Store:
    """The works of a file that ``build`` wrote."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    @classmethod
    def open(cls, path: Path) -> Store:
        if not path.is_file():
            raise StoreError("There is no title store at that place.")
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            version, = connection.execute("SELECT schema_version FROM title_store").fetchone() or (None,)
        except sqlite3.DatabaseError as exc:
            connection.close()
            raise StoreError("The title store is damaged.") from exc
        if version != SCHEMA_VERSION:
            connection.close()
            raise StoreError("The title store is of another version. Make it again.")
        return cls(connection)

    def _ask(self, question: str, kind: str, values: Iterable[str]) -> Iterator[tuple[Any, ...]]:
        asked = list(values)
        for start in range(0, len(asked), AT_ONCE):
            part = asked[start:start + AT_ONCE]
            yield from self.connection.execute(question.format(marks=",".join("?" * len(part))), (kind, *part))

    def named(self, kind: str, keys: Iterable[str]) -> dict[str, list[Named]]:
        """The works of each name."""
        named: dict[str, list[Named]] = defaultdict(list)
        for spelled, written, *work in self._ask(
                f"SELECT key, written, {_COLUMNS} FROM names n "
                "JOIN works w ON w.kind = n.kind AND w.tmdb_id = n.tmdb_id WHERE n.kind = ? AND n.key IN ({marks})", kind, keys):
            named[spelled].append(Named(_work(work), frozenset(written.split())))
        return dict(named)

    def has(self, kind: str, title: str) -> bool:
        """Whether any work has the name of a title."""
        return any(self._ask("SELECT 1 FROM names WHERE kind = ? AND key IN ({marks})", kind, (key(title_reading.read(title).name),)))

    def works(self, kind: str, numbers: Iterable[str] | None = None) -> dict[str, Work]:
        """The works with these TMDB IDs, or all."""
        rows = self.connection.execute(f"SELECT {_COLUMNS} FROM works w WHERE kind = ?", (kind,)) if numbers is None else self._ask(
            f"SELECT {_COLUMNS} FROM works w WHERE kind = ? AND tmdb_id IN ({{marks}})", kind, numbers)
        return {work[0]: _work(work) for work in rows}

    def pictured(self, kind: str, paths: Iterable[str]) -> dict[str, Work]:
        """The work of each official poster. One that two works have proves neither."""
        found: dict[str, set[Work]] = defaultdict(set)
        for path, *work in self._ask(
                f"SELECT path, {_COLUMNS} FROM pictures p "
                "JOIN works w ON w.kind = p.kind AND w.tmdb_id = p.tmdb_id WHERE p.kind = ? AND p.path IN ({marks})", kind, paths):
            found[path].add(_work(work))
        return {path: works.pop() for path, works in found.items() if len(works) == 1}

    def facts(self, kind: str, numbers: Iterable[str]) -> dict[str, dict[str, Any]]:
        """All that is known of works, as ``vod_tmdb`` gives it."""
        of_number = {_number(kind, number): number for number in numbers}
        asked, found = list(of_number), {}
        for start in range(0, len(asked), AT_ONCE):
            part = asked[start:start + AT_ONCE]
            for number, packed in self.connection.execute(
                    f"SELECT number, packed FROM facts WHERE number IN ({','.join('?' * len(part))})", part):
                found[of_number[number]] = json.loads(zlib.decompress(packed))
        return found


class StoreError(ValueError):
    """A store that can't be used."""


def _number(kind: str, tmdb_id: str) -> int:
    """Movies and shows are numbered apart, so the facts of both can stand in one table."""
    return 2 * int(tmdb_id) + (kind == "series")


def _work(row: Sequence[Any]) -> Work:
    number, year, votes, language, adult, episodes, documentary, stations = row
    return Work(number, year, votes, language, bool(adult), episodes, bool(documentary), frozenset(filter(None, stations.split("\n"))))


# --- Making it -----------------------------------------------------------------
class Entry(NamedTuple):
    """An identified title of a published list."""
    title: str
    original_title: str
    work: Work
    picture: str | None = None
    facts: bytes | None = None


def names_of(kind: str, titles: Sequence[str], entries: Iterable[tuple[str, str, str]]) -> dict[tuple[str, str], set[str]]:
    """Every name that one list has for its works, by key and TMDB ID, with what it writes around it (``Named.written``).

    ``titles`` are all of its titles, from which its habits are learned, and ``entries`` title, original title and TMDB ID.
    """
    habits = title_reading.Habits(titles)
    names: dict[tuple[str, str], set[str]] = defaultdict(set)
    for title, original_title, number in entries:
        reading = title_reading.read(title, habits, kind=kind)
        for name, year in ((reading.name, reading.year), (reading.second, None), (original_title, None)):
            if name and (spelled := key(name)):
                names[spelled, number].update((article(name), *([year] if year else ())))
    return names


def add_names(connection: sqlite3.Connection, kind: str, names: Mapping[tuple[str, str], Collection[str]]) -> None:
    known = {(spelled, number): written for spelled, number, written in connection.execute(
        "SELECT key, tmdb_id, written FROM names WHERE kind = ?", (kind,))}
    connection.executemany("INSERT OR REPLACE INTO names VALUES (?, ?, ?, ?)", (
        (kind, *name, " ".join(sorted({*written, *known.get(name, "").split()}))) for name, written in names.items()))


def add_works(connection: sqlite3.Connection, kind: str, entries: Iterable[Entry]) -> None:
    for entry in entries:
        *of_work, stations = entry.work
        connection.execute("INSERT OR IGNORE INTO works VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (kind, *of_work, "\n".join(sorted(stations))))
        connection.execute("INSERT OR IGNORE INTO facts VALUES (?, ?)", (_number(kind, entry.work.tmdb_id), entry.facts))
        if entry.picture:
            connection.execute("INSERT OR IGNORE INTO pictures VALUES (?, ?, ?)", (kind, entry.picture, entry.work.tmdb_id))


def work_of(facts: Mapping[str, Any], is_adult: bool = False) -> Work:
    """What tells a work apart, of all that ``vod_tmdb`` knows about it."""
    return Work(facts["tmdbId"], (facts["releaseDate"] or "")[:4] or None, facts["voteCount"] or 0, facts["originalLanguage"],
                is_adult, facts["episodeCount"] or 0, "documentary" in map(str.casefold, facts["genres"] or ()),
                frozenset(station["name"] for station in facts["originalPlatforms"] or () if station.get("name")))


def entry_of(item: Mapping[str, Any]) -> Entry | None:
    """What the store keeps of a published title, or nothing if nobody identified it."""
    facts = vod_last_publish.details(item)
    if facts is None or not facts["tmdbId"]:
        return None
    return Entry(
        item["title"], facts["originalTitle"] or "", work_of(facts, item.get("adult") is True),
        poster_identity(item), zlib.compress(json.dumps(facts, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6))


def _read_part(part: tuple[Path, Mapping[str, Any]]) -> list[tuple[str, Entry | None]]:
    folder, shard = part
    return [(item["title"], entry_of(item)) for item in app_catalog.read_artifact(folder, shard)["items"]]


def _names_of(job: tuple[str, list[str], list[tuple[str, str, str]]]) -> dict[tuple[str, str], set[str]]:
    return names_of(*job)


def _known(works: Sequence[tuple[bytes, str]]) -> list[tuple[Entry, dict[str, set[str]]]]:
    """Works as ``known_works.py`` keeps them, each with the articles in front of its names by their keys."""
    found = []
    for packed, names in works:
        facts = json.loads(zlib.decompress(packed))
        written: dict[str, set[str]] = defaultdict(set)
        for name in names.split("\n"):
            if spelled := key(name):
                written[spelled].add(article(name))
        found.append((Entry("", "", work_of(facts), poster_identity({"artwork": facts}), packed), dict(written)))
    return found


def add_known(connection: sqlite3.Connection, known: Path, pool: concurrent.futures.Executor) -> None:
    """Add the works that people know. What a list told about one stays."""
    with contextlib.closing(sqlite3.connect(f"{known.resolve().as_uri()}?mode=ro", uri=True)) as works:
        for kind in ("movie", "series"):
            rows = works.execute("SELECT facts, names FROM works WHERE kind = ? AND facts IS NOT NULL", (kind,)).fetchall()
            names: dict[tuple[str, str], set[str]] = {}
            for found in pool.map(_known, (rows[start:start + 2000] for start in range(0, len(rows), 2000))):
                add_works(connection, kind, (entry for entry, _names in found))
                names.update(((spelled, entry.work.tmdb_id), articles) for entry, written in found for spelled, articles in written.items())
            add_names(connection, kind, dict(sorted(names.items())))


def build(catalogs: Sequence[Path], out: Path, *, known: Path | None = None, now: int | None = None,
          processes: int | None = None) -> dict[str, int]:
    """Write the store of everything that these published catalogs identified, and of the works that people know."""
    parts = []  # (list, kind, folder, shard)
    for folder in catalogs:
        index = json.loads((folder / "index.json").read_bytes())
        for server in index["servers"]:
            for plural, kind in (("movies", "movie"), ("series", "series")):
                parts.extend(((str(folder), server["serverId"], kind), (folder, shard))
                             for shard in app_catalog.read_artifact(folder, server[plural])["shards"])
    lists: dict[tuple[str, str, str], list[tuple[str, Entry | None]]] = defaultdict(list)
    out.parent.mkdir(parents=True, exist_ok=True)
    made = out.with_name(f".{out.name}.{os.getpid()}")
    try:
        with contextlib.closing(sqlite3.connect(made)) as connection, concurrent.futures.ProcessPoolExecutor(processes) as pool:
            connection.executescript(f"PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF; {_SCHEMA}")
            for (place, _part), titles in zip(parts, pool.map(_read_part, [part for _place, part in parts]), strict=True):
                lists[place].extend((title, entry and entry._replace(facts=None)) for title, entry in titles)
                add_works(connection, place[2], filter(None, (entry for _title, entry in titles)))
            jobs = [(kind, [title for title, _entry in titles],
                     [(entry.title, entry.original_title, entry.work.tmdb_id) for _title, entry in titles if entry])
                    for (_folder, _server, kind), titles in lists.items()]
            for (kind, *_rest), names in zip(jobs, pool.map(_names_of, jobs), strict=True):
                add_names(connection, kind, names)
            count = sum(map(len, lists.values()))
            if not count:
                raise StoreError("The catalogs have no titles.")
            if known:
                add_known(connection, known, pool)
            connection.execute("INSERT INTO title_store VALUES (?, ?, ?)", (SCHEMA_VERSION, now or int(time.time()), count))
            connection.commit()
            told = {"titles": count, **{f"{table}{plural}": connection.execute(
                f"SELECT count(*) FROM {table} WHERE kind = ?", (kind,)).fetchone()[0]
                for table in ("works", "names") for plural, kind in (("OfMovies", "movie"), ("OfShows", "series"))}}
        made.replace(out)
    finally:
        made.unlink(missing_ok=True)
    return told


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--catalog", type=Path, action="append", required=True,
                        help="a folder that the builder or playlist_titles.py wrote, with its index.json; can be repeated")
    parser.add_argument("--known", type=Path, help="what known_works.py collected")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(build(args.catalog, args.out, known=args.known), indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (StoreError, vod.CatalogBuildError, sqlite3.DatabaseError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
