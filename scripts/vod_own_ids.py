"""Titles whose server names the work itself, by the ID that it has at TMDB.

A lookup believes such an ID when TMDB's answer has the name in the list, in English or in the language of the
work. Many names are others: translated ("PL - DOM NA WZGÓRZACH (1993)" is "A House in the Hills"), cut, misspelt,
or with more than the name in them. On 26 December 2026 some 4,300 films and 1,400 shows of two servers had an ID
and no details, and about 1,000 of them stood there as empty cards.

TMDB has a work's names in all languages, and is asked for them here. The ID comes from the server's own lookup by
name, though, and that goes wrong in ways which can be told:

* it takes a namesake, above all an English film for one in a folder of Indian films ("Gold (2022)");
* it takes a short film that hardly anybody knows for a feature film;
* it takes the first film for the second, or another part of the same series;
* it takes a longer name in which the title is only the first word;
* it gives one ID to many titles that it found nothing for.

So the ID is right when the name and the year agree and nothing speaks against it. A name that TMDB does not have
has to be a translation, which is as much as the year and the folder can tell.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any, NamedTuple

try:
    from .category_language import _script_language, title_code
    from .cyrillic_names import in_cyrillic, sounds
    from .folder_networks import NETWORK_SHARE, Folder, _networks
    from .vod_copies import HOME_SHARE, HOME_TITLES, KNOWN_VOTES, LONG_NAME, ONE_LANGUAGE, identified
    from .vod_file_lengths import SHORT_MINUTES, File, _fits, _NoAnswer, _year
    from .vod_first_days import (
        ALIKE_LONG, ALIKE_SHORT, MISSPELT, OWN_LETTERS, PART, SAME, SHORT_NAME, Listed, Wanted, _is_part, _server, _words)
    from .vod_indian_shows import OF_SHOW
    from .vod_show_episodes import ALIKE, _alike, _is_counted_otherwise, _Show
except ImportError:
    from category_language import _script_language, title_code
    from cyrillic_names import in_cyrillic, sounds
    from folder_networks import NETWORK_SHARE, Folder, _networks
    from vod_copies import HOME_SHARE, HOME_TITLES, KNOWN_VOTES, LONG_NAME, ONE_LANGUAGE, identified
    from vod_file_lengths import SHORT_MINUTES, File, _fits, _NoAnswer, _year
    from vod_first_days import (
        ALIKE_LONG, ALIKE_SHORT, MISSPELT, OWN_LETTERS, PART, SAME, SHORT_NAME, Listed, Wanted, _is_part, _server, _words)
    from vod_indian_shows import OF_SHOW
    from vod_show_episodes import ALIKE, _alike, _is_counted_otherwise, _Show

# A work is one of many in its folder when so large a share of the identified titles is in its language, and the
# share says something when there are so many of them. The titles with one code are a folder of their own.
MANY_SHARE, LEAST_KNOWN, LEAST_OF_CODE = 0.3, 10, 20
# So many voters, and so many times as many as a namesake has, make a work the one that is meant.
KNOWN, KNOWN_RATIO = 10, 10
# A film can reach a country or a server so many years later, or stand there with a wrong year.
YEARS_OFF = 5
# A dubbed show can come in so many times as many pieces as it has episodes.
PIECES = 5
# Of a known show no server has this many times as many as TMDB lists.
MORE_EPISODES = 2
# "Movie (1970)": the first day of a computer's calendar stands for no day at all.
NO_YEAR = 1970
# Two names in one language with a smaller share of their letters in common, in order, are those of two works.
ALIKE_NAMES = 0.7
# Letters of a name that says enough when it is only written down by its sound.
LONG_SOUND = 8
ROMAN = dict(zip("II III IV VI VII VIII IX".split(), (2, 3, 4, 6, 7, 8, 9)))
NUMBERS = re.compile(rf"(?<!\d)\d{{1,2}}(?!\w)|(?<!\w)(?:{'|'.join(ROMAN)})(?!\w)")
YEAR_LABEL = re.compile(r"[(\[]\s*(?:\d{1,2}\.\d{1,2}\.)?((?:19|20)\d\d)\b")


class _Work(NamedTuple):
    """A film or a show as TMDB has it."""
    listed: Listed
    show: _Show

    @property
    def minutes(self) -> int:
        return self.show.details.get("runtimeMinutes") or 0

    def years_from(self, year: int) -> int | None:
        """How far off a year is from the one in which it came out, or from those in which it ran."""
        first = _year(self.listed.released)
        last = _year(self.show.details.get("lastAirDate")) or first
        return max(first - year, year - last, 0) if first else None


class _Judge:
    """Tells for titles of one kind whether the work is theirs that their server names."""

    def __init__(self, kind: str, titles: Iterable[Wanted], client: Any, files: Mapping[str, File]):
        self._kind, self._client, self._files = kind, client, files
        self.work = lru_cache(maxsize=None)(self._ask)
        shown: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        self._languages: dict[Any, Counter[str | None]] = defaultdict(Counter)  # of a folder, and of a code in it
        self._given: dict[tuple[str, str], list[Wanted]] = defaultdict(list)
        for title in titles:
            details, folder = title.show.details, title.show.folder
            shown[folder].append(details)
            if identified(details):
                for group in (folder, (folder, title_code(title.show.title))):
                    self._languages[group][details.get("originalLanguage")] += 1
            if given := self.given_id(title):
                self._given[_server(title), given].append(title)
        self._folders = {folder: Folder(details) for folder, details in shown.items()}

    def given_id(self, title: Wanted) -> str | None:
        """The ID that the server sends with a title, or with its file."""
        file = self._files.get(title.show.content_id)
        return file and file.tmdb_id or title.show.tmdb_id

    def _ask(self, tmdb_id: str) -> _Work | None:
        answer = self._client.work(self._kind, tmdb_id)
        if answer is None:
            raise _NoAnswer
        if not answer:
            return None  # TMDB has no such work, or not any more.
        details = answer["details"]
        listed = Listed(
            tmdb_id, "", details.get("originalTitle") or "", details.get("releaseDate") or "",
            details.get("voteCount") or 0, details.get("originalLanguage") or "", tuple(answer["countries"]), "",
            tuple(answer["names"]))
        return _Work(listed, _Show(tmdb_id, details, answer["seasons"]))

    def learn(self, title: Wanted, work: _Work) -> None:
        """Count a work that was found as one of its folder."""
        for group in (title.show.folder, (title.show.folder, title_code(title.show.title))):
            self._languages[group][work.listed.language] += 1

    def named(self, title: Wanted) -> tuple[_Work, bool] | None:
        """The work that the server names, if TMDB has it by the name of the title, and whether that lacks a season."""
        work = self.work(self.given_id(title))
        if work is None or self._is_refuted(title, work):
            return None
        name, is_cut = title.agrees_with(work.listed)
        if not name and _sounds_like(title, work.listed):
            name, is_cut = MISSPELT, False
        if not name:
            return None
        year, language = self._year_of(title), work.listed.language
        off = work.years_from(year) if year else None
        is_long = _is_long(title)
        is_usual = (self._share(title, language) or 0) >= MANY_SHARE
        if name == PART and _is_sequel(title, work.listed) or (
                self._kind == "movie" and _has_other_number(title, work.listed, off)):
            return None
        if off is not None and off <= 1:
            if (is_long or is_usual) and not ((off or name != SAME) and self._has_twin(title, work, year)):
                return work, is_cut
        elif (off or 0) > YEARS_OFF or name != SAME and not (off is None and is_usual and self._kind == "series") or (
                is_cut and self._kind == "movie"):
            return None
        # Where a folder holds little but Hindi films, a foreign one with a short name is a wrong lookup, like its year.
        if not is_long and not _script_language(title.show.name) and (
                _speaks_only(self._spoken_in(title)) not in (None, language)):
            return None
        return None if self._has_namesake(title, work, name, year, off) else (work, is_cut)

    def translated(self, title: Wanted) -> tuple[_Work, bool] | None:
        """The work that the server names, if TMDB has it by other names and the title can be a translation."""
        work = self.work(self.given_id(title))
        if work is None or self._is_refuted(title, work) or title.agrees_with(work.listed)[0]:
            return None
        year, language = self._year_of(title), work.listed.language
        off = work.years_from(year) if year else None
        written = _written_in(title)
        if written in (None, "en", language) or (off or 0) > 1 or self._kind == "movie" and (
                off is None or 0 < work.minutes < SHORT_MINUTES):
            return None
        if off is None:  # Only the folder and the episodes can tell.
            held = title.show.episodes
            if (self._share(title, language) or 0) < MANY_SHARE and not (held.total and _alike(held, work.show) >= ALIKE):
                return None
        ours, theirs = (self._share(title, spoken) or 0 for spoken in (written, language))
        if ours >= MANY_SHARE and theirs < HOME_SHARE:
            return None  # A folder of Tunisian films: what is in another language there is a wrong lookup.
        if _begins_words(title, work.listed) or not {*title.names, *title.parts}.isdisjoint(work.listed.names):
            return None
        if off != 0 and not (theirs >= MANY_SHARE and language != "en") and self._is_given_to_others(title, written):
            return None
        if year and self._has_twin(title, work, year, 1 if off or _is_long(title) else 0):
            return None
        return work, False

    def _year_of(self, title: Wanted) -> int | None:
        """The year in a title. That of a show without one comes from the same lookup as its ID."""
        label = YEAR_LABEL.search(title.show.title)
        year = label[1] if label else title.show.year if self._kind == "movie" else None
        return int(year) if year and int(year) != NO_YEAR else None

    def _is_refuted(self, title: Wanted, work: _Work) -> bool:
        """Whether anything but the name speaks against a work."""
        countries = work.listed.countries
        if title.countries and countries and title.countries.isdisjoint(countries):
            return True
        if self._kind == "movie":
            file = self._files.get(title.show.content_id)
            return (0 < work.minutes < SHORT_MINUTES and work.listed.votes < KNOWN_VOTES
                    or bool(file and file.minutes and work.minutes) and not _fits(file.minutes, work.minutes))
        folder, held = self._folders[title.show.folder], title.show.episodes
        is_alike = bool(held.total) and _alike(held, work.show) >= ALIKE
        if (folder.speaks_for_networks and _networks(work.show.details) and folder.share(work.show.details) < NETWORK_SHARE
                and not is_alike and not self._year_of(title)):
            return True
        episodes = sum(work.show.seasons.values())
        if not work.listed.released and not episodes and (self._share(title, work.listed.language) or 0) < MANY_SHARE:
            return True  # TMDB knows nothing of it but the name.
        # A dubbed show can be cut into other pieces, and TMDB lacks many episodes of a show that hardly anybody knows.
        if title.spoken and work.listed.language not in title.spoken:
            return held.total > PIECES * episodes
        return bool(held.total) and (not _is_counted_otherwise(held, work.show)
                                     or held.total >= MORE_EPISODES * episodes and work.listed.votes >= KNOWN)

    def _spoken_in(self, title: Wanted) -> Counter[str]:
        """The languages of what is identified in the folder of a title, or among those with its code there."""
        of_code = self._languages[title.show.folder, title_code(title.show.title)]
        return of_code if of_code.total() >= LEAST_OF_CODE else self._languages[title.show.folder]

    def _share(self, title: Wanted, language: str) -> float | None:
        """How large a part of the folder is in a language, or None when too little of it is known."""
        languages = self._spoken_in(title)
        if languages.total() < LEAST_KNOWN:
            return None
        return languages[language] / languages.total() if languages[language] >= HOME_TITLES else 0

    def _is_given_to_others(self, title: Wanted, written: str) -> bool:
        """Whether the server sends the same ID with a title of quite another name in the same language."""
        mine = ["".join(words) for words in (*title.names, *title.parts)]
        for other in self._given[_server(title), self.given_id(title)]:
            if (_script_language(other.show.name) or other._language) == written and not any(
                    name in called or called in name or SequenceMatcher(None, name, called).ratio() >= ALIKE_NAMES
                    for name in mine for called in map("".join, (*other.names, *other.parts))):
                return True
        return False

    def _namesakes(self, title: Wanted, work: _Work, year: int | None) -> Iterator[tuple[str, int | None, int]]:
        """The other works with the very name of a title: the ID, how many years off the title's own, and the votes."""
        ask = self._client.films_called if self._kind == "movie" else self._client.shows_called
        words = _words(title.show.plain_name)
        for language in title.languages:
            called = ask(title.show.plain_name, year and str(year), language)
            if called is None:
                raise _NoAnswer
            for tmdb_id, *names, released, votes in called:
                if tmdb_id != work.listed.tmdb_id and words in map(_words, names):
                    yield tmdb_id, abs(_year(released) - year) if year and released else None, votes

    def _has_twin(self, title: Wanted, work: _Work, year: int, reach: int = 0) -> bool:
        """Whether another work has the very name of the title and its year, or one that is so near to it."""
        return any(theirs is not None and theirs <= reach for _, theirs, _ in self._namesakes(title, work, year))

    def _has_namesake(self, title: Wanted, work: _Work, name: int, year: int | None, off: int | None) -> bool:
        """Whether another work has the very name of the title and can be meant as well."""
        for tmdb_id, theirs, votes in self._namesakes(title, work, year):
            is_of_year = theirs is not None and theirs <= 1
            if off is None or theirs is None or theirs <= max(off, 1):
                if is_of_year and (off or 0) > 1 or name != SAME or not self._outweighs(title, work, tmdb_id, votes):
                    return True
            elif off <= 1 and self._is_more_at_home(title, tmdb_id, work):
                return True  # "Genius (2016)" in a folder of Hindi films: the year is that of the wrong lookup, too.
        return False

    def _is_more_at_home(self, title: Wanted, tmdb_id: str, work: _Work) -> bool:
        """Whether a namesake is in a language of the folder, and the work is not in one that is as usual there.

        English tells nothing, as every folder has English works.
        """
        namesake = self.work(tmdb_id)
        if namesake is None or namesake.listed.language == "en":
            return False
        theirs, ours = (self._share(title, listed.language) or 0 for listed in (namesake.listed, work.listed))
        return theirs >= HOME_SHARE and theirs > ours

    def _outweighs(self, title: Wanted, work: _Work, tmdb_id: str, votes: int) -> bool:
        """Whether a work is far better known than a namesake whose language is no more usual in the folder."""
        if work.listed.votes < max(KNOWN, KNOWN_RATIO * votes):
            return False
        namesake = self.work(tmdb_id)
        ours, theirs, english = (self._share(title, language) for language in (
            work.listed.language, namesake.listed.language if namesake else "", "en"))
        if ours is None:
            return True
        if max(ours, english) < HOME_SHARE:
            return False  # "Justice - 2024" in a folder of Kannada films is not the well-known Polish one.
        return theirs < HOME_SHARE or ours >= max(theirs, MANY_SHARE)


