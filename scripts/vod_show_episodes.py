"""Which show a title is, by the episodes that the server holds of it.

A provider looks up its shows by name alone, and the first day that it sends with them
comes from the same lookup. So a wrong show confirms itself: on 25 December 2026 "Suits"
on server 1 had the details of the Japanese remake with 26 episodes, but the server held
all nine seasons of the American show. "Homeland", "Shameless" and "The Office" were
other shows too.

The files know better. How many episodes there are of each season tells which show of a
name they are, and how long they run can speak against it. This is asked for shows that
hold more episodes than theirs has or began on another day, for shows without details,
and for shows in the folder of a network that is not theirs, a part at a time.

The title can come from the wrong lookup too: "The Boys" stood in the list as "The Hunt".
Its files kept the name that the provider gave them, "The Boys - S01E01". So where the files
name another show than the title, they are looked up under that name, which becomes the title.
"""
from __future__ import annotations

import html
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from difflib import SequenceMatcher
from functools import lru_cache
from statistics import median
from typing import Any, NamedTuple

try:
    from .category_language import title_code
    from .folder_networks import FOLDER_SHARE, LABEL, NETWORK_SHARE, Folder
    from .vod_copies import HOME_SHARE, HOME_TITLES, identified
    from .vod_file_lengths import LONG_NAME, _letters, _NoAnswer, _year
    from .vod_series_language import language_word
    from .vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, _empty, _title_and_year
except ImportError:
    from category_language import title_code
    from folder_networks import FOLDER_SHARE, LABEL, NETWORK_SHARE, Folder
    from vod_copies import HOME_SHARE, HOME_TITLES, identified
    from vod_file_lengths import LONG_NAME, _letters, _NoAnswer, _year
    from vod_series_language import language_word
    from vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, _empty, _title_and_year

# Seasons that are counted in years, "2019" for one, are numbered in another way on TMDB.
LEAST_YEAR = 1900
# The first day of a show differs by a day or two between countries.
NEAR_DAYS = 3
# A show whose first day is this far off is another one, or its details are.
OTHER_DAYS, OTHER_YEARS = 60, 2
# Shares of the episodes that a server and TMDB have in common, season by season. They
# count some shows differently: a long episode as two, a special as an episode.
ALIKE, MOSTLY, CLOSE = 0.9, 0.6, 0.05
# So many episodes in one season are hardly the same for two shows of one name by chance.
ENOUGH_EPISODES, MANY_EPISODES = 12, 60
# TMDB has some shows with hardly any of their episodes.
FEW_EPISODES = 5
# A file is as long as its episode when it runs within two minutes or 5% of it. No server
# cuts all episodes of a season by 30%, unless it cuts them into other pieces.
LOOSE_MINUTES, LOOSE_SHARE, CUT = 2, 0.05, 0.7
# Fewer different lengths than this are the time that a channel gives a show, advertising included.
REAL_LENGTHS = 3
# TMDB sends a season with everybody who is in it, so a longer one is not asked for.
LONGEST_SEASON = 400
# "The Boys - S01E01 - The Name of the Game": what stands before the number is the show.
FILE = re.compile(r"(.*?)\s*[-–:.]?\s*\(?S\s?\d{1,4}\s?[. ]?E\s?\d{1,4}\b", re.I)
AND = re.compile(r"\s+(?:&|and)\s+", re.I)
COUNTRY = re.compile(r"\s+(?:UK|USA?|AUS?|NZ|CA|Australia|Canada|India)$")
# Two names are no spellings of one with fewer letters in common, in order, or with a word that the other
# has nothing like, unless they begin alike.
SPELLED_ALIKE, WORD_ALIKE, SAME_START = 0.65, 0.7, 10
# A name with fewer letters is anybody's, and with no more than these it is none.
SHORT_NAME, NO_NAME = 4, 2


class Episodes(NamedTuple):
    """The episodes that a server holds of a show."""
    seasons: Mapping[int, int]  # how many there are of each season
    first_day: str | None  # when the first of all was shown, as the provider says
    minutes: Mapping[tuple[int, int], float] = {}  # how long the files run, by season and number
    name: str | None = None  # what the files call the show
    came: str | None = None  # when the server got the first of them

    @property
    def total(self) -> int:
        return sum(self.seasons.values())

    @property
    def whole_day(self) -> str | None:
        """The first day, unless it only stands for a year."""
        return None if self.first_day and self.first_day.endswith("-01-01") else self.first_day


