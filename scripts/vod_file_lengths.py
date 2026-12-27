"""Which film a movie is, by the length of its file.

With the details of a movie a provider sends how long its file runs. The lookup by
name and year can't see that. On 25 December 2026 server 1 had 959 movies with the
details of a short film, and the files of a third of them ran for 60 to 170 minutes:
its "Oculus (2013)" is the horror film of 104 minutes, which TMDB dates 2014, and not
a Dutch short of 14 minutes. The length also tells which of several films with one
name a movie without details is, and whether the provider's own ID is right.

Movies are asked for a part at a time, because each one is a request to the provider,
and what a file said is kept as long as its title stays the same.

The details can also hold a description that the provider wrote itself. Many Arabic films
and Polish documentaries are known to nobody else, so that is the only one they have.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

import requests

try:
    from . import build_vod_catalogs as vod
    from .vod_copies import HOME_SHARE, HOME_TITLES, KNOWN_VOTES, SHORT_NAME, identified
    from .vod_indian_films import _SUBTITLE, EARLY, KNOWN_SHORT_VOTES, SHORT_MINUTES
    from .vod_poster_index import poster_identity
    from .vod_provider_evidence import DeadlineSession
    from .vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, _empty
except ImportError:
    import build_vod_catalogs as vod
    from vod_copies import HOME_SHARE, HOME_TITLES, KNOWN_VOTES, SHORT_NAME, identified
    from vod_indian_films import _SUBTITLE, EARLY, KNOWN_SHORT_VOTES, SHORT_MINUTES
    from vod_poster_index import poster_identity
    from vod_provider_evidence import DeadlineSession
    from vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, _empty

# Shorter lengths are not believed: they are trailers, extras and single episodes.
LEAST_MINUTES, LONGEST_MINUTES = 40, 24 * 60
# A file this long, and twice as long as the film, holds another film.
FEATURE_MINUTES = 60
# The files of 160 movies whose film was certain: nine in ten ran within three minutes or
# 5% of TMDB's running time, and most within one minute.
LOOSE_MINUTES, LOOSE_SHARE, EXACT_MINUTES = 3, 0.05, 1
# Years between the title and the provider's own film when their names are the same.
ID_YEARS = 3
# When more films than this have the name, one of another year can be as long by chance.
COMMON_NAME = 8
# Two films rarely share a name with so many letters.
LONG_NAME = 16
# A file that said nothing is asked again after so long. On 26 December 2026 server 1 left
# out the length of 30 files in 40, and had told all of them seven minutes before.
ASK_AGAIN = timedelta(days=7)
# When so many requests in a row fail, the provider answers nobody.
REFUSALS = 12
LAST_REQUEST_SECONDS = 10
_TMDB_ID = re.compile(r"[1-9][0-9]{0,11}")
# A description with fewer words that the title has not says nothing: "Kolejne przygody Roszpunki".
LEAST_WORDS = 7
# One that more titles than this have is about none of them: a server has the same for every Formula 1 race.
SHARED_TEXT = 3
# One with an address in it advertises something.
_ADDRESS = re.compile(r"https?:|www\.|@\w", re.IGNORECASE)
# Latin letters that Unicode does not take apart into a plain one and its accent.
_PLAIN = str.maketrans({"ı": "i", "ø": "o", "ł": "l", "đ": "d", "ð": "d", "ß": "ss", "æ": "ae", "œ": "oe", "þ": "th",
                        "&": " and "})


class File(NamedTuple):
    """What the provider's details of a movie say about its file."""
    minutes: float | None  # as measured, or None
    tmdb_id: str | None  # the ID in the details, which the provider's list often leaves out
    text: str | None = None  # the description, if the provider wrote it for this very movie


class Title(NamedTuple):
    content_id: str
    folder: str  # of one server
    name: str  # as it is looked up
    year: str | None
    details: Mapping[str, Any]
    tmdb_id: str | None = None  # the provider's own
    added: str | None = None  # when the server got it
    file: File | None = None
    picture: str | None = None  # the provider's own, when it is one of TMDB's

    @property
    def length(self) -> float | None:
        return self.file.minutes if self.file else None

    @property
    def given_id(self) -> str | None:
        return self.file and self.file.tmdb_id or self.tmdb_id

    def is_near(self, year: int | None) -> bool:
        """Whether a film of that year can be this title. TMDB often has another day for the first showing."""
        return self.year is None or year is None or abs(year - int(self.year)) <= 1


