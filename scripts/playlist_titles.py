#!/usr/bin/env python3
"""The movies and shows of anybody's list: read, identified and written for the app.

    python3 scripts/playlist_titles.py --list playlist.m3u --store titles.sqlite3 --out catalog
    python3 scripts/playlist_titles.py --movies get_vod_streams.json --movie-folders get_vod_categories.json \\
        --shows get_series.json --show-folders get_series_categories.json --store titles.sqlite3 --out catalog

Nobody has to have seen the list before. An M3U playlist writes each episode on a line of its own; the lines of a show are
put together again. ``title_reading`` finds the names, and ``title_store`` the works behind them without asking anybody.
``title_search`` asks TMDB about the rest if the environment has a key for it (TMDB_READ_ACCESS_TOKEN or TMDB_API_KEY).

``build_skytvplayer_catalog`` writes the result, with the steps that also make those of our own lists. So the files are
the same, and there is one engine to improve. It gets each title in the one layout that it knows best:
"EN ★ MaXXXine - 2024 [4K]" arrives as "MaXXXine (2024) [4K]" with English as its language.

The address of a stream holds its owner's login. Only its number and its kind are read from it (see ``playlist``).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import closing
import csv
from dataclasses import dataclass, field, replace
from functools import lru_cache, partial
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from adult_folders import says_adult
import build_skytvplayer_catalog as app_catalog
import build_vod_catalogs as vod
from category_language import (CategoryLanguage, CategoryLanguageResolver, ProviderLanguageProfile, _abbreviation_languages, _fold,
                               _mode, _tokens)
from list_language import Audience, NATIVE, way, words
import playlist
from side_by_side import for_each, side_by_side
import title_reading
from title_reading import Habits, Reading
import title_search
import title_store
from vod_poster_index import poster_identity
from vod_series_language import language_word
import vod_tmdb

SERVER = "server_4"  # our own servers are 1 to 3
MAX_LINES = 3_000_000
PIECE, TOGETHER = 8_000_000, 10_000  # so many letters of a playlist and so many titles are read in one process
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
    told: dict[str, Any] | None = None  # by TMDB about its work, if the store doesn't have it
    spoken: str = ""  # the languages that the list says itself: "English;French"


@dataclass
class Listed:
    movies: list[Item] = field(default_factory=list)
    shows: list[Item] = field(default_factory=list)
    left_out: Counter[str] = field(default_factory=Counter)


# --- Playlists -----------------------------------------------------------------
_YES = frozenset(("1", "true", "yes"))
_EPISODE_KINDS = frozenset("series serie tvshow tvshows episode episodes".split())
_SHOW_PATH = re.compile(r"/series/", re.I)
_EXTENSION = re.compile(r"\.([A-Za-z0-9]{2,5})\Z")
_HOST = re.compile(r"[a-z][a-z0-9+.-]*://[^/?#:]+", re.I)
_NUMBER = re.compile(r"(?:tmdb[:=_-]?)?([1-9]\d{0,8})\Z", re.I)
_TITLES_FOLDER = re.compile(r"(?<![^\W_])(?:vod|movies?|films?|filmes?|pel[ií]culas?|filme|filmy|kino|sinema)(?![^\W_])", re.I)
_YEAR_AT_THE_END = re.compile(r"[(\[]\s*(?:19|20)\d\d\s*[)\]]\s*(?:[(\[][^()\[\]]*[)\]]\s*)*\Z")


class Line(NamedTuple):
    """A movie or an episode as a playlist has it."""
    item_id: str
    title: str
    folder: str = ""
    is_episode: bool = False
    picture: str = ""
    extension: str = ""
    tmdb_id: str = ""
    spoken: str = ""
    is_adult: bool = False
    released: str = ""  # a year or a day

    def facts(self) -> dict[str, Any]:
        """What the line says besides its name, in the words of an Xtream server."""
        return {name: value for name, value in (("stream_icon", self.picture), ("container_extension", self.extension),
                                                ("tmdb_id", self.tmdb_id), ("is_adult", self.is_adult), ("year", self.released)) if value}


def _kind(attributes: Mapping[str, str], title: str, folder: str, path: str) -> str | None:
    """Whether a line is a "movie" or an "episode". A channel is neither."""
    told = {attributes.get("tvg-type", "").casefold(), attributes.get("type", "").casefold()}
    if attributes.get("media", "").casefold() in _YES:  # Kodi's word for what is no channel
        told.add("vod")
    if told & _EPISODE_KINDS or _SHOW_PATH.search(path):
        return "episode"
    has_place = bool(title_reading._PLACE_SHORT.search(title) or title_reading._PLACE_WORDS.search(title))
    if told & playlist._KINDS or playlist._FILM_FILE.search(path) or playlist._FILM_FOLDER.search(path):
        return "episode" if has_place else "movie"
    if has_place:
        return "episode"
    return "movie" if _TITLES_FOLDER.search(folder) and _YEAR_AT_THE_END.search(title) else None


def _m3u(text: str) -> tuple[list[Line], int]:
    """The movies and episodes of a playlist, and how many channels it has."""
    lines: list[Line] = []
    channels = 0
    told: tuple[dict[str, str], str] | None = None
    group = ""

    def add(address: str) -> None:
        nonlocal channels
        assert told is not None
        attributes, name = told
        title = playlist._shown(name or attributes.get("tvg-name", ""))
        folder = playlist._shown(attributes.get("group-title") or attributes.get("group") or group)
        path = playlist._parts(address)[0]
        picture = attributes.get("tvg-logo") or attributes.get("logo") or ""
        if (host := _HOST.match(address)) and picture[:len(host[0])].casefold() == host[0].casefold():
            picture = ""  # It would tell where the list is from.
        kind = _kind(attributes, title, folder, path)
        if kind is None:
            channels += 1
            return
        extension = _EXTENSION.search(path)
        number = _NUMBER.fullmatch(attributes.get("tmdb-id") or attributes.get("tmdb") or "")
        is_adult = attributes.get("adult", "").casefold() in _YES or attributes.get("parent-code", "0") not in ("", "0")
        lines.append(Line(playlist._stream_number(address), title, folder, kind == "episode",
                          picture, extension[1].lower() if extension else "", number[1] if number else "",
                          attributes.get("tvg-language", ""), is_adult))

    for raw in text.split("\n"):
        raw = raw.strip()
        if not raw:
            continue
        opening = raw[:8].upper()
        if opening.startswith("#EXTINF"):
            if told:  # The one before has no address.
                add("")
                group = ""
            told = playlist._extinf(raw)
        elif opening.startswith("#EXTGRP"):
            group = raw.partition(":")[2].strip()
        elif raw[0] != "#":
            if told:
                add(raw)
            told, group = None, ""
    if told:
        add("")
    return lines, channels


def _cut(text: str) -> list[str]:
    """A long playlist in pieces that can be read side by side. Each ends behind an address."""
    pieces = []
    start = 0
    while len(text) - start > 1.5 * PIECE:
        end = start + PIECE
        while 0 <= (end := text.find("\n#", end + 1)) and text[text.rfind("\n", start, end) + 1] in "#\n":
            pass
        if end < 0:
            break
        pieces.append(text[start:end])
        start = end + 1
    return [*pieces, text[start:]]


_COLUMNS = {**playlist._COLUMNS, "stream_id": ("stream_id", "vod_id", "stream", "id"),
            "name": ("name", "title", "stream_display_name", "movie", "show"),
            "released": ("year", "releasedate", "release_date", "released")}


def _table(text: str) -> Iterator[Line]:
    heading = text.partition("\n")[0]
    rows = csv.DictReader(io.StringIO(text), delimiter=max(",;\t|", key=heading.count))
    try:
        named = {re.sub(r"[\s-]+", "_", (title or "").strip().casefold()): title for title in rows.fieldnames or ()}
        columns = {part: next((named[title] for title in _COLUMNS[part] if title in named), None)
                   for part in ("stream_id", "name", "category", "released")}
        if columns["name"] is None:
            raise playlist.PlaylistError("The list is no playlist, no answer of a server, and no table with titles.")
        for row in rows:
            title = playlist._shown(row.get(columns["name"]) or "")
            number, folder, released = ((row.get(columns[part]) or "") if columns[part] else ""
                                        for part in ("stream_id", "category", "released"))
            is_episode = bool(title_reading._PLACE_SHORT.search(title))  # Its day is not the show's.
            yield Line(number.strip(), title, playlist._shown(folder), is_episode, released="" if is_episode else released)
    except csv.Error as exc:
        raise playlist.PlaylistError("The table is damaged.") from exc


def read_playlist(content: bytes, store: title_store.Store | None = None) -> Listed:
    """The movies and shows of an M3U playlist or a table.

    A ``store`` tells which words in front of the names are labels: behind them stand works that it knows.
    """
    text = playlist._decoded(content)
    listed = Listed()
    if re.search(r"^\s*#EXT(?:INF|M3U)", text[:1 << 20], re.I | re.M):
        pieces = _cut(text)
        read = side_by_side(_m3u, pieces)
        found: Iterable[Line] = (line for lines, _channels in read for line in lines)
        if channels := sum(channels for _lines, channels in read):
            listed.left_out["a channel"] = channels
    else:
        found = _table(text)
    lines: dict[str, Line] = {}
    alike: Counter[tuple[str, str]] = Counter()
    for line in found:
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
            item_id = _made_up("p", f"{line.title}\0{line.folder}\0{alike[line.title, line.folder]}")
        lines[item_id] = line._replace(item_id=item_id)
        if len(lines) > MAX_LINES:
            raise playlist.PlaylistError(f"The list has more than {MAX_LINES:,} movies and episodes.")
    if not lines:
        raise playlist.PlaylistError("The list has no movies or shows.")
    movies = [line for line in lines.values() if not line.is_episode]
    readings = _readings([line.title for line in movies], "movie", store)
    listed.movies = [Item(line.item_id, reading, line.folder, line.facts(), spoken=line.spoken)
                     for line, reading in zip(movies, readings, strict=True)]
    listed.shows = shows_of([line for line in lines.values() if line.is_episode], store)
    return listed


def _readings(titles: Sequence[str], kind: str, store: title_store.Store | None) -> list[Reading]:
    known_as = "movie" if kind == "movie" else "series"
    habits = Habits(dict.fromkeys(map(title_reading.show_part, titles)) if kind == "episode" else titles,
                    partial(store.has, known_as) if store else None)
    return for_each(partial(title_reading.read, habits=habits, kind=kind), titles, together=TOGETHER)


def _made_up(letter: str, told: str) -> str:
    return letter + hashlib.sha256(told.encode("utf-8")).hexdigest()[:20]


def _episode(line: Line, season: int, number: int, title: str) -> dict[str, Any]:
    """An episode in the words of the builder, which then has to read it only once (``vod_series``)."""
    return {"id": line.item_id, "seasonNumber": season, "episodeNumber": number, "title": title or f"Episode {number}",
            "containerExtension": line.extension or None, "addedAt": None, "airDate": None, "overview": None,
            "durationSeconds": None, "stillUrl": None}


def shows_of(episodes: Sequence[Line], store: title_store.Store | None = None) -> list[Item]:
    """The shows that single lines of episodes belong to."""
    folders = list(dict.fromkeys(line.folder for line in episodes))
    of_folders = Habits(folders)
    by_folder: dict[str, list[tuple[Line, Reading]]] = defaultdict(list)
    for line, reading in zip(episodes, _readings([line.title for line in episodes], "episode", store), strict=True):
        by_folder[line.folder].append((line, reading))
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
                                   SHOWS_FOLDER if own_folder else folder, spoken=line.spoken)
            season = 1 if place.season is None else place.season
            number = place.episode if place.episode is not None else len(shows[copy].episodes) + 1
            shows[copy].episodes.append(_episode(line, season, number, title))
            if line.picture:
                pictures[copy][line.picture] += 1
            if line.tmdb_id:
                shows[copy].facts.setdefault("tmdb_id", line.tmdb_id)
            if line.is_adult or own_folder and says_adult(folder):
                shows[copy].facts["is_adult"] = True
    for copy, seen in pictures.items():
        shows[copy].facts["cover"] = seen.most_common(1)[0][0]
    return list(shows.values())


# --- Answers of an Xtream server -------------------------------------------------
_OWN_FIELDS = frozenset("name title stream_display_name stream_id vod_id series_id category_id category_ids category_name num".split())


def _rows(content: bytes | None) -> list[Mapping[str, Any]]:
    return playlist._json(playlist._decoded(content)) if content else []


def read_server(movies: bytes | None = None, movie_folders: bytes | None = None, shows: bytes | None = None,
                show_folders: bytes | None = None, details: Mapping[str, Any] = {},
                store: title_store.Store | None = None) -> Listed:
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
        titles = [title for _id, title, _folder, _row in rows]
        seen: set[str] = set()
        for (item_id, _title, folder, row), reading in zip(rows, _readings(titles, kind, store), strict=True):
            if item_id in seen:
                listed.left_out["the same number again"] += 1
                continue
            seen.add(item_id)
            facts = {name: value for name, value in row.items() if name not in _OWN_FIELDS}
            episodes = list(_episodes(details.get(item_id))) if kind == "series" else []
            items.append(Item(item_id, reading, folder, facts, episodes))
    if not listed.movies and not listed.shows:
        raise playlist.PlaylistError("The list has no movies or shows.")
    return listed


def _episodes(detail: Any) -> Iterator[dict[str, Any]]:
    """The rows of a show's get_series_info answer: by season, or as some servers' one list after the other."""
    seasons = detail.get("episodes") if isinstance(detail, Mapping) else None
    for rows in seasons.values() if isinstance(seasons, Mapping) else seasons if isinstance(seasons, list) else ():
        yield from (row for row in (rows if isinstance(rows, list) else ()) if isinstance(row, dict))


# --- The works behind the titles ---------------------------------------------------
def identify(items: Sequence[Item], kind: str, store: title_store.Store, tmdb: title_search.Clients | None = None) -> None:
    """Find the works, in the store or else at TMDB."""
    titles = []
    for item in items:
        artwork = vod.normalize_artwork([item.facts])
        number = vod.normalize_tmdb_id([item.facts])
        episodes = {(str(row.get("seasonNumber", row.get("season"))), str(row.get("episodeNumber", row.get("episode_num"))))
                    for row in item.episodes}
        reading = item.reading
        if not reading.year and (day := vod.normalize_release_date([item.facts])):  # {"name": "Heat", "year": "1995"}
            reading = reading._replace(year=day[:4])
        titles.append(title_store.Title(reading, item.folder, poster_identity({"artwork": artwork}), number, len(episodes)))
    usual = title_store.Usual()
    for item, found in zip(items, title_store.identify(titles, kind, store, usual), strict=True):
        item.found = found
    if tmdb is None:
        return
    said = Spoken(items)
    unknown = [(item, title) for item, title in zip(items, titles, strict=True)
               if item.found is None and not item.reading.is_part and not _is_for_adults(item)]  # TMDB's search leaves those out.
    asked = [(title, next(iter(said.languages(item)), None)) for item, title in unknown]
    for (item, _title), answer in zip(unknown, title_search.search(asked, kind, store, usual, tmdb), strict=True):
        if answer:
            item.found, item.told = answer


# --- Languages -----------------------------------------------------------------------
_COUNTRY = re.compile(r"[A-Z]{2}")
_OF_SUBTITLES = re.compile(r"(?<![^\W_])[^\W\d_]{2,12}[ -]sub(?:s|bed|titles?|titled)?(?![^\W_])", re.I)
_BREAK = re.compile(r"[^\w]+|_")
_SEVERAL = re.compile(r"(?<![^\W_])(?:multi|dual)", re.I)
_MOSTLY_SUBTITLED = re.compile(r"(?<![^\W_])(?:animes?|manga|donghua|k-?dramas?|doramas?)(?![^\W_])", re.I)


# So many works of a folder have to be known, and so large a share made in one language.
FEW_WORKS, NEARLY_ALL = 10, 0.9


def _way(text: str, otherwise: str = "market") -> str:
    """Whether copies are dubbed or subtitled, in the words that the builder knows and in those of other languages."""
    told = {_mode(_fold(text), None), way(text)} - {"market", None}
    return ("mixed" if len(told) > 1 else told.pop()) if told else otherwise


@lru_cache(maxsize=4096)
def _begins_language(mark: str) -> str | None:
    """The only language whose name begins with three capitals that no standard knows: "TAG", "ROM"."""
    if not re.fullmatch(r"(?!CAN|MAN)[A-Z]{3}", mark) or title_reading.told_by(mark, True):  # Canada, and a word
        return None
    codes = {code for name, code in vod.LANGUAGE_NAMES.items() if name.startswith(mark.casefold())}
    return codes.pop() if len(codes) == 1 else None


def _is_code(label: str) -> bool:
    return bool(re.fullmatch(r"[A-Z]{2,4}", label)) and title_reading.told_by(label) <= {title_reading.PLACE}


class Spoken:
    """What the titles and the folders of a list say about the languages of its copies.

    "GR" is Greek in one list and Gujarati in another, so ``ProviderLanguageProfile`` learns what a list's codes mean from
    its folders and from the works that were identified. It knows a code in front of a name, and the builder reads only the
    layouts of our own lists. So what anything else says is settled here.
    """

    def __init__(self, items: Sequence[Item]):
        self.items = items
        of_folder = Counter(item.folder for item in items)
        self.plain = {folder: title_reading.plain(folder) for folder in of_folder}
        self.of_builder = CategoryLanguageResolver(of_folder)
        # A list can write its codes behind the names as well: "Dune (2021) [DE]".
        behind = sum(any(map(_is_code, item.reading.behind_it)) for item in items)
        self.has_codes_behind = behind >= ProviderLanguageProfile.MIN_PREFIX_SHARE * len(items)
        self.made_in: defaultdict[str, Counter[str]] = defaultdict(Counter)
        coded, marked = [], []
        for item in items:
            original = item.found.work.language if item.found else None
            if original:
                self.made_in[item.folder][original] += 1
            if code := self._code(item.reading):
                country = next((f" ({label})" for label in reversed(item.reading.behind_it) if _COUNTRY.fullmatch(label)), "")
                coded.append((f"{code} - {item.reading.name}{country}", self.plain[item.folder], original))
            if original and item.reading.behind_it:
                marked.append((" ".join(f"[{label}]" for label in item.reading.behind_it), None, original))
        self.profile = ProviderLanguageProfile(self.plain.values(), coded)
        self.marks = ProviderLanguageProfile((), marked).title_marks
        self.audience = Audience(of_folder, {folder: "+".join(said.codes) for folder in of_folder
                                             if (said := self._said_by_name(folder))})
        self.known: dict[tuple[Any, ...], list[str]] = {}

    def languages(self, item: Item) -> list[str]:
        """The languages of a copy, or nothing where only the builder can tell them: the folder's or the original ones."""
        original = item.found.work.language if item.found else self._made_in(item)
        about = item.reading.labels, item.reading.fronts, item.folder, original
        if about not in self.known:
            said = self._said(item)
            codes = said.combine(original) if said else []
            several = any(map(_SEVERAL.search, item.reading.labels))
            self.known[about] = [original, *(code for code in codes if code != original)] if several and codes and original else codes
        return self.known[about]

    def _made_in(self, item: Item) -> str | None:
        """The language of the country that a list with codes in front writes behind a name: "EN - Elite (2018) (ES)"."""
        codes = [told[0].codes[0] for label in item.reading.behind_it if _COUNTRY.fullmatch(label) and (told := self._label(label))]
        return codes[0] if codes and self.profile.marks_countries and self._code(item.reading) else None

    def _said(self, item: Item) -> CategoryLanguage | None:
        code = self._code(item.reading)
        front = self._front(code, item) if code else None
        is_country = self.profile.marks_countries and code is not None
        behind = [told for label in item.reading.behind_it if not (front and label == code)
                  and not (is_country and _COUNTRY.fullmatch(label)) and (told := self._label(label))]
        exact = [said for said, is_exact in behind if is_exact]
        if exact:  # "[Hindi] [Tamil]", "[Chinese] English Subtitles"
            exact = [said for said in exact if said.mode != "sub"] or exact
            return replace(exact[0], codes=tuple(dict.fromkeys(code for said in exact for code in said.codes)))
        said = front or next((said for said, _is_exact in behind), None) or self._spoken(item.spoken) or self._folder(item.folder)
        if said and said.mode in {"market", "mixed"} and len(said.codes) == 1 and any(
                _way(label) == "dub" for label in item.reading.behind_it):
            return replace(said, mode="dub")  # "AR - Case Closed Dubbed (2001)"
        return said

    def _code(self, reading: Reading) -> str | None:
        """The label in front of a name that can be a code for a language: "DE" in "4K | DE - Dark"."""
        fronts = reading.labels[:reading.fronts]
        for label in fronts:
            if title_reading.PLACE in title_reading.told_by(label):
                return label.upper()
        if unknown := next((label for label in fronts if label.isupper() and not title_reading.told_by(label)), None):
            return unknown
        return next(filter(_is_code, reading.behind_it), None) if self.has_codes_behind else None

    def _front(self, code: str, item: Item) -> CategoryLanguage | None:
        said = self.profile.resolve(f"{code} - {item.reading.name}", self.plain[item.folder])
        if said is not None and said.source == "title_tag":
            return said
        return self.profile.categories.resolve(f"[{code}]")  # Too few titles have it for the list to show what it means.

    def _label(self, label: str) -> tuple[CategoryLanguage, bool] | None:
        """What a label says, and whether it names the sound and not only a country: "Türkçe Dublaj", "[HIN+ENG]", "(CZ)"."""
        codes: list[str] = []
        is_exact = False
        spoken = _OF_SUBTITLES.sub(" ", label)  # "Korean ENG-SUB" is spoken in Korean.
        if any(map(language_word, _BREAK.split(spoken))):
            label = spoken
        names_sound = "audio" in words(label) or _way(label) == "dub"  # "GR-AUDIO", "Bg.Audio"
        for word in _BREAK.split(label):
            spelled = "".join(words(word))
            code = self.marks.get(word) or NATIVE.get(spelled) or (language_word(word) or _begins_language(word) if len(word) > 2 else None)
            if code:
                is_exact = True
            elif word.isupper() or names_sound and len(word) < 4:
                _is_tag, code, _implied = self.profile.categories._tag_code(spelled)
                is_exact = is_exact or code == spelled  # "ES" is Spanish and "MX" a country.
            if code and code not in codes:
                codes.append(code)
        is_exact = is_exact or names_sound
        return (CategoryLanguage(tuple(codes), _way(label, "dub" if is_exact else "market"), "title"), is_exact) if codes else None

    def _spoken(self, languages: str) -> CategoryLanguage | None:
        """What the list itself says in the words of a playlist: ``tvg-language="English;French"``."""
        named = (language_word(word) or NATIVE.get("".join(words(word))) for word in re.split(r"[^\w]+", languages))
        codes = dict.fromkeys(filter(None, named))
        return CategoryLanguage(tuple(codes), "dub", "title") if codes else None

    def _said_by_name(self, folder: str) -> CategoryLanguage | None:
        name = self.plain[folder]
        return self.profile.categories.resolve(name) or self.profile.categories.words(name)

    def _short_for(self, folder: str) -> str | None:
        """The language whose name a folder's code shortens: "MA | Movies" is no Arabic folder if its films are Malayalam.

        English films stand in the folders of every language, so they don't count.
        """
        made_in = self.made_in[folder]
        others = made_in.total() - made_in["en"]
        if others < ProviderLanguageProfile.MIN_LEARNED_ITEMS:
            return None
        language, count = max(((code, count) for code, count in made_in.items() if code != "en"), key=lambda told: told[1])
        codes = (code for code, _where in _tokens(self.plain[folder]))
        return language if 2 * count > others and any(language in _abbreviation_languages(code) for code in codes) else None

    def _folder(self, folder: str) -> CategoryLanguage | None:
        of_builder = self.of_builder.resolve(folder) or self.of_builder.words(folder)
        if (code := self._short_for(folder)) and not (of_builder and code in of_builder.codes):
            return CategoryLanguage((code,), _way(folder), "learned")
        if of_builder:
            return None
        if said := self._said_by_name(folder):
            return replace(said, mode=_way(folder, said.mode))
        if languages := self.audience.language(folder):
            codes = tuple(languages.split("+"))
            mode = _way(folder, "mixed" if _MOSTLY_SUBTITLED.search(folder) else "market")
            return CategoryLanguage(codes, "shared" if len(codes) > 1 and mode != "dub" else mode, "word")
        made_in = self.made_in[folder]  # Nearly all films of "Kollywood 2024" are Tamil, so one that nobody knows is as well.
        code, count = made_in.most_common(1)[0] if made_in else (None, 0)
        if code not in (None, "en") and made_in.total() >= FEW_WORKS and count >= NEARLY_ALL * made_in.total():
            return CategoryLanguage((code,), "fallback", "learned")
        return None


