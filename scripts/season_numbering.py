"""What a list entry says about the episodes of a season, and whether two entries number them alike.

Servers list a show once per language and upload, and not every upload counts
its episodes the same way: a double episode is one or two, a country splits a
season, a remake stands under the ID of the older show. Air dates and names tell.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
import re
from typing import Any
import unicodedata

# Countries can air an episode a day or two apart. A week is the next episode,
# and in a daily show a day is.
SAME_AIRING_DAYS = 3
# Of the episodes that can be compared, this share must agree.
SAME_NUMBERING_SHARE = 0.9
# First dates further apart mean a remake, or a wrong ID.
SAME_SEASON_DAYS = 366

_NUMBERED = re.compile(r".*?\bS\d{1,4}\s*E\d{1,5}\b(?:\s*-\s*E?\d{1,5}\b)?", re.I | re.S)
_WORDS = re.compile(r"[^\W_]+")


def air_day(value: Any) -> int | None:
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    # Lists write "2013-01-01" when they only know the year.
    return None if (day.month, day.day) == (1, 1) else day.toordinal()


def episode_name(title: Any, number: int) -> str | None:
    """The episode's own name; None for "Show - S01E07 - Episode 7"."""
    if not isinstance(title, str):
        return None
    match = _NUMBERED.match(title)
    if not match:
        return None
    words = _WORDS.findall(unicodedata.normalize("NFKC", title[match.end():]).casefold())
    if not words or (len(words) <= 2 and words[-1].lstrip("0") == str(number)):
        return None
    return " ".join(words)


class Season:
    def __init__(self, days: Mapping[int, int | None], names: dict[int, set[str]]):
        known = sorted({day for day in days.values() if day is not None})
        # One day for a whole season is a release day. It cannot tell its episodes apart.
        self.days = {number: day for number, day in days.items() if day is not None} if len(known) > 1 else {}
        self.first = known[0] if known else None
        self.weekly = len(known) > 1 and (known[-1] - known[0]) / (len(known) - 1) > SAME_AIRING_DAYS
        self.names = names
        self.numbers = set(days)

    def same_day(self, number: int, other: Season) -> bool | None:
        mine, theirs = self.days.get(number), other.days.get(number)
        if mine is None or theirs is None:
            return None
        return abs(mine - theirs) <= (SAME_AIRING_DAYS if self.weekly and other.weekly else 0)

    def _places(self) -> dict[str, int]:
        """Where each name stands. A name that several episodes have says nothing."""
        uses = Counter(name for names in self.names.values() for name in names)
        return {name: number for number, names in self.names.items() for name in names if uses[name] == 1}

    def agrees_with(self, other: Season) -> bool | None:
        """Whether dates and names put the episodes at the same numbers. None where nothing can be compared."""
        if self.first is not None and other.first is not None and abs(self.first - other.first) > SAME_SEASON_DAYS:
            return False
        days = {number: self.same_day(number, other) for number in self.numbers & other.numbers}
        agree, differ = sum(same is True for same in days.values()), sum(same is False for same in days.values())
        places = other._places()
        for name, number in self._places().items():
            if name in places and places[name] != number:
                differ += 1
            elif name in places and days.get(number) is None:
                agree += 1
        return agree >= SAME_NUMBERING_SHARE * (agree + differ) if agree or differ else None

    def numbered_like(self, other: Season) -> bool:
        """Without dates and names, only exactly the same episodes count as the same season."""
        agrees = self.agrees_with(other)
        return self.numbers == other.numbers if agrees is None else agrees

    def join(self, other: Season) -> None:
        if not self.numbers:
            self.weekly = other.weekly  # The entry with the most air dates joins first.
        if self.first is None:
            self.first = other.first
        self.numbers |= other.numbers
        for number, day in other.days.items():
            self.days.setdefault(number, day)
        for number, names in other.names.items():
            self.names.setdefault(number, set()).update(names)


def read_seasons(episodes: Sequence[Mapping[str, Any]], season_type: type[Season] = Season) -> dict[int, Season]:
    days: dict[int, dict[int, int | None]] = {}
    names: dict[int, dict[int, set[str]]] = {}
    for episode in episodes:
        season, number = episode["seasonNumber"], episode["episodeNumber"]
        day = air_day(episode.get("airDate"))
        if days.setdefault(season, {}).get(number) is None:
            days[season][number] = day
        name = episode_name(episode.get("title"), number)
        if name:
            names.setdefault(season, {}).setdefault(number, set()).add(name)
    return {season: season_type(found, names.get(season, {})) for season, found in days.items()}
