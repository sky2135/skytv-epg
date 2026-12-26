"""Placeholder-guide refinements derived from published guide results.

Every channel name below is a real provider spelling observed in published
server metadata; the expectations describe what a viewer should see.
"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_epg_streaming as runner  # noqa: E402
import provider_event_slots  # noqa: E402
import provider_presentation  # noqa: E402


def epoch(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


def dummy_row(name: str, *, category: str = "General", server: str = "server_1",
              epg_id: str = "Synthetic.Channel.local") -> runner.MappingRow:
    raw = {
        "channel_name": name,
        "canonical_name": name,
        "category_name": category,
        "epg_id": epg_id,
        "source": "dummy",
        "epg_feed": "DUMMY_CHANNELS",
    }
    return runner.MappingRow(
        row_number=2, server_id=server, server_label=server, stream_id="1",
        enabled=True, channel_name=name, canonical_name=name, category_id="1",
        category_name=category, channel_number="", action="AUTO_DUMMY",
        requested_source="dummy", effective_source="dummy",
        epg_feed="DUMMY_CHANNELS", epg_id=epg_id, logo_url="",
        sort_priority=1000, reason="", notes="",
        metadata=runner.build_metadata(raw, 2),
    )


class DatedEventSlotTests(unittest.TestCase):
    def test_parses_wrapper_payload_and_stamp(self) -> None:
        slot = provider_event_slots.dated_event_slot(
            "(MX) (VIX 04) | NFL Blitz (2026-09-20 12:45:00)"
        )
        self.assertEqual(
            (slot.wrapper, slot.payload, slot.stamp, slot.empty),
            ("(MX) (VIX 04)", "NFL Blitz", "2026-09-20 12:45:00", False),
        )
        slot = provider_event_slots.dated_event_slot(
            "US (MAX 001) | Men | Lissone (166.7km): Coppa Agostoni (2026-10-04 09:40:00)"
        )
        self.assertEqual(slot.payload, "Men | Lissone (166.7km): Coppa Agostoni")
        self.assertEqual(
            provider_event_slots.dated_event_slot(
                "PL+ 040|  Aston Villa v Arsenal (2026-08-31 18:50:00)"
            ).wrapper,
            "PL+ 040",
        )

    def test_empty_payload_and_sentinel_year_are_empty_slots(self) -> None:
        for name in (
            "US (MLS 038) |  (2098-12-31 08:00:03)",
            "(Apple) (MLS) 041 |  (2098-12-31 08:00:01)",
            "(FLSP 999) |  (2098-12-31 08:09:32)",
        ):
            with self.subTest(name=name):
                self.assertTrue(provider_event_slots.dated_event_slot(name).empty)

    def test_rejects_names_without_slot_number_pipe_or_full_stamp(self) -> None:
        for name in (
            "UK: News | Today (2026-10-04 09:40:00)",
            "Sky Sports News",
            "(NBA 27) NBA Today (2026-10-04)",
            "(NBA 27) | NBA Today (2026-10-04 09:40)",
            "(NBA 27) | NBA\x00 (2026-10-04 09:40:00)",
        ):
            with self.subTest(name=name):
                self.assertIsNone(provider_event_slots.dated_event_slot(name))


class RoleInferenceTests(unittest.TestCase):
    def test_americas_region_tag_and_event_clocks_are_not_radio(self) -> None:
        self.assertEqual(runner.infer_role("|AM| BRAZIL\nBR - GLOBO NEWS"), "linear")
        self.assertEqual(runner.infer_role("|AM| CANADA DAZN PPV\nDAZN 12"), "ppv")
        self.assertEqual(
            runner.infer_role(
                "Matchroom Event 03: British Open - Day 3 | snooker | Wed 25 Sep 9:00:00 AM"
            ),
            "event",
        )
        self.assertEqual(
            runner.infer_role("TSN+ 02 :SC September Plays of the Month A @ Oct 24 1:00 AM"),
            "linear",
        )

    def test_real_radio_evidence_is_kept(self) -> None:
        for text in ("Carib Radio Pulse (89.5 FM)", "MA - CHADA FM HD", ".UK = Absolute Radio", "WINS 1010 AM"):
            with self.subTest(text=text):
                self.assertEqual(runner.infer_role(text), "radio")

    def test_dated_slots_are_events_unless_ppv(self) -> None:
        self.assertEqual(
            runner.infer_role("SPORTS\n(MX) (VIX 04) | NFL Blitz (2026-09-20 12:45:00)"),
            "event",
        )
        self.assertEqual(
            runner.infer_role("PPV\n(UEFA TV 01) | Portugal _ Nigeria (2026-06-10 19:45:00)"),
            "ppv",
        )


class DecoratedHeadingTests(unittest.TestCase):
    def test_divider_rows_are_headings_without_category_echo(self) -> None:
        for name in (
            "##### |NO| MOVIES #####",
            "BG: ################## Bulgaria Channels######################",
            "########## ALBANIA GENERAL CHANNELS ###########################",
            "##### 24/7 SPANISH #####",
        ):
            with self.subTest(name=name):
                self.assertIsNotNone(provider_presentation.decorated_heading_label(name))
                row = dummy_row(name)
                self.assertEqual(runner.synthetic_programme_classification(row), "groupHeader")
                self.assertEqual(
                    runner.synthetic_programme_title(row, reference_epoch=epoch("2026-12-15T12:00:00")),
                    provider_presentation.BRAND_TITLE,
                )

    def test_channels_numbered_banks_and_adult_rows_are_not_headings(self) -> None:
        for name in ("Sky Sports News", "### Event 01 ###", "*** XXX Adult ***",
                     "UK: Sky ### One", "## News ##", "*_*_*_*_* CineMania Bangla Cinema *_*_*_*_*"):
            with self.subTest(name=name):
                self.assertIsNone(provider_presentation.decorated_heading_label(name))

    def test_heading_identity_policy_is_unchanged(self) -> None:
        # Mapping-level heading identity still requires category corroboration.
        self.assertIsNone(provider_presentation.heading_identity("##### |NO| MOVIES #####", "NORWAY"))


class MarketWrapperTests(unittest.TestCase):
    def test_market_and_platform_wrappers(self) -> None:
        cases = {
            "IT:  SKY CALCIO 1 HD": "SKY CALCIO 1 HD",
            "PL | PolsatBoxGo | Polsat HD": "Polsat HD",
            "PL | TVP | TVP Info FHD": "TVP Info FHD",
            "NPL | METV  | HD": "METV",
            "EX-YU: VAVOOM | SI": "VAVOOM",
            "EX-YU: SPORT KLUB 3 | HR": "SPORT KLUB 3",
            "CRIC || TEN SPORTS": "TEN SPORTS",
            ".UK = Nation Radio": "Nation Radio",
            "|AU| 10 Shake Canberra HD": "10 Shake Canberra HD",
            "(MX) (IZ) Azteca uno (San Juan del Rio)": "Azteca uno (San Juan del Rio)",
            "CA (FR) ICI Tele Saskatchewan HD": "ICI Tele Saskatchewan HD",
            "RU: Musical,Vostok TV": "Vostok TV",
            "PL-M| UltraTV 4K": "UltraTV 4K",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(runner.strip_provider_market_wrapper(name), expected)

    def test_brands_leagues_and_plain_names_are_kept(self) -> None:
        for name in ("ESPN: Deportes", "NFL | Arizona Cardinals", "USA Network",
                     "Sky Sports | Main Event", "Carib (FLOW) CNN", "(CNN) International"):
            with self.subTest(name=name):
                self.assertEqual(runner.strip_provider_market_wrapper(name), name)

    def test_channel_name_titles(self) -> None:
        reference = epoch("2026-12-15T12:00:00")
        cases = {
            "IT:  SKY CALCIO 1 HD": "Sky Calcio 1",
            "PL | PolsatBoxGo | Polsat HD": "Polsat",
            "PT: CBS Reality HD": "CBS Reality",
            "IR: IRIB Sepehr": "IRIB Sepehr",
            "PB : SADA TV HD": "Sada TV",
            "AT | RTL Austria -HD (Local)": "RTL Austria",
            "13th Street -HD (Local) ''hevc h.265''": "13th Street",
            "USA Network": "USA Network",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(
                    runner.synthetic_programme_title(dummy_row(name), reference_epoch=reference),
                    expected,
                )

    def test_long_all_capital_words_in_mixed_names_are_title_cased(self) -> None:
        self.assertEqual(runner._smart_synthetic_title("HINDI Movies"), "Hindi Movies")
        self.assertEqual(runner._smart_synthetic_title("ALB: Dark PRIME 3"), "ALB: Dark Prime 3")
        self.assertEqual(runner._smart_synthetic_title("IRIB Sepehr"), "IRIB Sepehr")

    def test_all_caps_possessive_is_not_capitalized(self) -> None:
        self.assertEqual(runner._smart_synthetic_title("NCAA WOMEN`S BASKETBALL"), "NCAA Women`s Basketball")


class DatedSlotGuideTests(unittest.TestCase):
    def title(self, name: str, at: str, **kwargs) -> str:
        return runner.synthetic_programme_title(
            dummy_row(name, **kwargs), reference_epoch=epoch(at)
        )

    def test_dated_slot_is_an_event_with_the_wrapper_removed(self) -> None:
        name = "(MX) (VIX 04) | NFL Blitz (2026-09-20 12:45:00)"
        self.assertEqual(runner.synthetic_programme_classification(dummy_row(name)), "event")
        self.assertEqual(
            self.title(name, "2026-09-19T12:00:00"),
            "Next event: NFL Blitz on Sep 20, 2026 12:45 PM EDT",
        )
        self.assertEqual(self.title(name, "2026-09-20T17:00:00"), "Live (scheduled): NFL Blitz")
        self.assertEqual(self.title(name, "2026-12-15T12:00:00"), "No upcoming event announced")

    def test_empty_and_sentinel_slots_say_no_event(self) -> None:
        for name in ("US (MLS 038) |  (2098-12-31 08:00:03)", "(Apple) (F1) 050 |  (2098-12-31 08:00:36)"):
            with self.subTest(name=name):
                self.assertEqual(self.title(name, "2026-12-15T12:00:00"), "No Event Scheduled")

    def test_a_numbered_place_without_a_game_says_no_event(self) -> None:
        for name, category in (("TSN+ 96 :", "CANADA (LIVE EVENT ONLY)"), (":Tennis  20", "SPORTS | Tennis Channel"),
                               ("EFL11:", "LIVE | EFL Events"), ("FR| DISNEY+ 15 -", "|EU| DISNEY+ PPV")):
            with self.subTest(name=name):
                self.assertEqual(self.title(name, "2026-12-26T12:00:00", category=category), "No Event Scheduled")
        for name, category, shown in (
                ("NCAAF 51:  Penn State vs. Northwestern", "|NA| USA NCAA", "Penn State vs. Northwestern"),
                ("PPV EVENT 68:", "PPV (LIVE ONLY MATCH TIME)", "Event To Be Announced")):
            with self.subTest(name=name):
                self.assertIn(shown, self.title(name, "2026-12-26T12:00:00", category=category))

    def test_a_bare_place_says_no_event_where_the_list_names_the_games(self) -> None:
        rows = [dummy_row(name, category=category, epg_id="PPV.EVENTS.Dummy.us", server=server) for name, category, server in (
            ("NCAAF 04", "US | Sports", "server_2"), ("NCAAF 02 Florida State vs Oklahoma 530PM", "US | Sports", "server_2"),
            ("NCAAF 05", "US | Sports", "server_1"), ("GB DAZN 26 (LIVE EVENT ONLY)", "SPORTS | DAZN CA/GB", "server_2"))]
        self.assertEqual(runner.mark_places_without_a_game(rows), {"server_2": 1, "server_1": 0})
        titles = [runner.synthetic_programme_title(row, reference_epoch=epoch("2026-12-26T12:00:00")) for row in rows]
        self.assertEqual(titles[:2], ["No Event Scheduled", "Florida State vs Oklahoma (5:30 PM, date not given)"])
        self.assertNotIn("No Event Scheduled", titles[2:])

    def test_underscore_separators_become_punctuation(self) -> None:
        title = self.title(
            "(TC+ 01) |  ATP Tokyo & ATP Beijing: De Minaur_ Alex _ Rublev_ Andrey (2026-10-04 02:55:00)",
            "2026-10-03T12:00:00",
        )
        self.assertIn("De Minaur, Alex - Rublev, Andrey", title)

    def test_slot_of_an_unknown_service_gets_no_start_until_certainly_past(self) -> None:
        name = "(CR) (TDMAX+ 02) | Barrileras Eliminatoria _ San Carlos (2026-10-03 22:20:29)"
        upcoming = runner.decode_synthetic_event_title(dummy_row(name), reference_epoch=epoch("2026-10-02T12:00:00"))
        self.assertIsNone(upcoming.start_epoch)
        self.assertEqual(upcoming.timing_evidence, "unknown_timezone")
        self.assertIn("Barrileras Eliminatoria - San Carlos", upcoming.name)
        self.assertEqual(self.title(name, "2026-10-04T00:00:00"), f"{upcoming.name} (2026-10-03 22:20)")
        self.assertEqual(self.title(name, "2026-10-07T00:00:00"), "No upcoming event announced")

    def test_australian_slot_clock_is_sydney_time(self) -> None:
        # Kick-off was 13:30 in England, ten minutes after the stamp.
        name = "AU (STAN 02) | Manchester United v Liverpool  WSL 2026/27 (2026-10-03 22:20:29)"
        decoded = runner.decode_synthetic_event_title(dummy_row(name), reference_epoch=epoch("2026-10-02T12:00:00"))
        self.assertEqual(decoded.start_epoch, epoch("2026-10-03T12:20:29"))
        self.assertIn("Oct 3, 2026 8:20 AM EDT", self.title(name, "2026-10-02T12:00:00"))

    def test_dated_slot_clock_is_eastern_on_server_3_too(self) -> None:
        # The puck dropped at 7 PM in Denver, 9 PM Eastern.
        name = "US (ESPN+ 500) | Hockey: Islanders vs. Avalanche (Islanders Broadcast) (2026-12-16 21:00:45)"
        row = dummy_row(name, category="ESPN+", server="server_3")
        decoded = runner.decode_synthetic_event_title(row, reference_epoch=epoch("2026-12-15T12:00:00"))
        self.assertEqual(decoded.start_epoch, epoch("2026-12-17T02:00:45"))

    def test_existing_sentinel_slots_now_say_no_event(self) -> None:
        row = dummy_row("(FLSP 999) |  (2098-12-31 08:09:32)", category="FLOSPORTS", server="server_3")
        decoded = runner.decode_synthetic_event_title(row, reference_epoch=epoch("2026-12-15T12:00:00"))
        self.assertEqual((decoded.name, decoded.timing_status), ("No Event Scheduled", "no_event"))


if __name__ == "__main__":
    unittest.main()
