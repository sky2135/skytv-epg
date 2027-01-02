"""Titles that hold more than one name, and those that the usual lookup never searches for.

"Golden Boy (Yalı Çapkını)", "بیگانه : زمین / Alien: Earth", "The X-Files (US)" and "فيلم باب الحديد" are one or two
names and something else, and TMDB finds nothing under the whole. A folder's code in front, "LAT" or "AF", could be a
part of the name, so the usual lookup asks for a TMDB picture as proof and does not even search without one. On
26 December 2026 some 9,000 titles of three servers had no details for one of these reasons, "The Muppet Show (GB)" and
"مسلسل قيامة ارطغرل" among them.

TMDB is asked for the works of every name, in the language of its letters and in that of the folder. Many works share a
name, so one of these has to speak for the one that is taken:

* the server shows a picture that is this work's own: it has looked the title up at TMDB itself then;
* it describes a show as TMDB describes the work;
* two names of the title are names of the work;
* one name and the year are the work's, or it is the only work of that name. A name that is short, or a work that a
  server would hardly have in that folder, is not enough then (see also vod_copies).

The server's own lookup goes by the name too, and it takes a namesake here and there: "Sleepy Hollow (1999)" came with
the picture of "The Legend of Sleepy Hollow". So a better known work that has the very name in that year goes first.
Seasons, parts and pieces of a fight night take what describes the work, and not its ID: an app joins all titles that
have one ID to one card.
"""
from __future__ import annotations

import contextlib
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from functools import lru_cache
from typing import Any, NamedTuple

try:
    from .category_language import _script_language
    from .channel_countries import _BY_NAME, CODES
    from .vod_copies import KNOWN_VOTES, LONG_NAME, _at_home, _speaks_only, identified, name_is_enough
    from .vod_file_lengths import _fits, _letters, _NoAnswer, _year
    from .vod_first_days import ARTICLE, OWN_LETTERS, Wanted, _is_same_text, _numbers, _plain
    from .vod_indian_films import EARLY, KNOWN_SHORT_VOTES, SHORT_MINUTES
    from .vod_indian_shows import OF_SHOW
    from .vod_official_aliases import exact_display_key
    from .vod_poster_index import poster_identity
    from .vod_show_episodes import ALIKE, FEW_EPISODES, Episodes, _alike, _is_counted_otherwise, _Show
    from .vod_show_episodes import Title as Show
    from .vod_title_cleanup import COPY_WORDS, PART_WORDS, _copy_marks
    from .vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, DUBBING_FAMILY, _empty
except ImportError:
    from category_language import _script_language
    from channel_countries import _BY_NAME, CODES
    from vod_copies import KNOWN_VOTES, LONG_NAME, _at_home, _speaks_only, identified, name_is_enough
    from vod_file_lengths import _fits, _letters, _NoAnswer, _year
    from vod_first_days import ARTICLE, OWN_LETTERS, Wanted, _is_same_text, _numbers, _plain
    from vod_indian_films import EARLY, KNOWN_SHORT_VOTES, SHORT_MINUTES
    from vod_indian_shows import OF_SHOW
    from vod_official_aliases import exact_display_key
    from vod_poster_index import poster_identity
    from vod_show_episodes import ALIKE, FEW_EPISODES, Episodes, _alike, _is_counted_otherwise, _Show
    from vod_show_episodes import Title as Show
    from vod_title_cleanup import COPY_WORDS, PART_WORDS, _copy_marks
    from vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, DUBBING_FAMILY, _empty

# Where another name begins: "Martyrs (Mártires)", "بیگانه : زمین / Alien: Earth". A bracket within a word belongs to it.
BREAK = re.compile(r"\s*(?:\||(?<![^\W\d_])[(\[{]|[(\[{](?=[^()\[\]{}]{3})|[)\]}](?![^\W\d_]))\s*|\s+/+\s*|\s*/+\s+")
# Where a part of one can begin. It is a name of its own only beside another: "Kardelenler, Snowdrops".
WEAK_BREAK = re.compile(r"\s+[-–—]+\s*|\s*[-–—]+\s+|\s*[:;؛]\s+|\s*[,،]\s+")
# "Film", "series", "programme", "dubbed" and the print, wherever they stand: "HDCAM فيلم أهل الكهف". The number of the
# season stands in front of the word for a series here and there.
KIND = re.compile(
    r"(?<!\w)\d*(?:(?:ال)?(?:فيلم|فلم|مسرحية|مسلسل|برنامج|وثائقي)"
    r"(?:\s+(?:ال)?(?:مغربي|تونسي|جزائري|مصري|لبناني|سوري|وثائقي))?"
    r"|مدبلجة?|مترجمة?|d?h+d?cam|hdam|hdts|cam|dubbed|sub(?:s|bed)?|f?hd|4k)(?!\w)", re.I)