class Title(NamedTuple):
    content_id: str
    folder: str  # of one server
    title: str
    name: str  # as it is looked up
    year: str | None
    details: Mapping[str, Any]
    tmdb_id: str | None  # the provider's own
    episodes: Episodes

    @property
    def plain_name(self) -> str:
        """The name without a language or a country in brackets."""
        return " ".join(LABEL.sub(" ", self.name).split()) or self.name

    @property
    def languages(self) -> set[str]:
        """The languages that stand in brackets, written out: "(UK)" is no Ukrainian."""
        return {language_word(label) for label in LABEL.findall(self.title) if len(label) > 2} - {None}

    @property
    def has_no_name(self) -> bool:
        """Whether a title holds nothing but a code and labels, like "PK - C"."""
        return len(_letters(LABEL.sub(" ", self.name))) <= NO_NAME

    @property
    def by_its_files(self) -> Title | None:
        """The same show under the name on its files, when that is another one."""
        called = self.episodes.name
        if not called or called.casefold() == self.title.casefold():
            return None
        named = self._replace(title=called, name=_title_and_year({"title": called}, cleanup=True, kind="series")[0])
        return named if _spelled(named.plain_name) not in ("", _spelled(self.plain_name)) else None


def _spelled(name: str) -> str:
    """The letters of a name: "Harry & Meghan" is "Harry and Meghan"."""
    return _letters(name.replace("&", " and "))


def _called_on_files(names: Mapping[tuple[int, int], str]) -> str | None:
    """What the files call their show: the first and most of them, or nearly all."""
    spellings = defaultdict(Counter)
    for name in names.values():
        spellings[_letters(name)][name] += 1
    spellings.pop("", None)
    if not spellings:
        return None
    letters, spelled = max(spellings.items(), key=lambda entry: entry[1].total())
    share = spelled.total() / len(names)
    is_first = _letters(names[min(names)]) == letters
    return spelled.most_common(1)[0][0] if share > 0.5 and is_first or share >= ALIKE else None


def read(rows: Iterable[Mapping[str, Any]]) -> Episodes:
    """What a server's list of episodes says about its show."""
    days: dict[tuple[int, int], str | None] = {}
    minutes, names, came = {}, {}, None
    for row in rows:
        episode = row["seasonNumber"], row["episodeNumber"]
        days[episode] = days.get(episode) or row.get("airDate")
        if row.get("addedAt"):
            came = min(came or row["addedAt"], row["addedAt"])
        file = FILE.match(html.unescape(row.get("title") or ""))
        names.setdefault(episode, file[1].strip() if file else "")
        if (row.get("durationSeconds") or 0) >= 60:
            minutes.setdefault(episode, row["durationSeconds"] / 60)
    seasons = Counter(season for season, _number in days if 1 <= season < LEAST_YEAR)
    return Episodes(dict(sorted(seasons.items())), days.get((1, 1)), minutes, _called_on_files(names), came and came[:10])


class _Show(NamedTuple):
    tmdb_id: str
    details: Mapping[str, Any]
    seasons: Mapping[int, int]

    @property
    def first_day(self) -> str | None:
        return self.details.get("releaseDate")

    @property
    def language(self) -> str | None:
        return self.details.get("originalLanguage")

    @property
    def votes(self) -> int:
        return self.details.get("voteCount") or 0

    @property
    def is_known(self) -> bool:
        return self.votes >= DOMINANT_MATCH_MIN_VOTES


def _days_apart(day: str | None, other: str | None) -> int | None:
    return abs((date.fromisoformat(day) - date.fromisoformat(other)).days) if day and other else None


def _is_same_day(day: str | None, other: str | None) -> bool:
    apart = _days_apart(day, other)
    return apart is not None and apart <= NEAR_DAYS


def _alike(held: Episodes, show: _Show) -> float:
    """How far the seasons on the server are those of a show: 1 when each has as many episodes."""
    pairs = [(count, show.seasons.get(season, 0)) for season, count in held.seasons.items()]
    return sum(map(min, pairs)) / sum(map(max, pairs))


def _has_no_room(held: Episodes, show: _Show) -> bool:
    """Whether a show has too few episodes to be the one on the server."""
    strange = sum(max(0, count - show.seasons.get(season, 0)) for season, count in held.seasons.items())
    return bool(show.seasons) and held.total > sum(show.seasons.values()) and strange > held.total / 3


