from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import live_sports_feed as feed  # noqa: E402

NOW = 1_797_524_154  # 2026-12-17T16:15:54Z
HOUR = 3600

SKY = feed.FeedChannel("101", "UK: SKY SPORTS MAIN EVENT FHD", "UK SPORTS", "sports", ("soccer",), "linear")
TNT = feed.FeedChannel("202", "TNT SPORT 1 HD", "UK SPORTS", "sports", ("multi_sport",), "linear")
ESPN = feed.FeedChannel("303", "US| ESPN 4K", "USA SPORTS", "sports", ("multi_sport",), "linear")
BBC = feed.FeedChannel("404", "UK: BBC ONE HD", "UK", "entertainment", (), "linear")
NEWS = feed.FeedChannel("505", "UK: SKY SPORTS NEWS FHD", "UK SPORTS", "sports", (), "linear")
ESPN_PLUS = feed.FeedChannel(
    "606", "US (ESPN+ 061) | Los Angeles Kings vs. Pittsburgh Penguins", "|NA| USA ESPN+",
    "events", ("baseball",), "event",
)


def programme(title: str, *, subtitle: str = "", start: int = NOW - HOUR, minutes: int = 120,
              categories: list[str] | None = None, **extra) -> dict:
    row = {
        "start": start, "stop": start + minutes * 60, "title": title,
        "sourceType": "epgshare", "categories": categories or [],
    }
    if subtitle:
        row["subtitle"] = subtitle
    row.update(extra)
    return row


def classify(row: dict, channel: feed.FeedChannel = SKY, **kwargs):
    return feed.classify_guide_programme(row, channel, reference_epoch=NOW, **kwargs)


class LiveMarkerTests(unittest.TestCase):
    def test_live_prefix_and_suffix_markers(self) -> None:
        self.assertEqual(feed.strip_live_marker("Live: Cyclocross"), ("Cyclocross", True))
        self.assertEqual(feed.strip_live_marker("LIVE EFL Cup"), ("EFL Cup", True))
        self.assertEqual(
            feed.strip_live_marker("Al Hilal x Abha - Ao Vivo"), ("Al Hilal x Abha", True)
        )
        self.assertEqual(feed.strip_live_marker("Lively Debate"), ("Lively Debate", False))
        self.assertEqual(feed.strip_live_marker("NFL Live"), ("NFL Live", False))


