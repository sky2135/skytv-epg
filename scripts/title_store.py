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
    how: str  # "picture", "number", "year", "episodes", "listed year", "next year" or "name"


# So many letters make a name that hardly two works share, and so few one that many do.
LONG, SHORT = 15, 8
# So many people voted for a work that is widely known.
KNOWN_VOTES = 50
FEW_EPISODES, MANY_EPISODES = 4, 7
# A name that several works have is taken for one if its language is at least this usual where the title stands.
USUAL = {(True, True): 0.03, (True, False): 0.1, (False, True): 0.003, (False, False): 0.01}  # is short, is widely known


class Usual:
    """In which languages the works of a folder were made, and those with one label or code.

    "Beast (2022)" in a folder of Indian films is the Tamil one, and nothing else in the title says so. "The Visit (2015)"
    among documentaries is not the horror film.
    """

    WEIGHT = 5  # what the whole list says counts like so many titles of the folder

    def __init__(self) -> None:
        self.whole: Counter[str | None] = Counter()
        self.groups: defaultdict[str, Counter[str | None]] = defaultdict(Counter)
        self.documentaries: Counter[str] = Counter()

    def add(self, groups: Iterable[str], work: Work) -> None:
        self.whole[work.language] += 1
        for group in groups:
            self.groups[group][work.language] += 1
            self.documentaries[group] += work.is_documentary

    def allows(self, groups: Iterable[str], work: Work, least: float) -> bool:
        """Whether a work can be expected there."""
        return self.share(groups, work.language) >= least and (work.is_documentary or not any(
            2 * self.documentaries[group] > self.groups[group].total() >= self.WEIGHT for group in groups if group in self.groups))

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
        if found is None:
            continue
        work, how, is_certain = found
        is_whole = not year and name == f"{reading.name} {reading.year}"  # "Death Race 2000", which is of 1975
        if position and (how not in ("year", "episodes") and not is_whole or work.is_adult):
            continue  # Another way to read a title needs the better proof.
        if not is_certain:
            if usual is None:
                continue
            if not usual.allows(groups(title), work, USUAL[len(spelled) < SHORT, work.votes >= KNOWN_VOTES]):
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
    if title.episodes and work.episodes:  # A list has hardly more episodes of a show than there are, and seldom a few of many.
        least, most = (0.1, 1.5) if length >= LONG else (0.3, 1.1) if work.votes >= KNOWN_VOTES else (0.6, 1.1)
        if not least * work.episodes <= title.episodes <= most * work.episodes + 1:
            return None
    second = title.reading.second  # "Trap (Tuzak)" is no work that nobody calls Tuzak.
    if second and work not in {known.work for known in named.get(key(second), ())}:
        return None
    return work, "name", length >= LONG


def identify(titles: Sequence[Title], kind: str, store: Store) -> list[Found | None]:
    """The work of each title of a list, as far as the store knows it and the title proves it."""
    named = store.named(kind, {key(name) for title in titles for name in _names(title)})
    pictured = store.pictured(kind, {title.picture for title in titles if title.picture})
    numbered = store.works(kind, {number for title in titles if (number := title.tmdb_id or title.reading.tmdb_id)})
    found: list[Found | None] = []
    usual = Usual()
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
    return [known or (None if title.reading.is_part else choose(title, named, usual))
            for title, known in zip(titles, found, strict=True)]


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
    documentary INTEGER, PRIMARY KEY (kind, tmdb_id)) WITHOUT ROWID;
CREATE TABLE facts (number INTEGER PRIMARY KEY, packed BLOB);
CREATE TABLE names (kind TEXT, key TEXT, tmdb_id TEXT, written TEXT, PRIMARY KEY (kind, key, tmdb_id)) WITHOUT ROWID;
CREATE TABLE pictures (kind TEXT, path TEXT, tmdb_id TEXT, PRIMARY KEY (kind, path, tmdb_id)) WITHOUT ROWID;
"""
_COLUMNS = "w.tmdb_id, w.year, w.votes, w.language, w.adult, w.episodes, w.documentary"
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

    def works(self, kind: str, numbers: Iterable[str]) -> dict[str, Work]:
        return {work[0]: _work(work) for work in self._ask(
            f"SELECT {_COLUMNS} FROM works w WHERE kind = ? AND tmdb_id IN ({{marks}})",
            kind, numbers)}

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
    number, year, votes, language, adult, episodes, documentary = row
    return Work(number, year, votes, language, bool(adult), episodes, bool(documentary))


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
        connection.execute("INSERT OR IGNORE INTO works VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (kind, *entry.work))
        connection.execute("INSERT OR IGNORE INTO facts VALUES (?, ?)", (_number(kind, entry.work.tmdb_id), entry.facts))
        if entry.picture:
            connection.execute("INSERT OR IGNORE INTO pictures VALUES (?, ?, ?)", (kind, entry.picture, entry.work.tmdb_id))


def entry_of(item: Mapping[str, Any]) -> Entry | None:
    """What the store keeps of a published title, or nothing if nobody identified it."""
    facts = vod_last_publish.details(item)
    if facts is None or not facts["tmdbId"]:
        return None
    return Entry(
        item["title"], facts["originalTitle"] or "",
        Work(facts["tmdbId"], (facts["releaseDate"] or "")[:4] or None, facts["voteCount"] or 0, facts["originalLanguage"],
             item.get("adult") is True, facts["episodeCount"] or 0, "documentary" in (facts["genres"] or ())),
        poster_identity(item), zlib.compress(json.dumps(facts, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6))


def _read_part(part: tuple[Path, Mapping[str, Any]]) -> list[tuple[str, Entry | None]]:
    folder, shard = part
    return [(item["title"], entry_of(item)) for item in app_catalog.read_artifact(folder, shard)["items"]]


def _names_of(job: tuple[str, list[str], list[tuple[str, str, str]]]) -> dict[tuple[str, str], set[str]]:
    return names_of(*job)


def build(catalogs: Sequence[Path], out: Path, *, now: int | None = None, processes: int | None = None) -> dict[str, int]:
    """Write the store of everything that these published catalogs identified."""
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
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(build(args.catalog, args.out), indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (StoreError, vod.CatalogBuildError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