def _number(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return number if math.isfinite(number) else 0


def read(detail: Any) -> File:
    """The file of a movie, from the provider's answer to ``get_vod_info``."""
    info = detail.get("info") if isinstance(detail, Mapping) else None
    info = info if isinstance(info, Mapping) else {}
    video, tmdb_id = info.get("video"), str(info.get("tmdb_id") or info.get("tmdb") or "")
    clock = str(info.get("duration") or "").split(":")
    # One provider writes minutes where seconds belong: 83 beside "01:23:08".
    minutes = (sum(_number(part) * unit for part, unit in zip(clock, (60, 1, 1 / 60))) if len(clock) == 3 else 0
               ) or _number(info.get("duration_secs")) / 60
    # Without a bit rate or a picture size nobody opened the file: the length is TMDB's own.
    measured = _number(info.get("bitrate")) or isinstance(video, Mapping) and _number(video.get("width"))
    # Beside an ID stands TMDB's description of that film, and for a third of the movies it is another one.
    text = "" if tmdb_id not in ("", "0") else vod.clean_text(vod._first_value((info,), ("plot", "description", "overview")), 4000)
    return File(round(minutes, 1) if measured and LEAST_MINUTES <= minutes <= LONGEST_MINUTES else None,
                tmdb_id if _TMDB_ID.fullmatch(tmdb_id) else None,
                # One that begins with a small letter is a piece of something else.
                text if text and not text[0].islower() and not _ADDRESS.search(text) else None)


def _without_secrets(file: File, config: Any) -> File:
    """The file without a description that names the provider's address or a login."""
    if file.text is None or config is None:
        return file
    hosts = {(urlsplit(config.base_url).hostname or "").casefold(), *config.redirect_hosts} - {""}
    try:
        vod.ensure_no_secret_reflection(file.text, config)
    except vod.CatalogBuildError:
        return file._replace(text=None)
    return file._replace(text=None) if any(host in file.text.casefold() for host in hosts) else file


def worth_asking(published: Iterable[Mapping[str, Any]]) -> list[str]:
    """The published movies whose film the file could tell: first those shown as a short film, then the newest."""
    shorts, unknown = [], []
    for item in published:
        match = item.get("metadataMatch") or ""
        if match.startswith("matched_"):
            if 0 < (item.get("runtimeMinutes") or 0) <= SHORT_MINUTES:
                shorts.append(item)
        elif not match.startswith("reviewed_") and item.get("adult") is not True:
            unknown.append(item)
    return [item["id"] for items in (shorts, unknown)
            for item in sorted(items, key=lambda item: item.get("addedAt") or "", reverse=True)]


def ask(config: Any, wanted: Sequence[str], *, seconds: float, workers: int) -> dict[str, File]:
    """The files of these movies, as many as the provider names in this time."""
    deadline = time.monotonic() + seconds
    files, failed, waiting, lock, refused = {}, [], iter(wanted), threading.Lock(), 0

    def work() -> None:
        nonlocal refused
        session = DeadlineSession(deadline, {"requests": 0}, len(wanted) * 5)
        budget = vod.DownloadBudget()
        try:
            while True:
                with lock:
                    identifier = next(waiting, None)
                    if identifier is None or refused >= REFUSALS or time.monotonic() > deadline - LAST_REQUEST_SECONDS:
                        return
                try:
                    answer = vod._request_panel_json_once(
                        session, config, "get_vod_info", item_id=identifier, maximum_bytes=512 * 1024, budget=budget)
                except (vod.CatalogBuildError, requests.RequestException):
                    with lock:
                        refused += 1
                        if time.monotonic() < deadline:  # Otherwise only the time ran out.
                            failed.append(identifier)
                    continue
                with lock:
                    refused = 0
                    files[identifier] = _without_secrets(read(answer), config)
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=workers) as executor:
        for done in [executor.submit(work) for _ in range(workers)]:
            done.result()
    if refused < REFUSALS:  # The provider answers, so those failures were theirs.
        files.update((identifier, File(None, None)) for identifier in failed)
    return files