class MatchupParsingTests(unittest.TestCase):
    def test_common_separators(self) -> None:
        self.assertEqual(feed.parse_matchup("Arsenal v Chelsea")[:2], ("Arsenal", "Chelsea"))
        self.assertEqual(feed.parse_matchup("Real Sociedad vs. Getafe")[:2], ("Real Sociedad", "Getafe"))
        self.assertEqual(feed.parse_matchup("Santos x Botafogo")[:2], ("Santos", "Botafogo"))
        self.assertEqual(
            feed.parse_matchup("Crewe Alexandra v Salford City (Kick-off 8.00pm)")[:2],
            ("Crewe Alexandra", "Salford City"),
        )

    def test_context_and_commas(self) -> None:
        home, away, context = feed.parse_matchup("1st Test Day 1: SA v ENG")
        self.assertEqual((home, away, context), ("SA", "ENG", "1st Test Day 1"))
        self.assertEqual(
            feed.parse_matchup("South Africa vs India, 1st T20I; Twenty20 Cricket")[:2],
            ("South Africa", "India"),
        )
        self.assertEqual(
            feed.parse_matchup(
                "TATA Indian Premier League 2026 - M74: Final - Royal Challengers Bengaluru vs Gujarat Titans"
            )[:2],
            ("Royal Challengers Bengaluru", "Gujarat Titans"),
        )

    def test_at_only_with_us_context_and_dash_only_when_allowed(self) -> None:
        self.assertIsNone(feed.parse_matchup("Seattle Storm at Los Angeles Sparks"))
        self.assertEqual(
            feed.parse_matchup("Seattle Storm at Los Angeles Sparks", allow_at=True)[:2],
            ("Seattle Storm", "Los Angeles Sparks"),
        )
        self.assertIsNone(feed.parse_matchup("Boston Bruins - St. Louis Blues"))
        self.assertEqual(
            feed.parse_matchup("Boston Bruins - St. Louis Blues", allow_dash=True)[:2],
            ("Boston Bruins", "St. Louis Blues"),
        )
        self.assertIsNone(
            feed.parse_matchup("Finais - Dushanbe, Tajiquistão", allow_dash=True)
        )

    def test_brackets_inside_brackets_are_left_out(self) -> None:
        self.assertEqual(
            feed.parse_matchup("Basketball: Spurs vs. Knicks (Spurs vs. Knicks (Main Feed))")[:2],
            ("Spurs", "Knicks"),
        )

    def test_same_teams(self) -> None:
        for first, second in (
            (("San Antonio", "New York"), ("Spurs", "Knicks")),
            (("Philadelphia", "LA Lakers"), ("Lakers", "76ers")),
        ):
            self.assertFalse(feed.same_teams(first, second))
        for first, second in (
            (("San Antonio", "New York"), ("New York Knicks", "San Antonio Spurs")),
            (("Spurs", "Knicks"), ("New York Knicks", "San Antonio Spurs")),
            (("Spurs", "Everton"), ("Everton", "Tottenham Hotspur")),
            (("Philadelphia", "LA Lakers"), ("Los Angeles Lakers", "Philadelphia 76ers")),
            (("NY Knicks", "Miami"), ("New York Knicks", "Miami Heat")),
        ):
            with self.subTest(first=first, second=second):
                self.assertTrue(feed.same_teams(first, second))
                self.assertTrue(feed.team_words(*first) & feed.team_words(*second))

    def test_listed_teams_leaves_shows_out(self) -> None:
        self.assertEqual(feed.listed_teams("Live EFL Cup", "Fleetwood v Everton"), ("Fleetwood", "Everton"))
        self.assertEqual(feed.listed_teams("Denver Broncos @ Las Vegas Raiders", "NFL"),
                         ("Denver Broncos", "Las Vegas Raiders"))
        self.assertIsNone(feed.listed_teams("Arsenal v Chelsea Highlights"))
        self.assertIsNone(feed.listed_teams("Al Hassad"))

    def test_multi_game_hub_needs_a_featured_game(self) -> None:
        self.assertIsNone(feed.parse_matchup("NHL: DET vs. PHI • SEA vs. PIT"))
        home, away, context = feed.parse_matchup("NHL: ANA vs. MIN • CAR vs. COL (ANA vs. MIN )")
        self.assertEqual((home, away, context), ("ANA", "MIN", "NHL"))


class SportDetectionTests(unittest.TestCase):
    def test_ordered_rules(self) -> None:
        cases = {
            "Premier League Darts": "darts",
            "Live 1st Test Day 2: SA v ENG": "cricket",
            "College Football": "american_football",
            "NCAA Men's Basketball": "basketball",
            "Hockey: Kraken vs Penguins": "ice_hockey",
            "UEFA Conference League": "soccer",
            "Sky Racing 2 Late Night": "horse_racing",
            "Men's Alpine Skiing World Cup": "winter_sports",
            "Bundesliga": "soccer",
        }
        for text, sport in cases.items():
            with self.subTest(text=text):
                self.assertEqual(feed.detect_sport(text), sport)


