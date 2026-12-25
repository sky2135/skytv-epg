#!/usr/bin/env python3
"""Put the schedule of a source with a wrong clock back at the right time.

beIN's Middle East listing at EPGShare (IDs ending in ``.bein``) had three
faults at once on 24 December 2026:

* its times are Mecca times under another time zone, so every programme stands
  two hours too late;
* on about half of its channels the days are counted from one day too early;
* where a listing prints the programme that runs over midnight twice, its count
  jumps a day, and everything after that stands a day too late.

Which channels are on the wrong day depends on what was on at midnight, so the
correction can't be written down.  Every build proves it again from the games:
other sources list the same games at their real start.

* The clock: the difference that many different games share, leaving whole days
  out.  Repeats of a game stand at any distance, live games all at the same.
* The day: the games of the channel itself.  A channel with too few games takes
  the day from the end of its listing, because the source publishes the same
  last day for all of its channels.  Channels that do have games must confirm
  that in the same build.
* A channel for which nothing is proven keeps a placeholder.  No guide is
  better than a wrong one.

Only ``WATCHED_SOURCES`` are touched.  No other source listed a single game more
than three hours before it was played.
"""
from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

if __package__:
    from . import live_sports_feed
else:
    import live_sports_feed

HOUR = 3600
DAY = 24 * HOUR
HALF_HOUR = HOUR // 2

# The time zone in which each of these sources counts its days.
WATCHED_SOURCES: Mapping[str, int] = {"bein": 3 * HOUR}

# Listings of one game start this close together.  Some include the build-up.
AGREEMENT_SECONDS = 20 * 60
# How far a listing may be from the half hour it is counted for.
ROUNDING_SECONDS = 10 * 60
# No build-up is this long, so an earlier listing cannot be right.
IMPOSSIBLY_EARLY_SECONDS = 3 * HOUR
# Half a day of clock error and one wrong day.
MAXIMUM_SHIFT_SECONDS = 12 * HOUR + DAY + ROUNDING_SECONDS

# So many sources agree on a real start, or cast doubt on a day.
SOURCES_FOR_PROOF = 3
SOURCES_FOR_DOUBT = 2
# What proves the clock of a source.
CLOCK_GAMES = 6
CLOCK_START_TIMES = 3
# What proves the day of a channel by itself.
CHANNEL_GAMES = 2
# So many channels must confirm the common last day, and so many times the
# number of channels that speak against it.
LAST_DAY_CHANNELS = 3


@dataclass(frozen=True, order=True)
class Airing:
    """One full-length listing of a game between two named teams."""

    start: int
    channel: str
    home: str
    away: str

    @property
    def source(self) -> str:
        return source_of(self.channel)

    @property
    def witness(self) -> str:
        """Whose word this is.  beIN repeats a game at the same hour in Malaysia, Singapore and Indonesia."""

        return "bein" if "bein" in self.channel.casefold() else self.source

    @property
    def teams(self) -> tuple[str, str]:
        return self.home, self.away


def source_of(epg_id: str) -> str:
    """``beIN_SPORTS1_DIGITAL_Mono_AR.bein`` comes from the source ``bein``."""

    return str(epg_id).rsplit(".", 1)[-1].casefold()


