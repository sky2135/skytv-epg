"""Names such as "1pm Panthers at Steelers" give no day, others no time zone. The guides of other channels know it."""
import unittest
from datetime import datetime, timezone

from scripts import build_epg_streaming as runner
from scripts import event_days, event_replays, provider_event_guide
from tests.test_build_epg_streaming import _mapping_row, _snapshot_mapping_bytes
from tests.test_event_replays import announced, table

HOUR = 3600
DAY = 24 * HOUR


def epoch(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


# Saturday, 26 December 2026, 1:35 PM in New York.
NOW = epoch("2026-12-26T18:35")
SUNDAY = epoch("2026-12-27T18:00")
NAME = "NFL  | 11 - 1pm Panthers at Steelers"
TEAM = ("NFL-PittsburghSteelers.us", "Carolina Panthers at Pittsburgh Steelers", SUNDAY)


def found_start(*listings, name=NAME, now=NOW, seen=None, absent=None):
    first, last = event_days.search_window(now=now, seen=seen, absent=absent)
    starts = provider_event_guide.possible_starts(name, first=first, last=last, category="US | NFL")
    listed, = event_replays.listings_of(
        table(*listings), [announced("Football: Panthers vs. Steelers", now)], first=first - DAY, last=last + DAY)
    return event_days.proven_start(starts.get("", ()), listed, now=now)


class ProvenStartTests(unittest.TestCase):
    def test_the_guides_know_the_day(self):
        self.assertEqual(found_start(TEAM), SUNDAY)
        # A station that says "live", and two countries that have the game at that hour.
        self.assertEqual(found_start(("KDKA.us", "NFL Football: Panthers at Steelers (Live)", SUNDAY)), SUNDAY)
        self.assertEqual(found_start(*(
            (channel, "NFL: Carolina Panthers vs. Pittsburgh Steelers", SUNDAY)
            for channel in ("DAZN.1.de", "Kayo.au"))), SUNDAY)

    def test_the_name_has_the_hour(self):
        """ESPN+ writes half an hour less, for the talk before the game."""
        self.assertEqual(found_start((*TEAM[:2], SUNDAY + HOUR // 2)), SUNDAY)
        self.assertIsNone(found_start((*TEAM[:2], SUNDAY + 3 * HOUR)))
        self.assertIsNone(found_start(TEAM, name="NFL  | 11 - 1pm UK Panthers at Steelers"))

    def test_without_proof_the_day_stays_open(self):
        self.assertIsNone(found_start())
        # One broadcaster's listing is a repeat nine times out of ten.
        self.assertIsNone(found_start(("ESPN2.au", "NFL: Carolina Panthers vs. Pittsburgh Steelers", SUNDAY)))
        self.assertIsNone(found_start((TEAM[0], "Baltimore Ravens at Pittsburgh Steelers", SUNDAY)))
        # Played at 8 PM on Thursday, and shown again in two countries at 1 PM on Sunday.
        repeats = [(channel, "NFL: Carolina Panthers vs. Pittsburgh Steelers", SUNDAY)
                   for channel in ("DAZN.1.de", "Kayo.au")]
        self.assertIsNone(found_start((*TEAM[:2], SUNDAY - 65 * HOUR), *repeats))

    def test_of_several_days_the_next_one_counts(self):
        """A series: the same teams at the same hour, day after day."""
        series = [(*TEAM[:2], SUNDAY + day * DAY) for day in (-1, 0, 1)]
        self.assertEqual(found_start(*series), SUNDAY - DAY)  # on since half an hour
        self.assertEqual(found_start(*series, now=NOW + 3 * HOUR), SUNDAY)
        self.assertEqual(found_start(*series, now=SUNDAY + DAY + 5 * HOUR), SUNDAY + DAY)

    def test_the_age_of_the_name_limits_the_days(self):
        yesterday = (*TEAM[:2], SUNDAY - 2 * DAY)
        self.assertEqual(found_start(yesterday), SUNDAY - 2 * DAY)
        # A name that came today is not about the game of yesterday,
        self.assertIsNone(found_start(yesterday, seen=NOW, absent=NOW - 4 * HOUR))
        self.assertEqual(found_start(TEAM, seen=NOW, absent=NOW - 4 * HOUR), SUNDAY)
        # and one that has stood there for eight days is not about the game of tomorrow.
        self.assertIsNone(found_start(TEAM, seen=NOW - 8 * DAY, absent=NOW - 9 * DAY))


class ProvenClockTests(unittest.TestCase):
    LONDON, PARIS = "Europe/London", "Europe/Paris"

    def test_two_games_and_twice_as_many_as_any_other_zone(self):
        for games, clock in (
            (({self.LONDON}, {self.LONDON}), self.LONDON),
            (({self.LONDON}, {self.LONDON, self.PARIS}), self.LONDON),
            (({self.LONDON}, {self.LONDON}, {self.LONDON}, {self.PARIS}, {self.PARIS}), ""),
            (({self.LONDON},), ""), (({self.LONDON}, {self.PARIS}), ""), ((), ""),
        ):
            with self.subTest(games=games):
                self.assertEqual(event_days.proven_clock(games), clock)

    def test_two_zones_with_the_same_hour_count_once(self):
        self.assertNotIn("UTC", event_days.clocks(NOW))
        self.assertIn("UTC", event_days.clocks(epoch("2026-07-01T12:00")))
        for now in (NOW, epoch("2026-07-01T12:00")):
            self.assertIn(self.LONDON, event_days.clocks(now))


class GuideOfAnOpenGameTests(unittest.TestCase):
    def guide(self, *listings, names, category="US | NFL", is_new=False):
        sheet = [
            _mapping_row(server_id="server_2", stream_id=stream_id, channel_name=name, category_name=category,
                         epg_id="PPV.EVENTS.Dummy.us", source="dummy", epg_feed="DUMMY_CHANNELS")
            for stream_id, name in names.items()
        ]
        rows = runner.parse_mapping_csv(_snapshot_mapping_bytes(sheet), {"server_2"}, require_enabled_servers=False)
        for row in rows if is_new else ():
            row.name_seen_epoch, row.name_absent_epoch = NOW, NOW - 6 * HOUR
        connection = table(*listings)
        summary = runner.mark_event_games(rows, connection, now_epoch=NOW)
        runner.insert_synthetic_guides(connection=connection, rows=rows, window_start=NOW - DAY,
                                       window_end=NOW + 3 * DAY, reference_epoch=NOW)
        lines = {
            row.stream_id: connection.execute(
                "SELECT title, min(start_epoch), min(description) FROM programmes WHERE source_key=? "
                "GROUP BY title ORDER BY 2", (row.source_key,)).fetchall() for row in rows
        }
        feed = runner.collect_live_sports_candidates(rows=rows, connection=connection, generated_at=NOW)
        return summary, lines, {candidate.channel.stream_id: candidate.start for candidate in feed}

    def test_the_guide_says_the_day_and_the_feed_has_the_game(self):
        summary, lines, feed = self.guide(TEAM, names={
            "11": NAME, "12": "NFL  | 12 - 1pm Browns at Ravens", "18": "NFL  | 18 -",
        })
        self.assertEqual(summary, {"announcedGames": 0, "replays": [], "openGames": 2, "startsFound": 1,
                                   "clocksFound": {}})
        self.assertEqual(
            [line[0] for line in lines["11"]],
            ["Next game: Panthers at Steelers on Dec 27, 2026 1:00 PM EST", "Live (scheduled): Panthers at Steelers",
             "No upcoming event announced"])
        self.assertEqual(lines["11"][1][1], SUNDAY)
        for _title, _start, description in lines["11"][:2]:
            self.assertIn("the rest is from the guides of other channels.", description)
        self.assertEqual([line[0] for line in lines["12"]], ["Browns at Ravens (1 PM, date not given)"])
        self.assertEqual(feed, {"11": SUNDAY})

    def test_a_game_of_yesterday_is_over(self):
        _summary, lines, feed = self.guide((*TEAM[:2], SUNDAY - 2 * DAY), names={"11": NAME})
        now = [title for title, start, _ in lines["11"] if start <= NOW]
        self.assertEqual(now[-1], "No upcoming event announced")
        self.assertEqual(feed, {"11": SUNDAY - 2 * DAY})

    # A list of server 2 on 26 December 2026. Other channels had 5 of its 35 games.
    EFL = {
        "21": "EFL01: (CH) Bolton 12:30 Burnley 27/12", "22": "EFL03: (CH) Blackburn 15:00 Birmingham 27/12",
        "23": "EFL35: (L2) Shrewsbury 15:00 Swindon 27/12",
    }
    BOLTON = ("SkySportsFootball.uk", "Live EFL: Bolton Wanderers v Burnley", epoch("2026-12-27T12:30"))
    BLACKBURN = ("SkySportsMix.uk", "Live EFL: Blackburn Rovers v Birmingham City", epoch("2026-12-27T15:00"))

    def test_two_games_tell_the_time_zone_of_their_list(self):
        summary, lines, feed = self.guide(
            self.BOLTON, self.BLACKBURN, names=self.EFL, category="LIVE | EFL Events", is_new=True)
        self.assertEqual(summary["clocksFound"], {"server_2 / LIVE | EFL Events / efl": "Europe/London"})
        self.assertEqual(summary["startsFound"], 3)
        self.assertEqual(
            [line[0] for line in lines["23"]],
            ["Next game: (L2) Shrewsbury vs Swindon on Dec 27, 2026 10:00 AM EST",
             "Live (scheduled): (L2) Shrewsbury vs Swindon", "No upcoming event announced"])
        self.assertEqual(feed, {"21": self.BOLTON[2], "22": self.BLACKBURN[2], "23": self.BLACKBURN[2]})

    def test_the_stamps_of_a_service_that_nobody_listed(self):
        """They have the year, so it doesn't matter how long they have stood there."""
        _summary, _lines, feed = self.guide(self.BOLTON, self.BLACKBURN, category="LIVE | XYZ", names={
            "31": "XYZ SPORT 01 | Bolton vs Burnley (2026-12-27 13:30:00)",
            "32": "XYZ SPORT 02 | Blackburn vs Birmingham (2026-12-27 16:00:00)",
            "33": "XYZ SPORT 03 | Shrewsbury vs Swindon (2026-12-28 16:00:00)",
        })
        self.assertEqual(feed, {"31": self.BOLTON[2], "32": self.BLACKBURN[2], "33": self.BLACKBURN[2] + DAY})

    def test_without_the_zone_the_guide_gives_the_words_of_the_provider(self):
        for listings in ((), (self.BOLTON,), (self.BOLTON, (*self.BLACKBURN[:2], self.BLACKBURN[2] - HOUR))):
            with self.subTest(listings=len(listings)):
                summary, lines, feed = self.guide(
                    *listings, names=self.EFL, category="LIVE | EFL Events", is_new=True)
                self.assertEqual((summary["clocksFound"], feed), ({}, {}))
                self.assertEqual([line[0] for line in lines["23"]], ["(L2) Shrewsbury vs Swindon (27/12 15:00)"])

    def test_a_game_whose_day_may_be_of_another_year_needs_its_own_proof(self):
        """Nobody knows how long these names have stood there."""
        _summary, lines, feed = self.guide(self.BOLTON, self.BLACKBURN, names=self.EFL, category="LIVE | EFL Events")
        self.assertEqual(feed, {"21": self.BOLTON[2], "22": self.BLACKBURN[2]})
        self.assertEqual([line[0] for line in lines["23"]], ["(L2) Shrewsbury vs Swindon (27/12 15:00)"])


if __name__ == "__main__":
    unittest.main()
