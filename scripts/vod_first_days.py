"""Shows that are told by the first day which a server sends with them.

A server looks its shows up at TMDB too. It passes on the first day and the description of
what it found, but the name in its own way: cut ("Self Made" for "Self Made: Inspired by the
Life of Madam C.J. Walker"), in two languages, with a word for dubbed or with a typing mistake.
Arabic names are spelled in several ways on top of that. A lookup by such a name finds nothing:
on 25 December 2026 some 2,500 shows of three servers had a first day and no details.

Few shows begin on one day. Among those a name that is written otherwise is easily told, and so
is the description, which TMDB has in the language of the title. Both come from one lookup by
name, though, and that can have found a namesake: "The Office (U.S.)" had the day and the
description of the Indian one. So the name has to agree with the show, nothing may speak against
it, and TMDB may not know another show that the name fits better. A title that has only the
description of a show gets the rest of the details that belong to it, but not its identity.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from difflib import SequenceMatcher
from functools import cached_property, lru_cache
from typing import Any, NamedTuple

try:
    from .category_language import _script_language
    from .channel_countries import _BY_NAME, _CODES
    from .folder_networks import LABEL, NETWORK_SHARE, Folder, _networks
    from .vod_copies import identified
    from .vod_file_lengths import _letters, _NoAnswer, _year
    from .vod_indian_shows import MADE_FOR_EACH_LANGUAGE, NUMBER, OF_SHOW, SEASON, YEAR
    from .vod_official_aliases import exact_display_key
    from .vod_series_language import language_word
    from .vod_show_episodes import ALIKE, COUNTRY, FEW_EPISODES, Title, _alike, _is_counted_otherwise, _Show
    from .vod_tmdb import TEXT_BEGINNING
except ImportError:
    from category_language import _script_language
    from channel_countries import _BY_NAME, _CODES
    from folder_networks import LABEL, NETWORK_SHARE, Folder, _networks
    from vod_copies import identified
    from vod_file_lengths import _letters, _NoAnswer, _year
    from vod_indian_shows import MADE_FOR_EACH_LANGUAGE, NUMBER, OF_SHOW, SEASON, YEAR
    from vod_official_aliases import exact_display_key
    from vod_series_language import language_word
    from vod_show_episodes import ALIKE, COUNTRY, FEW_EPISODES, Title, _alike, _is_counted_otherwise, _Show
    from vod_tmdb import TEXT_BEGINNING

# The share of the words at its beginning that the same description has in common, and how many there have to be.
# TMDB changes its texts now and then, and a server keeps the one that it got.
SAME_TEXT, FEW_WORDS = 0.7, 5
# How two names agree. A part of a name, or one with a typing mistake, needs some letters to say anything.
SAME, PART, MISSPELT = 3, 2, 1
SHORT_NAME = 5
# The share of the letters that a misspelt name has in common with the right one, in a long name and in a short one.
LONG_NAME, ALIKE_LONG, ALIKE_SHORT = 8, 0.8, 0.9
# So many voters know a show well enough that a title without more to tell would mean it.
KNOWN_VOTES = 10
# A title in Latin letters is listed in English, and in the language of its folder unless that has its own letters.
OWN_LETTERS = frozenset("ar bn el fa gu he hi ja kn ko km lo ml mr ne pa si ta te th ur zh".split())
# Arabic is written with or without the marks for short vowels, the article and some dots, and with two kinds of digits.
MARKS = re.compile("[\u0640\u064b-\u065f\u0670]")
ONE_LETTER = str.maketrans("أإآٱىیةکگڨ٠١٢٣٤٥٦٧٨٩", "اااايي" "هككق0123456789")
ARTICLE = re.compile(r"\bال(?=\w{2})")
# "Series", "programme", "dubbed" and the like. The number of the season stands in front of it here and there.
KIND = re.compile(r"(?<!\w)\d*(?:مسلسل|برنامج|مدبلجة?|مترجمة?|sub(?:s|bed)?|dubbed|hd|4k)(?!\w)", re.I)
IN_FRONT = re.compile(r"^\s*(\d+)\s*(?=مسلسل|برنامج)")
ARABIC_SEASON = re.compile(r"\s+(?:ج\s*\d*|الجزء\s+\S+|الموسم\s+\S+)$")
# Where a second name can begin.
BREAK = re.compile(r"\s*[/:;؛|()\[\]]\s*|\s+[-–—]+\s*|\s*[-–—]+\s+|\s*[,،]\s+")
SCRIPTS = (("[\u0600-\u06ff0-9]+", 2), (r"[A-Za-zÀ-ž'’0-9]+", 4))
YEAR_LABEL = re.compile(r"[(\[]\s*(?:19|20)\d\d\s*[)\]]")
# "مكرر ل 326565": TMDB marks an entry that it has twice.
DOUBLE = re.compile(r"\d{5}")


def _plain(text: str) -> str:
    return MARKS.sub("", unicodedata.normalize("NFKC", text)).translate(ONE_LETTER)


@lru_cache(maxsize=None)
def _words(name: str) -> tuple[str, ...]:
    """The words of a name, however it is spelled. Indian names keep their vowel signs: "राधा" is not "राधे"."""
    text = _plain(name).replace("&", " and ").replace("'", "").replace("’", "")
    return tuple(letters for word in exact_display_key(ARTICLE.sub("", text)).split() if (letters := _letters(word)))


def _numbers(name: str) -> set[int]:
    return set(map(int, re.findall(r"\d+", _plain(name))))


def _in_one_script(name: str) -> list[tuple[str, ...]]:
    """The words of a name in each script that it has enough of: "EG مسلسل الوصية"."""
    alone = ((" ".join(re.findall(letters, name)), least) for letters, least in SCRIPTS)
    return [_words(part) for part, least in alone if sum(map(str.isalpha, part)) >= least]


def _is_same_text(text: str, other: str) -> bool:
    one, two = ({word for word in re.findall(r"\w+", _plain(text[:TEXT_BEGINNING]).casefold()) if len(word) > 2}
                for text in (text, other))
    fewer = min(len(one), len(two))
    return fewer >= FEW_WORDS and len(one & two) >= SAME_TEXT * fewer


class Listed(NamedTuple):
    """A show as TMDB lists it in one language."""
    tmdb_id: str
    title: str
    original: str
    released: str
    votes: int
    language: str
    countries: tuple[str, ...]
    text: str  # the beginning of its description
    others: tuple[str, ...] = ()  # its names in other languages, as far as they were asked for

    @property
    def names(self) -> set[tuple[str, ...]]:
        return {words for name in (self.title, self.original, *self.others)
                for words in (_words(name), *_in_one_script(name)) if words}

    @property
    def parts(self) -> set[tuple[str, ...]]:
        return {words for name in (self.title, self.original, *self.others)
                for part in BREAK.split(name) if (words := _words(part))}


class _Entry(NamedTuple):
    """How a show of the day agrees with a title."""
    name: int
    has_text: bool
    is_cut: bool  # whether the name does so without the season
    show: Listed

    @property
    def weight(self) -> int:
        """The name comes first: TMDB has the description of one show under another here and there."""
        return 2 * self.name + 5 * self.has_text


class Wanted:
    """A show without details, and what its server says about it."""

    def __init__(self, show: Title, day: str | None, text: str | None, language: str | None):
        self.show, self.text = show, text or ""
        # The first of January only stands for the year.
        self.day = day if day and len(day) == 10 and not day.endswith("-01-01") else None
        self._language = language  # the one that its folder names

    @cached_property
    def languages(self) -> list[str]:
        """The languages in which its name and its description can be listed."""
        written, told = _script_language(self.show.name), _script_language(self.text)
        languages = {written or "en", told or written or "en"}
        if written and re.search(r"[A-Za-z]{4}", self.show.name):
            languages.add("en")
        if not written and self._language and self._language not in OWN_LETTERS:
            languages.add(self._language)
        return sorted(languages)

    @cached_property
    def spoken(self) -> set[str]:
        """The languages that it can be in, as far as its title or its folder says so."""
        named = {language for word in re.findall(r"[^\W\d_]{3,}", self.show.title) if (language := language_word(word))}
        return named or {_script_language(self.show.name) or self._language} - {None}

    @cached_property
    def names(self) -> dict[tuple[str, ...], bool]:
        """The names it can have, and whether one lacks what made the title a season."""
        name = " ".join(LABEL.sub(" ", KIND.sub(" ", IN_FRONT.sub("", self.show.name))).split())
        number = IN_FRONT.match(self.show.name)
        names = {_words(name): number is not None}
        for more in (self.show.year, number and number[1]):  # "Rafta Rafta (2024)", "101 مسلسل عشق"
            if more:
                names |= {_words(f"{name} {more}"): False, _words(f"{more} {name}"): False}
        for pattern in (ARABIC_SEASON, SEASON, YEAR, NUMBER):
            name = pattern.sub("", name)
            names.setdefault(_words(name), True)
        *words, last = name.split() or [""]
        if words and language_word(last):  # "Newsense TELUGU"
            names.setdefault(_words(" ".join(words)), names[_words(name)])
        for alone in _in_one_script(name):
            names.setdefault(alone, names[_words(name)])
        return {words: is_cut for words, is_cut in names.items() if words}

    @cached_property
    def parts(self) -> list[tuple[str, ...]]:
        """The names between its brackets, dashes and colons, without the language."""
        return [words for part in BREAK.split(KIND.sub(" ", self.show.name)) if not language_word(part.strip())
                and (words := _words(ARABIC_SEASON.sub("", SEASON.sub("", part))))]

    @cached_property
    def countries(self) -> set[str]:
        """The countries that the title names in brackets or at its end."""
        ending = COUNTRY.search(self.show.plain_name)
        labels = [label.replace(".", "").strip().casefold() for label in LABEL.findall(self.show.title)]
        return {_CODES.get(label) or _BY_NAME[label] for label in (*labels, ending[0].strip().casefold() if ending else "")
                if label in _CODES or label in _BY_NAME}

    def agrees_with(self, show: Listed) -> tuple[int, bool]:
        """How the name agrees with that of a show, if it does, and whether it lacks a season then."""
        names = show.names
        spelled = {"".join(order(name)) for name in names for order in (tuple, sorted)}
        for words, is_cut in self.names.items():
            if "".join(words) in spelled or "".join(sorted(words)) in spelled:
                return SAME, is_cut
        if self.has_both_names(show):
            return SAME, False
        long = {words for words in (*self.names, *self.parts) if len("".join(words)) >= SHORT_NAME}
        if not long.isdisjoint(show.parts | names):
            return PART, False
        for words, is_cut in self.names.items():
            for name in names:
                one, two = "".join(words), "".join(name)
                least = min(len(one), len(two))
                if least >= SHORT_NAME and SequenceMatcher(None, one, two).ratio() >= (
                        ALIKE_LONG if least >= LONG_NAME else ALIKE_SHORT):
                    return MISSPELT, is_cut
        return 0, True

    def can_hide(self, other: Wanted) -> bool:
        """Whether another title of the same show can be another part of it: it has another name in the same language."""
        if not {*self.names, *self.parts}.isdisjoint({*other.names, *other.parts}):
            return False
        if self.spoken and other.spoken:
            return not self.spoken.isdisjoint(other.spoken)
        return _script_language(self.show.name) == _script_language(other.show.name)

    def has_both_names(self, show: Listed) -> bool:
        """Whether it gives the show's name in two languages: "Sahtekarlar - Lovers & Liars"."""
        return len(set(self.parts)) > 1 and all(part in show.names for part in self.parts)