# What else tells only about the copy: "Robin Hood (Extended Version)", "Chaos (Kids)".
MARKS = COPY_WORDS | frozenset(
    "kids the edition version v ver extended extendida cut directors director full new ai".split())
# A part of an event, a season or an episode.
DATE = re.compile(r"\d{4}\W\d{1,2}\W\d{1,2}|\d{1,2}[./]\d{1,2}[./]\d{2,4}"
                  r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\W+\d{1,2}\W+\d{4}", re.I)
EVENT_PART = re.compile(
    r"(?<!\w)p(?:re|er)(?:lim|mli)(?:inarie)?s?(?!\w)|(?<!\w)(?:\d+|vs?)(?!\w).*"
    r"(?<!\w)(?:main(?:\s+(?:card|event))?|ppv|kick-?off|weigh-?ins?|countdown|highlights|(?:pre|post)[\s-]?show)"
    r"(?:\W*$|(?!\w)[^()\[\]]*[)\]]\W*$)", re.I)
# Who meet in a fight or a game: "Zuffa Boxing 10: Aaron McKenna vs. Etinosa Oliha".
RIVALS = re.compile(r"([^\W\d_]+)[\s.]+v(?:s|ersus)?(?!\w)[\s.]*((?:[^\W\d_]+[\s.'’-]*)+)", re.I)
SEASON = re.compile(r"\s+(?:ج\s*\d*|(?:الجزء|الموسم|الحلقة)\s+\S+.*|s\d{1,2}|season\s*\d+)$", re.I)
SEASON_IN_FRONT = re.compile(r"^\s*\d+\s*(?=مسلسل|برنامج)")
# "Bigg Boss 18" is a season, and "Bahu No 1" is none.
LAST_NUMBER = re.compile(r"(?<=[^\W\d_])(?<!\bno)\s+\d{1,2}$", re.I)
YEARS = re.compile(r"(?:19|20)\d\d(?:\s*[-–]\s*(?:\d{2}|\d{4})?)?")
# For whom it is: "Sausage Party (+18)".
AGE = re.compile(r"\s*(?:\+\s*\d{1,2}|\d{1,2}\s*\+)\s*")
PARTS = PART_WORDS | frozenset(
    "group stage of volume saison staffel temporada sezon teil parte partie pt p1 p2 p3 p4".split())
# Letters that a name has at least, and a second one in the same title.
SHORTEST, SHORTEST_OTHER = 2, 3
# A computer that has no date writes this year.
NO_YEAR = "1970"
# So many works are asked for all their pictures.
MOST_PICTURES = 3
# A folder holds titles of its time only when so many of its identified ones came out within three years.
OF_ITS_TIME, FEW_TITLES = 0.8, 5


@lru_cache(maxsize=None)
def spelled(name: str) -> frozenset[tuple[str, ...]]:
    """The words of a name, the same however a list writes them, with and without what only tells its kind."""
    found = set()
    for text in (name, KIND.sub(" ", name)):
        text = _plain(text).replace("&", " and ").replace("'", "").replace("’", "")
        words = exact_display_key(ARTICLE.sub("", text)).split()
        found.add(tuple(filter(None, map(_letters, words))))
    return frozenset(found - {()})


def _keys(name: str) -> frozenset[str]:
    return frozenset("".join(words) for words in spelled(name))


def _is_latin(word: str) -> bool | None:
    letters = [character for character in word if character.isalpha()]
    return any(unicodedata.name(letter, "").startswith("LATIN") for letter in letters) if letters else None


def _in_each_script(text: str) -> list[str]:
    """A name in Latin letters and one in others that stand side by side: "Abutaleb ابوطالب"."""
    words = text.split()
    alone = [" ".join(word for word in words if _is_latin(word) is not other) for other in (False, True)]
    latin, others = (sum(map(len, (word for word in words if _is_latin(word) is script))) for script in (True, False))
    return alone if latin > 3 and others > 1 else [text]


def _country(label: str) -> str | None:
    if re.fullmatch(r"[A-Z]{2,3}", label):
        return CODES.get(label.casefold())
    return _BY_NAME.get(label.casefold())


def _spoken(language: str | None) -> str | None:
    """A language, and one for all of India: its films are dubbed into each other's languages."""
    return "hi" if language in DUBBING_FAMILY else language


def _trimmed(text: str) -> str:
    return " ".join(text.replace("_", " ").split()).strip(" .,:;!'\"-–—•")


class Names(NamedTuple):
    """What the name of a title holds."""
    names: tuple[str, ...]  # each can be that of the work
    parts: tuple[str, ...]  # what stands between the dashes, colons and commas of these
    countries: frozenset[str]
    is_part: bool  # of a movie or a show
    is_piece: bool  # of a fight night


@lru_cache(maxsize=None)
def read(name: str) -> Names:
    names, parts, countries, others = {}, {}, set(), []
    is_part = bool(DATE.search(name) or SEASON_IN_FRONT.search(name))
    for position, segment in enumerate(BREAK.split(SEASON_IN_FRONT.sub("", name))):
        text = _trimmed(KIND.sub(" ", segment))
        words = [_letters(word) for word in re.findall(r"[^\W_]+", text)]
        country = _country(segment.strip()) if names else None
        if country:
            countries.add(country)
        elif _copy_marks(text, MARKS) or all(word in PARTS or word.isdigit() for word in words):
            others.append(text or _trimmed(segment))  # "Cam"
            is_part = is_part or position > 0 and any(word in PARTS or word.isdigit() for word in words) and not (
                YEARS.fullmatch(text) or AGE.fullmatch(segment) or _copy_marks(text, MARKS))
        else:
            whole = SEASON.sub("", text)
            is_part = is_part or whole != text
            for alone in map(_trimmed, _in_each_script(whole)):
                between = [part for part in map(_trimmed, WEAK_BREAK.split(alone)) if part]
                own = [part for part in between if not _copy_marks(part, MARKS)]
                alone = alone if len(own) == len(between) else " - ".join(own)
                if sum(map(str.isalnum, alone)) >= (SHORTEST_OTHER if names else SHORTEST):
                    names.setdefault(min(_keys(alone), key=len, default=alone), alone)
                    parts.update({part: None for part in own if len(own) > 1 and len(part) >= SHORTEST_OTHER})
    if not names and others and others[0]:  # "It", "1917" and "Kino" are names where nothing else is one.
        names[others[0]] = others[0]
    return Names(tuple(names.values()), tuple(parts), frozenset(countries), is_part, bool(EVENT_PART.search(name)))


class Title(NamedTuple):
    content_id: str
    folder: str  # of one server
    title: str
    name: str  # as it is looked up
    year: str | None
    details: Mapping[str, Any]
    tmdb_id: str | None = None  # the provider's own
    episodes: Episodes | None = None  # those of a show
    picture: str | None = None  # the provider's own, when it is one of TMDB's
    text: str = ""  # how the provider describes a show
    language: str | None = None  # the one that its folder names
    added: str | None = None  # when the server got a movie
    minutes: float | None = None  # how long its file runs
    is_searched: bool = True  # whether the usual lookup asks for it under its name
    is_adult: bool = False  # as its server says

    @property
    def server(self) -> str:
        return self.content_id.split(":", 1)[0]

    @property
    def is_worth_asking(self) -> bool:
        names = read(self.name).names
        return bool(names) and not self.is_adult and (
            bool(self.picture) or not self.is_searched or [*map(_keys, names)] != [_keys(self.name)])

    @property
    def years(self) -> list[str | None]:
        """The years to ask for, and none at last."""
        return [self.year, None] if self.year else [None]

    def languages(self, name: str) -> list[str]:
        """The languages in which TMDB may list a name of it."""
        written = _script_language(name)
        if re.search("[\u0400-\u04ff]", name):
            written = self.language if self.language in ("bg", "mk", "sr", "uk") else "ru"
        if written:
            return [written, "en"] if self.picture else [written]
        return [language for language in dict.fromkeys((self.language, "en")) if language and language not in OWN_LETTERS]

    @property
    def as_show(self) -> Wanted:
        return Wanted(Show(*self[:7], self.episodes), None, self.text, self.language)


class Work(NamedTuple):
    """A movie or show as TMDB lists it under a name, in the language that was asked for."""
    tmdb_id: str
    title: str
    original: str
    released: str
    votes: int
    language: str
    countries: tuple[str, ...]  # of a show
    text: str  # the beginning of its description
    picture: str

    @property
    def keys(self) -> frozenset[str]:
        return _keys(self.title) | _keys(self.original)


class _Entry:
    """A work that TMDB lists under a name of a title, and what speaks for it."""

    def __init__(self, work: Work, details: Mapping[str, Any] | None = None, has_picture: bool = False):
        self.work, self.details = work, details  # as another title has them
        self.names: set[str] = set()  # those of the title that it has
        self.has_picture, self.has_text = has_picture, False

    def is_proven(self, title: Title) -> bool:
        return self.has_picture or self.has_text or len(self.names) > 1 and self.is_near(title)

    def years_from(self, title: Title) -> int | None:
        """How many years it came out before or after the one in the title, when both are known."""
        came_out = _year(self.work.released)
        return abs(came_out - int(title.year)) if came_out and title.year else None

    def is_near(self, title: Title) -> bool:
        return (self.years_from(title) or 0) <= 1

    def is_evening_of(self, title: Title) -> bool:
        """Whether a title is one fight of an evening: it names others than the work does."""
        work = self.work
        if work.votes >= KNOWN_VOTES or any(RIVALS.search(name) for name in self.names):
            return False
        for named, other in ((title.name, f"{work.title} {work.original}"), (work.title, title.name)):
            if rivals := RIVALS.search(named):
                words, one, two = (set(map(_letters, re.findall(r"[^\W_]+", text))) for text in (other, *rivals.groups()))
                return words.isdisjoint(one) or words.isdisjoint(two)
        return False


class _Found(NamedTuple):
    tmdb_id: str
    details: Mapping[str, Any]
    by: str
    is_part: bool = False  # Only a season or a part of the show
    is_namesake: bool = False  # The server shows the picture of another work
    numbers: frozenset[int] = frozenset()  # those of the title that the work's name has not


class _Finder:
    """Finds the work of a title under the names that it holds."""

    def __init__(self, kind: str, client: Any, titles: Iterable[Title]):
        self._kind, self._client = kind, client
        self._languages: dict[str, Counter[str]] = defaultdict(Counter)
        self._spoken: dict[str, Counter[str]] = defaultdict(Counter)
        self._years: dict[str, list[int]] = defaultdict(list)
        self._time: dict[str, int | None] = {}
        self._shown: dict[str, dict[str, Title]] = defaultdict(dict)
        self._names: dict[str, set[str]] = defaultdict(set)
        for title in titles:
            if not identified(title.details):
                continue
            details, work = title.details, title.details["tmdbId"]
            self._languages[title.folder][details.get("originalLanguage") or ""] += 1
            self._spoken[title.folder][_spoken(details.get("originalLanguage")) or ""] += 1
            self._names[work] |= _keys(title.name) | _keys(details.get("originalTitle") or "")
            if year := _year(details.get("releaseDate")):
                self._years[title.folder].append(year)
            if not details.get("rejectedIdentity"):  # A picture that came with a refused work is that one's.
                for picture in {title.picture, poster_identity({"artwork": details})} - {None}:
                    self._shown[picture].setdefault(work, title)

    def _named(self, name: str, year: str | None, language: str) -> list[Work]:
        works = self._client.works_named(self._kind, name, year, language)
        if works is None:
            raise _NoAnswer
        return [Work(*work[:6], tuple(work[6]), *work[7:]) for work in works]

    def _shown_elsewhere(self, title: Title) -> _Entry | None:
        """The work whose picture the title has, as far as another title that is identified has it too."""
        shown = self._shown.get(title.picture or "", {})
        if len(shown) != 1:
            return None
        (work, other), = shown.items()
        details = other.details
        entry = _Entry(Work(work, details.get("originalTitle") or "", "", details.get("releaseDate") or "",
                            details.get("voteCount") or 0, details.get("originalLanguage") or "", (), "", ""), details, True)
        entry.names = {name for name in read(title.name).names if not self._names[work].isdisjoint(_keys(name))}
        return entry if entry.is_near(title) else None

    def _entries(self, title: Title) -> list[_Entry]:
        names, parts = read(title.name).names, read(title.name).parts
        known = self._shown_elsewhere(title)
        entries = {known.work.tmdb_id: known} if known else {}
        if known and known.names:
            return [known]
        for year in title.years:
            # A part of a name is anybody's, so only the picture can tell the work then.
            for name in (*names, *(parts if title.picture and year == title.year else ())):
                for language in title.languages(name):
                    works = self._named(name, year, language)
                    for work in works:
                        entry = entries.setdefault(work.tmdb_id, _Entry(work))
                        entry.names |= {other for other in names if not work.keys.isdisjoint(_keys(other))}
                        if len(names) == 1 and len(parts) > 1:  # "Kardelenler, Snowdrops"
                            both = {part for part in parts if not work.keys.isdisjoint(_keys(part))}
                            entry.names |= both if len(both) > 1 else set()
                        entry.has_picture |= bool(title.picture) and work.picture == title.picture
                        entry.has_text |= _is_same_text(title.text, work.text)
                    if not works or any(entry.is_proven(title) for entry in entries.values()):
                        break  # In another language TMDB finds the same works.
                if any(entry.is_proven(title) for entry in entries.values()):
                    return list(entries.values())
            if any(entry.names and entry.years_from(title) == 0 for entry in entries.values()):
                break
        return list(entries.values())

    def _look_at_pictures(self, title: Title, entries: Iterable[_Entry]) -> None:
        """Ask for all pictures of the likeliest works: a server can show one that is not the first."""
        likely = sorted((entry for entry in entries if entry.names or title.year and entry.is_near(title)),
                        key=lambda entry: (-len(entry.names), not entry.is_near(title), -entry.work.votes))
        for entry in likely[:MOST_PICTURES]:
            has_picture = self._client.has_poster(self._kind, entry.work.tmdb_id, title.picture)
            if has_picture is None:
                raise _NoAnswer
            if has_picture:
                entry.has_picture = True
                return

    def find(self, title: Title) -> _Found | None:
        found = self._find(title)
        show = LAST_NUMBER.sub("", title.name)
        if self._kind == "series" and show != title.name and not title.year and (found is None or found.is_part):
            season = self._find(title._replace(name=show))
            return season._replace(is_part=True) if season else found
        return found

    def _find(self, title: Title) -> _Found | None:
        entries = self._entries(title)
        if title.picture and not any(entry.is_proven(title) for entry in entries):
            self._look_at_pictures(title, entries)
        found = self._proven(title, entries) or self._named_alone(title, entries)
        if found is None and title.year == NO_YEAR:
            title = title._replace(year=None)
            found = self._proven(title, entries) or self._named_alone(title, entries)
        return found

    def _details(self, entry: _Entry) -> Mapping[str, Any] | None:
        """The details of a work, unless TMDB has deleted it or it is for adults."""
        details = entry.details
        if details is None:
            ask = self._client.film if self._kind == "movie" else self._client.show
            answer = ask(entry.work.tmdb_id)
            if answer is None:
                raise _NoAnswer
            details = answer.get("details")
        # Nothing gets behind the parental lock by a freer reading.
        return details if details and not details.get("adult") else None

    def _proven(self, title: Title, entries: list[_Entry]) -> _Found | None:
        """The work that the picture, the description or two names of the title prove."""
        proven = [entry for entry in entries if entry.is_proven(title)]
        if not proven:
            return None
        entry = max(proven, key=lambda entry: (entry.has_picture, entry.has_text, len(entry.names), entry.is_near(title),
                                               entry.work.votes))
        is_told_wrong = any(
            other is not entry and other.names and other.is_near(title) and other.work.votes >= entry.work.votes
            and not (entry.names and entry.is_near(title)) for other in entries)
        if is_told_wrong or not entry.is_near(title) and not self._is_likely(title, entry):
            return None
        if not (entry.has_picture or entry.has_text) and len(proven) > 1:
            return None  # "Под прикритие (Undercover)" are names of a Bulgarian show, and of two others.
        details = self._details(entry)
        if details is None:
            return None
        numbers = frozenset() if entry.names else _numbers(title.name) - _numbers(
            f"{entry.work.title} {entry.work.original}") - {int(title.year or 0), _year(entry.work.released)}
        # "The Mission 3" with the picture of "The Mission". A second part does not come out in the year of the first.
        is_part = bool(numbers) and entry.years_from(title) != 0
        if self._kind == "movie":
            if is_part:
                return None
            is_part = entry.is_evening_of(title)
        by = "the picture" if entry.has_picture else "the description" if entry.has_text else "two names"
        return _Found(entry.work.tmdb_id, details, by, is_part, numbers=frozenset(numbers))

    def _is_likely(self, title: Title, entry: _Entry) -> bool:
        """Whether a title can mean a work that came out in another year.

        The lookup of a server goes by the name and finds a namesake from anywhere: "Fatwa (2022)" from India came with
        the picture of a film from Tunisia of 2018.
        """
        work, language = entry.work, _spoken(entry.work.language)
        return bool(entry.names) and (
            work.votes >= KNOWN_VOTES or any(len(key) >= LONG_NAME for name in entry.names for key in _keys(name))
            or language in (_spoken(_script_language(title.name)), _spoken(title.language))
            or _at_home({"originalLanguage": language}, self._spoken[title.folder]))

    def _named_alone(self, title: Title, entries: list[_Entry]) -> _Found | None:
        """The work that has one name of the title, when nothing else tells which one it is."""
        named = [entry for entry in entries if entry.names]
        years = {entry.work.tmdb_id: entry.years_from(title) for entry in named}
        for apart in (0, 1) if title.year else (None,):
            fitting = sorted((entry for entry in named if years[entry.work.tmdb_id] == apart or not title.year),
                             key=lambda entry: -entry.work.votes)
            if fitting:
                break
        else:
            return None
        if len(fitting) > 1:
            home = [entry for entry in fitting if _speaks_only(entry.work.language, self._languages[title.folder])]
            fitting = home if len(home) == 1 else fitting
        entry, *others = fitting
        if others and (not title.year or entry.work.votes < max(
                DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO * max(others[0].work.votes, 1))):
            return None
        if apart and len(named) > 1 or self._is_of_another_time(title, entry.work):
            return None
        details = {"originalLanguage": entry.work.language, "voteCount": entry.work.votes}
        is_enough = apart == 0 and self._is_expected(title, entry.work) or any(
            name_is_enough(spelled(name), title.year, details, self._languages[title.folder], apart == 0)
            for name in entry.names)
        if not is_enough and self._kind == "movie":
            return None
        details = self._details(entry)
        if details is None or self._is_refuted(title, entry.work, details, is_enough):
            return None
        return _Found(entry.work.tmdb_id, details, "one name", self._kind == "movie" and entry.is_evening_of(title),
                      any(entry.has_picture for entry in entries))

    def judge(self, title: Title, details: Mapping[str, Any], is_part: bool) -> _Found | None:
        """What vod_open_titles found, unless something speaks against it that only the files and the server tell."""
        work = Work(details["tmdbId"], details["originalTitle"] or "", "", details["releaseDate"] or "",
                    details["voteCount"] or 0, details["originalLanguage"] or "", (), "", "")
        if details.get("adult") or self._is_of_another_time(title, work) or self._is_refuted(title, work, details, True):
            return None
        return _Found(work.tmdb_id, details, "the search", is_part or self._kind == "movie" and _Entry(work).is_evening_of(title))

    def _is_expected(self, title: Title, work: Work) -> bool:
        """Whether a server is likely to have the work of a name and a year, however short the name is."""
        if work.language != "en" and work.language in (title.language, _script_language(title.name)):
            return True
        languages = self._spoken[title.folder]
        return work.votes >= KNOWN_VOTES and not any(
            _speaks_only(language, languages) for language in languages if language != _spoken(work.language))

    def _is_of_another_time(self, title: Title, work: Work) -> bool:
        """Whether the folder holds the titles of one year, and this is none: "2026 رمضانك مصري"."""
        came_out = _year(work.released)
        if title.folder not in self._time:
            years = self._years[title.folder]
            most = Counter(years).most_common(1)[0][0] if len(years) >= FEW_TITLES else 0
            near = sum(abs(year - most) <= 1 for year in years)
            self._time[title.folder] = most if near >= OF_ITS_TIME * len(years) else None
        time = self._time[title.folder]
        return bool(time and came_out and not title.year) and abs(came_out - time) > 1

    def _is_refuted(self, title: Title, work: Work, details: Mapping[str, Any], is_enough: bool) -> bool:
        """Whether something speaks against a work of which only the name is known to agree."""
        countries = read(title.name).countries
        if countries and work.countries and countries.isdisjoint(work.countries):
            return True
        came = title.episodes.came if title.episodes else title.added
        released = work.released or details.get("releaseDate")
        if came and released and date.fromisoformat(released) - EARLY > date.fromisoformat(came[:10]):
            return True  # It came out after the server had the title.
        if self._kind == "movie":
            minutes = details.get("runtimeMinutes") or 0
            if title.minutes and minutes:
                return not _fits(title.minutes, minutes)
            # A server has the film, and not the short of the same name that hardly anybody knows.
            return 0 < minutes < SHORT_MINUTES and work.votes < KNOWN_SHORT_VOTES
        held = title.episodes
        if not held or not held.total:
            return not is_enough
        answer = self._client.show(work.tmdb_id)
        if answer is None:
            raise _NoAnswer
        show = _Show(work.tmdb_id, details, answer.get("seasons") or {})
        if not is_enough:
            return held.total < FEW_EPISODES or _alike(held, show) < ALIKE
        # A dubbed show can be cut into other pieces.
        spoken = _script_language(title.name) or title.language
        return work.language == spoken and not _is_counted_otherwise(held, show)


def settle(kind: str, titles: Iterable[Title], client: Any) -> dict[str, dict[str, Any]]:
    """The details to use, by content ID, for titles of one kind from all lists that have none.

    ``client`` asks TMDB as far as its allowance goes, and keeps the answers.
    """
    titles = list(titles)
    finder = _Finder(kind, client, titles)
    held: dict[tuple[str, str], list[Title]] = defaultdict(list)
    for title in titles:
        if kind == "series" and identified(title.details):
            held[title.server, title.details["tmdbId"]].append(title)
    # What a server says about a title whose identity was refused belongs to the refused one.
    unknown = [title._replace(picture=None, text="") if title.details.get("rejectedIdentity") else title
               for title in titles if not identified(title.details) and not title.details.get("ofShow")]
    still_open = {title.content_id: title for title in unknown if not title.is_adult}
    unknown = [title for title in unknown if title.is_worth_asking]
    answers, waiting = [], 0
    for title in sorted(unknown, key=lambda title: (not title.picture, title.is_searched)):
        # "City singler (Part 2)" can be a movie of its own. Then only its picture tells which one it belongs to.
        is_part = kind == "movie" and read(title.name).is_part and not read(title.name).is_piece
        if is_part and not title.picture:
            continue
        try:
            found = finder.find(title)
        except _NoAnswer:
            waiting += 1
            continue
        if found and not (is_part and found.by != "the picture"):
            answers.append((title, found))
            del still_open[title.content_id]
    import vod_open_titles  # It needs the builder, and that needs this module.
    for title, details, is_part in vod_open_titles.find(kind, titles, still_open, client):
        with contextlib.suppress(_NoAnswer):
            if found := finder.judge(title, details, is_part):
                answers.append((title, found))
    numbers: dict[tuple[str, str], set[frozenset[int]]] = defaultdict(set)
    for title, found in answers:
        numbers[title.server, found.tmdb_id] |= {found.numbers} - {frozenset()}
    settled = {}
    for title, found in answers:
        details, others, names = found.details, held[title.server, found.tmdb_id], read(title.name)
        # An app joins all titles with the ID of a work to one card and opens only one of them in each language.
        before = dict(_empty(None, "no_match"), rejectedIdentity=True) if identified(title.details) else title.details
        if found.is_part or names.is_part or names.is_piece or (
                any(title.as_show.can_hide(other.as_show) for other in others) if kind == "series"
                else found.numbers and len(numbers[title.server, found.tmdb_id]) > 1):  # "Camille Vol 1" and "Vol 2"
            settled[title.content_id] = dict(before, ofShow={key: details.get(key) for key in OF_SHOW})
            continue
        others.append(title)
        is_refused = found.is_namesake or bool(before.get("rejectedIdentity")) or (
            title.tmdb_id not in (None, found.tmdb_id))
        settled[title.content_id] = dict(details, matchStatus="matched_search", rejectedIdentity=is_refused,
                                         keepsText=kind == "series" and not is_refused)
        settled[title.content_id].pop("title", None)  # That is the other copy's (see vod_show_episodes).
    counts = Counter(found.by for _title, found in answers)
    print(f"{kind}: the names in the titles gave {len(settled):,} of {len(unknown):,} their work: "
          + ", ".join(f"{counts[by]:,} by {by}" for by in ("the picture", "the description", "two names", "one name", "the search"))
          + f". {sum(identified(title.details) for title, _found in answers):,} had a namesake; {waiting:,} wait for TMDB.")
    return settled
