#!/usr/bin/env python3
"""Find the day of a game whose channel gives only an hour.

``NFL | 11 - 1pm Panthers at Steelers`` stands on a provider's list for days, and
all its guide could say was "1 PM, date not given".  The guides of other channels
know the day: there is one on which the two teams play at one o'clock.
"""
from __future__ import annotations

from collections.abc import Collection, Sequence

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


__all__ = ["SAME_CLOCK_SECONDS", "proven_start", "search_window"]
