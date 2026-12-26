from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from provider_event_guide import parse_provider_event


def epoch(year, month, day, hour=0, minute=0, second=0):
    return int(datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc).timestamp())


NOW = epoch(2026, 10, 15, 12)


class ProviderEventGuideTests(unittest.TestCase):
    def parse(self, value, **kwargs):
        kwargs.setdefault("reference_epoch", NOW)
        return parse_provider_event(value, **kwargs)

    def test_current_provider_dual_date_labels_corroborate_at_their_precision(self):
        result = self.parse(
            "US (ESPN+ 001) | 2026 Example Cup_ Day 1 (Team Red vs. Team Blue) "
            "Oct 15 7:00AM ET (2026-10-15 07:00:00)"
        )
        self.assertEqual(result.name, "2026 Example Cup Day 1 (Team Red vs. Team Blue)")
        self.assertEqual(result.start_epoch, epoch(2026, 10, 15, 11))
        self.assertEqual(result.timing_status, "scheduled")
        self.assertEqual(result.timing_evidence, "corroborated_provider_datetime")
        self.assertEqual(result.time_label, "Oct 15, 2026 7:00 AM EDT")
        jitter = self.parse(
            "US (ESPN+ 002) | Red vs Blue Oct15 10:00PM ET (2026-10-15 22:00:15)"
        )
        self.assertEqual(jitter.start_epoch, epoch(2026, 10, 16, 2, 0, 15))
        self.assertEqual(jitter.name, "Red vs Blue")
        self.assertIsNone(jitter.explicit_end_epoch)

    def test_conflicting_dates_are_never_turned_into_scheduled_live_windows(self):
        for text in (
            "US (ESPN+ 001) | Red vs Blue Oct 15 7:00AM ET (2026-10-15 08:00:00)",
            "US (ESPN+ 001) | Red vs Blue Oct 15 7:00AM ET (2026-10-15 07:01:00)",
            "PPV EVENT 01: Red vs Blue (2026-10-15 07:00:00 ET) (2026-10-15 07:00:15 ET)",
        ):
            with self.subTest(text=text):
                result = self.parse(text)
                self.assertIsNone(result.start_epoch)
                self.assertEqual(result.timing_status, "ambiguous")

    def test_stale_september_name_decodes_to_the_past_not_next_year(self):
        result = self.parse("US (ESPN+ 001) | Red vs Blue Sep 30 10:00AM")
        self.assertEqual(result.start_epoch, epoch(2026, 9, 30, 14))
        self.assertLess(result.start_epoch, NOW)
        self.assertEqual(result.timing_evidence, "inferred_nearby_year")

    def test_yearless_dates_require_a_nearby_year_and_support_new_year(self):
        rollover = self.parse(
            "PPV EVENT 01: New Year Match (01.02 8:00 PM ET)",
            reference_epoch=epoch(2026, 12, 30, 12),
        )
        self.assertEqual(rollover.start_epoch, epoch(2027, 1, 3, 1))
        self.assertEqual(rollover.time_label, "Jan 2, 2027 8:00 PM EST")
        summer = self.parse(
            "PPV EVENT 01: Summer Match (07.15 9:00 AM ET)", reference_epoch=epoch(2026, 7, 1, 12)
        )
        self.assertEqual(summer.start_epoch, epoch(2026, 7, 15, 13))
        distant = self.parse("US (ESPN+ 001) | Red vs Blue Feb 1 7:00PM ET")
        self.assertIsNone(distant.start_epoch)
        self.assertEqual(distant.timing_evidence, "year_unresolved")

    def test_month_names_accept_explicit_year_before_or_after_the_clock(self):
        for label in (
            "Oct 15 2026 7:00PM ET", "Oct 15, 2026 7:00PM ET",
            "2026 Oct 15 7:00PM ET", "Oct 15 7:00PM ET 2026",
        ):
            with self.subTest(label=label):
                result = self.parse("PPV EVENT 01: Red vs Blue " + label)
                self.assertEqual(result.start_epoch, epoch(2026, 10, 15, 23))
                self.assertEqual(result.name, "Red vs Blue")

    def test_utc_and_numeric_offset_clocks_preserve_the_actual_instant(self):
        for label, expected in (
            ("2026-10-15T19:30:15Z", epoch(2026, 10, 15, 19, 30, 15)),
            ("2026-10-15 19:30 UTC", epoch(2026, 10, 15, 19, 30)),
            ("2026-10-15T19:30:00+02:00", epoch(2026, 10, 15, 17, 30)),
            ("2026-10-15T19:30:00-0400", epoch(2026, 10, 15, 23, 30)),
        ):
            with self.subTest(label=label):
                result = self.parse("PPV EVENT 01: Red vs Blue " + label)
                self.assertEqual(result.start_epoch, expected)
                self.assertEqual(result.name, "Red vs Blue")

    def test_naive_clocks_need_a_known_route_or_documented_legacy_format(self):
        unknown = self.parse("AU: NETFLIX PPV 1 - Red vs Blue Oct 15 7:00PM")
        self.assertIsNone(unknown.start_epoch)
        self.assertEqual(unknown.timing_evidence, "unknown_timezone")
        known = self.parse("ESPNPLAY 001 | Red vs Blue Oct 15 7:00PM", family="us_espn_play")
        self.assertEqual(known.start_epoch, epoch(2026, 10, 15, 23))
        legacy = self.parse("PPV EVENT 01: Red vs Blue (2026-10-15 19:00:00)", family="ppv_event")
        self.assertEqual(legacy.start_epoch, epoch(2026, 10, 15, 23))
        for zone in ("PDT", "JST", "HST", "KST", "SGT", "NZST", "jst", "ET+4", "Asia/Tokyo"):
            with self.subTest(zone=zone):
                unsupported = self.parse("US (ESPN+ 001) | Red vs Blue Oct 15 7:00PM " + zone)
                self.assertIsNone(unsupported.start_epoch)
                unsupported_end = self.parse("US (ESPN+ 001) | Red vs Blue Oct 15 7:00PM-9:00PM " + zone)
                self.assertIsNone(unsupported_end.start_epoch)
                self.assertIsNone(unsupported_end.explicit_end_epoch)
        outside_legacy = self.parse("PPV EVENT 01: Red vs Blue (2026-10-15 19:00:00) JST")
        self.assertIsNone(outside_legacy.start_epoch)

    def test_nonexistent_and_ambiguous_eastern_times_are_rejected(self):
        cases = (
            ("2026-03-08 02:30:00 ET", "invalid"),
            ("2026-11-01 01:30:00 ET", "ambiguous"),
            ("2026-07-15 09:00:00 EST", "invalid"),
            ("2026-12-15 09:00:00 EDT", "invalid"),
        )
        for stamp, status in cases:
            with self.subTest(stamp=stamp):
                result = self.parse("PPV EVENT 01: Red vs Blue (" + stamp + ")")
                self.assertIsNone(result.start_epoch)
                self.assertEqual(result.timing_status, status)

    def test_explicit_est_and_edt_disambiguate_fall_back_hour(self):
        edt = self.parse("PPV EVENT 01: Red vs Blue (2026-11-01 01:30:00 EDT)")
        est = self.parse("PPV EVENT 01: Red vs Blue (2026-11-01 01:30:00 EST)")
        self.assertEqual(edt.start_epoch, epoch(2026, 11, 1, 5, 30))
        self.assertEqual(est.start_epoch, epoch(2026, 11, 1, 6, 30))

    def test_explicit_end_points_are_retained_without_a_guessed_duration(self):
        full = self.parse("PPV EVENT 01: Red vs Blue (2026-10-15T19:00Z) to (2026-10-15T22:00Z)")
        self.assertEqual(full.start_epoch, epoch(2026, 10, 15, 19))
        self.assertEqual(full.explicit_end_epoch, epoch(2026, 10, 15, 22))
        self.assertEqual(full.name, "Red vs Blue")
        clock = self.parse("US (ESPN+ 001) | Red vs Blue Oct 15 11:00PM-1:00AM ET")
        self.assertEqual(clock.start_epoch, epoch(2026, 10, 16, 3))
        self.assertEqual(clock.explicit_end_epoch, epoch(2026, 10, 16, 5))
        self.assertEqual(clock.name, "Red vs Blue")
        single = self.parse("PPV EVENT 01: Red vs Blue (2026-10-15 19:00:00 ET)")
        self.assertIsNone(single.explicit_end_epoch)

    def test_invalid_calendar_offset_or_range_never_gets_an_epoch(self):
        for label in (
            "(2026-02-30 19:00:00 ET)", "(2026-10-15 25:00:00 ET)",
            "(10.15 13:00PM ET)", "2026-10-15T19:30:00+25:00",
            "(2026-10-15 07:000 ET)", "(2026-10-15 07:00:001 ET)",
            "(2098-01-01 00:00:00)",
            "(2026-10-15T19:00Z) to (2026-10-15T18:00Z)",
            "(2026-10-15T19:00Z) to (2026-10-18T19:00Z)",
        ):
            with self.subTest(label=label):
                result = self.parse("PPV EVENT 01: Red vs Blue " + label)
                self.assertIsNone(result.start_epoch)

    def test_provider_off_air_no_event_and_blank_states_override_old_dates(self):
        for payload, status, expected in (
            ("No Event Scheduled", "no_event", "No Event Scheduled"),
            ("OFF AIR", "off_air", "Off Air"),
            ("Coming Soon", "tba", "Event To Be Announced"),
            ("", "tba", "Event To Be Announced"),
        ):
            with self.subTest(payload=payload):
                result = self.parse("US (ESPN+ 001) | " + payload + " (2026-10-15 07:00:00)")
                self.assertEqual(result.timing_status, status)
                self.assertEqual(result.name, expected)
                self.assertIsNone(result.start_epoch)
        self.assertEqual(self.parse(None).timing_status, "tba")

    def test_slot_and_quality_cleanup_preserves_event_identity(self):
        for label in (
            "US (ESPN 003) | Red vs Blue (HD)", "US (ESPNPLAY 003) | Red vs Blue FHD",
            "US ESPNPLAY 003 | Red vs Blue HD", "(FLSP 003) | Red vs Blue HD",
            "USA - FLO 3: Red vs Blue HD", "NFL | 03 - Red vs Blue HD",
            "US: DAZN PPV 3 - Red vs Blue HD", "PPV EVENT 03: Red vs Blue HD",
        ):
            with self.subTest(label=label):
                self.assertEqual(self.parse(label).name, "Red vs Blue")

    def test_controls_and_size_bounds_fail_closed_without_poisoning_output(self):
        result = self.parse("US (ESPN+ 001) | Red\x00 vs Blue Oct 15 7:00PM ET")
        self.assertNotIn("\x00", result.name)
        self.assertIsNone(result.start_epoch)
        self.assertEqual(result.timing_evidence, "control_characters")
        clean_spaces = self.parse("US (ESPN+ 001) | Red\n vs\t Blue Oct 15 7:00PM ET")
        self.assertEqual(clean_spaces.start_epoch, epoch(2026, 10, 15, 23))
        self.assertEqual(self.parse("A" * 2049).timing_status, "invalid")
        for unsafe in ("\ud800", "\uffff", "\u202e"):
            with self.subTest(unsafe=repr(unsafe)):
                unsafe_result = self.parse("US (ESPN+ 001) | Red" + unsafe + " vs Blue Oct 15 7:00PM ET")
                self.assertIsNone(unsafe_result.start_epoch)
                self.assertNotIn(unsafe, unsafe_result.name)
        too_many = self.parse("Match " + " (2026-10-15 19:00:00 ET)" * 5)
        self.assertIsNone(too_many.start_epoch)
        self.assertEqual(too_many.timing_status, "ambiguous")

    def test_parenthesized_us_espn_play_bank_prefix_and_bare_slots(self):
        result = self.parse("(US) ESPN PLAY 1 | Red vs Blue Oct15 7:00PM ET", family="us_espn_play")
        self.assertEqual(result.name, "Red vs Blue")
        self.assertEqual(result.start_epoch, epoch(2026, 10, 15, 23))
        bare = self.parse("(US) ESPN PLAY1", family="us_espn_play")
        self.assertEqual(bare.timing_status, "tba")
        self.assertEqual(bare.name, "Event To Be Announced")

    def test_australian_espn_play_accepts_explicit_utc_but_never_assumes_eastern(self):
        result = self.parse("(AU) ESPN PLAY 1 | Red vs Blue 2026-10-15T19:00:00Z", family="au_espn_play")
        self.assertEqual(result.name, "Red vs Blue")
        self.assertEqual(result.start_epoch, epoch(2026, 10, 15, 19))
        for date in ("Oct15 7:00PM", "(2026-10-15 19:00:00)"):
            with self.subTest(date=date):
                naive = self.parse("(AU) ESPN PLAY1 | Red vs Blue " + date, family="au_espn_play")
                self.assertIsNone(naive.start_epoch)
                self.assertEqual(naive.timing_evidence, "unknown_timezone")

    def test_linear_espn_names_are_not_removed_as_play_bank_prefixes(self):
        for name in ("ESPN", "ESPN2", "(US) ESPN 2", "(AU) ESPN", "(US) ESPN PLAY 1000", "(US) ESPN PLAY 0"):
            with self.subTest(name=name):
                self.assertEqual(self.parse(name).name, name)

    def test_explicit_start_marker_is_removed_with_its_date_only(self):
        result = self.parse(
            "MLB01: Team Red vs Team Blue start:2026-09-30 19:00:00",
            family="league_event", category="USA | MLB",
        )
        self.assertEqual(result.name, "Team Red vs Team Blue")
        self.assertEqual(result.start_epoch, epoch(2026, 9, 30, 23))
        self.assertLess(result.start_epoch, NOW)
        self.assertEqual(
            self.parse("PPV EVENT 01: Fresh Start (2026-10-15 19:00:00 ET)").name,
            "Fresh Start",
        )
        self.assertEqual(self.parse("PPV EVENT 01: Game start: time TBA").timing_status, "tba")

    def test_labeled_mlb_start_stop_ranges_preserve_both_exact_endpoints(self):
        cases = (
            (
                "MLB 02 : Brewers x Dodgers Start:2026-10-16 01:00:00 stop 2026-10-16 08:13:20",
                "Brewers x Dodgers", epoch(2026, 10, 16, 5), epoch(2026, 10, 16, 12, 13, 20),
            ),
            (
                "MLB 02 | Dodgers x Phillies start:2026-07-21 23:40:00 stop:2026-07-22 06:53:20",
                "Dodgers x Phillies", epoch(2026, 7, 22, 3, 40), epoch(2026, 7, 22, 10, 53, 20),
            ),
            (
                "MLB02| Red x Blue Start:2026-10-16T01:00:00Z END:2026-10-16T08:13:20Z",
                "Red x Blue", epoch(2026, 10, 16, 1), epoch(2026, 10, 16, 8, 13, 20),
            ),
        )
        for label, name, start, end in cases:
            with self.subTest(label=label):
                result = self.parse(label, family="league_event", category="|NA| USA MLB")
                self.assertEqual(result.name, name)
                self.assertEqual(result.start_epoch, start)
                self.assertEqual(result.explicit_end_epoch, end)
                self.assertEqual(result.timing_status, "scheduled")

    def test_configured_naive_iso_offset_resolves_mlb_range_and_displays_eastern(self):
        result = self.parse(
            "MLB 02 : Brewers x Dodgers Start:2026-10-16 01:00:00 stop 2026-10-16 08:13:20",
            family="league_event", category="|NA| USA MLB", naive_iso_timezone="+01:00",
        )
        self.assertEqual(result.start_epoch, 1792108800)
        self.assertEqual(result.explicit_end_epoch, 1792134800)
        self.assertEqual(result.explicit_end_epoch - result.start_epoch, 26000)
        self.assertEqual(result.time_label, "Oct 15, 2026 8:00 PM EDT")
        self.assertEqual(result.timezone, "UTC+01:00")

    def test_configured_iso_offset_never_overrides_explicit_zones_or_range_inheritance(self):
        for start_zone, stop_zone, expected in (
            ("Z", "Z", epoch(2026, 10, 16, 1)),
            (" ET", " ET", epoch(2026, 10, 16, 5)),
            ("+02:00", "+02:00", epoch(2026, 10, 15, 23)),
            ("", " ET", epoch(2026, 10, 16, 5)),
            ("Z", " ET", epoch(2026, 10, 16, 1)),
        ):
            with self.subTest(start_zone=start_zone, stop_zone=stop_zone):
                result = self.parse(
                    f"MLB02| Red x Blue start:2026-10-16 01:00:00{start_zone} "
                    f"stop:2026-10-16 08:13:20{stop_zone}",
                    family="league_event", category="|NA| USA MLB", naive_iso_timezone="+01:00",
                )
                self.assertEqual(result.start_epoch, expected)
                self.assertIn("EDT", result.time_label)
        clock_range = self.parse(
            "MLB02| Red x Blue 2026-10-16 01:00:00 until 08:13:20 ET",
            family="league_event", category="|NA| USA MLB", naive_iso_timezone="+01:00",
        )
        self.assertEqual(clock_range.start_epoch, epoch(2026, 10, 16, 5))
        self.assertEqual(clock_range.explicit_end_epoch, epoch(2026, 10, 16, 12, 13, 20))

    def test_configured_iso_offset_preserves_same_wall_explicit_corroboration(self):
        for iso, expected in (
            ("07:00:00", epoch(2026, 10, 15, 11)),
            ("07:00:15", epoch(2026, 10, 15, 11, 0, 15)),
            ("12:00:15", epoch(2026, 10, 15, 11, 0, 15)),
        ):
            with self.subTest(iso=iso):
                result = self.parse(
                    f"US (ESPN+ 001) | Red vs Blue Oct15 7:00AM ET (2026-10-15 {iso})",
                    naive_iso_timezone="+01:00",
                )
                self.assertEqual(result.start_epoch, expected)
                self.assertEqual(result.timing_evidence, "corroborated_provider_datetime")
                self.assertEqual(result.time_label, "Oct 15, 2026 7:00 AM EDT")
        for iso in ("07:01:00", "12:01:00", "13:00:00"):
            with self.subTest(conflicting_iso=iso):
                result = self.parse(
                    f"US (ESPN+ 001) | Red vs Blue Oct15 7:00AM ET (2026-10-15 {iso})",
                    naive_iso_timezone="+01:00",
                )
                self.assertIsNone(result.start_epoch)
                self.assertEqual(result.timing_status, "ambiguous")
        conflict = self.parse(
            "PPV EVENT 01: Red vs Blue (2026-10-15 07:00:00 ET) "
            "(2026-10-15 07:00:00Z) (2026-10-15 07:00:00)",
            naive_iso_timezone="+01:00",
        )
        self.assertEqual(conflict.timing_status, "ambiguous")
        self.assertIsNone(conflict.start_epoch)

    def test_configured_iso_offset_never_moves_a_lone_parenthesized_stamp(self):
        # Provider names of December 2026. The guides of other channels list the
        # same games at these Eastern times.
        for label, family, expected in (
            ("US (ESPN+ 010) | Football: San Diego St vs. UNLV (San Diego St vs. UNLV) (2026-12-24 19:00:00)",
             "us_espn_plus", epoch(2026, 12, 25, 0)),
            ("US (ESPN+ 019) | Basketball: Spurs vs. Knicks (Spurs vs. Knicks) (2026-12-25 12:00:05)",
             "us_espn_plus", epoch(2026, 12, 25, 17, 0, 5)),
            ("(FLSP 304) | FloGrappling: IBJJF Kids INTL Las Vegas (Mat 26) (2026-12-12 12:30:40)",
             "flosports", epoch(2026, 12, 12, 17, 30, 40)),
            ("US (Flo 780) | [Hockey|2025 Tahoe Knight Monsters vs Idaho Steelheads Away] (2025-11-01 21:10:05)",
             "us_flo", epoch(2025, 11, 2, 1, 10, 5)),
        ):
            with self.subTest(label=label):
                result = self.parse(label, family=family, naive_iso_timezone="+01:00")
                self.assertEqual(result.start_epoch, expected)
                self.assertEqual(result.timing_status, "scheduled")
                self.assertEqual(result.timezone, "America/New_York")
                self.assertEqual(result, self.parse(label, family=family))

    def test_a_lone_stamp_has_the_clock_of_its_service(self):
        # Provider names of autumn 2026, ten minutes before the known start of each game.
        for label, expected in (
            ("PL+ 019| Ipswich Town v Brentford (2026-10-17 13:50:00)", epoch(2026, 10, 17, 13, 50)),
            ("UK (MAX 006) | Shenzhen Open | Final | Evening Session (2026-10-17 11:30:00)", epoch(2026, 10, 17, 11, 30)),
            ("AU (STAN 033) | Manchester City v Ipswich Town  Premier League Matchweek 7 2026/2027 (2026-10-18 00:50:34)",
             epoch(2026, 10, 17, 13, 50, 34)),
            ("(MX) (VIX 04) | Toluca (F) vs. Santos Laguna (F) (2026-10-19 19:40:00)", epoch(2026, 10, 19, 23, 40)),
            ("(Fanatiz 100) | Once Caldas vs Llaneros (2026-10-19 21:10:00)", epoch(2026, 10, 20, 1, 10)),
        ):
            with self.subTest(label=label):
                result = self.parse(label)
                self.assertEqual((result.start_epoch, result.timing_status), (expected, "scheduled"))
                self.assertTrue(result.time_label.endswith("EDT"), result.time_label)

    def test_a_lone_stamp_of_an_unknown_service_names_no_clock(self):
        label = "(CR) (TDMAX+ 19) | Barrileras Eliminatoria _ San Carlos (2026-10-17 09:00:00)"
        result = self.parse(label)
        self.assertIsNone(result.start_epoch)
        self.assertEqual((result.timing_evidence, result.time_label), ("unknown_timezone", "2026-10-17 09:00"))
        self.assertEqual(self.parse("(CR) (TDMAX+ 19) | Red v Blue (2026-08-29 11:20:00)").timing_status, "past")

    def test_configured_iso_offset_leaves_human_dates_and_default_calls_unchanged(self):
        for label in ("Oct16 1:00AM", "(10.16 1:00AM)"):
            with self.subTest(label=label):
                result = self.parse("US (ESPN+ 001) | Red vs Blue " + label, naive_iso_timezone="+01:00")
                self.assertEqual(result.start_epoch, epoch(2026, 10, 16, 5))
        label = "PPV EVENT 01: Red vs Blue 2026-10-15T07:00:00Z (2026-10-15 07:00:00)"
        self.assertEqual(self.parse(label, family="ppv_event").timing_status, "ambiguous")
        configured = self.parse(label, naive_iso_timezone="+01:00")
        self.assertEqual(configured.start_epoch, epoch(2026, 10, 15, 7))
        self.assertEqual(configured.time_label, "Oct 15, 2026 3:00 AM EDT")
        default = self.parse("MLB02| Red x Blue start:2026-10-16 01:00:00", category="USA MLB")
        self.assertEqual(default.start_epoch, epoch(2026, 10, 16, 5))

    def test_configured_fixed_offset_displays_winter_and_dst_transitions_without_guessing(self):
        for stamp, label in (
            ("2026-12-16 01:00:00", "Dec 15, 2026 7:00 PM EST"),
            ("2026-03-08 07:30:00", "Mar 8, 2026 1:30 AM EST"),
            ("2026-03-08 08:30:00", "Mar 8, 2026 3:30 AM EDT"),
            ("2026-11-01 06:30:00", "Nov 1, 2026 1:30 AM EDT"),
            ("2026-11-01 07:30:00", "Nov 1, 2026 1:30 AM EST"),
        ):
            with self.subTest(stamp=stamp):
                result = self.parse("MLB02| Red x Blue start:" + stamp, naive_iso_timezone="+01:00")
                self.assertEqual(result.timing_status, "scheduled")
                self.assertEqual(result.time_label, label)
        for stamp, status in (
            ("2026-03-08 02:30:00 ET", "invalid"),
            ("2026-11-01 01:30:00 ET", "ambiguous"),
        ):
            with self.subTest(explicit_eastern=stamp):
                result = self.parse("MLB02| Red x Blue start:" + stamp, naive_iso_timezone="+01:00")
                self.assertIsNone(result.start_epoch)
                self.assertEqual(result.timing_status, status)

    def test_invalid_configured_iso_timezone_fails_before_parsing(self):
        for zone in (None, True, "PST", "America/New_York", "+15:00", "+01:99", " +01:00", " "):
            with self.subTest(zone=zone):
                with self.assertRaises(ValueError):
                    self.parse("No Event Scheduled", naive_iso_timezone=zone)

    def test_labeled_ranges_reject_invalid_endpoints_and_remove_stop_labels(self):
        for start, end in (
            ("2026-10-16 08:00:00", "2026-10-16 01:00:00"),
            ("2026-10-16 01:00:00", "2026-10-16 01:00:00"),
            ("2026-10-16 01:00:00", "2026-10-18 01:00:01"),
            ("2026-10-16 01:00:00", "2026-10-16 25:00:00"),
        ):
            with self.subTest(start=start, end=end):
                result = self.parse(
                    f"MLB 02 | Red x Blue start:{start} stop:{end}",
                    family="league_event", category="|NA| USA MLB",
                )
                self.assertEqual(result.name, "Red x Blue")
                self.assertEqual(result.timing_status, "invalid")
                self.assertIsNone(result.start_epoch)
                self.assertIsNone(result.explicit_end_epoch)
        boundary = self.parse(
            "MLB02| Red x Blue start:2026-10-16 01:00:00 end:2026-10-18 01:00:00",
            family="league_event", category="|NA| USA MLB",
        )
        self.assertEqual(boundary.explicit_end_epoch - boundary.start_epoch, 48 * 3600)

    def test_labeled_ranges_never_override_unknown_zones_or_conflicting_dates(self):
        for label in (
            "MLB02| Red x Blue start:2026-10-16 01:00:00 PST stop:2026-10-16 08:00:00",
            "MLB02| Red x Blue start:2026-10-16 01:00:00 stop:2026-10-16 08:00:00 JST",
            "MLB02| Red x Blue start:2026-10-16 01:00:00 stop:2026-10-16 08:00:00 (2026-10-16 09:00:00)",
        ):
            with self.subTest(label=label):
                result = self.parse(label, family="league_event", category="|NA| USA MLB")
                self.assertIsNone(result.start_epoch)
                self.assertIsNone(result.explicit_end_epoch)
                self.assertNotRegex(result.name.casefold(), r"\b(?:start|stop|end)\s*:?")
        unmarked = self.parse(
            "MLB02| Red x Blue 2026-10-16 01:00:00 stop:2026-10-16 08:00:00",
            family="league_event", category="|NA| USA MLB",
        )
        self.assertIsNone(unmarked.start_epoch)
        unknown = self.parse(
            "AU: Red x Blue start:2026-10-16 01:00:00 stop:2026-10-16 08:00:00"
        )
        self.assertIsNone(unknown.start_epoch)
        self.assertEqual(unknown.timing_evidence, "unknown_timezone")

    def test_mixed_case_unsupported_zones_reject_both_labeled_range_endpoints(self):
        for zone in ("Jst", "Hst", "Kst", "Sgt", "Hkt", "Nzst", "Nzdt", "Akst", "Akdt", "Acst", "Acdt", "Awst"):
            for endpoint in ("start", "stop"):
                with self.subTest(zone=zone, endpoint=endpoint):
                    start_zone = f" {zone}" if endpoint == "start" else ""
                    stop_zone = f" {zone}" if endpoint == "stop" else ""
                    result = self.parse(
                        f"MLB02| Red x Blue start:2026-10-16 01:00:00{start_zone} "
                        f"stop:2026-10-16 08:00:00{stop_zone}",
                        family="league_event", category="|NA| USA MLB",
                    )
                    self.assertIsNone(result.start_epoch)
                    self.assertIsNone(result.explicit_end_epoch)
                    self.assertEqual(result.timing_evidence, "unknown_timezone")

    def test_nfl_clock_without_a_date_never_gets_a_scheduled_epoch(self):
        result = self.parse("NFL |01-TNF 8:15pm Eagles at Bears", family="league_event", category="NFL")
        self.assertEqual(result.name, "Eagles at Bears")
        self.assertEqual(result.time_label, "TNF 8:15 PM")
        self.assertEqual(result.timing_status, "unscheduled")
        self.assertIsNone(result.start_epoch)
        self.assertIsNone(result.explicit_end_epoch)

    def test_unnumbered_summer_league_day_without_year_or_clock_stays_unscheduled(self):
        result = self.parse(
            "NBA Summer League Mavericks vs Thunder jul 16",
            family="league_event", category="NBA",
        )
        self.assertEqual(result.name, "NBA Summer League Mavericks vs Thunder jul 16")
        self.assertEqual(result.timing_status, "unscheduled")
        self.assertIsNone(result.start_epoch)

    def test_title_leaves_out_the_time_and_the_slot_wherever_they_stand(self):
        """The first form is server 2's, reported by the owner on 18 December 2026."""
        for name, category, title in (
            ("Charlotte Hornets vs Oklahoma City Thunder (Hornets) @ Oct 18 7:00 PM :NBA 01", "US | NBA",
             "Charlotte Hornets vs Oklahoma City Thunder (Hornets)"),
            ("NBA 01: Lakers vs Celtics @ Oct 19 8:30 PM", "US | NBA", "Lakers vs Celtics"),
            ("Leafs @ Bruins @ Oct 19 8:30 PM :NHL 03", "US | NHL", "Leafs @ Bruins"),
            # The number of a card is part of its name, the number of a slot is not.
            ("UFC 310: Pantoja vs Asakura @ Oct 19 10 PM ET", "US | UFC", "UFC 310: Pantoja vs Asakura"),
            ("Main Card: UFC 310 @ Oct 19 10 PM ET", "US | UFC", "Main Card: UFC 310"),
            ("UFC 05: Main Card @ Oct 19 10 PM ET", "US | UFC", "Main Card"),
            ("US (Flo 780) | Tahoe vs Idaho (2026-10-19 21:10:05)", "US | FLO", "Tahoe vs Idaho"),
        ):
            with self.subTest(name=name):
                result = self.parse(name, category=category)
                self.assertEqual((result.name, result.timing_status), (title, "scheduled"))

    def test_a_place_behind_the_game_tells_the_clock_of_its_service(self):
        """Other channels' guides had the English games of this day 0 to 30 minutes after the time in the name."""
        now = epoch(2026, 12, 26, 12)
        for name, category, start in (
            ("English Football League: Wolves vs Swansea City @ Dec 26 9:30 AM :Paramount+  07", "SPORTS | Paramount+",
             epoch(2026, 12, 26, 14, 30)),
            ("Utah Jazz vs Indiana Pacers @ Dec 26 5:00 PM :NBA  03", "SPORTS", epoch(2026, 12, 26, 22)),
            ("SC: Top Games of the Year C @ Dec 26 04:30 :TSN+  11", "SPORTS | TSN+", None),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.parse(name, reference_epoch=now, category=category).start_epoch, start)

    def test_a_game_without_a_time_leaves_out_its_slot_too(self):
        for name, title in (
            ("WHL 00: Calgary @ Portland - #202", "Calgary @ Portland - #202"),
            ("AFL TV 00 | Collingwood vs Carlton 10.30", "Collingwood vs Carlton 10.30"),
            ("TH | MonoMax PL 01: Brentford vs Newcastle United", "Brentford vs Newcastle United"),
            ("US-DAZN 3 HD (D): MICHIGAN @ IOWA", "MICHIGAN @ IOWA"),
            ("UK: DAZN PPV 20 - Anderlecht vs. Malines | Jupiler Pro League - | 8K EXCLUSIVE",
             "Anderlecht vs. Malines | Jupiler Pro League"),
            ("UK: NETFLIX PPV 1 - | 8K EXCLUSIVE", "NETFLIX PPV 1"),
            # The number of a card, and a league beside the channel's own name, stay.
            ("DE - OKTAGON 99: Aras vs. Flores", "OKTAGON 99: Aras vs. Flores"),
            ("NCAAF 01: ESPN", "NCAAF 01: ESPN"),
            ("EFL L1 | Leicester City (Stream 1)", "EFL L1 | Leicester City (Stream 1)"),
        ):
            with self.subTest(name=name):
                result = self.parse(name)
                self.assertEqual((result.name, result.timing_status), (title, "unscheduled"))

    def test_flsp_without_pipe_keeps_source_event_name_and_explicit_date(self):
        result = self.parse(
            "(FLSP 001) bikes: Tour of Example (2026-10-15 12:00:00)",
            family="flosports", category="FLOSPORTS",
        )
        self.assertEqual(result.name, "bikes: Tour of Example")
        self.assertEqual(result.start_epoch, epoch(2026, 10, 15, 16))


if __name__ == "__main__":
    unittest.main()