class GuideClassificationTests(unittest.TestCase):
    def test_live_marked_matchup_from_subtitle(self) -> None:
        candidate = classify(programme("Live EFL Cup", subtitle="Fleetwood Town v Everton (Kick-off 8.00pm)"))
        self.assertIsNotNone(candidate)
        self.assertEqual((candidate.home, candidate.away), ("Fleetwood Town", "Everton"))
        self.assertEqual(candidate.league, "EFL Cup")
        self.assertEqual(candidate.sport, "soccer")
        self.assertEqual(candidate.evidence, "guide_live_title")
        self.assertTrue(candidate.guide_confirmed)

    def test_xmltv_live_flag_is_strongest(self) -> None:
        candidate = classify(programme("NFL Football", broadcastType=["live"], categories=["Sports"]), ESPN)
        self.assertEqual(candidate.evidence, "guide_live_flag")
        self.assertEqual(candidate.sport, "american_football")

    def test_live_title_without_event_structure_is_a_show(self) -> None:
        for title in (
            "Live: SportsCenter", "Live: Get Up", "Live: The Premier League Show",
            "Live: NBA Today", "Live: Sky Sports FC", "NFL Live", "Live: NFL Live",
        ):
            with self.subTest(title=title):
                self.assertIsNone(classify(programme(title, categories=["Sports"]), ESPN))

    def test_replays_highlights_and_magazines_are_excluded(self) -> None:
        for title, subtitle in (
            ("EFL Cup Highlights", "Liverpool v Bournemouth"),
            ("Retro League One", "Charlton Athletic v Sunderland"),
            ("Classic Premier League", "Arsenal v Chelsea"),
            ("Arsenal v Chelsea (R)", ""),
            ("Arsenal v Chelsea Replay", ""),
            ("Live: Arsenal v Chelsea Rewind", ""),
            ("UEFA Europa League Magazine", ""),
            ("VT - Santos x Botafogo", ""),
            ("NBA Hawks Post Game", ""),
            ("Live: Pre-Match Build-Up", "Arsenal v Chelsea"),
        ):
            with self.subTest(title=title):
                self.assertIsNone(classify(programme(title, subtitle=subtitle, broadcastType=["live"])))

    def test_previously_shown_and_old_seasons_are_excluded(self) -> None:
        self.assertIsNone(classify(programme("Arsenal v Chelsea", broadcastType=["previously-shown"])))
        self.assertIsNone(classify(programme("Arsenal v Chelsea", previouslyShown={})))
        self.assertIsNone(classify(programme("PL Greatest Games: Newc v Arsenal '11")))
        self.assertIsNone(classify(programme("Live: 2025 Asia Cup: India v Pakistan")))
        self.assertIsNone(classify(programme("Arsenal v Chelsea", date="20240101")))
        self.assertIsNotNone(classify(programme("Live: Premier League 2026/27: Arsenal v Chelsea")))

    def test_inferred_matchup_needs_sports_channel_length_and_no_repeat(self) -> None:
        row = programme("Real Sociedad vs Getafe", minutes=120)
        candidate = classify(row)
        self.assertEqual(candidate.evidence, "guide_schedule")
        self.assertIsNone(classify(row, repeated=True))
        self.assertIsNone(classify(programme("Real Sociedad vs Getafe", minutes=30)))
        self.assertIsNone(classify(row, BBC))
        # A live title on a general channel is still a sports event.
        self.assertIsNotNone(classify(programme("Live: FA Cup", subtitle="Arsenal v Chelsea"), BBC))

    def test_news_channels_and_synthetic_rows_are_ignored(self) -> None:
        self.assertIsNone(classify(programme("Live: EFL Cup", subtitle="Arsenal v Chelsea"), NEWS))
        self.assertIsNone(classify(programme("Live: EFL Cup", subtitle="Arsenal v Chelsea", sourceType="synthetic")))
        self.assertIsNone(classify(programme("Next game: Storm at Sparks at 05/09/2027 06:00 PM EDT")))

    def test_repeated_airings(self) -> None:
        rows = [
            programme("Arsenal v Chelsea", start=NOW - 10 * HOUR),
            programme("Live: Arsenal v Chelsea", start=NOW),
            programme("Spurs v Everton", start=NOW),
        ]
        self.assertEqual(feed.repeated_airings(rows), {1})


class ProviderEventTests(unittest.TestCase):
    def test_provider_game_uses_sport_from_name_not_slot_metadata(self) -> None:
        candidate = feed.classify_provider_event(
            ESPN_PLUS, name="NHL: Los Angeles Kings vs. Pittsburgh Penguins", start=NOW + HOUR,
        )
        self.assertEqual(candidate.sport, "ice_hockey")
        self.assertEqual(candidate.league, "NHL")
        self.assertEqual(candidate.evidence, "provider_schedule")
        self.assertFalse(candidate.guide_confirmed)
        self.assertEqual(candidate.stop - candidate.start, feed._DEFAULT_PROVIDER_SECONDS["ice_hockey"])

    def test_provider_shows_and_undated_slots_are_rejected(self) -> None:
        for name in ("The Point", "Football: LSU Football Press Conference", "NFL Network: NFL Live",
                     "Thu 12/17 the Rich Eisen Show"):
            with self.subTest(name=name):
                self.assertIsNone(feed.classify_provider_event(ESPN_PLUS, name=name, start=NOW))
        self.assertIsNone(feed.classify_provider_event(ESPN_PLUS, name="Kings vs Penguins", start=None))

    def test_explicit_end_is_kept(self) -> None:
        candidate = feed.classify_provider_event(
            ESPN_PLUS, name="Kings vs Penguins", start=NOW, explicit_stop=NOW + 2 * HOUR,
        )
        self.assertEqual(candidate.stop, NOW + 2 * HOUR)