def _written_in(title: Wanted) -> str | None:
    """The language of a name by its letters, or by its folder. In Latin letters a Hindi folder has English names."""
    return _script_language(title.show.name) or (title._language if title._language not in OWN_LETTERS else None)


def _is_long(title: Wanted) -> bool:
    """Whether a name is so long that two works hardly share it."""
    return len("".join(_words(title.show.plain_name))) >= LONG_NAME


def _sounds_like(title: Wanted, work: Listed) -> bool:
    """Whether a title is a Cyrillic name in Latin letters: "Zavedi me vkashti" is "Заведи ме вкъщи"."""
    called = [sound for words in work.names if in_cyrillic("".join(words)) for sound in sounds(words)]
    if not called:
        return False
    return any(SequenceMatcher(None, mine, sound).ratio() >= (
        ALIKE_LONG if min(len(mine), len(sound)) >= LONG_SOUND else ALIKE_SHORT)
        for mine in sounds(_words(title.show.plain_name)) if len(mine) >= SHORT_NAME for sound in called)


def _has_other_number(title: Wanted, work: Listed, off: int | None) -> bool:
    """Whether a film has another number than the title ("With/In Volume 1" and "2"), or none and came out in another year."""
    counted = Counter(number for name in {work.original, *work.others} for number in _part_numbers(name))
    # TMDB has an odd name here and there: "Attack on Titan II" is one of six for the first film.
    theirs = {number for number, names in counted.items() if names > 1} or set(counted)
    if _words(title.show.plain_name) in work.names:  # "75 ans après, le jour le plus long"
        theirs |= _part_numbers(title.show.plain_name)
    mine = _part_numbers(title.show.title)
    return bool(mine - theirs) and (bool(theirs) and mine.isdisjoint(theirs) or bool(off))


