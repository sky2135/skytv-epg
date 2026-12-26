from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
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

    def test_other_ways_to_say_live(self) -> None:
        for title, bare in (
            ("(L) PL: Tottenham vs Bournemouth", "PL: Tottenham vs Bournemouth"),
            ("Kobe Storks vs Alvark Tokyo (L)", "Kobe Storks vs Alvark Tokyo"),
            ("NBA - Brooklyn Nets x New Orleans Pelicans (Direto)", "NBA - Brooklyn Nets x New Orleans Pelicans"),
            ("Everton v Sunderland LIVE", "Everton v Sunderland"),
            ("PREMIER LEAGUE LIVE: ASTON VILLA v LEEDS UNITED", "PREMIER LEAGUE: ASTON VILLA v LEEDS UNITED"),
            ("Fulham vs Brighton ᴸᶦᵛᵉ", "Fulham vs Brighton"),
        ):
            with self.subTest(title=title):
                self.assertEqual(feed.strip_live_marker(title), (bare, True))
        self.assertEqual(feed.strip_live_marker("Everton v Sunderland (H)"), ("Everton v Sunderland (H)", False))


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

    def test_a_side_is_the_team_alone(self) -> None:
        for title, sides in (
            ("Third Test Day 1 S1: AUS v NZL 3rd Test D1", ("AUS", "NZL")),
            ("NFL Football: 2026 Week 16 Green Bay Packers vs. Chicago Bears", ("Green Bay Packers", "Chicago Bears")),
            ("• Hull City v Liverpool Premier League Matchweek 17 2026/2027", ("Hull City", "Liverpool")),
            ("Sharks v Saints Final Coverage", ("Sharks", "Saints")),
            ("Blackburn Rovers v Birmingham City in the Championship", ("Blackburn Rovers", "Birmingham City")),
            ("Udinese v Napoli From Stadio Friuli", ("Udinese", "Napoli")),
            ("Karachi vs Faisalabad. The Women's Tape Ball League", ("Karachi", "Faisalabad")),
            # The description runs on behind the second side.
            ("Test Cricket: South Africa v England South Africa", ("South Africa", "England")),
            ("Premier League: Everton v Leeds United Premier League", ("Everton", "Leeds United")),
            # These belong to the names.
            ("North Melbourne v Melbourne", ("North Melbourne", "Melbourne")),
            ("Santos x Atlético Nacional", ("Santos", "Atlético Nacional")),
            ("San Francisco 49ers vs Philadelphia 76ers", ("San Francisco 49ers", "Philadelphia 76ers")),
        ):
            with self.subTest(title=title):
                self.assertEqual(feed.parse_matchup(title)[:2], sides)

    def test_a_round_is_no_side(self) -> None:
        self.assertIsNone(feed.parse_matchup("NZ Super Smash - Round 1 Auckland", allow_dash=True))

    def test_same_teams(self) -> None:
        for first, second in (
            (("San Antonio", "New York"), ("Spurs", "Knicks")),
            (("Philadelphia", "LA Lakers"), ("Lakers", "76ers")),
            (("Perth.S", "Melbourne.S"), ("Perth Scorchers", "Melbourne Renegades")),
        ):
            self.assertFalse(feed.same_teams(first, second))
        for first, second in (
            (("San Antonio", "New York"), ("New York Knicks", "San Antonio Spurs")),
            (("Spurs", "Knicks"), ("New York Knicks", "San Antonio Spurs")),
            (("Spurs", "Everton"), ("Everton", "Tottenham Hotspur")),
            (("Philadelphia", "LA Lakers"), ("Los Angeles Lakers", "Philadelphia 76ers")),
            (("NY Knicks", "Miami"), ("New York Knicks", "Miami Heat")),
            (("Perth.S", "Melbourne.R"), ("Perth Scorchers", "Melbourne Renegades")),
            (("C Palace", "N Forest"), ("Crystal Palace", "Nottingham Forest")),
            (("Man Utd", "Nott'm Forest"), ("Manchester United", "Nottingham Forest")),
            (("Portland Trailblazers", "Hearts"), ("Portland Trail Blazers", "Heart of Midlothian")),
        ):
            with self.subTest(first=first, second=second):
                self.assertTrue(feed.same_teams(first, second))
                self.assertTrue(feed.team_words(*first) & feed.team_words(*second))

    def test_codes_of_two_teams(self) -> None:
        spurs = ("Tottenham Hotspur", "Bournemouth")
        self.assertTrue(feed.same_teams(("TOT", "BOU"), spurs))
        self.assertTrue(feed.same_teams(("BOU", "TOT"), spurs))
        self.assertTrue(feed.same_teams(("PHI", "LAL"), ("LA Lakers", "Philadelphia 76ers")))
        self.assertFalse(feed.same_teams(("TOT", "BRE"), spurs))
        # Only in capitals.
        self.assertFalse(feed.same_teams(("Tot", "Bou"), spurs))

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

    def test_sports_named_in_the_language_of_the_listing(self) -> None:
        cases = {
            "Košarka - Turska liga: Bahcesehir - Trabzonspor": "basketball",
            "Férfi kosárlabda Magyar Kupa": "basketball",
            "كرة السلة العالمية": "basketball",
            "Siatkówka kobiet: Mistrzostwa Europy 2026 - mecz półfinałowy: Polska - Włochy": "volleyball",
            "Волейбол. Чемпионат Италии. Серия А1. Новара - Веро Воллей": "volleyball",
            "Bundesliga håndball: Gummersbach - Füchse Berlin": "handball",
            "Гандбол. Чемпионат Германии. МТ Мельзунген - Рейн-Неккар Лёвен": "handball",
            "Хоккей. КХЛ. Салават Юлаев (Уфа) - Автомобилист": "ice_hockey",
            "Hokej na trawie mężczyzn: Hokej Superliga - mecz: Grunwald - Pomorzanin": "field_hockey",
            "Fudbal - Engleska liga: Hull - Liverpool": "soccer",
            "LaLiga HL 26/27: Barcelona v R Madrid": "soccer",
            "תקצירי כדורגל ישראלי": "soccer",
            "NCAA, americký fotbal": "american_football",
            "Live: Αμερικάνικο Ποδόσφαιρο: Ντιτρόιτ Λάιονς - Νιου Γιορκ Τζάιαντς": "american_football",
            "Amerikai futball: Detroit Lions - New York Giants": "american_football",
            "Američki fudbal: Detroit - New York": "american_football",
            "Ποδόσφαιρο: Χαλ - Λίβερπουλ": "soccer",
            "Resumen Final Copa Davis": "tennis",
            "Τένις: Γαλλικό Οπεν": "tennis",
            "Formel 1: Großer Preis von Mexiko": "motorsport",
            "Żużel: PGE Ekstraliga - mecz: FOGO Unia Leszno - KRONO-PLAST Włókniarz": "motorsport",
            "Boks: David Morrell - Yamaguchi Falcão": "boxing",
            "HSBC SVNS Series 2027: Australia vs France - Dubai Day 1, Women": "rugby",
            "Pikado - Svetsko prvenstvo: Runda 3": "darts",
        }
        for text, sport in cases.items():
            with self.subTest(text=text):
                self.assertEqual(feed.detect_sport(text), sport)

    def test_the_name_of_a_sport_is_no_league(self) -> None:
        """A card says "Basketball" in front of the league, and "Basketball · Basketball: NBA" stood there."""
        for league, sport, expected in (
            ("Basketball: NBA", "basketball", "NBA"), ("CRICKET-SUPER SMASH T20", "cricket", "SUPER SMASH T20"),
            ("Μπάσκετ", "basketball", ""), ("Αμερικάνικο Ποδόσφαιρο", "american_football", ""), ("Hockey", "ice_hockey", ""),
            ("Live: Football - Premier League", "soccer", "Premier League"),
            # These say which.
            ("NHL Hockey", "ice_hockey", "NHL Hockey"), ("Rugby Championship", "rugby", "Rugby Championship"),
            ("College Football", "american_football", "College Football"), ("Football League One", "soccer", "Football League One"),
        ):
            with self.subTest(league=league):
                self.assertEqual(feed._clean_league(league, sport=sport), expected)

    def test_a_card_writes_the_league_behind_the_sport(self) -> None:
        """Home said "Hockey · NHL Ice Hockey", "Rugby · Rugby Top 14" and "Football · PL 26/27"."""
        for league, sport, expected in (
            ("NHL Hockey", "ice_hockey", "NHL"), ("NHL Ice Hockey", "ice_hockey", "NHL"), ("TGL Golf", "golf", "TGL"),
            ("NFL Football", "american_football", "NFL"), ("Cricket WTPL", "cricket", "WTPL"),
            ("Top 14 Rugby Union", "rugby", "Top 14"), ("Rugby Top 14", "rugby", "Top 14"),
            ("Premier League Soccer", "soccer", "Premier League"), ("Football Ligue 1", "soccer", "Ligue 1"),
            ("Football Scottish Premiership", "soccer", "Scottish Premiership"), ("A-League Soccer", "soccer", "A-League"),
            ("Basketball Herren Superliga", "basketball", "Herren Superliga"),
            # Its season and week.
            ("PL 26/27", "soccer", "PL"), ("NFL Domestic 2026/2027", "american_football", "NFL Domestic"),
            ("NBA Season 2026", "basketball", "NBA"), ("Int CRI '26", "cricket", "Int CRI"),
            ("English Premier League 2026/2027 Week 17", "soccer", "English Premier League"),
            ("TAIWAN PROFESSIONAL BASKETBALL LEAGUE 2026-27", "basketball", "Taiwan Professional Basketball League"),
            ("SUPER SMASH T20", "cricket", "Super Smash T20"),
            # The evenings of a broadcaster.
            ("SNF", "soccer", ""), ("Saturday Night Football", "soccer", ""), ("LI 26/27", "soccer", ""),
            # Without the sport these would say too little.
            *((name, sport, name) for name, sport in (
                ("College Football", "american_football"), ("Test Cricket", "cricket"), ("Football League", "soccer"),
                ("Major League Soccer", "soccer"), ("United Rugby Championship", "rugby"), ("Elior Champ Rugby", "rugby"),
                ("2027 IIHF World Junior Championship", "ice_hockey"), ("World Cup 2026", "soccer"), ("Top 14", "rugby"),
            )),
        ):
            with self.subTest(league=league):
                self.assertEqual(feed._league_name(league, sport=sport), expected)

    def test_table_tennis_is_no_tennis(self) -> None:
        for text in ("Major League Table Tennis", "Stolni Tenis: Ettu Cup: Varaždin",
                     "Настольный теннис. Мужчины. Чемпионат Германии. Бундеслига"):
            with self.subTest(text=text):
                self.assertEqual(feed.detect_sport(text), "other")

    def test_leagues_that_name_no_sport(self) -> None:
        self.assertEqual(feed.detect_sport("LIVE: NBL - Breakers vs. Hawks"), "basketball")
        self.assertEqual(feed.detect_sport("Live: Big Bash", "Perth Scorchers v Melbourne Stars"), "cricket")

    def test_races_of_horses_and_greyhounds(self) -> None:
        for text in ("Racing TV HD", "UK: SKY SPORTS RACING", "Dubai Racing 2", "Racing.Com Melbourne", "Equidia",
                     "Premier Greyhound Racing", "Greyhounds Live", "Sky Thoroughbred Central Race Day"):
            with self.subTest(text=text):
                self.assertEqual(feed.detect_sport(text), "horse_racing")
        # Races of cars, a football club, an ice hockey club and a volleyball league.
        for text, sport in (("NASCAR Racing Classics", "motorsport"), ("Racing de Santander", ""), ("The Office - Turf War", ""),
                            ("Hockey: Soo Jr. Greyhounds U18 AAA vs North Bay Trappers", "ice_hockey"),
                            ("Savouge vs. Criss Cross Preliminary Round 2026 Spikers Turf Invitational", "volleyball")):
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
            "Live: NBA Today", "Live: Sky Sports FC", "NFL Live", "Live: NFL Live", "Live: NBA Tip-Off",
            "Live: NBA Layup Lines", "Live: NFL Gameday Kickoff", "Live: College GameDay",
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
            ("Antevisão AVS x FC Porto B (Direto)", ""),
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

    def test_a_season_is_over_in_summer(self) -> None:
        def current(title: str, day: str) -> bool:
            start = int(datetime.fromisoformat(f"{day}T18:00+00:00").timestamp())
            return classify(programme(f"Live: {title}: Patriots v Jets", start=start)) is not None

        for title, day in (
            ("NFL 2026", "2026-12-27"), ("NFL 2026", "2027-01-03"), ("NFL '26", "2027-01-03"),
            ("NFL 2026/27", "2027-01-03"), ("NFL '26/27", "2027-06-01"), ("Cup 2025-27", "2026-12-27"),
        ):
            with self.subTest(title=title, day=day):
                self.assertTrue(current(title, day))
        for title, day in (
            ("NFL 2025", "2026-12-27"), ("NFL '25", "2026-12-27"), ("NFL 2025/26", "2026-12-27"),
            ("NFL 2026", "2027-08-01"), ("NFL '94", "2026-12-27"),
        ):
            with self.subTest(title=title, day=day):
                self.assertFalse(current(title, day))
        # A club can have the year it was founded in its name.
        self.assertIsNotNone(classify(programme("Live: Serie A: Milan v Como 1907")))

    def test_full_names_below_a_title_with_codes(self) -> None:
        game = classify(programme("BBL 26/27: ADS v SYT", subtitle="Big Bash - Adelaide Strikers vs Sydney Thunder"))
        self.assertEqual((game.title, game.league, game.sport),
                         ("Adelaide Strikers vs Sydney Thunder", "BBL 26/27", "cricket"))
        self.assertEqual(classify(programme("BBL: ADS v SYT", subtitle="Match 9")).title, "ADS vs SYT")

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
            channel = feed.FeedChannel(stream, f"Sport {stream}", "SPORTS", "sports", ("basketball",), "linear",
                                       {"1": "One.uk", "2": "Two.fr", "3": "Three.pt"}[stream])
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
        series = (("MLB: Atlanta Braves vs New York Mets", "MLB-NewYorkMets.us", 0),
                  ("MLB: Atlanta Braves vs New York Mets", "MLB-NewYorkMets.us", 24))
        self.assertEqual([hours for *_, hours in self._times(*series)], [0, 24])
        # ... and other sports only have one the next day when a guide calls it live.
        soccer = [("Soccer: Real Sociedad vs Getafe", schedule, 0) for schedule in ("A.uk", "B.fr", "C.es")]
        again = "Soccer: Getafe vs Real Sociedad"
        self.assertEqual(self._times(*soccer, (again, "D.pt", 24), (again, "E.nl", 24)),
                         [("Real Sociedad vs Getafe", 3, 0)])
        self.assertEqual(len(self._times(*soccer, (f"Live: {again}", "D.pt", 24))), 2)

    def test_yesterdays_game_shows_what_is_a_repeat(self) -> None:
        """Christmas 2026: ESPN 2 Australia and Portugal's Sport TV 2 repeated two games in the same hour."""
        game = "NBA: New York Knicks vs San Antonio Spurs"
        repeats = ((game, "ESPN2.au", 1), (game, "Sport.TV2.pt", 1.1))
        self.assertEqual([hours for *_, hours in self._times(*repeats)], [1.1])
        # The game ended ten hours ago, so it isn't listed itself.
        self.assertEqual(self._times((f"Live: {game}", "ESPN.us2", -13.5), *repeats), [])

    def test_a_game_at_noon_after_one_in_the_evening(self) -> None:
        """8 PM and 1 PM in New York are 17 hours apart and one UTC date."""
        game = "MLB: Atlanta Braves vs New York Mets"
        saturday, sunday = 9 * HOUR, 26 * HOUR  # after 2026-12-17T16:15:54Z
        self.assertEqual(feed._utc_date(NOW + saturday), feed._utc_date(NOW + sunday))
        mets = self._channel(1, "New York Mets", "MLB-NewYorkMets.us")
        national = [self._channel(number, f"Sport {number}", schedule)
                    for number, schedule in enumerate(("FOX.us", "Sportsnet.ca", "ESPN.uk"), 2)]
        for now in (NOW, NOW + saturday + 8 * HOUR):  # before the first game, and after it
            events = feed.build_feed(server_id="server_1", generated_at=now, candidates=[
                classify(programme(f"Live: {game}", start=NOW + saturday, minutes=180), channel) for channel in national
            ] + [classify(programme(game, start=NOW + sunday, minutes=180), mets)])["events"]
            self.assertIn(NOW + sunday, [event["start"] for event in events])
            self.assertEqual(len({event["id"] for event in events}), 2 if now == NOW else 1)

    def test_a_listing_of_one_broadcaster_is_a_repeat(self) -> None:
        def hours(*schedules: tuple[str, float], title: str = "LaLiga: Celta vs Atletico de Madrid") -> list[float]:
            return [hours for *_, hours in self._times(*((title, *schedule) for schedule in schedules))]

        self.assertEqual(hours(("Premier.uk", 0), ("Now.hk", 3), ("beIN.ae", 23.5)), [])
        # Two lists of one channel, two of a broadcaster's channels, or its channels in two countries are one.
        self.assertEqual(hours(("Premier.uk", 0), ("Premier.HD.uk", 0)), [])
        self.assertEqual(hours(("beIN_SPORTS1_ENGLISH_Digital_Mono.bein", 0), ("beINSports1En.qa", 0),
                               ("BeIn.Sports.HD.1.fr", 0)), [])
        # Two broadcasters of one country may both fill the night with the game of the evening ...
        self.assertEqual(hours(("Premier.uk", 0), ("Sky.uk", 0)), [])
        # ... and so can one channel's lists of two sources. ".openepg" names the source, not a country.
        self.assertEqual(hours(("RUGBY.za", 0), ("SS.Rugby.za.openepg", 0)), [])
        self.assertEqual(hours(("Premier.uk", 3), ("DAZN.1.es.openepg", 3)), [3])
        # ... those of two countries only list it together when it is played.
        self.assertEqual(hours(("Premier.uk", 0), ("Now.hk", 3), ("DAZN.es", 3)), [3])
        # Or by chance: then others had it before.
        self.assertEqual(hours(("Premier.uk", 0), ("Astro.my", -5), ("Now.hk", 3), ("DAZN.es", 3)), [])

    def test_a_teams_own_channel_lists_its_games(self) -> None:
        self.assertEqual(self._times(("NBA: Chicago Bulls vs Detroit Pistons", "NBA-ChicagoBulls.us", 0)),
                         [("Chicago Bulls vs Detroit Pistons", 1, 0)])
        self.assertEqual(self._times(("Soccer: Motherwell vs Celtic", "Motherwell.spfl", 0)),
                         [("Motherwell vs Celtic", 1, 0)])
        # A club's programme is full of old games.
        self.assertEqual(self._times(("Soccer: Real Madrid vs Getafe", "RealMadridTV.es", 0)), [])

    def test_start_is_where_most_broadcasters_have_it(self) -> None:
        """Christmas Day 2026: beIN listed the first game an hour before its tip-off."""
        game = "NBA: New York Knicks vs San Antonio Spurs"
        self.assertEqual(self._times(
            (game, "beIN.ae", -1), (f"Live: {game}", "ESPN.us2", 0), (f"Live: {game}", "Sky.uk", -0.1),
            (game, "Sport.pt", 0),
        ), [("New York Knicks vs San Antonio Spurs", 4, 0)])
        # With one listing each, the earlier start is the build-up, whichever of them says live.
        for early, late in (("Live: ", "Live: "), ("Live: ", ""), ("", "Live: ")):
            self.assertEqual(self._times((f"{early}{game}", "Sky.uk", -0.75), (f"{late}{game}", "Sport.pt", 0)),
                             [("New York Knicks vs San Antonio Spurs", 2, 0)])

    def test_a_game_ends_when_most_broadcasters_leave_it(self) -> None:
        def hours(title: str, *listings: tuple[str, float]) -> float:
            candidates = [
                classify(programme(title, start=self.TIP_OFF, minutes=int(length * 60)),
                         self._channel(number, f"Sport {number}", schedule))
                for number, (schedule, length) in enumerate(listings)
            ]
            event, = feed.build_feed(server_id="server_1", generated_at=NOW, candidates=candidates)["events"]
            return (event["stop"] - event["start"]) / HOUR

        soccer, cricket = "Live: Soccer: Fulham v Brighton", "Live: Test Cricket: South Africa v England"
        # One broadcaster repeats the game right behind it in one listing.
        self.assertEqual(hours(soccer, ("Sky.uk", 2.25), ("Star.in", 7), ("Sport.pt", 2)), 2.25)
        self.assertEqual(hours(soccer, ("Star.in", 7)), 3)
        # Sky's main channel leaves a day of Test cricket after four hours, its cricket channel stays.
        self.assertEqual(hours(cricket, ("Sky.Main.uk", 4), ("Sky.Cricket.uk", 8)), 8)

    def test_a_day_of_cricket_in_three_parts_is_one_game(self) -> None:
        fox = feed.FeedChannel("1", "Fox Cricket", "SPORTS", "sports", ("cricket",), "linear", "Fox.Cricket.au")
        parts = [
            classify(programme(f"Live: Test Cricket: AUS v NZL Third Test Day 1 S{number}",
                               start=int(NOW + start * HOUR), minutes=minutes), fox)
            for number, start, minutes in ((1, 1, 120), (2, 3.7, 120), (3, 6, 120))
        ]
        event, = feed.build_feed(server_id="server_1", generated_at=NOW, candidates=parts)["events"]
        self.assertEqual((event["title"], event["start"], event["stop"]), ("AUS vs NZL", NOW + HOUR, NOW + 8 * HOUR))
        self.assertEqual([(channel["start"], channel["stop"]) for channel in event["channels"]],
                         [(NOW + HOUR, NOW + 8 * HOUR)])

    def test_the_guides_of_all_servers_decide(self) -> None:
        """Boxing Day 2026: on server 1 only beIN had Ipswich vs Brentford, and beIN doesn't say live."""
        def listing(server: str, stream: str, title: str, schedule: str, minutes: int) -> feed.Candidate:
            channel = feed.FeedChannel(stream, f"Sport {stream}", "SPORTS", "sports", (), "linear", schedule, server)
            return classify(programme(title, start=self.TIP_OFF + minutes * 60, minutes=130), channel)

        game = "Soccer: Ipswich Town vs Brentford"
        candidates = [
            listing("server_1", "7", game, "beIN.4.qa", -60),
            listing("server_2", "7", f"Live: {game}", "DAZN.4.pt", 0),
            listing("server_2", "8", game, "Sky.4.nz", 0),
        ]
        events = {
            server: feed.build_feed(server_id=server, generated_at=NOW, candidates=candidates)["events"]
            for server in ("server_1", "server_2", "server_3")
        }
        self.assertEqual({server: [([channel["name"] for channel in event["channels"]], event["start"])
                                   for event in found] for server, found in events.items()},
                         {"server_1": [(["Sport 7"], self.TIP_OFF)],
                          "server_2": [(["Sport 7", "Sport 8"], self.TIP_OFF)], "server_3": []})
        # Alone, it could be an old game.
        self.assertEqual(feed.build_feed(server_id="server_1", generated_at=NOW, candidates=candidates[:1])["events"], [])

    def test_football_is_one_family(self) -> None:
        """Dubai's list says "football", which its category took for Australia's."""
        self.assertEqual(self._times(
            ("Live: Soccer: Western Sydney Wanderers vs Newcastle Jets", "FoxSports.au", 0),
            ("AFL: Western Sydney Wanderers vs Newcastle Jets", "Dubai.Sports.ae", 0),
        ), [("Western Sydney Wanderers vs Newcastle Jets", 2, 0)])

    def test_away_team_first_is_a_repeat_too(self) -> None:
        airings = [programme(title, start=NOW + hours * HOUR, categories=["NHL"])
                   for title, hours in (("Toronto at Detroit", 0), ("Toronto at Detroit", 12))]
        self.assertEqual(feed.repeated_airings(airings), {1})