class FeedBuildTests(unittest.TestCase):
    def _feed(self, candidates):
        return feed.build_feed(server_id="server_1", generated_at=NOW, candidates=candidates)

    def test_same_game_across_channels_is_one_event(self) -> None:
        candidates = [
            classify(programme("Live 1st Test Day 1: SA v ENG", start=NOW - HOUR, minutes=480,
                               categories=["Sports", "Cricket"])),
            classify(programme("Live Test Cricket", subtitle="South Africa v England",
                               start=NOW - HOUR + 15 * 60, minutes=480), TNT),
            classify(programme("Live: Arsenal v Chelsea", start=NOW + 2 * HOUR), ESPN),
        ]
        result = self._feed(candidates)
        self.assertEqual(len(result["events"]), 2)
        cricket = result["events"][0]
        self.assertEqual(cricket["sport"], "cricket")
        self.assertEqual(cricket["status"], "live")
        self.assertEqual({channel["streamId"] for channel in cricket["channels"]}, {"101", "202"})
        self.assertEqual(result["events"][1]["status"], "upcoming")
        self.assertEqual(result["counts"], {"live": 1, "upcoming": 1, "ended": 0})

    def test_abbreviated_and_shortened_team_names_merge(self) -> None:
        first = classify(programme("Live EFL", subtitle="West Brom v Sheff Utd", start=NOW + HOUR))
        second = classify(programme("Live EFL", subtitle="West Bromwich Albion v Sheffield United",
                                    start=NOW + HOUR), TNT)
        self.assertEqual(len(self._feed([first, second])["events"]), 1)

    def test_different_games_or_times_stay_separate(self) -> None:
        first = classify(programme("Live: Arsenal v Chelsea", start=NOW))
        other_game = classify(programme("Live: Arsenal v Everton", start=NOW), TNT)
        later = classify(programme("Live: Arsenal v Chelsea", start=NOW + 20 * HOUR), TNT)
        self.assertEqual(len(self._feed([first, other_game, later])["events"]), 3)

    def test_guide_and_provider_copies_merge_and_guide_leads(self) -> None:
        guide = classify(programme("Live: NHL Hockey", subtitle="Los Angeles Kings vs Pittsburgh Penguins",
                                   start=NOW + HOUR, minutes=180), ESPN)
        provider = feed.classify_provider_event(
            ESPN_PLUS, name="Los Angeles Kings vs. Pittsburgh Penguins", start=NOW + HOUR + 600,
        )
        event = self._feed([provider, guide])["events"][0]
        self.assertTrue(event["guideConfirmed"])
        self.assertTrue(event["guideLive"])
        self.assertEqual(event["start"], NOW + HOUR)
        self.assertEqual([channel["streamId"] for channel in event["channels"]], ["303", "606"])
        self.assertEqual([channel["guideConfirmed"] for channel in event["channels"]], [True, False])
        self.assertEqual(event["channels"][0]["quality"], "4K")
        self.assertEqual((event["home"], event["away"]), ("Los Angeles Kings", "Pittsburgh Penguins"))

    def test_window_and_ordering(self) -> None:
        candidates = [
            classify(programme("Live: Arsenal v Chelsea", start=NOW + 3 * HOUR)),
            classify(programme("Live: Spurs v Everton", start=NOW - 5 * HOUR)),  # ended 3h ago
            classify(programme("Live: Leeds v Burnley", start=NOW - HOUR, minutes=60)),  # just ended
            classify(programme("Live: Hull v Stoke", start=NOW - 30 * 60), TNT),
            classify(programme("Live: Derby v Luton", start=NOW + 31 * HOUR), TNT),
        ]
        result = self._feed(candidates)
        self.assertEqual(
            [(event["title"], event["status"]) for event in result["events"]],
            [("Hull vs Stoke", "live"), ("Arsenal vs Chelsea", "upcoming"), ("Leeds vs Burnley", "ended")],
        )
        self.assertEqual(result["windowStart"], NOW - feed.PAST_WINDOW_SECONDS)
        self.assertEqual(result["windowEnd"], NOW + feed.FUTURE_WINDOW_SECONDS)

    def test_event_ids_are_stable_and_order_independent(self) -> None:
        one = classify(programme("Live: Arsenal v Chelsea", start=NOW + HOUR))
        two = classify(programme("Live: Chelsea v Arsenal", start=NOW + HOUR + 300))
        first = self._feed([one])["events"][0]["id"]
        self.assertEqual(first, self._feed([two])["events"][0]["id"])
        self.assertRegex(first, r"^ev_[0-9a-f]{20}$")


    def test_same_title_at_another_time_is_another_game(self) -> None:
        candidates = [
            classify(programme("Live: NBA Basketball", start=NOW + hours * HOUR, minutes=150,
                               categories=["Basketball"]), ESPN)
            for hours in (0, 3, 6)
        ]
        events = self._feed(candidates)["events"]
        self.assertEqual([event["start"] for event in events], [NOW, NOW + 3 * HOUR, NOW + 6 * HOUR])
        self.assertEqual(len({event["id"] for event in events}), 3)

    def test_best_supported_of_two_times_is_the_game(self) -> None:
        def listing(start: int, stream: str) -> feed.Candidate:
            channel = feed.FeedChannel(stream, f"Sport {stream}", "SPORTS", "sports", ("basketball",), "linear")
            return classify(programme("New York Knicks vs San Antonio Spurs", start=start, minutes=150), channel)

        # One channel lists the game at a wrong time, before two others.
        events = self._feed([
            listing(NOW, "1"), listing(NOW + 3 * HOUR, "2"), listing(NOW + 3 * HOUR, "3"),
        ])["events"]
        self.assertEqual([(event["start"], len(event["channels"])) for event in events],
                         [(NOW + 3 * HOUR, 2)])