def _is_sequel(title: Wanted, work: Listed) -> bool:
    """Whether a title and a work share only a part of their names, and the rest is no translation: two of a series."""
    whole = work.names
    if not whole.isdisjoint(title.parts) or not work.parts.isdisjoint(title.names):
        return False
    if _written_in(title) not in (None, "en", work.language):
        return False
    return not any(SequenceMatcher(None, mine, name).ratio() >= ALIKE_LONG
                   for mine in map("".join, title.names) for name in map("".join, whole))


def _speaks_only(languages: Counter[str]) -> str | None:
    """The language of a folder that holds little else. English is none, as every folder has English works."""
    language, count = languages.most_common(1)[0] if languages else (None, 0)
    return language if language != "en" and count >= max(HOME_TITLES, ONE_LANGUAGE * languages.total()) else None


def _part_numbers(name: str) -> set[int]:
    """The numbers in a name that can count parts, so no years and no picture sizes."""
    return {ROMAN.get(number) or int(number) for number in NUMBERS.findall(name)}


def _begins_words(title: Wanted, work: Listed) -> bool:
    """Whether each word of a title begins one of a longer name: a search finds "Black Adam" under "Black"."""
    return any(len(name) >= len(words) and all(any(word.startswith(mine) for word in name) for mine in words)
               for words in title.names for name in work.names)