class _Finder:
    """Finds the show of a title among all that began on its first day."""

    def __init__(self, client: Any, folders: Mapping[str, Folder]):
        self._client, self._folders = client, folders
        self._begun = lru_cache(maxsize=None)(self._ask_begun)
        self.show = lru_cache(maxsize=None)(self._ask)

    def _ask_begun(self, day: str, language: str) -> list[Listed]:
        shows = self._client.shows_begun(day, language)
        if shows is None:
            raise _NoAnswer
        return [Listed(*show[:6], tuple(show[6]), show[7]) for show in shows if not DOUBLE.search(show[1])]

    def _ask(self, tmdb_id: str) -> _Show | None:
        answer = self._client.show(tmdb_id)
        if answer is None:
            raise _NoAnswer
        return _Show(tmdb_id, answer["details"], answer["seasons"]) if answer else None  # TMDB may have deleted it.

    def find(self, title: Wanted) -> tuple[_Show, bool] | None:
        """The show, and whether the title is only a season or a part of it, or may be."""
        found: dict[str, _Entry] = {}
        for language in title.languages:
            for show in self._begun(title.day, language):
                name, is_cut = title.agrees_with(show)
                entry = _Entry(name, _is_same_text(title.text, show.text), is_cut, show)
                before = found.get(show.tmdb_id, entry)
                best = max(before, entry, key=lambda entry: (entry.name, not entry.is_cut))
                found[show.tmdb_id] = best._replace(has_text=before.has_text or entry.has_text)
        weight = max((entry.weight for entry in found.values()), default=0)
        best = [entry for entry in found.values() if entry.weight == weight]
        if not weight or len(best) > 1 and best[0].name != SAME:
            return None
        # With one name and one first day they are one show that TMDB has twice.
        entry = min(best, key=lambda entry: (-entry.show.votes, int(entry.show.tmdb_id)))
        show = self.show(entry.show.tmdb_id)
        if show is None or self._is_refuted(title, entry.show, show, entry.name, entry.has_text):
            return None
        return show, not entry.name or _is_part(title, entry.show, show, entry.is_cut)

    def _is_refuted(self, title: Wanted, listed: Listed, show: _Show, name: int, has_text: bool) -> bool:
        """Whether anything speaks against a show."""
        details, held = show.details, title.show.episodes
        last = _year(details.get("lastAirDate") or title.day)
        is_out_of_time = title.show.year and not _year(title.day) - 1 <= int(title.show.year) <= last + 1
        is_from_elsewhere = title.countries and listed.countries and title.countries.isdisjoint(listed.countries)
        if not (has_text and name == SAME) and (is_out_of_time or is_from_elsewhere) or self._is_made_anew(title, listed, show):
            return True
        # A dubbed show can be cut into other pieces.
        if held.total and not (title.spoken and show.language not in title.spoken) and not _is_counted_otherwise(held, show):
            return True
        folder = self._folders[title.show.folder]
        if name != SAME and (held.seasons.keys() - show.seasons.keys() or folder.speaks_for_networks and _networks(
                details) and folder.share(details) < NETWORK_SHARE):
            return True
        # "Hunter 2023" with eight episodes, sent with the day and the text of the "Hunter" that ended in 1991
        if (is_out_of_time or not has_text and name != SAME) and (
                held.total < sum(show.seasons.get(season, 0) for season in held.seasons) / 2):
            return True
        return not title.has_both_names(listed) and not (
            held.total >= FEW_EPISODES and _alike(held, show) >= ALIKE) and self._has_namesake(title, show, name)

    def _is_made_anew(self, title: Wanted, listed: Listed, show: _Show) -> bool:
        """Whether the title is the same kind of show made in another language: "Indian Idol Telugu"."""
        genres = show.details.get("genres") or ()
        named = {language for word in re.findall(r"[^\W\d_]{3,}", title.show.title)
                 if (language := language_word(word)) and not any(_letters(word) in own for own in listed.names)}
        return bool(named) and listed.language not in named and not (genres and MADE_FOR_EACH_LANGUAGE.isdisjoint(genres))

    def _has_namesake(self, title: Wanted, show: _Show, name: int) -> bool:
        """Whether another show has the very name of the title: any, or a better known one if this one has it too."""
        called, year = self._client.shows_called(title.show.plain_name, None), title.show.year
        if called is None:
            raise _NoAnswer
        words = _words(title.show.plain_name)
        return any(tmdb_id != show.tmdb_id and words in map(_words, names)
                   and first_day and (not year or abs(_year(first_day) - int(year)) <= 1)
                   and (name != SAME or votes >= KNOWN_VOTES and votes > show.votes)
                   for tmdb_id, *names, first_day, votes in called)