# --- For the builder ------------------------------------------------------------------
_SHOWN_ELSEWHERE = {title_reading.PICTURE, title_reading.SERVICE, title_reading.SORT}
# What only tells how a file was made: "WEB-DL", "x264".
_OF_FILES = re.compile(r"(?:web|dl|blu-?ray|ray|b[dr]-?rip|hdrip|web-?rip|dvd-?rip|rip|hdtv|x\.?26[45]|h\.?26[45]|avc|aac|ac3|dts|remux|10bit|"
                       r"8bit|amzn|nf)[\d.]*", re.I)


def shown(reading: Reading, is_settled: bool = True) -> str:
    """The title in the layout that the builder and the app know best: "Dune (2021) [4K]".

    The languages don't stand there any more if they are settled.
    """
    title = reading.name + (f" ({reading.second})" if reading.second else "") + (f" ({reading.year})" if reading.year else "")
    if reading.place.season is not None:
        title += f" (Season {reading.place.season}" + (f"-{reading.place.last}" if reading.place.last else "") + ")"
    look: list[str] = []
    for position, label in enumerate(reading.labels):
        told = title_reading.told_by(label, True)
        picture = title_reading.words_of(label, title_reading.PICTURE)
        look.extend(word for word in picture if not _OF_FILES.fullmatch(word))
        if (position < reading.fronts or title_reading.says_nothing(label) or told and told <= _SHOWN_ELSEWHERE
                or picture and not told and not reading.is_part  # "1080p WEB DDP5 1-GRP", the end of a file's name
                or is_settled and told & {title_reading.PLACE, title_reading.SOUND} and not _SEVERAL.search(label)):
            continue
        title += f" [{label}]" if told & {title_reading.PLACE, title_reading.SOUND} else f" ({label})"
    title += "".join(f" [{word}]" for word in dict.fromkeys(look))
    return title[:300]


