"""ESPN+ shows Friday's NFL games again on Saturday morning, and the guide called them live."""
import json
import sqlite3
import unittest
from datetime import datetime, timezone

from scripts import build_epg_streaming as runner
from scripts import event_replays, live_sports_feed
from tests.test_build_epg_streaming import _mapping_row, _snapshot_mapping_bytes

HOUR = 3600
# Friday, 25 December 2026, 12:09 PM in New York.
NOW = int(datetime(2026, 12, 25, 17, 9, tzinfo=timezone.utc).timestamp())
# "Rams vs. Seahawks" at 8:15 PM, and again on Saturday at 6 AM.
KICK_OFF = int(datetime(2026, 12, 26, 1, 15, tzinfo=timezone.utc).timestamp())
AGAIN = int(datetime(2026, 12, 26, 11, tzinfo=timezone.utc).timestamp())
ESPN_PLUS = "|NA| USA ESPN+"


def table(*listings):
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE programmes (source_key TEXT, channel_key TEXT, start_epoch INTEGER, stop_epoch INTEGER, "
        "title TEXT, subtitle TEXT, description TEXT, categories_json TEXT, quality INTEGER, details_json TEXT)"
    )
    connection.execute("CREATE TABLE channels (source_key TEXT, channel_key TEXT, source_channel_id TEXT, "
                       "display_name TEXT, icon_url TEXT)")
    connection.executemany(
        "INSERT INTO programmes VALUES ('epgshare01', ?, ?, ?, ?, '', '', ?, 1, '{}')",
        ((channel, int(start), int(start + 3 * HOUR), title, json.dumps(["Sports", channel.partition("-")[0]]))
         for channel, title, start in listings),
    )
    return connection


def announced(name="Football: Rams vs. Seahawks", start=AGAIN):
    channel = live_sports_feed.FeedChannel("33", f"US (ESPN+ 033) | {name}", ESPN_PLUS, "events", (), "event")
    return live_sports_feed.classify_provider_event(channel, name=name, start=start)


def replayed(name="Football: Rams vs. Seahawks", start=AGAIN, *listings):
    game = announced(name, start)
    found, = event_replays.listings_of(table(*listings), [game], first=start - 96 * HOUR, last=start + 96 * HOUR)
    return event_replays.is_replay(game, found)


class ReplayTests(unittest.TestCase):
    TEAM = ("NFL-SeattleSeahawks.us", "Los Angeles Rams at Seattle Seahawks", KICK_OFF)

    def test_the_guides_know_when_the_game_was_played(self):
        self.assertTrue(replayed("Football: Rams vs. Seahawks", AGAIN, self.TEAM))
        self.assertTrue(replayed("Football: Rams vs. Seahawks", AGAIN,
                                 ("SporTV.br", "NFL: Seattle Seahawks x Los Angeles Rams - Ao Vivo", KICK_OFF)))
        self.assertTrue(replayed("Football: Rams vs. Seahawks", AGAIN + 24 * HOUR, self.TEAM))

    def test_without_proof_a_game_stays_live(self):
        self.assertFalse(replayed("Football: Rams vs. Seahawks", AGAIN))
        # One broadcaster's listing is a repeat itself: last season's game, or a wrong hour.
        self.assertFalse(replayed("Football: Rams vs. Seahawks", AGAIN,
                                  ("beIN_SPORTS1_ENGLISH.bein", "Los Angeles Rams vs Seattle Seahawks", KICK_OFF)))
        self.assertFalse(replayed("Football: Rams vs. Cardinals", AGAIN, self.TEAM))
        # Last week's game is no reason either.
        self.assertFalse(replayed("Football: Rams vs. Seahawks", AGAIN, (*self.TEAM[:2], AGAIN - 72 * HOUR)))

    def test_a_game_that_guides_list_at_that_hour_is_live(self):
        self.assertFalse(replayed("Football: Rams vs. Seahawks", AGAIN, self.TEAM, (*self.TEAM[:2], AGAIN + HOUR)))
        # At night two countries may both repeat the game of the evening.
        repeats = [(channel, "NFL: Los Angeles Rams vs. Seattle Seahawks", AGAIN)
                   for channel in ("Canal.NFL.Network.mx", "ESPN2.au")]
        self.assertTrue(replayed("Football: Rams vs. Seahawks", AGAIN, self.TEAM, *repeats))
        self.assertFalse(replayed("Football: Rams vs. Seahawks", AGAIN, *repeats))

    def test_a_second_game_of_the_same_teams_is_live(self):
        women = ("Kayo.au", "Live: WBBL: Sydney Sixers vs Brisbane Heat", KICK_OFF)
        self.assertFalse(replayed("Cricket: Sydney Sixers vs Brisbane Heat", KICK_OFF + 5 * HOUR, women))
        # Basketball and ice hockey teams meet again the next day, football teams don't.
        first = ("NBA-ChicagoBulls.us", "Detroit Pistons at Chicago Bulls", KICK_OFF)
        self.assertTrue(replayed("Basketball: Pistons vs. Bulls", KICK_OFF + 10 * HOUR, first))
        self.assertFalse(replayed("Basketball: Pistons vs. Bulls", KICK_OFF + 24 * HOUR, first))

    def test_no_nfl_game_begins_at_night(self):
        """Last week's games are older than the guide."""
        title = "Football: NFL Football: 2026 Week 15 Houston Texans vs. Kansas City Chiefs"
        self.assertTrue(replayed(title, int(datetime(2026, 12, 25, 10, tzinfo=timezone.utc).timestamp())))
        # London, 9:30 AM in New York.
        self.assertFalse(replayed(title, int(datetime(2026, 12, 25, 14, 30, tzinfo=timezone.utc).timestamp())))
        self.assertFalse(replayed(title, KICK_OFF))