def _is_in_parts(held: Episodes, show: _Show) -> bool:
    """Whether the server holds every episode in two, three or four parts."""
    return any(all(show.seasons.get(season, 0) * parts == count for season, count in held.seasons.items())
               for parts in (2, 3, 4))


def _is_counted_otherwise(held: Episodes, show: _Show) -> bool:
    """Whether a show that has other seasons can still be the one on the server."""
    total = sum(show.seasons.values())
    strange = sum(max(0, count - show.seasons.get(season, 0)) for season, count in held.seasons.items())
    return (total <= FEW_EPISODES or strange <= (1 - ALIKE) * held.total
            or abs(total - held.total) <= (1 - ALIKE) * max(total, held.total))


def _is_other_name(title: Title, named: Title) -> bool:
    """Whether the files name another show than the title, and not the same one in another spelling."""
    one, two = _spelled(title.plain_name), _spelled(named.plain_name)
    if title.has_no_name:
        return True
    if one in two or two in one or one[:SAME_START] == two[:SAME_START] or _is_latin(one) != _is_latin(two):
        return False
    words, others = sorted((_words(title.plain_name), _words(named.plain_name)), key=len)
    return _likeness(one, two) < SPELLED_ALIKE or any(
        all(_likeness(word, other) < WORD_ALIKE for other in others) for word in words)


def _words(name: str) -> list[str]:
    return [letters for word in name.split() if len(letters := _letters(word)) > NO_NAME and not letters.isdecimal()]


def _likeness(name: str, other: str) -> float:
    return SequenceMatcher(None, name, other).ratio()


def _is_latin(name: str) -> bool:
    return any("a" <= letter <= "z" for letter in name.casefold())


def _as_long(lengths: list[tuple[float, int | None]]) -> float:
    """The share of the files that run as long as their episodes."""
    return sum(bool(episode) and abs(file - episode) <= max(LOOSE_MINUTES, LOOSE_SHARE * episode)
               for file, episode in lengths) / len(lengths)


class _Found(NamedTuple):
    show: _Show | None  # None when the title names another show than the files, and nobody knows theirs
    title: str | None = None  # the one to show instead
    is_wrong: bool = False  # whether the title was another show's name


def _is_translation(title: Title) -> bool:
    """Whether a title can be a name in another language: "PL - Wiedźmin" is The Witcher.

    A code in front says so, unless it belongs to the name: "IT: Welcome to Derry".
    """
    return title_code(title.title) is not None and title_code(title.name) is None and not title.has_no_name


def _is_whole_name(named: Title, show: _Show, found: list[list[Any]]) -> bool:
    return any(_spelled(named.plain_name) in map(_spelled, called)
               for tmdb_id, *called, _first_day, _votes in found if tmdb_id == show.tmdb_id)


def _shown_name(named: Title, show: _Show, found: list[list[Any]]) -> str:
    """The name on the files as TMDB spells it, or TMDB's when they have only a part of it or another script."""
    names = [name for name in next(work[1:3] for work in found if work[0] == show.tmdb_id) if _is_latin(name)]
    return next((name for name in names if _spelled(name) == _spelled(named.plain_name)),
                names[0] if names else named.plain_name)


def _endings(name: str) -> set[str]:
    """What follows each comma and colon of a name."""
    return {_spelled(name[mark.end():]) for mark in re.finditer("[,:]", name)}