# A label in front of or behind a name that can only mean one thing. "18+" and "Dla dorosłych" also stand on films that are
# not for children, so a work that is known decides about these itself.
_EXPLICIT = re.compile(r"xxx|porn|erot|hentai|milf|порно|эрот", re.I)


def _is_for_adults(item: Item) -> bool:
    return bool(item.found and item.found.work.is_adult) or says_adult(item.folder) or any(
        map(_EXPLICIT.search, item.reading.labels))


def source_of(listed: Listed) -> dict[str, Any]:
    """The list as the builder takes it."""
    source: dict[str, Any] = {"series_details": {}}
    for kind, items, rows_key, folders_key in (("movie", listed.movies, "get_vod_streams", "get_vod_categories"),
                                               ("series", listed.shows, "get_series", "get_series_categories")):
        folders = {name: str(number) for number, name in enumerate(dict.fromkeys(item.folder for item in items if item.folder), 1)}
        source[folders_key] = [{"category_id": number, "category_name": name} for name, number in folders.items()]
        source[rows_key] = rows = []
        said = Spoken(items)
        for item in items:
            spoken = said.languages(item)
            row = {**item.facts, "stream_id" if kind == "movie" else "series_id": item.item_id,
                   "name": shown(item.reading, bool(spoken)), "category_id": folders.get(item.folder, "")}
            if spoken:
                row["audio_languages"] = spoken
            if _is_for_adults(item):
                row["is_adult"] = True
            rows.append(row)
            if item.episodes:
                seasons: dict[str, list[dict[str, Any]]] = defaultdict(list)
                for episode in item.episodes:
                    seasons[str(episode.get("seasonNumber", episode.get("season", 1)))].append(episode)
                source["series_details"][item.item_id] = {"episodes": dict(seasons)}
    return source