class KnownFiles:
    """What the files of one server's movies said, kept between builds."""

    def __init__(self, path: Path, titles: Mapping[str, str], today: str):
        self._path, self._titles, self._today = path, titles, today
        self._kept: dict[str, list[Any]] = {}
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))["movies"]
        except (OSError, ValueError, KeyError, TypeError):
            saved = {}
        for identifier, entry in saved.items() if isinstance(saved, dict) else ():
            # A provider gives the number of a movie that left to another one.
            if identifier in titles and self._is_valid(entry) and entry[0] == self._mark(identifier):
                self._kept[identifier] = entry

    def _mark(self, identifier: str) -> str:
        return hashlib.sha256(self._titles[identifier].encode("utf-8")).hexdigest()[:12]

    @staticmethod
    def _is_valid(entry: Any) -> bool:
        if not isinstance(entry, list) or len(entry) not in (4, 5):  # The older ones have no description.
            return False
        _mark, day, minutes, tmdb_id, *text = entry
        try:
            date.fromisoformat(day)
        except (TypeError, ValueError):
            return False
        return ((minutes is None or type(minutes) in (int, float) and LEAST_MINUTES <= minutes <= LONGEST_MINUTES)
                and (tmdb_id is None or isinstance(tmdb_id, str) and bool(_TMDB_ID.fullmatch(tmdb_id)))
                and all(one is None or isinstance(one, str) for one in text))

    def waiting(self, wanted: Iterable[str]) -> list[str]:
        """Those that were never asked for, those that were not read as now, and those that said nothing long ago."""
        again = (date.fromisoformat(self._today) - ASK_AGAIN).isoformat()

        def turn(identifier: str) -> int:
            entry = self._kept.get(identifier)
            if entry is None:
                return 1
            # Until 26 December 2026 no description was read, and no length from a clock beside a wrong number of seconds.
            if len(entry) == 4 and None in entry[2:]:
                return 2
            return 3 if entry[2] is None and entry[1] <= again else 0

        turns = {identifier: turn(identifier) for identifier in wanted if identifier in self._titles}
        return sorted(filter(turns.get, turns), key=turns.get)

    def add(self, files: Mapping[str, File]) -> None:
        for identifier, file in files.items():
            # A provider that leaves something out today said it before.
            known = File(*self._kept[identifier][2:]) if identifier in self._kept else File(None, None)
            tmdb_id = file.tmdb_id or known.tmdb_id
            self._kept[identifier] = [self._mark(identifier), self._today, file.minutes or known.minutes, tmdb_id,
                                      None if tmdb_id else file.text or known.text]
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = vod._temporary_path(self._path.parent, self._path.name)
        try:
            temporary.write_text(json.dumps({"version": 1, "movies": self._kept}, separators=(",", ":")), encoding="utf-8")
            os.replace(temporary, self._path)
        finally:
            temporary.unlink(missing_ok=True)

    def files(self) -> dict[str, File]:
        """What the files said, without the descriptions that say nothing about their movie."""
        files = {identifier: File(*entry[2:]) for identifier, entry in self._kept.items()}
        titles = defaultdict(set)
        for identifier, file in files.items():
            titles[file.text].add(self._titles[identifier])
        return {identifier: file if not file.text or len(titles[file.text]) <= SHARED_TEXT and _says_more(
                    file.text, self._titles[identifier]) else file._replace(text=None)
                for identifier, file in files.items()}


def _says_more(text: str, title: str) -> bool:
    """Whether a description tells more than the title does."""
    words, known = ({_letters(word) for word in re.findall(r"[^\W\d_]+", part)} for part in (text, title))
    return len(words - known) >= LEAST_WORDS


def _letters(name: str) -> str:
    """A name in any script, without accents, marks and spaces: "Pop Corn" and "Popcorn" are one."""
    text = unicodedata.normalize("NFD", name.casefold().translate(_PLAIN))
    return "".join(c for c in text if unicodedata.category(c)[0] in "LNM" and unicodedata.combining(c) < 200)


def _fits(length: float, minutes: int | None) -> bool:
    return bool(minutes) and abs(length - minutes) <= max(LOOSE_MINUTES, LOOSE_SHARE * minutes)


