"""Indian films that a lookup by name misses, or takes for another film.

Indian names have no fixed spelling in Latin letters: a provider writes "Nai Naveli
(2026)" and TMDB "Nayyi Navelli", so the lookup finds nothing. Short English names
have the opposite fault: "Luca" in a Malayalam folder is a film with Tovino Thomas,
and the lookup, or the provider's own, answers with Pixar's. On 25 December 2026
some 7,100 movies in the Indian folders of three servers had no details, and 545 had
those of a foreign film with the same name.

The folder settles both, together with TMDB's lists of all films in the languages
of that folder. Which languages and years a folder holds is learned from what is
identified in it, never from its name. The lists are small enough to compare every
name by its sound, and a film counts only when no other one fits as well.

A film that is dubbed into Hindi mostly gets another name there. Some servers write its
own behind that one, "Chennai Central (Vada Chennai) 2020" and "Har Din Diwali Prati Roju
Pandage (2020)", and the year is that of the dub. On 26 December 2026 the folder of such
films on one server had 274 without details. A folder holds dubs when many of its titles
end with the name of a film.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from functools import lru_cache
from itertools import chain
from typing import Any, NamedTuple

try:
    from .vod_copies import HOME_SHARE, HOME_TITLES, identified
    from .vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, DUBBING_FAMILY as INDIAN
except ImportError:
    from vod_copies import HOME_SHARE, HOME_TITLES, identified
    from vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, DUBBING_FAMILY as INDIAN

# The first Indian film with sound came out in 1931.
FIRST_YEAR = 1931
# Films made here are none that an Indian namesake replaces.
COUNTRIES = frozenset({"IN", "PK", "BD", "LK", "NP"})
# A folder is Indian when at least half of what is identified in it is.
MIN_IDENTIFIED = 10
# How two names can agree, the closest first, and how many letters the compared part
# needs when the film is of the title's year, of the year before or after, or the title
# has no year. Measured by taking the right film of 34,000 known titles out of the lists
# and counting what was found instead: shorter names find too many wrong films.
LETTERS = {"written": (1, 1, 7), "sound": (5, 9, 9), "consonants": (9, 12, None), "part": (5, None, None),
           "nearly": (9, 9, None)}
ALIKE = 0.75  # Names with the same consonants must share this much of their sound.
# Others must share so much of it: "Sankrathiki Vasthunam" and "Sankranthiki Vasthunam". With the
# right film out of the lists one title in 500 found another one like that.
NEARLY = 0.9
# A folder holds dubs when so many of its titles without details, and this share of them, have the
# name of a film behind their own. Elsewhere it is one in 75, by chance: "Raja Pokkiri Raja".
DUBS, DUBS_SHARE = 10, 0.1
# How many years older than its dub a film can be: when its name stands in brackets or behind
# several words, when it is the whole title, and when it stands behind a single word.
BEHIND_YEARS, WHOLE_YEARS, SHORT_YEARS = 20, 10, 3
# Letters of such a name in brackets, as the whole title, and behind other words. That one ends
# hardly any other name: "Extreme Khiladi" is not "Khiladi".
BRACKET_LETTERS, WHOLE_LETTERS, BEHIND_LETTERS, SAME_END = 3, 5, 6, 1
# The provider's own ID settles which film is meant when the names agree at all.
ID_LETTERS, ID_YEARS = 3, 3
# TMDB sometimes has the day of a cinema release for a film that a server had a little earlier.
EARLY = timedelta(days=30)
# A server has the feature film, not the short of the same name that hardly anybody knows.
SHORT_MINUTES, KNOWN_SHORT_VOTES = 40, 10
# Known foreign films are often dubbed into Indian languages, others hardly ever.
KNOWN_VOTES = 50
# Of the known foreign films in a folder of dubs one in 26 has an Indian namesake. When
# it is a quarter, the namesake is what the folder holds.
CONFUSED_SHARE = 0.25

# What providers write for one sound, in this order. "C" keeps "ch" apart until "c" is "k".
_SPELLINGS = (
    ("tch", "C"), ("chh", "C"), ("ch", "C"), ("ksh", "ks"), ("sh", "s"), ("zh", "l"), ("ck", "k"), ("ph", "p"),
    ("th", "t"), ("dh", "d"), ("bh", "b"), ("kh", "k"), ("gh", "g"), ("jh", "j"), ("rh", "r"), ("lh", "l"),
    ("nh", "n"), ("q", "k"), ("x", "ks"), ("z", "j"), ("f", "p"), ("ow", "au"), ("ou", "au"), ("w", "v"),
    ("oo", "u"), ("ee", "i"), ("aa", "a"), ("ii", "i"), ("uu", "u"), ("ay", "e"), ("ey", "e"), ("ai", "e"),
    ("ei", "e"), ("ae", "e"), ("y", "i"), ("c", "k"), ("C", "c"),
)
_VOICELESS = str.maketrans("gdbjs", "ktpcc")
_NUMERALS = {"ii": "2", "iii": "3", "iv": "4"}
# The Indian scripts stand in Unicode one after another, 128 places each, and the same
# letter has the same place in all of them.
_SCRIPTS = range(0x0900, 0x0D80)
_LETTER = dict(zip(range(0x15, 0x3A), (
    "k k g g n ch ch j j n t t d d n t t d d n n p p b b m y r r l l l v s s s h").split()))
_LETTER.update(zip(range(0x58, 0x60), "k k g j d d p y".split()))
_LAST_LETTER = dict(zip(range(0x7A, 0x80), "n n r l l k".split()))  # Malayalam's, without a vowel
_VOWEL = dict(zip(range(0x05, 0x15), "a a i i u u ri l e e e ai o o o au".split()))
_VOWEL_SIGN = dict(zip(range(0x3E, 0x4D), "a i i u u ri ri e e e ai o o o au".split()))
_NASAL, _NO_VOWEL, _PUNJABI_NASAL = (0x01, 0x02), 0x4D, 0x0A70
# Joiners, and the dot that marks a borrowed sound.
_SILENT = dict.fromkeys((0x200C, 0x200D, *range(0x093C, 0x0D80, 0x80)))

_LANGUAGE = "tamil|telugu|kannada|malayalam|hindi|bengali|bangla|punjabi|marathi|gujarati|urdu|odia|assamese"
_LABEL = re.compile(rf"(?:\s+(?:in\s+)?(?:(?:{_LANGUAGE})(?:\s+(?:dubbed|movie|film))?|full\s+movie|movie|full\s+hd"
                    r"|hd|hq|uncut|proper))+\s*$", re.I)
_BRACKET = re.compile(r"\(([^()]+)\)")
_SUBTITLE = re.compile(r"\s*[:|]\s+|\s+[-\u2013\u2014]+\s*|[-\u2013\u2014]\s+|\s*\(")


class Film(NamedTuple):
    """A film as TMDB lists it."""
    tmdb_id: str
    title: str
    original: str
    released: str
    votes: int
    language: str

    @property
    def year(self) -> int:
        return int(self.released[:4])


class Title(NamedTuple):
    content_id: str
    folder: str  # of one server
    name: str  # as it is looked up, in the provider's spelling
    year: str | None
    details: Mapping[str, Any]
    tmdb_id: str | None = None  # the provider's own
    added: str | None = None  # when the server got it
    code: str | None = None  # in front of the title: "eng" for "ENG - Beast (2022)"
    title: str = ""  # as the provider writes it

    @property
    def work(self) -> tuple:
        """The same for every copy that a server holds of a title."""
        return self.content_id.split(":", 1)[0], self.tmdb_id or (written(self.name), self.year)


class Choice(NamedTuple):
    title: Title
    film: Film
    unless_indian: str | None = None  # The work it replaces: that one stays if it was made in India after all.


def latin(name: str) -> str:
    """The name in Latin letters, when it is in an Indian script."""
    result, open_letter = [], False
    for character in name.translate(_SILENT):
        code = ord(character)
        place = code % 0x80 if code in _SCRIPTS else None
        if open_letter and place not in _VOWEL_SIGN and place != _NO_VOWEL:
            result.append("a")
        open_letter = place in _LETTER
        if place is None:
            result.append(character)
        elif place in _LETTER:
            result.append(_LETTER[place])
        elif place in _NASAL or code == _PUNJABI_NASAL:
            result.append("n")
        elif 0x66 <= place <= 0x6F:
            result.append(str(place - 0x66))
        else:
            result.append(_VOWEL.get(place) or _VOWEL_SIGN.get(place) or _LAST_LETTER.get(place, ""))
    return "".join(result) + "a" * open_letter


def written(name: str) -> str:
    """The name without accents and marks, in small letters."""
    text = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c)).casefold()
    text = re.sub("['\u2019\u02bc`\u00b4.]", "", text).replace("&", " and ")
    return " ".join(_NUMERALS.get(word, word) for word in re.sub(r"[^a-z0-9]+", " ", text).split())


def _letters(name: str) -> str:
    """The name as it is written, whatever the spaces: there is a film "90 ML" and one "90ML"."""
    return written(name).replace(" ", "")


def _once(text: str) -> str:
    return re.sub(r"([a-z])\1+", r"\1", text)


def sound(name: str) -> str:
    """The same for all spellings that sound alike: "Nai Naveli" and "Nayyi Navelli"."""
    words = []
    for word in written(name).split():
        for spelling, letter in _SPELLINGS:
            word = word.replace(spelling, letter)
        words.append(re.sub(r"(?<=.)h", "", _once(word)))
    return _once("".join(words))


def consonants(key: str) -> str:
    """What is left of a sound without vowels, and without the difference between "g" and "k"."""
    key = _once(key.translate(_VOICELESS))
    return _once(key[:1] + re.sub("[aeiou]", "", key[1:]))


def _main_part(name: str) -> str | None:
    """The name before its subtitle."""
    part = _SUBTITLE.split(name, maxsplit=1)[0].strip()
    return part if part and part != name.strip() else None


class Films:
    """Films by how their names are written and how they sound."""

    def __init__(self, films: Iterable[Film]):
        self.by_id: dict[str, Film] = {}
        self._names: dict[tuple[str, str], list[tuple[Film, str]]] = defaultdict(list)
        self._sounds: dict[str, list[tuple[Film, str]]] = defaultdict(list)  # by year
        self._ends: Counter[str] = Counter()  # what stands behind the first words of a name
        for film in films:
            self.by_id[film.tmdb_id] = film
            keys, ends = set(), set()
            for name in (film.title, film.original):
                in_latin = latin(name)
                key, words = sound(in_latin), written(in_latin).split()
                keys.update({("sound", key, key), ("consonants", consonants(key), key)})
                ends.update("".join(words[first:]) for first in range(1, len(words)))
                if in_latin == name:
                    keys.add(("written", _letters(name), key))
                if part := _main_part(in_latin):
                    keys.update({("part", sound(part), key), ("first words", _letters(part), key)})
            self._ends.update(ends)
            self._sounds[film.released[:4]].extend((film, key) for kind, key, _full in keys if kind == "sound")
            for kind, key, full in keys:
                if key:
                    self._names[kind, key].append((film, full))

    def written(self, name: str) -> list[Film]:
        """Films whose name is written the same."""
        return [film for film, _sound in self._names.get(("written", _letters(name)), ())]

    def named(self, name: str) -> set[Film]:
        """The same, and films that have a subtitle behind this name: "Commando - A One Man Army"."""
        return {*self.written(name), *(film for film, _sound in self._names.get(("first words", _letters(name)), ()))}

    def alike(self, name: str) -> list[tuple[str, int, Film]]:
        """Films whose name agrees: how, by how many letters, and which."""
        found = []
        for text in dict.fromkeys((name, _LABEL.sub("", name).strip() or name)):
            text = latin(text)
            key = sound(text)
            part = _main_part(text)
            for kind, wanted, films in (
                    ("written", key, self._names.get(("written", _letters(text)), ())),
                    ("sound", key, self._names.get(("sound", key), ())),
                    ("consonants", key, self._names.get(("consonants", consonants(key)), ())),
                    ("part", key, self._names.get(("part", key), ())),
                    ("part", sound(part or ""), self._names.get(("sound", sound(part)), ()) if part else ())):
                found.extend((kind, len(wanted), film) for film, full in films if kind != "consonants"
                             or difflib.SequenceMatcher(None, wanted, full, autojunk=False).ratio() >= ALIKE)
        return found

    def nearly(self, name: str, year: int) -> list[tuple[str, int, Film]]:
        """Films of this year, the one before and the one after whose name sounds nearly the same."""
        key = sound(latin(_LABEL.sub("", name).strip() or name))
        numbers, matcher = re.findall("[0-9]+", key), difflib.SequenceMatcher(None, "", key, autojunk=False)
        found = []
        for film, other in chain(*(self._sounds[str(near)] for near in range(year - 1, year + 2))):
            matcher.set_seq1(other)
            if (matcher.real_quick_ratio() >= NEARLY and matcher.quick_ratio() >= NEARLY and matcher.ratio() >= NEARLY
                    and re.findall("[0-9]+", other) == numbers):
                found.append(("nearly", len(key), film))
        return found

    def called(self, name: str) -> list[Film]:
        """Films whose name is written the same, or else sounds the same."""
        key = sound(latin(name))
        return self.written(name) or [
            film for film, _sound in self._names.get(("sound", key), ()) if len(key) >= LETTERS["sound"][1]]

    def behind(self, name: str) -> Iterable[tuple[list[Film], int]]:
        """The films whose name stands behind that of a dub, and how many years older they can be.

        Those in brackets come first, and then those of its last words, the longest name first.
        """
        for inner in _BRACKET.findall(name):
            if len(_letters(inner)) >= BRACKET_LETTERS and not _LABEL.fullmatch(f" {inner.strip()}"):
                yield self.called(inner), BEHIND_YEARS
        words = _BRACKET.sub(" ", name).split()
        for first in range(1, len(words)):
            last = " ".join(words[first:])
            if len(_letters(last)) >= BEHIND_LETTERS and self._ends[_letters(last)] <= SAME_END:
                yield self.called(last), BEHIND_YEARS if first > 1 else SHORT_YEARS


class _Folder:
    """What is identified in a folder tells what else can be in it."""

    def __init__(self, titles: Iterable[Title]):
        self.known = [title for title in titles if identified(title.details)]
        languages = Counter(title.details.get("originalLanguage") for title in self.known)
        self.languages = {language for language in INDIAN
                          if languages[language] >= max(HOME_TITLES, HOME_SHARE * len(self.known))}
        self.indian = len(self.known) >= MIN_IDENTIFIED and 2 * sum(languages[code] for code in INDIAN) >= len(self.known)
        years = sorted(int(title.details["releaseDate"][:4]) for title in self.known
                       if title.details.get("releaseDate") and title.details.get("originalLanguage") in self.languages)
        strays = len(years) // 50  # One in fifty at either end is a wrong year, not a rule.
        self.years = (years[strays], years[-1 - strays]) if years else (0, 0)

    def confuses(self, films: Films) -> bool:
        """Whether its known foreign films are mostly namesakes of what it holds."""
        foreign = {title.details["tmdbId"]: title.name for title in self.known
                   if _foreign(title.details) and _votes(title.details) >= KNOWN_VOTES}
        namesakes = sum(any(film.language in self.languages for film in films.written(name)) for name in foreign.values())
        return 0 < namesakes >= CONFUSED_SHARE * len(foreign)


def _foreign(details: Mapping[str, Any]) -> bool:
    return details.get("originalLanguage") not in INDIAN


def _votes(details: Mapping[str, Any]) -> int:
    return int(details.get("voteCount") or 0)


def _existed(film: Film, title: Title) -> bool:
    """Whether the film was out when the server got the title."""
    return not title.added or date.fromisoformat(film.released) - EARLY <= date.fromisoformat(title.added[:10])


def _only(films: Iterable[Film]) -> Film | None:
    """The one film that fits, or the one of several that people know."""
    ranked = sorted(set(films), key=lambda film: film.votes, reverse=True)
    if len(ranked) > 1 and (ranked[0].votes < DOMINANT_MATCH_MIN_VOTES
                            or ranked[0].votes < DOMINANT_MATCH_RATIO * max(ranked[1].votes, 1)):
        return None
    return ranked[0] if ranked else None


def _at_home(films: Iterable[Film], languages: Iterable[str], year: str | None) -> Film | None:
    """The one film in these languages that fits.

    When the title doesn't have its year, a well-known film in another language is as likely.
    """
    films = list(films)
    own = _only(film for film in films if film.language in languages)
    return own if own and (str(own.year) == year or _only(films) in (own, None)) else None


class IndianFolders:
    """The folders of all lists that hold Indian films, and what they say about their titles."""

    def __init__(self, titles: Iterable[Title]):
        self.titles = list(titles)
        self._codes = Counter((title.folder, title.code) for title in self.titles if identified(title.details))
        by_folder, self._years = defaultdict(list), {}
        for title in self.titles:
            by_folder[self._place(title)].append(title)
        folders = {place: _Folder(copies) for place, copies in by_folder.items()}
        self._folders = {place: folder for place, folder in folders.items() if folder.indian}
        for title in self.titles:  # Every folder that holds a copy narrows the years.
            if folder := self._folders.get(self._place(title)):
                first, last = self._years.get(title.work, folder.years)
                self._years[title.work] = max(first, folder.years[0]), min(last, folder.years[1])

    def _place(self, title: Title) -> tuple[str, str | None]:
        """The folder, or the part of it with the title's code: "VOD - INDIA" also holds a thousand "ENG - "."""
        enough = title.code and self._codes[title.folder, title.code] >= MIN_IDENTIFIED
        return title.folder, title.code if enough else None

    def _dubbed(self, title: Title, films: Iterable[Film], years: int) -> Film | None:
        """The only one of these films that can have been dubbed in the year of a title."""
        if not title.year and years < BEHIND_YEARS:
            return None
        possible = {film for film in films if _existed(film, title) and (
            not title.year or 0 <= int(title.year) - film.year <= years)}
        film = possible.pop() if len(possible) == 1 else None
        return film if film and film.language in self._folders[self._place(title)].languages else None

    def _behind(self, title: Title, films: Films) -> Film | None:
        """The film whose name stands behind that of its dub."""
        return next(filter(None, (self._dubbed(title, *found) for found in films.behind(title.name))), None)

    def _of_dub(self, title: Title, films: Films) -> Film | None:
        """The film of a title in a folder of dubs, whose year is that of the dub."""
        whole = films.called(title.name) if len(_letters(title.name)) >= WHOLE_LETTERS else ()
        return self._behind(title, films) or self._dubbed(title, whole, WHOLE_YEARS)

    def _dubs(self, films: Films) -> set[tuple[str, str | None]]:
        """The folders that hold dubs."""
        places = defaultdict(list)
        for title in self.titles:
            place = self._place(title)
            if place in self._folders:
                film = self._behind(title, films)
                # Those that have their details from the last build count as well.
                if not identified(title.details) or film and film.tmdb_id == title.details["tmdbId"]:
                    places[place].append(film is not None)
        return {place for place, found in places.items() if sum(found) >= max(DUBS, DUBS_SHARE * len(found))}

    @property
    def languages(self) -> set[str]:
        """The languages of which all films are needed."""
        return set().union(*(folder.languages for folder in self._folders.values()))

    def languages_of(self, title: Title) -> set[str] | None:
        """The Indian languages of the folder that holds a title, or None when that folder is not Indian."""
        folder = self._folders.get(self._place(title))
        return folder.languages if folder else None

    def choose(self, films: Iterable[Film]) -> list[Choice]:
        """The titles that are one of these films, but have no details or those of another film."""
        films, chosen = Films(films), []
        confusing = {place for place, folder in self._folders.items() if folder.confuses(films)}
        dubs = self._dubs(films)
        for title in self.titles:
            place = self._place(title)
            if not identified(title.details):
                film = self._by_name(title, films) or (self._of_dub(title, films) if place in dubs else None)
                choice = Choice(title, film) if film else None
            elif place in self._folders:
                choice = self._namesake(title, films, place in confusing)
            else:
                choice = None
            if choice:
                chosen.append(choice)
        return chosen

    def _by_name(self, title: Title, films: Films) -> Film | None:
        """The film of an unidentified title."""
        alike = [match for match in films.alike(title.name) if _existed(match[2], title)]
        given = films.by_id.get(title.tmdb_id or "")
        if given and any(film == given and letters >= ID_LETTERS for _kind, letters, film in alike) and (
                title.year is None or abs(given.year - int(title.year)) <= ID_YEARS):
            return given
        folder = self._folders.get(self._place(title))
        if folder is None:
            return None
        if title.year:
            alike += [match for match in films.nearly(title.name, int(title.year)) if _existed(match[2], title)]
        first, last = self._years[title.work]
        for kind, needed in LETTERS.items():
            for step in range(2) if title.year else (2,):
                fitting = [film for how, letters, film in alike
                           if how == kind and needed[step] and letters >= needed[step]
                           and (abs(film.year - int(title.year)) == step if title.year else first <= film.year <= last)]
                if any(film.language in folder.languages for film in fitting):
                    return _at_home(fitting, folder.languages, title.year)
        return None

    def _namesake(self, title: Title, films: Films, confusing: bool) -> Choice | None:
        """The film that a title should show instead of a stranger with the same name."""
        details, languages = title.details, self._folders[self._place(title)].languages
        if not title.year or details.get("originalLanguage") in languages:
            return None
        namesakes = [film for film in films.written(title.name) if _existed(film, title)]
        same_year = [film for film in namesakes if film.year == int(title.year)]
        if any(film.language in languages for film in same_year):
            film = _at_home(same_year, languages, title.year)
            return Choice(title, film) if film else None
        if not _foreign(details) or _votes(details) >= KNOWN_VOTES and not confusing:
            return None
        # A provider that looks its films up by name takes the year from there too, so that year proves nothing.
        any_year = details["matchStatus"] == "matched_id"
        first, last = self._years[title.work]
        film = _at_home((film for film in namesakes if first <= film.year <= last
                         and (any_year or abs(film.year - int(title.year)) == 1)), languages, title.year)
        return Choice(title, film, details["tmdbId"]) if film else None