_HOW = {"picture": "matched_poster", "number": "matched_id"}


class Lookup:
    """Tells the builder what is known of a title. Nothing is asked any more, except what is popular today."""

    def __init__(self, listed: Listed, store: title_store.Store, tmdb: title_search.Clients | None = None):
        self.tmdb = tmdb
        self.stats = {"requests": 0}
        self.max_requests = 0
        self.works: dict[tuple[str, str], tuple[str, str]] = {}
        self.facts: dict[tuple[str, str], dict[str, Any]] = {}
        self.services: dict[tuple[str, str], Any] = {}
        self.for_adults: set[tuple[str, str]] = set()  # as their labels say
        for kind, items in (("movie", listed.movies), ("series", listed.shows)):
            self.for_adults.update((kind, item.item_id) for item in items if any(
                map(says_adult, (*item.reading.labels, item.reading.second, item.reading.name.rpartition(":")[0]))))
            found = {item.item_id: item.found for item in items if item.found}
            self.works.update({(kind, item_id): (known.work.tmdb_id, _HOW.get(known.how, "matched_search"))
                               for item_id, known in found.items()})
            self.facts.update({(kind, item.found.work.tmdb_id): item.told for item in items if item.found and item.told})
            for number, facts in store.facts(kind, {
                    known.work.tmdb_id for known in found.values() if (kind, known.work.tmdb_id) not in self.facts}).items():
                service = facts.pop("service", None)
                self.facts[kind, number] = facts
                if service:
                    self.services[kind, number] = service

    def trending(self, kind: str) -> Any:
        return self.tmdb.mine().trending(kind) if self.tmdb else []

    def enrich(self, item: Mapping[str, Any], kind: str) -> dict[str, Any]:
        if known := self.works.get((kind, item["id"])):
            number, status = known
            return {**self.facts[kind, number], "matchStatus": status}
        facts = vod_tmdb._empty(None)
        return {**facts, "adult": True} if (kind, item["id"]) in self.for_adults else facts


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
        told[f"{name}FromTmdb"] = sum(item.told is not None or item.found is not None and item.found.how == "search" for item in items)
        told[f"{name}WithLanguage"] = sum(language != "und" for _number, language in published.values())
        unknown.update(item.folder for item in items if not published.get(item.item_id, (None,))[0])
    return {**told, "episodes": sum(len(item.episodes) for item in listed.shows), "leftOut": dict(listed.left_out),
            "largestFoldersWithUnknownTitles": dict(unknown.most_common(FOLDERS_SHOWN)), "seconds": round(seconds, 1)}