class GuideOfAReplayTests(unittest.TestCase):
    def rows(self):
        names = {
            "33": "US (ESPN+ 033) | Football: Rams vs. Seahawks (Rams vs. Seahawks) (2026-12-26 06:00:00)",
            "36": "US (ESPN+ 036) | Football: Virginia vs. Northwestern (Virginia vs. Northwestern) (2026-12-26 12:00:00)",
        }
        sheet = [
            _mapping_row(server_id="server_3", stream_id=stream_id, channel_name=name, category_name=ESPN_PLUS,
                         epg_id="PPV.EVENTS.Dummy.us", source="dummy", epg_feed="DUMMY_CHANNELS")
            for stream_id, name in names.items()
        ]
        return runner.parse_mapping_csv(_snapshot_mapping_bytes(sheet), {"server_3"}, require_enabled_servers=False)

    def test_live_stays_out_of_its_guide_and_of_the_feed(self):
        rows, connection = self.rows(), table(ReplayTests.TEAM)
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            runner.mark_event_games(rows, connection, now_epoch=NOW),
            {"announcedGames": 2, "replays": ["server_3: Rams vs Seahawks"], "openGames": 0, "startsFound": 0,
             "clocksFound": {}},
        )
        runner.insert_synthetic_guides(connection=connection, rows=rows, window_start=NOW - 24 * HOUR,
                                       window_end=NOW + 48 * HOUR, reference_epoch=NOW)
        titles = {
            row.stream_id: [title for title, in connection.execute(
                "SELECT DISTINCT title FROM programmes WHERE source_key=? ORDER BY start_epoch", (row.source_key,))]
            for row in rows
        }
        self.assertEqual([title.split(":")[0] for title in titles["33"]],
                         ["Next event", "Replay", "No upcoming event announced"])
        self.assertIn("Replay of ", titles["33"][0])
        self.assertIn("Rams vs. Seahawks", titles["33"][1])
        self.assertEqual([title.split(":")[0] for title in titles["36"]],
                         ["Next game", "Live (scheduled)", "No upcoming event announced"])
        candidates = runner.collect_live_sports_candidates(rows=rows, connection=connection, generated_at=NOW)
        self.assertEqual([candidate.channel.stream_id for candidate in candidates], ["36"])


if __name__ == "__main__":
    unittest.main()
