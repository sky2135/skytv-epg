"""Seasons of a show that only another entry of the same server and language has.

Uploads are split: server 1 has seasons 1 to 5 of Cobra Kai in one entry and
season 6 in another. An app opens one entry, so it needs to know where the
other seasons stand.

Entries share a TMDB ID, but that alone is not enough: "Big Brother" of two
countries has one ID in the lists, server 2 numbers the languages of some shows
as seasons, and one entry can have in season 1 what another splits into two.
So a season is only named when both entries are clearly the show that TMDB lists
and the season is on its list (see episode_names.listed_seasons), or when

* a season that both entries have is the same one by its dates or names, or two
  seasons have exactly the same episodes, or they have none in common and one
  goes on, by number and date, where the other stops;
* no season that both have speaks against it;
* the episodes of the added season have dates or names, each a different one,
  and the entry does not have them yet.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import Any

from season_numbering import SAME_AIRING_DAYS, Season, read_seasons

# So much of the added season must have a date or a name, and so little of that be in the entry already.
KNOWN_SHARE = 0.5
PRESENT_SHARE = 0.1
# A season that lists its names more than once holds several languages.
DIFFERENT_NAMES_SHARE = 0.8
# Without dates and names, an upload may still lack an episode or two of a season, and it
# takes two seasons with exactly the same episodes to know the show.
SAME_LENGTH_SHARE = 0.8
SAME_LENGTH_SEASONS = 2
# Between countries, a season starts within two months.
SAME_START_DAYS = 60
# Entries with no season in common: how many numbers apart, and how long a season can take to come.
NEXT_SEASONS = 2
DAYS_PER_SEASON = 1_600
FIRST_YEAR = 1000  # "Season 2024" is a year. It continues years, not season 3.

Seasons = Mapping[int, Season]


def _same_season(mine: Season, theirs: Season) -> bool | None:
    """None where nothing but the number of episodes can be compared, and that fits."""
    agrees = mine.agrees_with(theirs)
    if agrees is not None:
        return agrees
    if mine.first is not None and theirs.first is not None and min(mine.numbers) == min(theirs.numbers):
        return abs(mine.first - theirs.first) <= SAME_START_DAYS
    short, long = sorted((len(mine.numbers), len(theirs.numbers)))
    return None if short >= SAME_LENGTH_SHARE * long else False


def _in_order(entry: Seasons, other: Seasons) -> bool:
    """Whether later seasons start later. The two of "Big Brother" run at the same time."""
    dated = [[(number, season.first) for number, season in seasons.items() if number and season.first is not None]
             for seasons in (entry, other)]
    return all((day <= day_there) if number < number_there else (day >= day_there)
               for number, day in dated[0] for number_there, day_there in dated[1] if number != number_there)


def _goes_on(entry: Seasons, other: Seasons) -> bool:
    """For entries without a season in common: whether one starts, by number and date, near where the other stops."""
    near = min(((abs(number - there), number, there) for number in entry if number for there in other if there), default=None)
    if near is None or near[0] > NEXT_SEASONS:
        return False
    first, first_there = entry[near[1]].first, other[near[2]].first
    return first is not None and first_there is not None and 0 < abs(first - first_there) <= DAYS_PER_SEASON * near[0]


def _same_show(entry: Seasons, other: Seasons) -> bool:
    if (max(entry) >= FIRST_YEAR) != (max(other) >= FIRST_YEAR) or not _in_order(entry, other):
        return False
    shared = [number for number in entry.keys() & other.keys() if number]
    alike = [_same_season(entry[number], other[number]) for number in shared]
    same_length = sum(entry[number].numbers == other[number].numbers for number in shared)
    return False not in alike and (True in alike or same_length >= SAME_LENGTH_SEASONS or _goes_on(entry, other))


def _has(seasons: Iterable[Season], other: Season, episode: int) -> bool:
    """Whether one of the seasons has this episode, under any number. Loki has two called "Glorious Purpose"."""
    day, names = other.days.get(episode, other.first), other.names.get(episode)
    for season in seasons:
        if not names:
            if day in season.days.values():
                return True
            continue
        for number, found in season.names.items():
            if found & names:
                known = season.days.get(number, season.first)
                if day is None or known is None or abs(day - known) <= SAME_AIRING_DAYS:
                    return True
    return False


def _is_new(entry: Seasons, season: Season) -> bool:
    """Whether the season is known well enough, and holds other episodes than the entry has."""
    known = [episode for episode in season.numbers if episode in season.days or episode in season.names]
    if len(known) < KNOWN_SHARE * len(season.numbers):
        return False
    if len(set().union(*season.names.values())) < DIFFERENT_NAMES_SHARE * len(season.names):
        return False
    return sum(_has(entry.values(), season, episode) for episode in known) <= PRESENT_SHARE * len(known)


def seasons_elsewhere(entries: Mapping[str, Sequence[Mapping[str, Any]]],
                      listed: Mapping[str, Collection[int]] = MappingProxyType({})) -> dict[str, dict[int, str]]:
    """Of the entries of one show on one server in one language: the seasons each lacks, and who has them.

    ``listed`` names the seasons of an entry that are those of TMDB's list (see episode_names.listed_seasons).
    """
    seasons = {content_id: read_seasons(episodes) for content_id, episodes in entries.items() if episodes}
    found: dict[str, dict[int, str]] = {}
    for content_id in seasons:
        joined = dict(seasons[content_id])
        while True:
            # Once more after each addition: seasons 1 to 3 go on in an entry with 4 and 5, and that one in another with 6.
            having: dict[int, list[str]] = {}
            for other, theirs in seasons.items():
                missing = theirs.keys() - joined.keys() - {0}
                if other == content_id or not missing:
                    continue
                proven = missing.intersection(listed.get(other, ())) if listed.get(content_id) else set()
                if proven != missing and _same_show(joined, theirs):
                    proven |= {number for number in missing if _is_new(joined, theirs[number])}
                for number in proven:
                    having.setdefault(number, []).append(other)
            if not having:
                break
            added = {number: min(others, key=lambda other: (
                -len(seasons[other][number].numbers), -len(entries[other]), other)) for number, others in sorted(having.items())}
            found.setdefault(content_id, {}).update(added)
            joined.update({number: seasons[owner][number] for number, owner in added.items()})
    return found