class UnnamedListingTests(unittest.TestCase):
    """Christmas Day 2026: "NBA Basketball" stood on Home beside Celtics vs Heat, the game that it showed."""

    START = NOW + HOUR
    FROM_BOSTON = "From TD Garden in Boston. The Boston Celtics host the Miami Heat."

    def _games(self, *listings: tuple) -> list[tuple[str, list[int], float, float]]:
        """[(title, numbers of its listings, first hour, last hour)] of (title, description, guide, start, end)."""

        candidates = []
        for number, (title, about, schedule, start, stop, *category) in enumerate(listings):
            channel = feed.FeedChannel(str(number), f"Sport {number}", *(category or ["SPORTS"]), "sports", (),
                                       "linear", schedule)
            candidates.append(classify(programme(
                title, description=about, start=int(self.START + start * HOUR), minutes=round((stop - start) * 60),
            ), channel))
        self.assertNotIn(None, candidates)
        payload = feed.build_feed(server_id="server_1", generated_at=NOW, candidates=candidates)
        feed.validate_feed(payload)
        return [(event["title"], sorted(int(channel["streamId"]) for channel in event["channels"]),
                 (event["start"] - self.START) / HOUR, (event["stop"] - self.START) / HOUR)
                for event in payload["events"]]

    def test_a_listing_with_only_the_league_joins_its_game(self) -> None:
        game = ("Live: NBA: Boston Celtics vs Miami Heat", self.FROM_BOSTON, "ESPN.us2", 0, 2.5)
        for title, about in (
            ("Live: NBA Basketball", "The Heat visit the Celtics on Christmas Day."),
            ("Live: Basketball", "Miami Heat och Boston Celtics möts."),
            ("Live: Baloncesto NBA", "From TD Garden in Boston, Massachusetts."),
            ("Live: Basket NBA", "Från TD Garden i Boston."),
            ("Live: NBA Basketball", ""),
        ):
            with self.subTest(about):
                self.assertEqual(self._games(game, (title, about, "Viaplay.se", 0.1, 2.4)),
                                 [("Boston Celtics vs Miami Heat", [0, 1], 0, 2.5)])

    def test_a_listing_that_fits_no_game_or_several_stays_alone(self) -> None:
        celtics = ("Live: NBA: Boston Celtics vs Miami Heat", self.FROM_BOSTON, "ESPN.us2", 0, 2.5)
        bulls = ("Live: NBA: Chicago Bulls vs Detroit Pistons", "From the United Center in Chicago.", "TSN.ca", 0, 2.5)
        unnamed = "Live: NBA Basketball"
        for about, hours, others in (
            ("", (0, 2.5), (celtics, bulls)),  # one of two games
            ("From Madison Square Garden in New York.", (0, 2.5), (celtics,)),  # a third game
            ("", (3, 5.5), (celtics,)),  # the next one
        ):
            with self.subTest(about=about, hours=hours):
                alone = [listing for listing in self._games(*others, (unnamed, about, "Viaplay.se", *hours))
                         if listing[1] == [len(others)]]
                self.assertEqual([title for title, *_ in alone], ["NBA Basketball"])
        self.assertEqual(len(self._games(celtics, ("Live: Euroleague Basketball", "", "DAZN.es", 0, 2.5))), 2)

    def test_joined_listings_do_not_move_the_game(self) -> None:
        """180 stations of Fox print the same line, from 8 PM. The game starts at 8:15."""
        game = "Live: NFL: Seattle Seahawks vs Los Angeles Rams"
        stations = [("Live: NFL Football", "The Rams visit the Seahawks.", f"K{number:03}.us_locals1", -0.25, 3.25)
                    for number in range(5)]
        (title, listings, start, _), = self._games(
            (game, "", "Sky.uk", 0, 3.25), (game, "", "DAZN.de", 0, 3.25), *stations)
        self.assertEqual((title, len(listings), start), ("Seattle Seahawks vs Los Angeles Rams", 7, 0))
        # ... nor when they name the teams themselves.
        named = [(game, "The Rams visit the Seahawks.", *station[2:]) for station in stations]
        self.assertEqual(self._games((game, "", "Sky.uk", 0, 3.25), (game, "", "DAZN.de", 0, 3.25), *named)[0][2], 0)

    def test_a_game_lasts_as_long_as_most_listings_say(self) -> None:
        """Auckland Aces vs Northern Brave: two lists leave it early, four that name only the league stay."""
        game = "Live: Cricket: Auckland Aces vs Northern Brave"
        league = [("Live: Super Smash Cricket", f"{schedule}: the Aces meet the Brave.", schedule, 0, 4)
                  for schedule in ("Sky.nz", "Fox.au", "Willow.us", "TNT.uk")]
        self.assertEqual(self._games((game, "", "Sony.in", 0, 2.5), (game, "", "Astro.my", 0, 2.5), *league),
                         [("Auckland Aces vs Northern Brave", [0, 1, 2, 3, 4, 5], 0, 4)])

    def test_every_category_and_every_broadcast_keeps_a_place(self) -> None:
        """A big game runs on 700 channels, the list names 32: ABC's local stations hid the French channel."""
        game = "Live: NBA: Boston Celtics vs Miami Heat"
        stations = [(game, "ABC has it.", f"W{number:03}.us_locals1", 0, 2.5, "US| ABC") for number in range(60)]
        others = [(game, about, schedule, 0, 2.5, category) for about, schedule, category in (
            ("Les Celtics reçoivent le Heat.", "RDS.ca", "CA| SPORTS"),
            ("The Celtics host the Heat.", "TSN.ca", "CA| SPORTS"),
            ("", "NBA-BostonCeltics.us", "US| NBA TEAMS"),
        )]
        (_, listings, *_), = self._games(*stations, *others)
        self.assertEqual(len(listings), feed.MAX_CHANNELS_PER_EVENT)
        self.assertEqual(listings[-3:], [60, 61, 62])

    def test_a_card_has_the_names_that_its_sources_use(self) -> None:
        """One channel wrote "SA vs ENG", one "Tottenham Hotspurs", and it named the card."""

        def title(league: str, *names: tuple[str, str]) -> str:
            listings = [(f"Live: {league}: {name}", "", schedule, 0, 2.5) for name, schedule in names]
            # A listing with only the league says nothing about the names.
            unnamed = (f"Live: {league}", "", "Viaplay.se", 0, 2.5)
            (found, channels, *_), = self._games(*listings, unnamed)
            self.assertEqual(len(channels), len(names) + 1)
            return found

        self.assertEqual(title(
            "Premier League", ("Tottenham Hotspurs v Bournemouth", "Sky.nz"), ("Tottenham v Bournemouth", "beIN.qa"),
            ("Tottenham Hotspur v Bournemouth", "TNT.uk"), ("Tottenham Hotspur v Bournemouth", "DAZN.de"),
        ), "Tottenham Hotspur vs Bournemouth")
        self.assertEqual(title(
            "Test Cricket", ("SA v ENG", "Fox.au"), ("SA v ENG", "Sony.in"), ("South Africa v England", "Sky.uk"),
        ), "South Africa vs England")
        self.assertEqual(title(
            "Super Smash Cricket", ("MEN's- AUCKLAND ACES v NORTHERN BRAVE", "Star.in"),
            ("Auckland Aces v Northern Brave", "TVNZ.nz"),
        ), "Auckland Aces vs Northern Brave")
        self.assertEqual(title(
            "Test Cricket", ("England v BLACKCAPS", "Sky.nz"), ("England v New Zealand", "TNT.uk"),
        ), "England vs New Zealand")

    def test_a_card_has_the_league_that_most_sources_name(self) -> None:
        """Hull City vs Liverpool, 26 December 2026: "SNF" on one server, "PL 26/27" on another."""

        def league(*listings: tuple[str, str]) -> str:
            candidates = [
                classify(programme(f"Live: {name}: Hull City v Liverpool", start=NOW + HOUR, categories=["Football"]),
                         feed.FeedChannel(str(number), f"Sport {number}", "SPORTS", "sports", (), "linear", schedule,
                                          f"server_{number % 2}"))
                for number, (name, schedule) in enumerate(listings)
            ]
            # On every server the same, whatever its own channels write.
            found = {
                event.get("league", "") for number in range(min(2, len(listings)))
                for event in feed.build_feed(server_id=f"server_{number}", generated_at=NOW, candidates=candidates)["events"]
            }
            self.assertEqual(len(found), 1, found)
            return found.pop()

        self.assertEqual(league(
            ("SNF", "Sky.uk"), ("PL 26/27", "Sky.nz"), ("Premier League 26/27", "beIN.qa"), ("Premier League Soccer", "NBC.us"),
        ), "Premier League")
        # Initials are the name that they stand for, and "EFL" is less than "EFL Championship".
        self.assertEqual(league(("PL", "Sky.uk"), ("PL", "TNT.uk"), ("PREMIER LEAGUE", "Fox.au")), "Premier League")
        self.assertEqual(league(("EFL", "Sky.uk"), ("EFL", "ITV.uk"), ("EFL Championship", "CBS.us")), "EFL Championship")
        # A label counts where nobody writes a name.
        self.assertEqual(league(("GPR 26/27", "Sky.nz"), ("GPR 26/27", "Fox.au"), ("Gallagher PREM", "TNT.uk")), "Gallagher PREM")
        self.assertEqual(league(("PL 26/27", "Sky.nz")), "PL")
        self.assertEqual(league(("SNF", "Sky.uk")), "")
        # Two that differ: the one that the first listing has.
        self.assertEqual(league(("Carabao Cup", "Sky.uk"), ("EFL Cup", "ESPN.us")), "Carabao Cup")

    def test_a_channel_with_several_games_is_no_game(self) -> None:
        for title in ("Live: NHL: TB vs. FLA • DET vs. NSH", "Live: NHL Hockey: TB vs. FLA, DET vs. NSH"):
            self.assertIsNone(classify(programme(title, minutes=180), ESPN), title)
            self.assertIsNone(feed.classify_provider_event(ESPN_PLUS, name=title, start=NOW), title)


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
        self.assertEqual({candidate.channel.server_id for candidate in candidates}, {"server_3"})
        self.assertEqual(by_stream["10"].title, "Fleetwood Town vs Everton")
        self.assertEqual(by_stream["20"].sport, "ice_hockey")
        self.assertEqual(by_stream["20"].evidence, "provider_schedule")
        self.assertIsInstance(connection, sqlite3.Connection)


if __name__ == "__main__":
    unittest.main()
