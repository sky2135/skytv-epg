from __future__ import annotations

import sys
import unittest
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import provider_event_slots as slots


class ProviderEventSlotTests(unittest.TestCase):
    def test_flsp_without_pipe_requires_its_matching_event_bank(self):
        name = "(FLSP 001) bikes: Tour of Example (2026-10-15 12:00:00)"
        for category in ("SPORTS | FLO", "|NA| USA FLOSPORTS", "FLSP Events"):
            with self.subTest(category=category):
                self.assertEqual(slots.event_slot_identity(name, category), ("flosports", "001"))
        for category in ("", "General", "USA Sports", "Flow Sports"):
            with self.subTest(category=category):
                self.assertIsNone(slots.event_slot_identity(name, category))

    def test_flsp_pipe_and_no_pipe_are_same_slot_only_in_unchanged_category(self):
        old = "(FLSP 001) | Old Event"
        new = "(FLSP 001) bikes: New Event"
        self.assertTrue(slots.is_same_event_slot(old, new, "FLOSPORTS", "FLOSPORTS"))
        self.assertFalse(slots.is_same_event_slot(old, new, "FLOSPORTS", "FLO"))
        self.assertFalse(slots.is_same_event_slot(old, "(FLSP 002) bikes: New Event", "FLOSPORTS", "FLOSPORTS"))
        self.assertEqual(slots.event_slot_identity("(FLSP 1000) | Existing format"), ("flosports", "1000"))

    def test_new_flsp_form_remains_anchored_numbered_and_bounded(self):
        for name in (
            "(FLSP 000) Event", "(FLSP 1) Event", "(FLSP 1000) Event",
            "Ordinary (FLSP 001) Event", "(FLO 001) Event", "(FLSP 001) " + "A" * 301,
            "(FLSP 001) Unsafe\x00 Event", "Flow Sports 1", "(FLSP 001)",
        ):
            with self.subTest(name=name[:60]):
                self.assertIsNone(slots.event_slot_identity(name, "FLOSPORTS"))

    def test_compact_mlb_requires_matching_category_and_retains_slot_identity(self):
        compact = "MLB01: Team Red vs Team Blue start:2026-09-30 19:00:00"
        self.assertEqual(slots.event_slot_identity(compact, "|NA| USA MLB"), ("league_event", "mlb:01"))
        self.assertTrue(slots.is_same_event_slot("MLB 01: Old Game", compact, "MLB", "MLB"))
        for category in ("", "NBA", "USA Sports", "MLBTV"):
            with self.subTest(category=category):
                self.assertIsNone(slots.event_slot_identity(compact, category))
        for name in ("MLB TV", "MLB Network", "NBA01: Game", "MLB0010: Game", "MLB00: Game"):
            with self.subTest(name=name):
                self.assertIsNone(slots.event_slot_identity(name, "MLB"))

    def test_a_place_is_empty_when_nothing_stands_at_its_mark(self):
        for name in ("TSN+ 96 :", "EFL11:", "CHL 53 HD (D):", "UK - MATCHROOM EVENTS 15:", "NHL  | 15 -", "LOI TV 11|",
                     "FR| DISNEY+ 15 -", ":Paramount+  15"):
            self.assertTrue(slots.is_empty_place(name), name)
        for name in ("CBC 1: FIS Alpine Skiing World Cup", "Serie A: Inter vs Lazio @ Dec 22 2:00 PM :Paramount+  01",
                     "NBA 05: Lakers vs Celtics, Game 7 -", "NCAAF 04", "GB DAZN 26 (LIVE EVENT ONLY)", "BBC 1",
                     "FR - FRANCE INFO:", "---------- GREEK CINEMA ----------", "EX-YU: SMILE | TEST |", "", None):
            self.assertFalse(slots.is_empty_place(name), name)

    def test_a_bare_number_is_a_place_without_a_game_where_the_series_names_its_games(self):
        def without_a_game(category, *names, is_event=True):
            found = slots.places_without_a_game((name, category, is_event) for name in names)
            self.assertEqual({place[1] for place in found} - {category}, set())
            return [name for name, _ in sorted(found)]

        self.assertEqual(without_a_game("US | Sports", "NCAAF 01 Minnesota vs Syracuse 7PM", "NCAAF 04", "NCAAB 12", "WNBA 6"),
                         ["NCAAF 04"])
        self.assertEqual(without_a_game(
            "|NA| USA B1G+ PPV", "BTN+ 1 HD (D): B1G+ | Field Hockey | Ball State at Michigan State | Tue 14 Oct 1:00 PM",
            "BTN+ 25 HD (D)", "BTN+ 7 HD (D)"), ["BTN+ 25 HD (D)", "BTN+ 7 HD (D)"])
        self.assertEqual(without_a_game("|EU| DISNEY+ PPV", "FR| DISNEY+ 15 -", "FR| DISNEY+ 80"), ["FR| DISNEY+ 80"])
        self.assertEqual(without_a_game("WTA", "WTA 1", "WTA 2: Swiatek v Gauff"), ["WTA 1"])
        # Nobody can know: no other place of the series says what is on.
        self.assertEqual(without_a_game("SPORTS | DAZN CA/GB", "GB DAZN 26 (LIVE EVENT ONLY)", "CA DAZN 26 (LIVE EVENT ONLY)"), [])
        self.assertEqual(without_a_game("|UK| PPV EVENTS", "UK - FITE TV 1 UHD", "UK - FITE TV 24/7 UHD", "UK - ITV 4: Darts"), [])
        self.assertEqual(without_a_game("|FR| SPORT", "FR - EUROSPORT 2", "FR - EUROSPORT 360 5: Sinner vs Zverev"), [])
        self.assertEqual(without_a_game("ESPN", "ESPN 4", "ESPN 5", "", "2026", None), [])

    def test_ordinary_channels_are_no_places_unless_three_marks_say_so(self):
        channels = [("EX-YU: CINE+ SELECT 1", "EX-YU", False), ("EX-YU: CINE+ SELECT 1-GODZILA VS KONG", "EX-YU", True),
                    ("CHL 1 HD (D)", "HOCKEY", False), *((f"CHL {number} HD (D):", "HOCKEY", False) for number in (53, 54))]
        self.assertEqual(slots.places_without_a_game(channels), set())
        self.assertEqual(slots.places_without_a_game([*channels, ("CHL 55 HD (D):", "HOCKEY", False)]), {("CHL 1 HD (D)", "HOCKEY")})

    def test_unnumbered_nba_matchup_is_descriptive_without_a_stable_identity(self):
        for separator in ("vs", "vs.", "versus", "at"):
            name = f"NBA Summer League Mavericks {separator} Thunder jul 16"
            with self.subTest(separator=separator):
                self.assertEqual(slots.descriptive_event_family(name, "NBA"), "league_event")
                self.assertIsNone(slots.event_slot_identity(name, "NBA"))
                self.assertFalse(slots.is_same_event_slot(name, name, "NBA", "NBA"))
        name = "NBA Summer League Mavericks vs Thunder jul 16"
        self.assertEqual(slots.descriptive_event_family(name, "USA Sports"), "")

    def test_descriptive_matchup_rejects_linear_channels_and_unrelated_text(self):
        for name in (
            "NBA TV", "NBA League Pass", "NBA Summer League", "NBA Summer League Highlights",
            "NBA Mavericks vs Thunder", "Special NBA Summer League Mavericks vs Thunder",
            "NBA Summer League Mavericks vs", "NBA Summer League Mavericks vs Thunder\x00",
            "NBA Summer League " + "A" * 301 + " vs Thunder",
        ):
            with self.subTest(name=name[:60]):
                self.assertEqual(slots.descriptive_event_family(name, "NBA"), "")


    def test_exact_descriptive_presentation_does_not_authorize_game_rotation(self):
        name = "NBA Summer League Mavericks vs Thunder jul 16"
        other = "NBA Summer League Mavericks vs Bulls jul 17"
        self.assertTrue(slots.is_same_event_presentation(name, name, "NBA", "NBA"))
        self.assertFalse(slots.is_same_event_presentation(name, other, "NBA", "NBA"))
        self.assertFalse(slots.is_same_event_presentation(name, name, "NBA", "Sports"))
        self.assertFalse(slots.is_same_event_slot(name, name, "NBA", "NBA"))
        self.assertIsNone(slots.event_slot_identity(name, "NBA"))
        self.assertFalse(slots.is_same_event_presentation("NBA TV", "NBA TV", "NBA", "NBA"))

    def test_historical_mlb_pipe_and_current_colon_share_the_exact_slot(self):
        category = "|NA| USA MLB"
        old = "MLB 02 | Team Red x Team Blue start:2026-07-21 23:40:00 stop:2026-07-22 06:53:20"
        new = "MLB 02 : Team Green x Team Gold Start:2026-10-16 01:00:00 stop2026-10-16 08:13:20"
        compact = "MLB02| Team Green x Team Gold"
        for name in (old, new, compact):
            with self.subTest(name=name):
                self.assertEqual(slots.event_slot_identity(name, category), ("league_event", "mlb:02"))
        self.assertTrue(slots.is_same_event_slot(old, new, category, category))
        self.assertTrue(slots.is_same_event_slot(old, compact, category, category))

    def test_pipe_slot_identity_still_rejects_different_brand_slot_or_category(self):
        original = "MLB 02 | Old Game"
        category = "|NA| USA MLB"
        for name, new_category in (
            ("MLB 01 | New Game", category),
            ("NFL 02 | New Game", category),
            ("MLB 02 | New Game", "|NA| USA NBA"),
            ("MLB 02 | New Game", "MLB"),
            ("MLB 02 | New Game", ""),
        ):
            with self.subTest(name=name, category=new_category):
                self.assertFalse(slots.is_same_event_slot(original, name, category, new_category))
        for wrong_category in ("", "Sports", "NBA", "MLBTV"):
            with self.subTest(category=wrong_category):
                self.assertIsNone(slots.event_slot_identity(original, wrong_category))

    def test_pipe_does_not_turn_linear_or_unanchored_names_into_slots(self):
        for name in (
            "MLB Network | 02", "MLB TV | 02", "MLBTV02| Game", "Special MLB02| Game",
            "MLB 02 Game", "MLB|02 Game", "MLB2| Game", "MLB0020| Game",
        ):
            with self.subTest(name=name):
                self.assertIsNone(slots.event_slot_identity(name, "MLB"))


if __name__ == "__main__":
    unittest.main()
