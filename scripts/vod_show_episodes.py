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
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from functools import lru_cache
from statistics import median
from typing import Any, NamedTuple

try:
    from .folder_networks import FOLDER_SHARE, LABEL, NETWORK_SHARE, Folder
    from .vod_copies import HOME_SHARE, HOME_TITLES, identified
    from .vod_file_lengths import LONG_NAME, _letters, _NoAnswer, _year
    from .vod_series_language import language_word
    from .vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO
except ImportError:
    from folder_networks import FOLDER_SHARE, LABEL, NETWORK_SHARE, Folder
    from vod_copies import HOME_SHARE, HOME_TITLES, identified
    from vod_file_lengths import LONG_NAME, _letters, _NoAnswer, _year
    from vod_series_language import language_word
    from vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO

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


class Episodes(NamedTuple):
    """The episodes that a server holds of a show."""
    seasons: Mapping[int, int]  # how many there are of each season
    first_day: str | None  # when the first of all was shown, as the provider says
    minutes: Mapping[tuple[int, int], float] = {}  # how long the files run, by season and number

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


def read(rows: Iterable[Mapping[str, Any]]) -> Episodes:
    """What a server's list of episodes says about its show."""
    days: dict[tuple[int, int], str | None] = {}
    minutes = {}
    for row in rows:
        episode = row["seasonNumber"], row["episodeNumber"]
        days[episode] = days.get(episode) or row.get("airDate")
        if (row.get("durationSeconds") or 0) >= 60:
            minutes.setdefault(episode, row["durationSeconds"] / 60)
    seasons = Counter(season for season, _number in days if 1 <= season < LEAST_YEAR)
    return Episodes(dict(sorted(seasons.items())), days.get((1, 1)), minutes)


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


def _as_long(lengths: list[tuple[float, int | None]]) -> float:
    """The share of the files that run as long as their episodes."""
    return sum(bool(episode) and abs(file - episode) <= max(LOOSE_MINUTES, LOOSE_SHARE * episode)
               for file, episode in lengths) / len(lengths)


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

    def _called(self, title: Title) -> tuple[list[_Show], list[_Show]]:
        """The shows with the name of a title, and those with another one that began on its first day."""
        year = (title.episodes.first_day or title.year or "")[:4] or None
        found = self._client.shows_called(title.plain_name, year) if _letters(title.plain_name) else []
        if found is None:
            raise _NoAnswer
        names = {tmdb_id: set(map(_letters, called)) for tmdb_id, *called, _first_day, _votes in found}
        # "Bigg Boss (Telugu)" is the "Bigg Boss Telugu", when there is one, and not the Tamil "Bigg Boss".
        same = next(filter(None, ([tmdb_id for tmdb_id, called in names.items() if _letters(name) in called]
                                  for name in (title.title, title.plain_name))), [])
        others = [tmdb_id for tmdb_id, *_names, first_day, _votes in found
                  if tmdb_id not in same and _is_same_day(title.episodes.whole_day, first_day or None)]
        return ([show for tmdb_id in same if (show := self.show(tmdb_id))],
                [show for tmdb_id in others if (show := self.show(tmdb_id))])

    def find(self, title: Title) -> _Show | None:
        """The show that the server holds, unless it is the one that the title has or nothing proves it."""
        shown = self.show(title.details["tmdbId"]) if identified(title.details) else None
        same, others = self._called(title)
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
        apart = None if is_refuted else _days_apart(held.whole_day, show.first_day)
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
    doubts = [(doubt, title) for title in titles if (doubt := _doubt(title, folders[title.folder])) is not None]
    for _doubt_, title in sorted(doubts, key=lambda entry: entry[0]):
        try:
            show = finder.find(title)
        except _NoAnswer:
            counts["waiting"] += 1
            continue
        if show is None or show.tmdb_id == title.details.get("tmdbId"):
            continue
        replaced = identified(title.details)
        # What the provider sends with a wrong show, its picture for one, is about that show.
        settled[title.content_id] = dict(
            show.details, rejectedIdentity=replaced or title.tmdb_id not in (None, show.tmdb_id))
        counts[replaced] += 1
    print(f"series: the episodes on the server gave {counts[False]:,} shows without details theirs and "
          f"{counts[True]:,} another show instead of a namesake; {counts['waiting']:,} of {len(doubts):,} wait for TMDB.")
    return settled