class RepeatTests(unittest.TestCase):
    """Christmas Day 2026: a game was on again the next morning as a new game."""

    TIP_OFF = NOW + HOUR

    @staticmethod
    def _channel(number: int, name: str, schedule: str) -> feed.FeedChannel:
        return feed.FeedChannel(str(number), name, "SPORTS", "sports", (), "linear", schedule)

    def _times(self, *listings: tuple[str, str, float]) -> list[tuple[str, int, float]]:
        """[(title, channels, hours after the tip-off)] of the published events."""
        candidates = [
            classify(programme(title, start=int(self.TIP_OFF + hours * HOUR), minutes=150),
                     self._channel(number, f"Sport {number}", schedule))
            for number, (title, schedule, hours) in enumerate(listings)
        ]
        self.assertNotIn(None, candidates)
        payload = feed.build_feed(server_id="server_1", generated_at=NOW, candidates=candidates)
        feed.validate_feed(payload)
        return [(event["title"], len(event["channels"]), (event["start"] - self.TIP_OFF) / HOUR)
                for event in payload["events"]]

    def test_next_mornings_repeat_is_not_a_new_game(self) -> None:
        self.assertEqual(self._times(
            ("Live: NBA: San Antonio Spurs @ New York Knicks", "NBA.TV.HD.us2", 0),
            ("NBA Basketball: San Antonio Spurs vs New York Knicks", "ESPN.us2", 0),
            ("NBA: New York Knicks x San Antonio Spurs", "SPORT.TV2.HD.pt", 14.5),
            ("NBA: San Antonio vs New York", "ESPN2.au", 19),
        ), [("San Antonio Spurs vs New York Knicks", 2, 0)])

    def test_next_game_of_a_series_stays(self) -> None:
        series = (("MLB: Mets vs Braves", "SNY.us2", 0), ("MLB: Mets vs Braves", "SNY.us2", 24))
        self.assertEqual([hours for *_, hours in self._times(*series)], [0, 24])
        # ... and other sports only have one the next day when a guide calls it live.
        soccer = [("Soccer: Real Sociedad vs Getafe", f"{name}.uk", 0) for name in ("A", "B", "C")]
        self.assertEqual(self._times(*soccer, ("Soccer: Getafe vs Real Sociedad", "D.pt", 24)),
                         [("Real Sociedad vs Getafe", 3, 0)])
        self.assertEqual(len(self._times(*soccer, ("Live: Soccer: Getafe vs Real Sociedad", "D.pt", 24))), 2)

    def test_a_game_that_is_only_repeated_is_left_out(self) -> None:
        often = [("LaLiga: Celta vs Atletico de Madrid", schedule, hours)
                 for schedule, hours in (("Premier.uk", 0), ("Now.hk", 3), ("beIN.ae", 23.5))]
        self.assertEqual(self._times(*often), [])
        self.assertEqual(len(self._times(*often[:2])), 1)
        # Two streams, or two lists of one channel, are still one guide ...
        twins = [("LaLiga: Celta vs Atletico de Madrid", schedule, 0)
                 for schedule in ("Premier.uk", "Premier.HD.uk")]
        self.assertEqual(self._times(*often, *twins), [])
        # ... but two broadcasters at once show a real game.
        self.assertEqual([hours for *_, hours in self._times(*often, ("LaLiga: Celta vs Atletico de Madrid", "DAZN.es", 3))], [3])

    def test_football_is_one_family(self) -> None:
        """Dubai's list says "football", which its category took for Australia's."""
        self.assertEqual(self._times(
            ("Live: Soccer: Western Sydney Wanderers vs Newcastle Jets", "FoxSports.au", 0),
            ("AFL: Western Sydney Wanderers vs Newcastle Jets", "Dubai.Sports.ae", 0.2),
        ), [("Western Sydney Wanderers vs Newcastle Jets", 2, 0)])

    def test_away_team_first_is_a_repeat_too(self) -> None:
        airings = [programme(title, start=NOW + hours * HOUR, categories=["NHL"])
                   for title, hours in (("Toronto at Detroit", 0), ("Toronto at Detroit", 12))]
        self.assertEqual(feed.repeated_airings(airings), {1})