def _is_exact(length: float, minutes: int) -> bool:
    return abs(length - minutes) <= EXACT_MINUTES


def _holds_another(title: Title) -> bool:
    """Whether the file is far too long for the film that the title shows."""
    minutes = title.details.get("runtimeMinutes") or 0
    return bool(title.length) and 0 < minutes <= SHORT_MINUTES and title.length >= max(FEATURE_MINUTES, 2 * minutes)


def _name_length(title: Title) -> int:
    return len(title.name.replace(" ", ""))


class _NoAnswer(Exception):
    """TMDB could not be asked, so nothing is decided about the title."""


class _Film(NamedTuple):
    tmdb_id: str
    details: Mapping[str, Any]

    @property
    def year(self) -> int | None:
        return _year(self.details.get("releaseDate"))

    @property
    def minutes(self) -> int | None:
        return self.details.get("runtimeMinutes")

    @property
    def votes(self) -> int:
        return self.details.get("voteCount") or 0


def _year(day: str | None) -> int | None:
    return int(day[:4]) if day else None


class _Finder:
    """Finds the film of a title among those with its name."""

    def __init__(self, client: Any, languages: Mapping[str, Counter[str]]):
        self._client, self._languages = client, languages
        self.film = lru_cache(maxsize=None)(self._ask)

    def _ask(self, tmdb_id: str) -> _Film | None:
        answer = self._client.film(tmdb_id)
        if answer is None:
            raise _NoAnswer
        return _Film(tmdb_id, answer["details"]) if answer else None  # TMDB may have deleted it.

    def _called(self, title: Title) -> tuple[dict[str, int | None], dict[str, int | None]]:
        """The films with exactly this name, those with a subtitle behind it, and their years."""
        name = _letters(title.name)
        found = self._client.films_called(title.name, title.year) if name else []
        if found is None:
            raise _NoAnswer
        exact, longer = {}, {}
        for tmdb_id, *names, released, _votes in found:
            if name in map(_letters, names):
                exact[tmdb_id] = _year(released)
            elif name in (_letters(_SUBTITLE.split(other, maxsplit=1)[0]) for other in names):
                longer[tmdb_id] = _year(released)
        return exact, longer

    def find(self, title: Title) -> _Film | None:
        """The one film that this file holds."""
        given = self.film(title.given_id) if title.given_id else None
        if given and _fits(title.length, given.minutes) and title.is_near(given.year):
            return given
        exact, longer = self._called(title)
        fitting = []
        for called in (exact, longer) if title.year else ():
            films = self._films(tmdb_id for tmdb_id, year in called.items() if year and title.is_near(year))
            if any(film.minutes and _is_exact(title.length, film.minutes) for film in films):
                return self._only(films, title)
            if any(_fits(title.length, film.minutes) for film in films):
                fitting.append(films)
        if fitting:
            film = self._only(fitting[0], title)
            # One that hardly anybody knows must not differ in everything but the name.
            return film if film and (film.year == int(title.year) or film.votes >= KNOWN_SHORT_VOTES
                                     or self.at_home(film, title.folder)) else None
        if given and given.tmdb_id in exact and (
                not given.minutes and title.is_near(given.year) or _fits(title.length, given.minutes) and (
                    abs(given.year - int(title.year)) <= ID_YEARS or _is_exact(title.length, given.minutes))):
            return given
        film = self._only(self._films(exact), title) if len(exact) <= COMMON_NAME else None
        return film if film and self._can_be(film, title, alone=len(exact) == 1) else None

    def _films(self, tmdb_ids: Iterable[str]) -> list[_Film]:
        return [film for tmdb_id in tmdb_ids if (film := self.film(tmdb_id))]

    @staticmethod
    def _only(films: Sequence[_Film], title: Title) -> _Film | None:
        """The only film that is as long as the file, or the one of several that people know."""
        first, *others = sorted((film for film in films if _fits(title.length, film.minutes)),
                                key=lambda film: film.votes, reverse=True) or [None]
        if others and first.votes < max(DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO * max(others[0].votes, 1)):
            return None
        # Another film of that year may be as long, when TMDB doesn't know its running time.
        unclear = first and any(not film.minutes and film.votes >= first.votes and film.year and title.is_near(film.year)
                                for film in films)
        return None if unclear else first

    def _can_be(self, film: _Film, title: Title, alone: bool) -> bool:
        """Whether a film can be the title although its year is another one, or not known.

        ``alone`` says that no other film has the name.
        """
        released = film.details.get("releaseDate")
        if released and title.added and date.fromisoformat(released) - EARLY > date.fromisoformat(title.added[:10]):
            return False  # It came out after the server had the title.
        if not title.year:
            return alone or self.at_home(film, title.folder)
        # The years in the names are often wrong, but then all the rest has to be right.
        return title.is_near(film.year) or _name_length(title) >= LONG_NAME or (
            _is_exact(title.length, film.minutes) and self.at_home(film, title.folder))

    def means_the_short(self, title: Title) -> bool:
        """Whether the title means the short film that it shows, although its file is so long.

        "Cat Burglar" is interactive, and its file holds every ending. TMDB says that
        "UFC 288: Sterling vs. Cejudo" runs for 3 minutes.
        """
        letters = _name_length(title)
        if (title.details.get("voteCount") or 0) >= KNOWN_SHORT_VOTES:
            return letters >= SHORT_NAME and " " in title.name.strip()
        return letters >= LONG_NAME and len(self._called(title)[0]) <= 1

    def has_its_picture(self, title: Title) -> bool:
        """Whether the provider's picture is one of the film that the title shows."""
        return bool(title.picture) and (
            title.picture == poster_identity({"artwork": title.details})
            or bool(self._client.has_poster("movie", title.details["tmdbId"], title.picture)))

    def at_home(self, film: _Film, folder: str) -> bool:
        """Whether the folder holds other films in the language of this one."""
        languages = self._languages[folder]
        return languages[film.details.get("originalLanguage")] >= max(HOME_TITLES, HOME_SHARE * languages.total())