def settle(kind: str, titles: Iterable[Wanted], client: Any,
           files: Mapping[str, File] | None = None) -> dict[str, dict[str, Any]]:
    """The details to use, by content ID, for titles of one kind from all lists that have none.

    ``client`` asks TMDB for the works as far as its allowance goes, and keeps the answers. ``files`` says how long the
    files of films run and which IDs came with them.
    """
    titles = list(titles)
    judge = _Judge(kind, titles, client, files or {})
    held, waiting = defaultdict(list), []
    for title in titles:
        if identified(title.show.details):
            held[_server(title), title.show.details["tmdbId"]].append(title)
        elif judge.given_id(title):
            waiting.append(title)
    # An empty card comes first: the lookup refused its ID, and with it the server's own picture and text.
    waiting.sort(key=lambda title: not title.show.details.get("rejectedIdentity"))
    unknown, found, unanswered = len(waiting), [], 0
    # What the names tell says which languages a folder holds, and so whether a translation can be right.
    for look in (judge.named, judge.translated):
        open_titles, waiting = waiting, []
        for title in open_titles:
            try:
                answer = look(title)
            except _NoAnswer:
                unanswered += 1
                continue
            if answer is None:
                waiting.append(title)
                continue
            work, is_cut = answer
            found.append((title, work, is_cut))
            held[_server(title), work.listed.tmdb_id].append(title)
            judge.learn(title, work)
    is_named = {title.show.content_id: title.agrees_with(work.listed)[0] == SAME for title, work, _ in found}
    settled, parts = {}, 0
    for title, work, is_cut in found:
        # An app joins all titles with the ID of a work to one card, where the parts of it could not be told apart.
        others = held[_server(title), work.listed.tmdb_id]
        if is_named[title.show.content_id]:  # Of two names the show's own stays whole.
            others = [other for other in others if is_named.get(other.show.content_id, True)]
        is_part = any(_is_other_part(title, other, work.listed) for other in others) if kind == "movie" else (
            _is_part(title, work.listed, work.show, is_cut) or any(title.can_hide(other) for other in others))
        details = work.show.details
        if is_part:
            described = {key: details.get(key) for key in OF_SHOW}
            settled[title.show.content_id] = dict(title.show.details, rejectedIdentity=False, ofShow=described)
        else:
            settled[title.show.content_id] = dict(details, rejectedIdentity=False, keepsText=True)
        parts += is_part
    print(f"{kind}: {len(settled):,} of {unknown:,} titles without details have the work that their server names, "
          f"{parts:,} of them as a part of it; {unanswered:,} wait for TMDB.")
    return settled


def _is_other_part(title: Wanted, other: Wanted, work: Listed) -> bool:
    """Whether a title is another part of a film than a second one: "Baby Police [Part 1] (2003)" beside "[Part 2]"."""
    if work.votes < KNOWN_VOTES and any("vs" in name for name in work.names):
        # A fight night comes in pieces: "Early Prelims", "Main Card", "Countdown", or each fight alone.
        mine, theirs = _said_beside(title, work), _said_beside(other, work)
        return bool(mine) and mine != theirs
    one, two = _part_numbers(title.show.title), _part_numbers(other.show.title)
    return bool(one - two and two - one) and title_code(title.show.title) == title_code(other.show.title)


def _said_beside(title: Wanted, work: Listed) -> set[str]:
    """The words of a title that are in no name of its work."""
    return set(_words(YEAR_LABEL.sub(" ", title.show.name))).difference(*work.names)
