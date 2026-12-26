#!/usr/bin/env python3
"""Find when a game is played whose channel leaves the day or the time zone open.

``NFL | 11 - 1pm Panthers at Steelers`` stands on a provider's list for days, and
all its guide could say was "1 PM, date not given".  The guides of other channels
know the day: there is one on which the two teams play at one o'clock.

``EFL01: (CH) Bolton 12:30 Burnley 26/12`` has a day and an hour, but not in which
country it is half past twelve.  The guides have that game and others of the list
at their hour in England, so the whole list is written in English time.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

if __package__:
    from . import event_name_clock, live_sports_feed
else:
    import event_name_clock
    import live_sports_feed

DAY = 86400
# How far from today the game of such a name is looked for.
PAST_SECONDS = 2 * DAY
FUTURE_SECONDS = 7 * DAY
# A name gives the kick-off or, as ESPN+ does, the half hour of talk before it.
SAME_CLOCK_SECONDS = 30 * 60
# So many games show in which time zone a list is written.
GAMES_THAT_SHOW_A_CLOCK = 2
# The time zones that a list may be written in.
_CLOCKS = (
    "Europe/London", "UTC", "Europe/Paris", "Europe/Athens", "Europe/Istanbul", "Asia/Dubai", "Asia/Karachi",
    "Asia/Kolkata", "Asia/Bangkok", "Asia/Singapore", "Australia/Sydney", "Pacific/Auckland", "America/Sao_Paulo",
    "America/New_York", "America/Chicago", "America/Los_Angeles",
)


@dataclass(frozen=True)
class OpenGame:
    """A game whose name leaves a part of its time open."""

    teams: frozenset[str]
    # The moments at which it may begin, by time zone; under "" when the zone is known.
    starts: Mapping[str, frozenset[int]]
    # The list of channels that it stands on, or None when the name doesn't tell.
    series: Hashable = None
    # The name gives a date, and has the year or is known to be new.
    has_a_certain_day: bool = False


def clocks(now: int) -> tuple[str, ...]:
    """The time zones that a list may be written in. Two with the same hour today count once."""
    moment = datetime.fromtimestamp(now, timezone.utc)
    by_hour: dict[object, str] = {}
    for zone in _CLOCKS:
        by_hour.setdefault(moment.astimezone(ZoneInfo(zone)).utcoffset(), zone)
    return tuple(by_hour.values())


def search_window(*, now: int, seen: int | None = None, absent: int | None = None) -> tuple[int, int]:
    """Between which moments the game of a name can begin.

    ``seen`` is when the name first appeared and ``absent`` the last moment it was
    known not to be there.  Nobody announces a game that is over, or one that is
    more than a week away.
    """
    first, last = now - PAST_SECONDS, now + FUTURE_SECONDS
    if absent is not None:
        first = max(first, absent - event_name_clock.RUNNING_SECONDS)
    if seen is not None:
        last = min(last, seen + event_name_clock.WRITTEN_AHEAD_SECONDS)
    return first, last


def proven_start(
    possible: Collection[int], listings: Sequence[live_sports_feed.Candidate], *, now: int,
) -> int | None:
    """At which of its possible starts a game is played, or None when no guide shows it.

    ``listings`` are what the guides have of the same two teams.  Of several days
    with a game at that hour, the next one counts.
    """
    plays = [
        (min(listing.start for listing in together), live_sports_feed.proof_of_play(together))
        for together in live_sports_feed.played_together(listings)
    ]
    # Where one listing says "live", two countries with the game at another hour repeat it.
    best = max((proof for _, proof in plays), default=0)
    days = sorted(
        start for start in possible
        if any(proof == best and abs(begin - start) <= SAME_CLOCK_SECONDS for begin, proof in plays)
    )
    coming = [start for start in days if start + event_name_clock.RUNNING_SECONDS > now]
    return coming[0] if coming else days[-1] if days else None


def proven_clock(games: Iterable[Collection[str]]) -> str:
    """The time zone that a list is written in, or "" when its games don't show it.

    Each of ``games`` holds the zones in which other guides have it at its hour.  A
    repeat or a wrong hour in some guide speaks for another zone now and then, so
    the right one needs twice as many games as any other.
    """
    votes = Counter(clock for clocks_of_game in games for clock in clocks_of_game).most_common(2)
    if not votes or votes[0][1] < GAMES_THAT_SHOW_A_CLOCK or len(votes) > 1 and votes[0][1] < 2 * votes[1][1]:
        return ""
    return votes[0][0]


def proven_clocks(
    games: Sequence[OpenGame], listings: Sequence[Sequence[live_sports_feed.Candidate]], *, now: int,
) -> dict[Hashable, str]:
    """The time zone of each list whose names don't give one, as far as the guides show it."""

    found: dict[Hashable, dict[frozenset[str], set[str]]] = defaultdict(lambda: defaultdict(set))
    for game, listed in zip(games, listings):
        if game.series is None or "" in game.starts:
            continue
        for clock, moments in game.starts.items():
            if proven_start(moments, listed, now=now) is not None:
                found[game.series][game.teams].add(clock)
    clocks_of_series = {series: proven_clock(by_teams.values()) for series, by_teams in found.items()}
    return {series: clock for series, clock in clocks_of_series.items() if clock}


def start_of(
    game: OpenGame, listings: Sequence[live_sports_feed.Candidate], clock_of_series: Mapping[Hashable, str], *, now: int,
) -> int | None:
    """When a game is played, or None when the guides of other channels don't show it."""

    if "" in game.starts:
        return proven_start(game.starts[""], listings, now=now)
    moments = game.starts.get(clock_of_series.get(game.series, ""), frozenset())
    if game.has_a_certain_day and len(moments) == 1:
        return next(iter(moments))
    return proven_start(moments, listings, now=now)


__all__ = ["OpenGame", "clocks", "proven_clock", "proven_clocks", "proven_start", "search_window", "start_of"]
