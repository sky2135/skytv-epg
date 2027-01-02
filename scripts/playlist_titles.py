#!/usr/bin/env python3
"""The movies and shows of anybody's list: read, identified and written for the app.

    python3 scripts/playlist_titles.py --list playlist.m3u --store titles.sqlite3 --out catalog
    python3 scripts/playlist_titles.py --movies get_vod_streams.json --movie-folders get_vod_categories.json \\
        --shows get_series.json --show-folders get_series_categories.json --store titles.sqlite3 --out catalog

Nobody has to have seen the list before. An M3U playlist writes each episode on a line of its own; the lines of a show are
put together again. ``title_reading`` finds the names, and ``title_store`` the works behind them without asking anybody.
What it doesn't know is looked up at TMDB if the environment has a key for it (TMDB_READ_ACCESS_TOKEN or TMDB_API_KEY).

``build_skytvplayer_catalog`` writes the result, with the steps that also make those of our own lists. So the files are
the same, and there is one engine to improve. It gets each title in the one layout that it knows best:
"EN ★ MaXXXine - 2024 [4K]" arrives as "MaXXXine (2024) [4K]" with English as its language.

The address of a stream holds its owner's login. Only its number and its kind are read from it (see ``playlist``).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
import csv
from dataclasses import dataclass, field
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_skytvplayer_catalog as app_catalog
import build_vod_catalogs as vod
from category_language import CategoryLanguageResolver, ProviderLanguageProfile
import playlist
import title_reading
from title_reading import Habits, Reading
import title_store
from vod_poster_index import poster_identity
from vod_series_language import language_word
import vod_tmdb

SERVER = "server_4"  # our own servers are 1 to 3
MAX_LINES = 3_000_000
FOLDERS_SHOWN = 12
SHOWS_FOLDER = "Series"  # of a show that has a folder of its own


@dataclass
class Item:
    """A movie or a show of a list."""
    item_id: str
    reading: Reading
    folder: str = ""
    facts: dict[str, Any] = field(default_factory=dict)  # what else the list says, in the words of an Xtream server
    episodes: list[dict[str, Any]] = field(default_factory=list)
    found: title_store.Found | None = None


@dataclass
class Listed:
    movies: list[Item] = field(default_factory=list)
    shows: list[Item] = field(default_factory=list)
    left_out: Counter[str] = field(default_factory=Counter)


# --- Playlists -----------------------------------------------------------------
_EPISODE_KINDS = frozenset("series serie tvshow tvshows episode episodes".split())
_SHOW_PATH = re.compile(r"/series/", re.I)
_EXTENSION = re.compile(r"\.([A-Za-z0-9]{2,5})\Z")
_NUMBER = re.compile(r"(?:tmdb[:=_-]?)?([1-9]\d{0,8})\Z", re.I)
_TITLES_FOLDER = re.compile(r"(?<![^\W_])(?:vod|movies?|films?|filmes?|pel[ií]culas?|filme|filmy|kino|sinema)(?![^\W_])", re.I)
_YEAR_AT_THE_END = re.compile(r"[(\[]\s*(?:19|20)\d\d\s*[)\]]\s*(?:[(\[][^()\[\]]*[)\]]\s*)*\Z")


@dataclass(frozen=True)
class Line:
    """A movie or an episode as a playlist has it."""
    item_id: str
    title: str
    folder: str
    is_episode: bool
    facts: dict[str, Any]


def _kind(attributes: Mapping[str, str], title: str, folder: str, address: str) -> str | None:
    """Whether a line is a "movie" or an "episode". A channel is neither."""
    told = {attributes.get("tvg-type", "").casefold(), attributes.get("type", "").casefold()}
    path = playlist._parts(address)[0]
    has_place = bool(title_reading._PLACE_SHORT.search(title) or title_reading._PLACE_WORDS.search(title))
    if told & _EPISODE_KINDS or _SHOW_PATH.search(path):
        return "episode"
    if playlist._is_film(attributes, address):
        return "episode" if has_place else "movie"
    if has_place:
        return "episode"
    return "movie" if _TITLES_FOLDER.search(folder) and _YEAR_AT_THE_END.search(title) else None


def _m3u(text: str, left_out: Counter[str]) -> Iterator[Line]:
    told: tuple[dict[str, str], str] | None = None
    group = ""

    def line_of(address: str) -> Line | None:
        assert told is not None
        attributes, name = told
        title = playlist._shown(name or attributes.get("tvg-name", ""))
        folder = playlist._shown(attributes.get("group-title") or attributes.get("group") or group)
        kind = _kind(attributes, title, folder, address)
        if kind is None:
            left_out["a channel"] += 1
            return None
        extension = _EXTENSION.search(playlist._parts(address)[0])
        number = _NUMBER.fullmatch(attributes.get("tmdb-id") or attributes.get("tmdb") or "")
        facts = {"stream_icon": attributes.get("tvg-logo") or attributes.get("logo"),
                 "container_extension": extension and extension[1].lower(), "tmdb_id": number and number[1]}
        return Line(playlist._stream_number(address), title, folder, kind == "episode",
                    {name: value for name, value in facts.items() if value})

    for raw in text.split("\n"):
        raw = raw.strip()
        if not raw:
            continue
        opening = raw[:8].upper()
        if opening.startswith("#EXTINF"):
            if told and (line := line_of("")):
                yield line
            if told:
                group = ""
            told = playlist._extinf(raw)
        elif opening.startswith("#EXTGRP"):
            group = raw.partition(":")[2].strip()
        elif raw[0] != "#":
            if told and (line := line_of(raw)):
                yield line
            told, group = None, ""
    if told and (line := line_of("")):
        yield line


_COLUMNS = {**playlist._COLUMNS, "stream_id": ("stream_id", "vod_id", "stream", "id"),
            "name": ("name", "title", "stream_display_name", "movie", "show")}


def _table(text: str) -> Iterator[Line]:
    heading = text.partition("\n")[0]
    rows = csv.DictReader(io.StringIO(text), delimiter=max(",;\t|", key=heading.count))
    try:
        named = {re.sub(r"[\s-]+", "_", (title or "").strip().casefold()): title for title in rows.fieldnames or ()}
        columns = {part: next((named[title] for title in _COLUMNS[part] if title in named), None)
                   for part in ("stream_id", "name", "category")}
        if columns["name"] is None:
            raise playlist.PlaylistError("The list is no playlist, no answer of a server, and no table with titles.")
        for row in rows:
            title = playlist._shown(row.get(columns["name"]) or "")
            yield Line(*((row.get(columns[part]) or "").strip() if columns[part] else "" for part in ("stream_id",)), title,
                       playlist._shown(row.get(columns["category"]) or "") if columns["category"] else "",
                       bool(title_reading._PLACE_SHORT.search(title)), {})
    except csv.Error as exc:
        raise playlist.PlaylistError("The table is damaged.") from exc


def read_playlist(content: bytes) -> Listed:
    """The movies and shows of an M3U playlist or a table."""
    text = playlist._decoded(content)
    listed = Listed()
    is_m3u = re.search(r"^\s*#EXT(?:INF|M3U)", text[:1 << 20], re.I | re.M)
    lines: dict[str, Line] = {}
    alike: Counter[tuple[str, str]] = Counter()
    for line in _m3u(text, listed.left_out) if is_m3u else _table(text):
        if not line.title:
            listed.left_out["without a name"] += 1
            continue
        alike[line.title, line.folder] += 1
        known = lines.get(line.item_id)
        if known and known.title == line.title:
            listed.left_out["the same stream again"] += 1
            continue
        item_id = vod.normalize_item_id(line.item_id)
        if not item_id or known:
            told = f"{line.title}\0{line.folder}\0{alike[line.title, line.folder]}"
            item_id = _made_up("p", told)
        lines[item_id] = Line(item_id, line.title, line.folder, line.is_episode, line.facts)
        if len(lines) > MAX_LINES:
            raise playlist.PlaylistError(f"The list has more than {MAX_LINES:,} movies and episodes.")
    if not lines:
        raise playlist.PlaylistError("The list has no movies or shows.")
    movies = [line for line in lines.values() if not line.is_episode]
    habits = Habits(line.title for line in movies)
    listed.movies = [Item(line.item_id, title_reading.read(line.title, habits, kind="movie"), line.folder, line.facts)
                     for line in movies]
    listed.shows = shows_of([line for line in lines.values() if line.is_episode])
    return listed


def _made_up(letter: str, told: str) -> str:
    return letter + hashlib.sha256(told.encode("utf-8")).hexdigest()[:20]


def shows_of(episodes: Sequence[Line]) -> list[Item]:
    """The shows that single lines of episodes belong to."""
    habits = Habits(dict.fromkeys(title_reading.show_part(line.title) for line in episodes))
    folders = list(dict.fromkeys(line.folder for line in episodes))
    of_folders = Habits(folders)
    by_folder: dict[str, list[tuple[Line, Reading]]] = defaultdict(list)
    for line in episodes:
        by_folder[line.folder].append((line, title_reading.read(line.title, habits, kind="episode")))
    shows: dict[tuple[Any, ...], Item] = {}
    pictures: dict[tuple[Any, ...], Counter[str]] = defaultdict(Counter)
    for folder, lines in by_folder.items():
        own = None if title_reading._only_marks(folder) else title_reading.read(folder, of_folders, kind="series")
        behind = [reading.name for _line, reading in lines if reading.stands_behind and reading.name]
        # "S01E02 - Pilot": where every episode has another name, the folder is the show.
        names_episodes = own is not None and len(behind) > 1 and len(set(behind)) > len(behind) / 2
        own_folder = own is not None and {title_store.key(own.name)} >= {
            title_store.key(reading.name) for _line, reading in lines
            if reading.name and not (names_episodes and reading.stands_behind)}
        for line, reading in lines:
            title = reading.behind
            if not reading.name or names_episodes and reading.stands_behind:
                title = reading.name
                show = own or Reading(folder or line.title)
                labels = tuple(dict.fromkeys((*show.labels, *reading.labels)))
                reading = show._replace(labels=labels, place=reading.place._replace(
                    season=reading.place.season if reading.place.season is not None else show.place.season))
            place = reading.place
            copy = folder, title_store.key(reading.name), reading.year, tuple(map(str.casefold, reading.labels))
            if copy not in shows:
                shows[copy] = Item(_made_up("s", "\0".join(map(str, copy))), reading._replace(place=title_reading.Place()),
                                   SHOWS_FOLDER if own_folder else folder)
            season = 1 if place.season is None else place.season
            number = place.episode if place.episode is not None else len(shows[copy].episodes) + 1
            shows[copy].episodes.append({
                "id": line.item_id, "season": season, "episode_num": number, "title": title or f"Episode {number}",
                "container_extension": line.facts.get("container_extension", "")})
            if picture := line.facts.get("stream_icon"):
                pictures[copy][picture] += 1
            if number := line.facts.get("tmdb_id"):
                shows[copy].facts.setdefault("tmdb_id", number)
    for copy, seen in pictures.items():
        shows[copy].facts["cover"] = seen.most_common(1)[0][0]
    return list(shows.values())


# --- Answers of an Xtream server -------------------------------------------------
_OWN_FIELDS = frozenset("name title stream_display_name category_id category_ids category_name num".split())


def _rows(content: bytes | None) -> list[Mapping[str, Any]]:
    return playlist._json(playlist._decoded(content)) if content else []


def read_server(movies: bytes | None = None, movie_folders: bytes | None = None, shows: bytes | None = None,
                show_folders: bytes | None = None, details: Mapping[str, Any] = {}) -> Listed:
    """The movies and shows of a server: get_vod_streams, get_series and the names of their folders.

    ``details`` are its answers to get_series_info by show, as far as somebody asked for them.
    """
    listed = Listed()
    for kind, content, folders, items in (("movie", movies, movie_folders, listed.movies),
                                          ("series", shows, show_folders, listed.shows)):
        named = playlist._folders(_rows(folders))
        rows = []
        for row in _rows(content):
            item_id = vod.normalize_item_id(playlist._said(row, *(("stream_id", "vod_id") if kind == "movie" else ("series_id",)), "id"))
            title = playlist._shown(playlist._said(row, "name", "title", "stream_display_name"))
            if item_id and title:
                folder = playlist._said(row, "category_name") or named.get(playlist._said(row, "category_id"), "")
                rows.append((item_id, title, playlist._shown(folder), row))
            else:
                listed.left_out["without a name or number"] += 1
        habits = Habits(title for _id, title, _folder, _row in rows)
        seen: set[str] = set()
        for item_id, title, folder, row in rows:
            if item_id in seen:
                listed.left_out["the same number again"] += 1
                continue
            seen.add(item_id)
            facts = {name: value for name, value in row.items() if name not in _OWN_FIELDS}
            episodes = list(_episodes(details.get(item_id))) if kind == "series" else []
            items.append(Item(item_id, title_reading.read(title, habits, kind=kind), folder, facts, episodes))
    if not listed.movies and not listed.shows:
        raise playlist.PlaylistError("The list has no movies or shows.")
    return listed


def _episodes(detail: Any) -> Iterator[dict[str, Any]]:
    """The rows of a show's get_series_info answer: by season, or as some servers' one list after the other."""
    seasons = detail.get("episodes") if isinstance(detail, Mapping) else None
    for rows in seasons.values() if isinstance(seasons, Mapping) else seasons if isinstance(seasons, list) else ():
        yield from (row for row in (rows if isinstance(rows, list) else ()) if isinstance(row, dict))


# --- The works behind the titles ---------------------------------------------------
def identify(items: Sequence[Item], kind: str, store: title_store.Store) -> None:
    titles = []
    for item in items:
        artwork = vod.normalize_artwork([item.facts])
        number = vod.normalize_tmdb_id([item.facts])
        episodes = {(str(row.get("season")), str(row.get("episode_num"))) for row in item.episodes}
        titles.append(title_store.Title(item.reading, item.folder, poster_identity({"artwork": artwork}), number, len(episodes)))
    for item, found in zip(items, title_store.identify(titles, kind, store), strict=True):
        item.found = found


# --- Languages -----------------------------------------------------------------------
def _codes(reading: Reading) -> Iterator[str]:
    """The labels of a title that are a code for a country or a language: "EN", "4K-DE", "LAT"."""
    for label in (reading.front, *reading.labels):
        if label and label.isupper() and len(label) <= 12 and not (len(label) > 3 and language_word(label.casefold())):
            yield label


def languages(items: Sequence[Item]) -> list[list[str]]:
    """The languages that the codes at the titles say, in the meaning that they have in this list.

    "GR" is Greek in one list and Gujarati in another. What a folder says, and a language that is written out at a title,
    the builder reads by itself.
    """
    originals = [item.found.work.language if item.found else None for item in items]
    folders = [item.folder for item in items]
    of_item: list[str | None] = [None] * len(items)
    coded = []
    for position, item in enumerate(items):
        for code in _codes(item.reading):
            if title_reading._told_by(code) & {title_reading.PLACE} or code == item.reading.front:
                of_item[position] = code
                coded.append((f"{code} - {item.reading.name}", item.folder, originals[position]))
                break
    profile = ProviderLanguageProfile(folders, coded)
    alone = CategoryLanguageResolver()
    spoken = []
    for code, item, original in zip(of_item, items, originals, strict=True):
        said = profile.resolve(f"{code} - {item.reading.name}", item.folder) if code else None
        if said is not None and said.source != "title_tag":
            said = None
        if code and said is None and title_reading._told_by(code) & {title_reading.PLACE}:
            said = alone.resolve(f"[{code}]")
        spoken.append(said.combine(original) if said else [])
    return spoken


# --- For the builder ------------------------------------------------------------------
def shown(reading: Reading) -> str:
    """The title in the layout that the builder and the app know best: "Dune (2021) [4K] (Hindi)"."""
    title = reading.name + (f" ({reading.year})" if reading.year else "")
    if reading.place.season is not None:
        title += f" (Season {reading.place.season}" + (f"-{reading.place.last}" if reading.place.last else "") + ")"
    for label in reading.labels:
        told = title_reading._told_by(label, True)
        names_language = any(language_word(word.casefold()) for word in title_reading._words(label) if len(word) > 3)
        if told & {title_reading.PICTURE, title_reading.SOUND}:
            title += f" [{label}]"
        elif names_language:
            title += f" ({label})"
    return title[:300]


def source_of(listed: Listed) -> dict[str, Any]:
    """The list as the builder takes it."""
    source: dict[str, Any] = {"series_details": {}}
    for kind, items, rows_key, folders_key in (("movie", listed.movies, "get_vod_streams", "get_vod_categories"),
                                               ("series", listed.shows, "get_series", "get_series_categories")):
        folders = {name: str(number) for number, name in enumerate(dict.fromkeys(item.folder for item in items if item.folder), 1)}
        source[folders_key] = [{"category_id": number, "category_name": name} for name, number in folders.items()]
        source[rows_key] = rows = []
        for item, spoken in zip(items, languages(items), strict=True):
            row = {**item.facts, "stream_id" if kind == "movie" else "series_id": item.item_id, "name": shown(item.reading),
                   "category_id": folders.get(item.folder, "")}
            if spoken:
                row["audio_languages"] = spoken
            rows.append(row)
            if item.episodes:
                seasons: dict[str, list[dict[str, Any]]] = defaultdict(list)
                for episode in item.episodes:
                    seasons[str(episode.get("season", 1))].append(episode)
                source["series_details"][item.item_id] = {"episodes": dict(seasons)}
    return source


_HOW = {"picture": "matched_poster", "number": "matched_id"}


class Lookup:
    """Tells the builder what the store knows of a title, and asks TMDB for the rest if somebody gave a key."""

    def __init__(self, listed: Listed, store: title_store.Store, tmdb: vod_tmdb.TmdbClient | None = None):
        self.tmdb = tmdb
        self.stats = tmdb.stats if tmdb else {"requests": 0}
        self.max_requests = tmdb.max_requests if tmdb else 0
        self.works: dict[tuple[str, str], tuple[str, str]] = {}
        self.facts: dict[tuple[str, str], dict[str, Any]] = {}
        self.services: dict[tuple[str, str], Any] = {}
        for kind, items in (("movie", listed.movies), ("series", listed.shows)):
            found = {item.item_id: item.found for item in items if item.found}
            self.works.update({(kind, item_id): (known.work.tmdb_id, _HOW.get(known.how, "matched_search"))
                               for item_id, known in found.items()})
            for number, facts in store.facts(kind, {known.work.tmdb_id for known in found.values()}).items():
                service = facts.pop("service", None)
                self.facts[kind, number] = facts
                if service:
                    self.services[kind, number] = service

    def trending(self, kind: str) -> Any:
        return self.tmdb.trending(kind) if self.tmdb else []

    def enrich(self, item: Mapping[str, Any], kind: str) -> dict[str, Any]:
        if known := self.works.get((kind, item["id"])):
            number, status = known
            return {**self.facts[kind, number], "matchStatus": status}
        if self.tmdb is None:
            return vod_tmdb._empty(None)
        self.tmdb.max_requests = self.max_requests
        return self.tmdb.enrich(item, kind)


def report(listed: Listed, out: Path, seconds: float) -> dict[str, Any]:
    """How much of the list was read and identified, and the largest folders with titles that nobody knows."""
    told: dict[str, Any] = {}
    unknown: Counter[str] = Counter()
    ids = {"movies": {}, "series": {}}
    for item in app_catalog.published_titles(out, {SERVER}):
        ids["movies" if "providerStreamId" in item else "series"][item["id"]] = (item["tmdbId"], item["language"])
    for name, items, published in (("movies", listed.movies, ids["movies"]), ("shows", listed.shows, ids["series"])):
        told[name] = len(items)
        told[f"{name}Identified"] = sum(bool(number) for number, _language in published.values())
        told[f"{name}FromStore"] = sum(item.found is not None for item in items)
        told[f"{name}WithLanguage"] = sum(language != "und" for _number, language in published.values())
        unknown.update(item.folder for item in items if not published.get(item.item_id, (None,))[0])
    return {**told, "episodes": sum(len(item.episodes) for item in listed.shows), "leftOut": dict(listed.left_out),
            "largestFoldersWithUnknownTitles": dict(unknown.most_common(FOLDERS_SHOWN)), "seconds": round(seconds, 1)}


def make(listed: Listed, store: Path, out: Path, *, tmdb: vod_tmdb.TmdbClient | None = None, now: str = "") -> dict[str, Any]:
    """Write the files of a list for the app to ``out`` and return the report."""
    started = time.monotonic()
    known = title_store.Store.open(store)
    for kind, items in (("movie", listed.movies), ("series", listed.shows)):
        identify(items, kind, known)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".titles-", dir=out.parent) as work:
        app_catalog.build(out, Path(work), [(SERVER, source_of(listed), None)], Lookup(listed, known, tmdb),  # type: ignore[arg-type]
                          vod.generated_timestamp(now))
    return report(listed, out, time.monotonic() - started)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", type=Path, help="an M3U playlist or a table")
    parser.add_argument("--movies", type=Path, help="an Xtream server's get_vod_streams answer")
    parser.add_argument("--movie-folders", type=Path, help="its get_vod_categories answer")
    parser.add_argument("--shows", type=Path, help="its get_series answer")
    parser.add_argument("--show-folders", type=Path, help="its get_series_categories answer")
    parser.add_argument("--store", type=Path, required=True, help="what title_store.py wrote")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tmdb-cache", type=Path, help="where answers of TMDB are kept for the next time")
    parser.add_argument("--tmdb-requests", type=int, default=1500)
    args = parser.parse_args(argv)
    if bool(args.list) == bool(args.movies or args.shows):
        parser.error("Give either --list, or the answers of a server with --movies and --shows.")
    if args.list:
        listed = read_playlist(args.list.read_bytes())
    else:
        listed = read_server(*(path.read_bytes() if path else None
                               for path in (args.movies, args.movie_folders, args.shows, args.show_folders)))
    token, key = os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", "")
    with tempfile.TemporaryDirectory() as work:
        tmdb = vod_tmdb.TmdbClient(args.tmdb_cache or Path(work), token, key, args.tmdb_requests) if token or key else None
        try:
            told = make(listed, args.store, args.out, tmdb=tmdb)
        finally:
            if tmdb:
                tmdb.close()
    print(json.dumps(told, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (playlist.PlaylistError, title_store.StoreError, vod.CatalogBuildError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
