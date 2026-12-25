#!/usr/bin/env python3
"""Tell last night's game from tonight's on a provider's event channels.

ESPN+ shows the NFL games of a day again during the night, and names those
channels like all others: ``US (ESPN+ 033) | Football: Rams vs. Seahawks
(2026-12-26 06:00:00)``.  The guide called that live, ten hours after the game
began.  When it was played stands in the listings of the other channels.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from zoneinfo import ZoneInfo

if __package__:
    from . import live_sports_feed
else:
    import live_sports_feed

HOUR = 3600
# The women's and the men's team of a club meet the same opponent on one day, and
# baseball teams play twice.  The second game starts sooner than this.
REPLAY_AFTER_SECONDS = 7 * HOUR
# Teams of these sports don't meet again within two days.
WEEKLY_SPORTS = frozenset({"soccer", "american_football", "australian_football", "rugby"})
WEEKLY_SECONDS = 48 * HOUR

_NEW_YORK = ZoneInfo("America/New_York")
_NFL_RE = re.compile(r"\bnfl\b", re.I)


def is_replay(
    announced: live_sports_feed.Candidate, listings: Sequence[live_sports_feed.Candidate],
) -> bool:
    """Whether a game that an event channel announces was played before.

    ``listings`` are what the guides have of the same two teams.  They must prove
    the earlier game better than one at the announced time.
    """

    # No NFL game begins between midnight and nine in the morning.
    if _NFL_RE.search(announced.league) and datetime.fromtimestamp(announced.start, _NEW_YORK).hour < 9:
        return True
    earlier = now = 0
    for together in live_sports_feed.played_together(listings):
        proof = live_sports_feed.proof_of_play(together)
        since = announced.start - min(listing.start for listing in together)
        weekly = {listing.sport for listing in together} <= WEEKLY_SPORTS
        if abs(since) <= live_sports_feed.BUILD_UP_SECONDS:
            now = max(now, proof)
        elif REPLAY_AFTER_SECONDS <= since < (WEEKLY_SECONDS if weekly else live_sports_feed.NEXT_GAME_SECONDS):
            earlier = max(earlier, proof)
    return earlier > now


def listings_of(
    connection: sqlite3.Connection, announced: Sequence[live_sports_feed.Candidate],
) -> list[list[live_sports_feed.Candidate]]:
    """For each announced game, what the guides have of its two teams from two days before it."""

    by_word: dict[str, list[int]] = defaultdict(list)
    for index, game in enumerate(announced):
        for word in live_sports_feed.team_words(game.home, game.away):
            by_word[word].append(index)
    found: list[list[live_sports_feed.Candidate]] = [[] for _ in announced]
    if not by_word:
        return found
    wanted = " OR ".join(
        f"{column} LIKE '{pattern}'"
        for column in ("title", "subtitle") for pattern in live_sports_feed.MATCHUP_PATTERNS
    )
    for source, channel, start, stop, title, subtitle, categories, details in connection.execute(
        "SELECT source_key, channel_key, start_epoch, stop_epoch, title, subtitle, categories_json, details_json "
        f"FROM programmes WHERE start_epoch BETWEEN ? AND ? AND source_key NOT LIKE 'synthetic:%' AND ({wanted})",
        (min(game.start for game in announced) - WEEKLY_SECONDS,
         max(game.start for game in announced) + live_sports_feed.BUILD_UP_SECONDS),
    ):
        teams = live_sports_feed.listed_teams(title, subtitle, categories)
        games = [] if teams is None else [
            index for index in {index for word in live_sports_feed.team_words(*teams) for index in by_word.get(word, ())}
            if live_sports_feed.same_teams(teams, (announced[index].home, announced[index].away))
        ]
        if not games:
            continue
        listing = live_sports_feed.classify_guide_programme(
            {**json.loads(details), "start": int(start), "stop": int(stop), "title": title, "subtitle": subtitle,
             "categories": json.loads(categories)},
            live_sports_feed.FeedChannel(stream_id="", name="", genre="sports", schedule=f"{source}:{channel}"),
            reference_epoch=int(start),
        )
        if listing is not None:
            for index in games:
                found[index].append(listing)
    return found


def find_replays(
    connection: sqlite3.Connection, announced: Sequence[live_sports_feed.Candidate],
) -> list[bool]:
    """For each announced game of two teams, whether it is shown again, not played."""

    return [is_replay(game, listings) for game, listings in zip(announced, listings_of(connection, announced))]