def _is_part(title: Wanted, listed: Listed, show: _Show, is_cut: bool) -> bool:
    """Whether a title is one season of its show, or a later year of it."""
    held, first = title.show.episodes.seasons, _year(listed.released)
    if len(show.seasons) > 1 and held.keys() >= show.seasons.keys():
        return False
    return bool(is_cut or held and 1 not in held and 1 in show.seasons
                or title.show.year and first and abs(int(title.show.year) - first) > 1
                or _numbers(YEAR_LABEL.sub(" ", KIND.sub(" ", title.show.title)))
                - _numbers(" ".join((listed.title, listed.original, *listed.others))) - {first})


def settle(titles: Iterable[Wanted], client: Any) -> dict[str, dict[str, Any]]:
    """The details to use, by content ID, for the shows of all lists that have none.

    ``client`` asks TMDB for the shows of a day as far as its allowance goes, and keeps the answers.
    """
    titles = list(titles)
    shown, held = defaultdict(list), defaultdict(list)
    for title in titles:
        shown[title.show.folder].append(title.show.details)
        if identified(title.show.details):
            held[_server(title), title.show.details["tmdbId"]].append(title)
    # What a server says about a show whose identity was refused belongs to the refused one.
    unknown = [title for title in titles if title.day and not (
        identified(title.show.details) or title.show.details.get("rejectedIdentity"))]
    days = Counter(title.day for title in unknown)
    finder = _Finder(client, {folder: Folder(details) for folder, details in shown.items()})
    found, waiting = [], 0
    for title in sorted(unknown, key=lambda title: -days[title.day]):
        try:
            show = finder.find(title)
        except _NoAnswer:
            waiting += 1
            continue
        if show is None:
            continue
        found.append((title, *show))
        if not show[1]:
            held[_server(title), show[0].tmdb_id].append(title)
    settled, parts = {}, 0
    for title, (tmdb_id, details, _seasons), is_part in found:
        # An app joins all titles with the ID of a show to one card and opens only one of them in each language.
        is_part = is_part or any(title.can_hide(other) for other in held[_server(title), tmdb_id])
        settled[title.show.content_id] = dict(title.show.details, ofShow={key: details.get(key) for key in OF_SHOW}) if (
            is_part) else dict(details, keepsText=True)
        parts += is_part
    print(f"series: {len(settled):,} of {len(unknown):,} shows without details were found among those that began on the "
          f"same day, {parts:,} of them as a part of one; {waiting:,} wait for TMDB.")
    return settled


def _server(title: Wanted) -> str:
    return title.show.content_id.split(":", 1)[0]