def make(listed: Listed, store: title_store.Store, out: Path, *, tmdb: title_search.Clients | None = None,
         now: str = "") -> dict[str, Any]:
    """Write the files of a list for the app to ``out`` and return the report."""
    started = time.monotonic()
    for kind, items in (("movie", listed.movies), ("series", listed.shows)):
        identify(items, kind, store, tmdb)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".titles-", dir=out.parent) as work:
        app_catalog.build(out, Path(work), [(SERVER, source_of(listed), None)], Lookup(listed, store, tmdb),  # type: ignore[arg-type]
                          vod.generated_timestamp(now))
    told = report(listed, out, time.monotonic() - started)
    return {**told, "questionsToTmdb": tmdb.questions(), "withoutAnswer": tmdb.without_answer} if tmdb else told


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", type=Path, help="an M3U playlist or a table")
    parser.add_argument("--movies", type=Path, help="an Xtream server's get_vod_streams answer")
    parser.add_argument("--movie-folders", type=Path, help="its get_vod_categories answer")
    parser.add_argument("--shows", type=Path, help="its get_series answer")
    parser.add_argument("--show-folders", type=Path, help="its get_series_categories answer")
    parser.add_argument("--store", type=Path, required=True, help="what title_store.py wrote")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tmdb-cache", type=Path, help="where the answers of TMDB are kept for the next time")
    parser.add_argument("--tmdb-rate", type=float, default=20, help="questions in a second; TMDB allows about 40 for one key")
    parser.add_argument("--tmdb-minutes", type=float, default=90,
                        help="after this time the rest stays unknown until the command runs again with the same cache")
    args = parser.parse_args(argv)
    if bool(args.list) == bool(args.movies or args.shows):
        parser.error("Give either --list, or the answers of a server with --movies and --shows.")
    token, key = os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", "")
    store = title_store.Store.open(args.store)
    with closing(store.connection), tempfile.TemporaryDirectory() as work:
        if args.list:
            listed = read_playlist(args.list.read_bytes(), store)
        else:
            listed = read_server(*(path.read_bytes() if path else None
                                   for path in (args.movies, args.movie_folders, args.shows, args.show_folders)), store=store)
        tmdb = title_search.Clients(args.tmdb_cache or Path(work), token, key, per_second=args.tmdb_rate,
                                    minutes=args.tmdb_minutes) if token or key else None
        try:
            told = make(listed, store, args.out, tmdb=tmdb)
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