class _Finder:
    """Finds the show of a title among those with its name."""

    def __init__(self, client: Any, folders: Mapping[str, Folder]):
        self._client, self._folders = client, folders
        self.show = lru_cache(maxsize=None)(self._ask)
        self._minutes = lru_cache(maxsize=None)(self._ask_minutes)

    def _ask(self, tmdb_id: str) -> _Show | None:
        answer = self._client.show(tmdb_id)
        if answer is None:
            raise _NoAnswer
        return _Show(tmdb_id, answer["details"], answer["seasons"]) if answer else None  # TMDB may have deleted it.

    def _ask_minutes(self, tmdb_id: str, season: int) -> Mapping[int, int]:
        minutes = self._client.episode_minutes(tmdb_id, season)
        if minutes is None:
            raise _NoAnswer
        return minutes

    def _search(self, title: Title) -> list[list[Any]]:
        """What TMDB finds under the name of a title."""
        name, year = title.plain_name, (title.episodes.first_day or title.year or "")[:4] or None
        found = self._client.shows_called(name, year) if _letters(name) else []
        if AND.search(name) and found is not None and not any(_spelled(name) in map(_spelled, work[1:3]) for work in found):
            more = self._client.shows_called(AND.sub(lambda word: " and " if "&" in word[0] else " & ", name), year)
            found = None if more is None else [*found, *(work for work in more if work not in found)]
        if found is None:
            raise _NoAnswer
        return found

    def _called(self, title: Title, found: list[list[Any]], is_cut: bool = False) -> tuple[list[_Show], list[_Show]]:
        """The shows with the name of a title, and those with another one that began on its first day.

        One server cuts names at their last comma. Where that can be, a name may also be the end of a longer one.
        """
        names = {tmdb_id: set(map(_spelled, called)) for tmdb_id, *called, _first_day, _votes in found}
        if is_cut:
            for tmdb_id, *called, _first_day, _votes in found:
                names[tmdb_id].update(*map(_endings, called))
        # "Bigg Boss (Telugu)" is the "Bigg Boss Telugu", when there is one, and not the Tamil "Bigg Boss".
        same = next(filter(None, ([tmdb_id for tmdb_id, called in names.items() if _spelled(name) in called]
                                  for name in (title.title, title.plain_name))), [])
        others = [tmdb_id for tmdb_id, *_names, first_day, _votes in found
                  if tmdb_id not in same and _is_same_day(title.episodes.whole_day, first_day or None)]
        return ([show for tmdb_id in same if (show := self.show(tmdb_id))],
                [show for tmdb_id in others if (show := self.show(tmdb_id))])

    def _shown(self, title: Title) -> _Show | None:
        return self.show(title.details["tmdbId"]) if identified(title.details) else None

    def find(self, title: Title) -> _Found | None:
        """The show that the server holds, unless it is the one that the title has or nothing proves it."""
        show = self._proven(title, self._shown(title), *self._called(title, self._search(title)))
        return _Found(show) if show else None

    def by_files(self, title: Title) -> _Found | None:
        """The show that the files name, when they name another one than the title."""
        named = title.by_its_files
        if named is None:
            return None
        shown, found = self._shown(title), self._search(named)
        same, others = self._called(named, found, is_cut=True)
        is_other = _is_other_name(title, named)
        # TMDB can know the show of the title by both names. If not, it counts, and its year, while nothing speaks against it.
        is_known = shown is not None and any(shown.tmdb_id == work[0] for work in found)
        if not is_known and (is_other or shown and title.episodes.total > sum(shown.seasons.values())):
            shown, named = None, named._replace(year=None)
        show = self._proven(named, shown, same, others)
        if show is None and not is_known and len(same) == 1 and self._is_named(named, shown, same[0], found):
            show = same[0]
        if _is_translation(title) or _spelled(COUNTRY.sub("", title.plain_name)) == _spelled(named.plain_name):
            return _Found(show) if show else None  # "Big Brother UK" says more than its files, "Big Brother".
        if show is None:
            return _Found(None, named.title, True) if is_other and not is_known else None
        # The files keep their code and labels: "कालकूट (Kannada)" becomes "Kaalkoot (Kannada)".
        name = _shown_name(named, show, found)
        return _Found(show, named.title.replace(named.plain_name, name, 1), _is_other_name(title, named._replace(name=name)))

    def _is_named(self, named: Title, shown: _Show | None, show: _Show, found: list[list[Any]]) -> bool:
        """Whether the only show with the name on the files is theirs, because nothing speaks against it."""
        held, languages = named.episodes, self._folders[named.folder].languages
        return bool(
            _is_whole_name(named, show, found) and len(_letters(named.plain_name)) >= SHORT_NAME and show.first_day
            and (shown is None or languages[show.language] > languages[shown.language])
            and (shown or named.year is None or self._is_near(named, show))
            and (sum(show.seasons.values()) <= FEW_EPISODES or not _has_no_room(held, show))
            and not self._is_refuted(named, show, shown))

    def _proven(self, title: Title, shown: _Show | None, same: list[_Show], others: list[_Show]) -> _Show | None:
        """The show with the name of a title whose episodes are those on the server."""
        if shown:
            # TMDB has some shows twice. The one that began with the show of the title is the same.
            same = [show for show in same if show.tmdb_id != shown.tmdb_id
                    and not _is_same_day(show.first_day, shown.first_day)]
        while show := self._instead(title, shown, same) if shown else self._unknown(title, same, others):
            if not self._is_refuted(title, show, shown):
                return show
            same, others = ([other for other in shows if other is not show] for shows in (same, others))
        return None

    def _unknown(self, title: Title, same: list[_Show], others: list[_Show]) -> _Show | None:
        """The show of a title without details."""
        held = title.episodes
        fitting = [show for show in same if self._fits(title, show) or self._is_short_but_right(title, show)]
        if fitting:
            return self._only(title, fitting)
        begun = [show for show in same if _is_same_day(held.whole_day, show.first_day)]
        if begun:
            show, *more = begun
            near = title.year is None or self._is_near(title, show)
            return show if near and not more and _is_counted_otherwise(held, show) else None
        return self._only(title, [show for show in others if _alike(held, show) >= (MOSTLY if show.is_known else 0.8)])

    def _instead(self, title: Title, shown: _Show, same: list[_Show]) -> _Show | None:
        """The show that the server holds instead of the one that the title has."""
        held = title.episodes
        fitting = [show for show in same if self._fits(title, show, shown)]
        if _has_no_room(held, shown):
            if _is_in_parts(held, shown):
                return self._only(title, [show for show in fitting
                                          if self._backing(title, show) and _alike(held, show) == 1])
            return self._only(title, [show for show in fitting if self._backing(title, show)
                                      or show.votes * (10 if len(held.seasons) > 1 else 2) >= shown.votes])
        show = self._only(title, fitting)
        if show is None or self._folders[title.folder].share(shown.details) >= NETWORK_SHARE:
            return None
        backing, alike, before = self._backing(title, show), _alike(held, show), _alike(held, shown)
        if backing and (alike >= ALIKE or show.is_known) and (
                alike >= before + CLOSE or alike == 1 > before
                or alike >= before - CLOSE and backing > self._backing(title, shown)):
            return show
        return show if len(held.seasons) > 2 and alike >= 0.95 and before <= MOSTLY else None

    def _backing(self, title: Title, show: _Show) -> int:
        """What speaks for a show besides its episodes: its first day, and the network of the folder.

        The first day counts less, because it comes from the provider's own lookup.
        """
        share = self._folders[title.folder].share(show.details)
        return (_is_same_day(title.episodes.whole_day, show.first_day)
                + (share >= NETWORK_SHARE) + (share >= FOLDER_SHARE))

    def _fits(self, title: Title, show: _Show, shown: _Show | None = None) -> bool:
        """Whether the episodes on the server are those of a show with the same name.

        ``shown`` is the one that the title has, if any.
        """
        held, alike = title.episodes, _alike(title.episodes, show)
        if self._backing(title, show):
            if _is_same_day(held.whole_day, show.first_day) and alike >= MOSTLY or alike == 1 and held.total > 1:
                return True
        elif not self._is_plausible(title, show, alike, shown):
            return False
        if alike < ALIKE or len(held.seasons) == 1 and held.total < ENOUGH_EPISODES:
            return False
        return (alike == 1 or len(held.seasons) > 1 or held.total >= MANY_EPISODES
                or self._folders[title.folder].share(show.details) >= NETWORK_SHARE
                or self._folders[title.folder].language == show.language)

    def _is_plausible(self, title: Title, show: _Show, alike: float, shown: _Show | None = None) -> bool:
        """Whether nothing speaks against a show that has only the name and the episodes of the title."""
        held = title.episodes
        if not show.first_day:
            return False
        if show.is_known or len(_letters(title.plain_name)) >= LONG_NAME:
            return True
        if len(set(held.seasons.values())) > 2 and alike >= 0.95:
            return True  # Seasons of all lengths are never the same by chance.
        if title.languages and show.language not in title.languages:
            return False
        if len(held.seasons) > 1 and alike == 1:
            return True
        # A first day that came with a show which can't be right says nothing.
        is_refuted = shown and _is_same_day(held.whole_day, shown.first_day) and _has_no_room(held, shown)
        apart = None if is_refuted else _days_apart(held.first_day, show.first_day)
        if apart is not None and apart > OTHER_YEARS * 366 and not self._is_near(title, show):
            return False
        languages = self._folders[title.folder].languages
        return bool(shown) and show.language == shown.language or (
            languages[show.language] >= max(HOME_TITLES, HOME_SHARE * languages.total()))

    def _is_refuted(self, title: Title, show: _Show, shown: _Show | None) -> bool:
        """Whether the files run otherwise than the episodes of a show, by the first season that both have.

        They are as long as those of the show that the title has, or all far too short or too long.
        """
        held = title.episodes
        season = next((season for season in held.seasons if season in show.seasons), None)
        lengths = self._lengths(title, show, season)
        known = [(file, episode) for file, episode in lengths if episode]
        if not known:
            return False
        if shown and season in shown.seasons:
            share = _as_long(self._lengths(title, shown, season))
            if share >= MOSTLY and share >= 2 * _as_long(lengths):
                return True
        if held.seasons[season] != show.seasons[season] or len({episode for _file, episode in known}) < REAL_LENGTHS:
            return False
        cut = median(file / episode for file, episode in known)
        return min(cut, 1 / cut) < CUT

    def _lengths(self, title: Title, show: _Show, season: int | None) -> list[tuple[float, int | None]]:
        """How long the files of a season run, each with the length of the episode that has its number."""
        files = {number: minutes for (part, number), minutes in title.episodes.minutes.items() if part == season}
        episodes = self._minutes(show.tmdb_id, season) if files and show.seasons[season] <= LONGEST_SEASON else {}
        return [(minutes, episodes.get(number)) for number, minutes in files.items()]

    @staticmethod
    def _is_near(title: Title, show: _Show) -> bool:
        return title.year is not None and abs(_year(show.first_day) - int(title.year)) <= 1

    def _is_short_but_right(self, title: Title, show: _Show) -> bool:
        """Whether a few episodes are enough, because all the rest agrees."""
        held = title.episodes
        return (held.total > 1 and _alike(held, show) == 1 and self._is_plausible(title, show, 1) and (
            show.is_known or len(_letters(title.plain_name)) >= LONG_NAME or self._is_near(title, show)
            or self._folders[title.folder].language == show.language))

    def _only(self, title: Title, shows: list[_Show]) -> _Show | None:
        """The one of several shows whose seasons are most alike and for which most speaks, or that people know."""
        if not shows:
            return None
        best = max(_alike(title.episodes, show) for show in shows)
        shows = [show for show in shows if _alike(title.episodes, show) >= (1 if best == 1 else best - CLOSE)]
        backing = max(self._backing(title, show) for show in shows)
        first, *more = sorted((show for show in shows if self._backing(title, show) == backing),
                              key=lambda show: show.votes, reverse=True)
        return first if not more or first.is_known and first.votes >= DOMINANT_MATCH_RATIO * more[0].votes else None