class SportOfTeamsTests(unittest.TestCase):
    """Names of two teams say nothing about the sport; another listing may."""

    BEIN_TENNIS = feed.FeedChannel("701", "beIN Sport English 1 4k", "SPORTS | TENNIS", "sports", ("tennis",), "linear")
    BEIN = feed.FeedChannel("702", "beIN SPORTS 1", "SPORTS | BEIN", "sports", (), "linear")

    def _sports(self, *listings) -> list[str]:
        return [candidate.sport for candidate in feed.settle_sports(listings)]

    def _named(self, title: str, category: str, start: int = NOW) -> feed.Candidate:
        return classify(programme(title, start=start, minutes=150, categories=[category]), ESPN)

    def test_listing_at_the_same_time_names_the_sport(self) -> None:
        game = programme("Oklahoma City vs Minnesota", minutes=150, start=NOW)
        named = self._named("Oklahoma City Thunder vs Minnesota Timberwolves", "Basketball")
        self.assertEqual(
            self._sports(classify(game, self.BEIN_TENNIS), classify(game, self.BEIN), named),
            ["basketball"] * 3,
        )
        # Without that listing only the channel is left.
        self.assertEqual(
            self._sports(classify(game, self.BEIN_TENNIS), classify(game, self.BEIN)),
            ["tennis", "other"],
        )

    def test_listing_at_another_time_only_removes_a_wrong_sport(self) -> None:
        repeat = programme("Oklahoma City vs Minnesota", minutes=150, start=NOW + 9 * HOUR)
        named = self._named("Oklahoma City Thunder vs Minnesota Timberwolves", "Basketball")
        self.assertEqual(
            self._sports(classify(repeat, self.BEIN_TENNIS), classify(repeat, self.BEIN), named)[:2],
            ["other", "other"],
        )

    def test_disagreeing_listings_leave_the_sport_open(self) -> None:
        game = programme("Arsenal vs Chelsea", minutes=120, start=NOW)
        soccer = self._named("Arsenal vs Chelsea", "Soccer")
        cricket = self._named("Arsenal vs Chelsea", "Cricket")
        self.assertEqual(self._sports(classify(game, self.BEIN_TENNIS), soccer, cricket)[0], "other")

    def test_named_sport_is_never_changed(self) -> None:
        self.assertEqual(
            self._sports(self._named("Arsenal vs Chelsea", "Basketball"), self._named("Arsenal vs Chelsea", "Soccer")),
            ["basketball", "soccer"],
        )