def settle(titles: Iterable[Title], client: Any) -> dict[str, dict[str, Any]]:
    """The details to use instead, by content ID, for the movies of all lists.

    ``client`` asks TMDB for films as far as its allowance goes, and keeps the answers.
    """
    titles = list(titles)
    languages: dict[str, Counter[str]] = defaultdict(Counter)
    for title in titles:
        if identified(title.details):
            languages[title.folder][title.details.get("originalLanguage")] += 1
    finder = _Finder(client, languages)
    wrong = [title for title in titles if identified(title.details) and _holds_another(title)]
    unknown = [title for title in titles if title.length and not identified(title.details)]
    settled, verdicts, counts = {}, defaultdict(dict), Counter()

    def replace(title: Title, film: _Film | None) -> None:
        # What a provider has with the ID of another film, its picture for one, is about that film. Many send only the
        # picture, and that would bring the film back.
        others = {title.tmdb_id, title.given_id} - {None, film.tmdb_id if film else None}
        is_about_another = bool(others) or identified(title.details) and finder.has_its_picture(title)
        settled[title.content_id] = dict(film.details if film else _empty(None, "no_match"), rejectedIdentity=is_about_another)
        counts[identified(title.details), bool(film)] += 1

    for title in [*wrong, *sorted(unknown, key=lambda title: title.added or "", reverse=True)]:
        try:
            film = finder.find(title)
        except _NoAnswer:
            counts["waiting"] += 1
            continue
        if identified(title.details):
            if film is None and finder.means_the_short(title):
                continue
            verdicts[title.name, title.year, title.details["tmdbId"]][film and film.tmdb_id] = film
        elif film is None:
            continue
        replace(title, film)
    # Copies that show the same wrong film, but whose file nobody could read.
    for title in titles:
        verdict = verdicts.get((title.name, title.year, title.details.get("tmdbId")), {})
        if len(verdict) == 1 and not title.length:
            film, = verdict.values()
            can_be = film and (film.votes >= KNOWN_VOTES or finder.at_home(film, title.folder))
            replace(title, film if can_be else None)
    print(f"movie: the length of the file gave {counts[False, True]:,} movies without details their film and "
          f"{counts[True, True]:,} another film instead of a short one; {counts[True, False]:,} lost the details of a "
          f"short film; {counts['waiting']:,} wait for TMDB.")
    return settled