def listed(client: Any, languages: Iterable[str]) -> list[Film] | None:
    """Every film in these languages, or None while a list of them is still to fetch."""
    lists = {(language, year): client.films_in(language, year) for language in sorted(languages)
             for year in range(FIRST_YEAR, client.this_year() + 2)}
    missing = sum(films is None for films in lists.values())
    if missing:
        print(f"movie: {missing:,} of {len(lists):,} lists of Indian films are still to fetch. No name is compared "
              "before all are there.")
        return None
    return [Film(*values, language) for (language, _year), films in lists.items() for values in films]


def settle(titles: Iterable[Title], client: Any) -> dict[str, dict[str, Any]]:
    """The details to use instead, by content ID, for the movies of all lists.

    [client] asks TMDB for lists and films as far as its allowance goes, and keeps the answers.
    """
    folders = IndianFolders(titles)
    films = listed(client, folders.languages)
    if films is None:
        return {}
    film = lru_cache(maxsize=None)(client.film)
    settled, waiting = {}, 0
    for title, found, stranger in folders.choose(films):
        replaced = film(stranger) if stranger else {"countries": ()}
        if replaced and not COUNTRIES.isdisjoint(replaced["countries"]):
            continue
        details = replaced and film(found.tmdb_id)
        if not details:
            waiting += 1
            continue
        if (0 < (details["details"].get("runtimeMinutes") or 0) < SHORT_MINUTES
                and (details["details"].get("voteCount") or 0) < KNOWN_SHORT_VOTES):
            continue
        # What a provider has with the ID of another film, its picture for one, is about that film.
        settled[title.content_id] = dict(
            details["details"], rejectedIdentity=title.tmdb_id not in (None, found.tmdb_id))
    print(f"movie: {len(settled):,} titles took the details of an Indian film found by its name; {waiting:,} wait for them.")
    return settled
