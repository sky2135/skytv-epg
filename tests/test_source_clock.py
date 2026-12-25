from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_epg_streaming as builder  # noqa: E402
import source_clock  # noqa: E402
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row  # noqa: E402

HOUR = 3600
DAY = 24 * HOUR
MIDNIGHT = 1_798_146_000  # 25 December 2026, 00:00 in Mecca
# Seconds to add to a listing whose only fault is the time zone, and to one
# that also counts its days from one day too early.
RIGHT_DAY = -2 * HOUR
DAY_EARLY = 22 * HOUR

GAMES = {
    "Arsenal vs Chelsea": 15 * HOUR,
    "Leeds vs Everton": 18 * HOUR,
    "Fulham vs Burnley": 21 * HOUR,
    "Miami vs Boston": DAY + 14 * HOUR,
    "Hull City vs Liverpool": DAY + 17 * HOUR,
    "Sunderland vs Derby": DAY + 19 * HOUR,
    "Genoa vs Torino": 2 * DAY + 14 * HOUR,
    "Lazio vs Napoli": 2 * DAY + 17 * HOUR,
}
OTHER_SOURCES = ("uk", "pt", "us", "za", "nz")


def schedule(channel, *games, days=3):
    """Three days without a gap: the games at their real start, shows between them."""

    starts = {MIDNIGHT + GAMES[game]: (MIDNIGHT + GAMES[game] + 2 * HOUR, game) for game in games}
    rows, now, number = [], MIDNIGHT, 0
    while now < MIDNIGHT + days * DAY:
        if now in starts:
            stop, title = starts[now]
        else:
            # A show runs over each midnight but the last.
            number += 1
            stop, title = now + 90 * 60, f"{channel} show {number}"
            stop = min([stop, MIDNIGHT + days * DAY, *(s for s in starts if s > now)])
        rows.append((now, stop, title))
        now = stop
    return rows


class SourceClockTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = builder.create_database(Path(temporary.name) / "test.sqlite")
        self.addCleanup(self.db.close)

    def insert(self, channel, rows):
        self.db.executemany(
            "INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)",
            [("epgshare01", channel, start, stop, title, "", "", "[]", 0, "{}")
             for start, stop, title in rows],
        )

    def listed(self, channel, rows, needs):
        """List these real programmes so that ``needs`` seconds must be added."""

        self.insert(channel, [(start - needs, stop - needs, title) for start, stop, title in rows])

    def others(self, games=GAMES, sources=OTHER_SOURCES):
        for source in sources:
            self.insert(f"Sports.{source}", [
                (MIDNIGHT + GAMES[game], MIDNIGHT + GAMES[game] + 2 * HOUR, game) for game in games
            ])

    def rows(self, channel):
        return self.db.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes WHERE channel_key = ? "
            "ORDER BY start_epoch", (channel,),
        ).fetchall()

    def bein(self):
        """Two channels a day early, two on the right day."""

        real = {
            "One.bein": schedule("One", "Arsenal vs Chelsea", "Miami vs Boston", "Genoa vs Torino"),
            "Two.bein": schedule("Two", "Leeds vs Everton", "Hull City vs Liverpool"),
            "Three.bein": schedule("Three", "Fulham vs Burnley", "Lazio vs Napoli"),
            "Four.bein": schedule("Four", "Sunderland vs Derby"),
        }
        for channel, needs in (
            ("One.bein", DAY_EARLY), ("Two.bein", RIGHT_DAY),
            ("Three.bein", DAY_EARLY), ("Four.bein", RIGHT_DAY),
        ):
            self.listed(channel, real[channel], needs)
        return real

    def test_each_channel_gets_its_own_day(self):
        self.others()
        other_rows = {source: self.rows(f"Sports.{source}") for source in OTHER_SOURCES}
        real = self.bein()
        summary, unproven = source_clock.correct_sources(self.db)
        self.assertEqual(unproven, frozenset())
        for channel, rows in real.items():
            with self.subTest(channel=channel):
                self.assertEqual(self.rows(channel), rows)
        for source, rows in other_rows.items():
            self.assertEqual(self.rows(f"Sports.{source}"), rows)
        self.assertEqual(summary["bein"]["channelsByMinutesAdded"], {"-120": 2, "1320": 2})
        self.assertEqual(summary["bein"]["gamesAgreeingOnClock"], 8)

    def test_channel_without_games_takes_the_day_from_the_common_end(self):
        self.others()
        self.bein()
        news = schedule("News")
        self.listed("News.bein", news, DAY_EARLY)
        films = schedule("Films")
        self.listed("Films.bein", films, RIGHT_DAY)
        summary, unproven = source_clock.correct_sources(self.db)
        self.assertEqual(self.rows("News.bein"), news)
        self.assertEqual(self.rows("Films.bein"), films)
        self.assertEqual(unproven, frozenset())
        self.assertEqual(summary["bein"]["channelsProvenByOwnGames"], 3)
        self.assertEqual(summary["bein"]["channelsProvenByLastDay"], 3)

    def test_programme_printed_twice_no_longer_costs_a_day(self):
        self.others()
        self.bein()
        real = schedule("Twice", "Leeds vs Everton", "Hull City vs Liverpool", "Lazio vs Napoli")
        listed, late = [], 0
        for start, stop, title in real:
            listed.append((start + late, stop + late, title))
            if start < MIDNIGHT + DAY < stop or start < MIDNIGHT + 2 * DAY < stop:
                late += DAY
                listed.append((start + late, stop + late, title))
        self.assertEqual(late, 2 * DAY)
        self.listed("Twice.bein", listed, RIGHT_DAY)
        summary, unproven = source_clock.correct_sources(self.db)
        self.assertEqual(self.rows("Twice.bein"), real)
        self.assertEqual(summary["bein"]["closedDayJumps"], 2)
        self.assertEqual(unproven, frozenset())

    def test_too_few_games_prove_nothing(self):
        self.others(games=("Arsenal vs Chelsea", "Leeds vs Everton", "Fulham vs Burnley"))
        real = self.bein()
        summary, unproven = source_clock.correct_sources(self.db)
        self.assertEqual(unproven, frozenset(real))
        self.assertEqual([self.rows(channel) for channel in real], [[]] * 4)
        self.assertEqual(summary["bein"]["channelsWithoutProof"], 4)
        self.assertEqual(len(self.rows("Sports.uk")), 3)

    def test_two_sources_are_no_proof(self):
        self.others(sources=("uk", "pt"))
        real = self.bein()
        self.assertEqual(source_clock.correct_sources(self.db)[1], frozenset(real))

    def test_one_broadcaster_in_three_countries_is_one_witness(self):
        """25 December 2026: three countries' beIN repeated AS FAR vs Azam FC at noon."""
        self.others(sources=OTHER_SOURCES[:1])
        for country in ("my", "sg", "id"):
            self.insert(f"beIN.Sports.3.{country}", [
                (MIDNIGHT + start, MIDNIGHT + start + 2 * HOUR, game) for game, start in GAMES.items()
            ])
        real = self.bein()
        self.assertEqual(source_clock.correct_sources(self.db)[1], frozenset(real))

    def test_right_listing_stays_as_it_is(self):
        self.others()
        real = {
            channel: schedule(channel, *games) for channel, games in {
                "One.bein": ("Arsenal vs Chelsea", "Miami vs Boston", "Genoa vs Torino"),
                "Two.bein": ("Leeds vs Everton", "Hull City vs Liverpool"),
                "Three.bein": ("Fulham vs Burnley", "Lazio vs Napoli"),
                "News.bein": (),
            }.items()
        }
        for channel, rows in real.items():
            self.insert(channel, rows)
        summary, unproven = source_clock.correct_sources(self.db)
        self.assertEqual({channel: self.rows(channel) for channel in real}, real)
        self.assertEqual(unproven, frozenset())
        self.assertEqual(summary["bein"]["channelsByMinutesAdded"], {"0": 4})

    def test_contradicting_channel_gets_no_guide(self):
        self.others()
        self.bein()
        # The last day is missing, so its end asks for another day than its game.
        self.listed("Short.bein", schedule("Short", "Leeds vs Everton", days=2), RIGHT_DAY)
        # A repeat that would be shown before the game was played.
        late_game = schedule("Repeats")
        late_game[1] = (late_game[1][0], late_game[1][1], "Arsenal vs Chelsea")
        self.listed("Repeats.bein", late_game, RIGHT_DAY)
        _, unproven = source_clock.correct_sources(self.db)
        self.assertEqual(unproven, {"Short.bein", "Repeats.bein"})
        self.assertEqual(self.rows("Short.bein") + self.rows("Repeats.bein"), [])

    def test_first_showing_counts_not_the_repeat_a_day_later(self):
        self.others()
        self.bein()
        real = schedule("Again", "Arsenal vs Chelsea", "Leeds vs Everton")
        real = [
            (start, stop, "Arsenal vs Chelsea")
            if start <= MIDNIGHT + DAY + 15 * HOUR < stop else (start, stop, title)
            for start, stop, title in real
        ]
        repeated = [row for row in real if row[2] == "Arsenal vs Chelsea"]
        self.assertEqual(len(repeated), 2)
        self.listed("Again.bein", real, DAY_EARLY)
        source_clock.correct_sources(self.db)
        self.assertEqual(self.rows("Again.bein"), real)

    def test_daily_programmes_are_no_jump(self):
        for channel, rows in {
            # The same show every evening, with others in between.
            "Daily.bein": [
                (MIDNIGHT + day * DAY + hour * HOUR, MIDNIGHT + day * DAY + (hour + 6) * HOUR,
                 "Evening news" if hour == 18 else f"Show {day} {hour}")
                for day in range(3) for hour in (0, 6, 12, 18)
            ],
            # One programme a day that fills it.
            "Loop.bein": [
                (MIDNIGHT + day * DAY, MIDNIGHT + (day + 1) * DAY, "Test card") for day in range(3)
            ],
        }.items():
            with self.subTest(channel=channel):
                self.insert(channel, rows)
                self.assertEqual(source_clock._close_jumps(self.db, channel), 0)
                self.assertEqual(self.rows(channel), rows)

    def test_moving_never_loses_a_neighbour(self):
        rows = [
            (MIDNIGHT + number * HOUR, MIDNIGHT + (number + 1) * HOUR, "Live") for number in range(5)
        ]
        self.insert("Loop.bein", rows)
        self.insert("Loop.uk", rows)
        self.assertEqual(source_clock.move_programmes(self.db, ["Loop.bein"], HOUR), 5)
        self.assertEqual(
            self.rows("Loop.bein"), [(start + HOUR, stop + HOUR, title) for start, stop, title in rows]
        )
        moved = source_clock.move_programmes(
            self.db, ["Loop.bein"], -30 * 60, since=MIDNIGHT + 4 * HOUR
        )
        self.assertEqual(moved, 2)
        self.assertEqual(
            [start - MIDNIGHT for start, _, _ in self.rows("Loop.bein")],
            [HOUR, 2 * HOUR, 3 * HOUR, 3.5 * HOUR, 4.5 * HOUR],
        )
        self.assertEqual(self.rows("Loop.uk"), rows)

    def test_build_gives_unproven_channels_a_placeholder(self):
        self.others()
        self.bein()
        self.listed("Short.bein", schedule("Short", "Leeds vs Everton", days=2), RIGHT_DAY)
        rows = builder.parse_mapping_csv(_mapping_bytes([
            _mapping_row(server_id="server_1", stream_id=str(number), channel_name=name,
                         category_name="Sports", epg_id=epg_id)
            for number, (name, epg_id) in enumerate((
                ("beIN SPORTS 1", "One.bein"), ("beIN SPORTS 9", "Short.bein"),
                ("Sky Sports", "Sports.uk"),
            ), start=1)
        ]), {"server_1"}, require_enabled_servers=False)
        result = builder.apply_source_clock_corrections(rows, self.db)
        self.assertEqual(result["placeholderRows"], 1)
        self.assertEqual(
            [row.runtime_synthetic_reason for row in rows],
            ["", builder.SOURCE_CLOCK_RUNTIME_REASON, ""],
        )

    def test_an_unproven_channel_keeps_the_listing_of_the_build_before(self):
        self.others()
        self.bein()
        self.listed("Short.bein", schedule("Short", "Leeds vs Everton", days=2), RIGHT_DAY)
        proven = schedule("Short", "Leeds vs Everton")
        rows = builder.parse_mapping_csv(_mapping_bytes([_mapping_row(
            server_id="server_1", stream_id="1", channel_name="beIN SPORTS 9", category_name="Sports",
            epg_id="Short.bein")]), {"server_1"}, require_enabled_servers=False)
        result = builder.apply_source_clock_corrections(
            rows, self.db, now_epoch=MIDNIGHT,
            kept={"Short.bein": [(*programme, "", "", "[]", 0, "{}") for programme in proven]})
        self.assertEqual((result["placeholderRows"], result["bridgedChannels"]), (0, 1))
        self.assertEqual(rows[0].runtime_synthetic_reason, "")
        self.assertEqual(self.rows("Short.bein"), proven)


if __name__ == "__main__":
    unittest.main()