def read_airings(connection: sqlite3.Connection) -> list[Airing]:
    """Every full-length game between two named teams in the EPGShare rows."""

    wanted = " OR ".join(
        f"{column} LIKE '{pattern}'"
        for column in ("title", "subtitle") for pattern in live_sports_feed.MATCHUP_PATTERNS
    )
    teams: dict[tuple[str, str, str], tuple[str, str] | None] = {}
    airings: set[Airing] = set()
    for channel, start, title, subtitle, categories in connection.execute(
        "SELECT channel_key, start_epoch, title, subtitle, categories_json FROM programmes "
        "WHERE source_key='epgshare01' AND stop_epoch - start_epoch BETWEEN ? AND ? "
        f"AND ({wanted})",
        (live_sports_feed.MIN_INFERRED_SECONDS, live_sports_feed.MAX_EVENT_SECONDS // 2),
    ):
        key = (title, subtitle, categories)
        if key not in teams:
            teams[key] = live_sports_feed.listed_teams(title, subtitle, categories)
        if teams[key] is not None:
            airings.add(Airing(int(start), str(channel), *teams[key]))
    return sorted(airings)


class _RealStarts:
    """The starts on which several other sources agree, for any two teams."""

    def __init__(self, airings: Iterable[Airing]) -> None:
        self._by_word: dict[str, set[Airing]] = defaultdict(set)
        for airing in airings:
            for word in live_sports_feed.team_words(*airing.teams):
                self._by_word[word].add(airing)

    def of(self, teams: tuple[str, str], sources: int) -> list[int]:
        listings = sorted(
            airing for airing in set().union(
                *(self._by_word.get(word, ()) for word in live_sports_feed.team_words(*teams))
            ) if live_sports_feed.same_teams(teams, airing.teams)
        )
        starts: list[int] = []
        first = 0
        while first < len(listings):
            together = [
                airing for airing in listings[first:]
                if airing.start - listings[first].start <= AGREEMENT_SECONDS
            ]
            if len({airing.witness for airing in together}) < sources:
                first += 1
                continue
            counts = Counter(airing.start for airing in together)
            starts.append(min(counts, key=lambda start: (-counts[start], start)))
            first += len(together)
        return starts


def _different_games(airings: Iterable[Airing]) -> list[list[Airing]]:
    games: list[list[Airing]] = []
    for airing in airings:
        for game in games:
            if live_sports_feed.same_teams(airing.teams, game[0].teams):
                game.append(airing)
                break
        else:
            games.append([airing])
    return games


@dataclass(frozen=True)
class _Game:
    """One game of the watched source and where the other sources place it."""

    airings: Sequence[Airing]
    proven: Sequence[int]
    doubted: Sequence[int]


def _clock_error(games: Sequence[_Game]) -> tuple[int | None, dict[str, int]]:
    """Seconds by which every listing is off, leaving whole days out."""

    votes: dict[int, set[int]] = defaultdict(set)
    starts: dict[int, set[int]] = defaultdict(set)
    for number, game in enumerate(games):
        for airing in game.airings:
            for real in game.proven:
                difference = real - airing.start
                rounded = round(difference / HALF_HOUR) * HALF_HOUR
                if (
                    abs(difference) <= MAXIMUM_SHIFT_SECONDS
                    and abs(difference - rounded) <= ROUNDING_SECONDS
                ):
                    error = (rounded + DAY // 2) % DAY - DAY // 2
                    votes[error].add(number)
                    starts[error].add(real)
    ranked = sorted(votes, key=lambda error: (-len(votes[error]), abs(error), error))
    agreeing = len(votes[ranked[0]]) if ranked else 0
    runner_up = len(votes[ranked[1]]) if len(ranked) > 1 else 0
    evidence = {
        "comparableGames": sum(1 for game in games if game.proven),
        "gamesAgreeingOnClock": agreeing,
        "gamesForAnotherClock": runner_up,
    }
    if (
        agreeing >= max(CLOCK_GAMES, 2 * runner_up)
        and len(starts[ranked[0]]) >= CLOCK_START_TIMES
    ):
        return ranked[0], evidence
    return None, evidence


def _days_asked_for(
    games: Sequence[_Game], channel: str, clock_error: int, *, doubt: bool = False,
) -> dict[int, int]:
    """How many games of this channel ask for each number of days."""

    asked: Counter[int] = Counter()
    for game in games:
        days = set()
        for airing in game.airings:
            if airing.channel != channel:
                continue
            for real in game.doubted if doubt else game.proven:
                difference = real - airing.start - clock_error
                day = round(difference / DAY)
                if abs(day) <= 1 and abs(difference - day * DAY) <= ROUNDING_SECONDS:
                    days.add(day)
        if days:
            # The first showing is the live one; the same hour of the next day
            # is a repeat.
            asked[max(days)] += 1
    return dict(asked)


def _shown_before_played(games: Sequence[_Game], channel: str, shift: int) -> bool:
    return any(
        game.proven and airing.channel == channel
        and airing.start + shift < game.proven[0] - IMPOSSIBLY_EARLY_SECONDS
        for game in games for airing in game.airings
    )


def _channel_shifts(
    games: Sequence[_Game], last_starts: Mapping[str, int], jumped: frozenset[str],
    clock_error: int, time_zone: int,
) -> tuple[dict[str, int], dict[str, int]]:
    """Seconds to add to each channel whose day is proven."""

    def last_day(channel: str, day: int) -> int:
        return (last_starts[channel] + clock_error + day * DAY + time_zone) // DAY

    asked = {
        channel: _days_asked_for(games, channel, clock_error) for channel in last_starts
    }
    confirmed = Counter(
        last_day(channel, next(iter(days))) for channel, days in asked.items()
        if len(days) == 1 and channel not in jumped
    )
    common_last_day = None
    if confirmed:
        day, channels = confirmed.most_common(1)[0]
        if channels >= LAST_DAY_CHANNELS * max(1, confirmed.total() - channels):
            common_last_day = day

    shifts: dict[str, int] = {}
    by_games = 0
    for channel, days in sorted(asked.items()):
        proven = len(days) == 1 and next(iter(days.values())) >= CHANNEL_GAMES
        if proven:
            day = next(iter(days))
        elif common_last_day is not None and channel not in jumped:
            day = common_last_day - last_day(channel, 0)
        else:
            continue
        shift = clock_error + day * DAY
        doubts = _days_asked_for(games, channel, clock_error, doubt=True)
        if day in (0, 1) and set(doubts) <= {day} and not _shown_before_played(
            games, channel, shift
        ):
            shifts[channel] = shift
            by_games += proven
    return shifts, {
        "channelsConfirmingLastDay": max(confirmed.values(), default=0),
        "channelsProvenByOwnGames": by_games,
        "channelsProvenByLastDay": len(shifts) - by_games,
    }


def move_programmes(
    connection: sqlite3.Connection, channels: Iterable[str], seconds: int,
    *, since: int = 0, source_key: str = "epgshare01",
) -> int:
    """Move every programme of these channels; returns the moved rows.

    With ``since`` only the programmes that start then or later are moved.
    """

    channels = sorted(channels)
    # Two steps, so that a moved row never meets one that has yet to move.
    far_away = 10 ** 11
    moved = 0
    for step, first in ((seconds + far_away, since), (-far_away, far_away // 2)):
        moved = sum(
            connection.execute(
                "UPDATE programmes SET start_epoch = start_epoch + ?, stop_epoch = stop_epoch + ? "
                "WHERE source_key = ? AND channel_key = ? AND start_epoch >= ?",
                (step, step, source_key, channel, first),
            ).rowcount for channel in channels
        )
    connection.commit()
    return moved


def _close_jumps(connection: sqlite3.Connection, channel: str) -> int:
    """Undo each jump of a day at a programme that is printed twice.

    The second copy follows the first directly, starts and stops exactly a day
    later, and the listing goes on from it without a gap.
    """

    rows = connection.execute(
        "SELECT start_epoch, stop_epoch, title FROM programmes "
        "WHERE source_key='epgshare01' AND channel_key = ? ORDER BY start_epoch, stop_epoch, title",
        (channel,),
    ).fetchall()
    copies = [
        copy for number, (first, copy) in enumerate(zip(rows, rows[1:]), start=2)
        if copy == (first[0] + DAY, first[1] + DAY, first[2]) and copy[0] > first[1]
        and (number == len(rows) or rows[number][0] == copy[1])
    ]
    for start, stop, title in reversed(copies):
        connection.execute(
            "DELETE FROM programmes WHERE source_key='epgshare01' AND channel_key = ? "
            "AND start_epoch = ? AND stop_epoch = ? AND title = ?",
            (channel, start, stop, title),
        )
        move_programmes(connection, (channel,), -DAY, since=start)
    return len(copies)


def correct_sources(
    connection: sqlite3.Connection, *, watched: Mapping[str, int] = WATCHED_SOURCES,
) -> tuple[dict[str, dict[str, object]], frozenset[str]]:
    """Correct the watched sources as far as the games prove it.

    Returns a public-safe summary per source, and the channels for which nothing
    is proven.  Their schedules are gone; they must not show another day's.
    """

    channels: dict[str, list[str]] = defaultdict(list)
    for (channel,) in connection.execute(
        "SELECT DISTINCT channel_key FROM programmes WHERE source_key='epgshare01'"
    ):
        if source_of(channel) in watched:
            channels[source_of(channel)].append(str(channel))
    jumps = {
        channel: _close_jumps(connection, channel)
        for own in channels.values() for channel in own
    }
    airings = read_airings(connection) if channels else []
    real_starts = _RealStarts(
        airing for airing in airings if airing.source not in watched
    )
    summary: dict[str, dict[str, object]] = {}
    unproven: set[str] = set()
    for source, own in sorted(channels.items()):
        games = [
            _Game(
                airings=game,
                proven=real_starts.of(game[0].teams, SOURCES_FOR_PROOF),
                doubted=real_starts.of(game[0].teams, SOURCES_FOR_DOUBT),
            )
            for game in _different_games(
                airing for airing in airings if airing.source == source
            )
        ]
        clock_error, evidence = _clock_error(games)
        shifts: dict[str, int] = {}
        if clock_error is not None:
            last_starts = {
                channel: connection.execute(
                    "SELECT MAX(start_epoch) FROM programmes "
                    "WHERE source_key='epgshare01' AND channel_key = ?", (channel,),
                ).fetchone()[0] for channel in own
            }
            shifts, by_channel = _channel_shifts(
                games, last_starts,
                frozenset(channel for channel in own if jumps[channel]),
                clock_error, watched[source],
            )
            evidence.update(by_channel)
        for shift in sorted(set(shifts.values()) - {0}):
            move_programmes(
                connection, (channel for channel in own if shifts.get(channel) == shift), shift
            )
        without_proof = [channel for channel in own if channel not in shifts]
        for channel in without_proof:
            connection.execute(
                "DELETE FROM programmes WHERE source_key='epgshare01' AND channel_key = ?",
                (channel,),
            )
        connection.commit()
        unproven.update(without_proof)
        summary[source] = {
            "channels": len(own),
            **evidence,
            "closedDayJumps": sum(jumps[channel] for channel in own),
            "channelsByMinutesAdded": {
                str(shift // 60): count for shift, count in sorted(Counter(shifts.values()).items())
            },
            "channelsWithoutProof": len(without_proof),
        }
    return summary, frozenset(unproven)


__all__ = [
    "Airing",
    "WATCHED_SOURCES",
    "correct_sources",
    "move_programmes",
    "read_airings",
    "source_of",
]