class PublicationTests(unittest.TestCase):
    def test_write_feed_reports_manifest_fields(self) -> None:
        result = feed.build_feed(
            server_id="server_2", generated_at=NOW,
            candidates=[classify(programme("Live: Arsenal v Chelsea"))],
        )
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "EPG" / "server_2_live_sports.json"
            fields = feed.write_feed(path, result)
            payload = path.read_bytes()
        self.assertEqual(fields["liveSportsFile"], "server_2_live_sports.json")
        self.assertEqual(fields["liveSportsSha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(fields["liveSportsEvents"], 1)
        self.assertEqual(json.loads(payload)["events"][0]["channels"][0]["name"], SKY.name)

    def test_validation_rejects_urls_and_bad_events(self) -> None:
        url_channel = feed.FeedChannel("1", "http://provider.example/live/user/pass/1.ts", genre="sports")
        bad = feed.build_feed(
            server_id="server_1", generated_at=NOW,
            candidates=[classify(programme("Live: Arsenal v Chelsea"), url_channel)],
        )
        with self.assertRaises(ValueError):
            feed.validate_feed(bad)
        with self.assertRaises(ValueError):
            feed.validate_feed({"schemaVersion": 2, "kind": feed.FEED_KIND, "events": []})


class BuilderIntegrationTests(unittest.TestCase):
    def test_collects_real_guide_and_provider_events(self) -> None:
        import build_epg_streaming as runner

        connection = runner.sqlite3.connect(":memory:")
        connection.execute(
            "CREATE TABLE programmes (source_key TEXT, channel_key TEXT, start_epoch INTEGER, "
            "stop_epoch INTEGER, title TEXT, subtitle TEXT, description TEXT, categories_json TEXT, "
            "quality INTEGER, details_json TEXT)"
        )
        rows_sql = [
            ("epgshare01", "Sky.Main.uk", NOW - HOUR, NOW + HOUR, "Live EFL Cup", "Fleetwood Town v Everton",
             "", "[]", 1, "{}"),
            ("epgshare01", "Sky.Main.uk", NOW + HOUR, NOW + 2 * HOUR, "EFL Cup Highlights",
             "Liverpool v Bournemouth", "", "[]", 1, "{}"),
        ]
        connection.executemany("INSERT INTO programmes VALUES (?,?,?,?,?,?,?,?,?,?)", rows_sql)

        def metadata(genre: str, sports: list[str], role: str):
            return runner.ChannelMetadata(
                region="europe", countries=["GB"], primary_language="en", languages=["en"],
                genre=genre, subgenres=[], sports=sports, religions=[], audiences=["general"],
                content_rating="general", channel_role=role, tags=[], status="auto",
                source="test", confidence=0.9, locked=False,
            )

        def mapping_row(stream_id: str, name: str, category: str, *, source: str, epg_id: str, meta):
            return runner.MappingRow(
                row_number=1, server_id="server_3", server_label="Server 3", stream_id=stream_id,
                enabled=True, channel_name=name, canonical_name=name, category_id="1",
                category_name=category, channel_number="", action="APPROVED",
                requested_source=source, effective_source=source, epg_feed="ALL_SOURCES1",
                epg_id=epg_id, logo_url="", sort_priority=1000, reason="", notes="", metadata=meta,
            )

        rows = [
            mapping_row("10", "UK: SKY SPORTS MAIN EVENT", "UK SPORTS", source="epgshare01",
                        epg_id="Sky.Main.uk", meta=metadata("sports", ["soccer"], "linear")),
            mapping_row("20", "US (ESPN+ 061) | NHL: Kings vs. Penguins (2026-12-17 19:00:00)",
                        "|NA| USA ESPN+", source="dummy", epg_id="PPV.EVENTS.Dummy.us",
                        meta=metadata("events", ["baseball"], "event")),
        ]
        rows = [row for row in rows if row.runtime_eligible]
        self.assertEqual(len(rows), 2)
        candidates = runner.collect_live_sports_candidates(
            rows=rows, connection=connection, generated_at=NOW,
        )
        by_stream = {candidate.channel.stream_id: candidate for candidate in candidates}
        self.assertEqual(set(by_stream), {"10", "20"})
        self.assertEqual(by_stream["10"].title, "Fleetwood Town vs Everton")
        self.assertEqual(by_stream["20"].sport, "ice_hockey")
        self.assertEqual(by_stream["20"].evidence, "provider_schedule")
        self.assertIsInstance(connection, sqlite3.Connection)


if __name__ == "__main__":
    unittest.main()