def _doubt(title: Title, folder: Folder) -> int | None:
    """How soon the show of a title is to be looked at, or None when nothing speaks against it."""
    details, held = title.details, title.episodes
    if not held.seasons:
        return None
    if not identified(details):
        return 1
    apart = _days_apart(held.first_day, details.get("releaseDate"))
    if held.total > (details.get("episodeCount") or held.total) or apart is not None and (
            apart > OTHER_DAYS if held.whole_day else apart > OTHER_YEARS * 366):
        return 0
    return 2 if folder.speaks_for_networks and folder.share(details) < NETWORK_SHARE else None


def settle(titles: Iterable[Title], client: Any) -> dict[str, dict[str, Any]]:
    """The details to use instead, by content ID, for the shows of all lists.

    ``client`` asks TMDB for shows as far as its allowance goes, and keeps the answers.
    """
    titles = list(titles)
    shown = defaultdict(list)
    for title in titles:
        shown[title.folder].append(title.details)
    folders = {folder: Folder(details) for folder, details in shown.items()}
    finder, settled, counts = _Finder(client, folders), {}, Counter()
    doubts = [(title, doubt) for title in titles if title.episodes.seasons
              and ((doubt := _doubt(title, folders[title.folder])) is not None or title.by_its_files)]
    for title, doubt in sorted(doubts, key=lambda entry: entry[1] or 0):
        try:
            found = finder.by_files(title) or (finder.find(title) if doubt is not None else None)
        except _NoAnswer:
            counts["waiting"] += 1
            continue
        if found is None:
            continue
        show, replaced = found.show, identified(title.details)
        # What the provider sends with a wrong show, its picture for one, is about that show.
        settled[title.content_id] = dict(
            show.details if show else _empty(None, "no_match"),
            rejectedIdentity=replaced or found.is_wrong or title.tmdb_id not in (None, show.tmdb_id))
        if found.title:
            settled[title.content_id]["title"] = found.title
        counts["named"] += bool(found.title)
        counts[replaced] += show is not None
    print(f"series: the episodes on the server gave {counts[False]:,} shows without details theirs and "
          f"{counts[True]:,} another show instead of a namesake; {counts['named']:,} are now called what their files say; "
          f"{counts['waiting']:,} of {len(doubts):,} wait for TMDB.")
    return settled
