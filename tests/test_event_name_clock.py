import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import event_name_clock as clock  # noqa: E402

CONTRACT = json.loads((ROOT / "contracts/event_names_cases.json").read_text(encoding="utf-8"))


def epoch(text):
    return int(datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())


def read(name, *, now, seen=None, absent=None, eastern=False):
    return clock.event_time(
        clock.read_name_times(name), now=now, seen=seen, absent=absent,
        default_zone="America/New_York" if eastern else "", month_first=True if eastern else None,
    )


class SharedCaseTests(unittest.TestCase):
    """The names SKytv reads the same way on the device."""

    def test_every_shared_case(self):
        now = epoch(CONTRACT["now"])
        for case in CONTRACT["cases"]:
            with self.subTest(name=case["name"], age=case["age"]):
                age = {
                    "new": {"seen": now, "absent": now - 86400},
                    "old": {"seen": now - 9 * 86400}, "unknown": {},
                }[case["age"]]
                found = read(case["name"], now=now, eastern=case.get("easternMarket", False), **age)
                if case["status"] == "none":
                    self.assertIsNone(found)
                    continue
                self.assertEqual(found.status, case["status"])
                self.assertEqual(found.words, case["words"])
                self.assertEqual(found.start_epoch, epoch(case["start"]) if "start" in case else None)
                self.assertEqual(found.end_epoch, epoch(case["end"]) if "end" in case else None)
                times = clock.read_name_times(case["name"])
                self.assertEqual(clock.event_title(case["name"], times), case["title"])


class WeekdayTests(unittest.TestCase):
    NAME = "03. EPL 01 | Brentford vs Newcastle United (Sat 12:30 UK)"
    KICK_OFF = epoch("2026-12-26T12:30:00Z")  # of a name written in the week before

    def test_the_owners_two_channels(self):
        """Server 2, LIVE | EPL Events, seen by the owner on Friday, 25 December 2026.

        Both games had been played on the Saturday before; the provider had not
        renamed the channels yet.
        """
        for name, start in (
            (self.NAME, "2026-12-19T12:30:00Z"),
            ("01. EPL | Goal Rush Match Day # 16 (Sat 15:00 UK)", "2026-12-19T15:00:00Z"),
        ):
            with self.subTest(name=name):
                photo = epoch("2026-12-25T05:06:00Z")
                self.assertEqual(read(name, now=photo).status, "open")
                named = epoch("2026-12-17T09:00:00Z")
                known = read(name, now=photo, seen=named, absent=named - 43200)
                self.assertEqual((known.status, known.start_epoch), ("scheduled", epoch(start)))

    def test_a_match_over_several_days_ends_after_its_last_day(self):
        name = "07. 2nd Test | South Africa vs England (Sat-Wed 08:00 UK)"
        seen = epoch("2026-12-19T09:00:00Z")
        for days, status in ((1, "open"), (11, "open"), (13, "past")):
            with self.subTest(days=days):
                found = read(name, now=seen + days * 86400, seen=seen, absent=seen - 3600)
                self.assertEqual((found.status, found.start_epoch), (status, None))

    def test_an_old_name_never_becomes_next_weeks_game(self):
        seen = epoch("2026-12-22T09:00:00Z")
        for now in ("2026-12-23T09:00:00Z", "2026-12-26T13:00:00Z", "2027-01-01T09:00:00Z", "2027-06-01T09:00:00Z"):
            with self.subTest(now=now):
                found = read(self.NAME, now=epoch(now), seen=seen, absent=seen - 3600)
                self.assertEqual(found.start_epoch, self.KICK_OFF)

    def test_a_saturday_between_two_reads_leaves_the_day_open(self):
        found = read(self.NAME, now=epoch("2026-12-28T09:00:00Z"),
                     seen=epoch("2026-12-28T09:00:00Z"), absent=epoch("2026-12-25T09:00:00Z"))
        self.assertEqual((found.status, found.start_epoch), ("open", None))
        self.assertEqual(found.words, "Sat 12:30 UK")

    def test_a_name_first_seen_during_its_game(self):
        found = read(self.NAME, now=self.KICK_OFF + 3600, seen=self.KICK_OFF + 3600, absent=self.KICK_OFF - 86400)
        self.assertEqual(found.start_epoch, self.KICK_OFF)

    def test_unknown_age_gives_no_start(self):
        self.assertEqual(read(self.NAME, now=self.KICK_OFF - 86400).status, "open")

    def test_uk_clock_follows_british_summer_time(self):
        seen = epoch("2026-08-28T09:00:00Z")
        found = read(self.NAME, now=seen, seen=seen, absent=seen - 3600)
        self.assertEqual(found.start_epoch, epoch("2026-08-29T11:30:00Z"))

    def test_a_missing_or_doubled_wall_clock_stays_open(self):
        for seen, name in (
            ("2026-03-27T09:00:00Z", "Red vs Blue (Sun 01:30 UK)"),  # clocks go forward at 01:00
            ("2026-10-23T09:00:00Z", "Red vs Blue (Sun 01:30 UK)"),  # and back at 02:00
        ):
            now = epoch(seen)
            self.assertEqual(read(name, now=now, seen=now, absent=now - 3600).status, "open")


class DateTests(unittest.TestCase):
    NOW = epoch("2026-12-25T10:00:00Z")

    def test_a_sibling_stamp_gives_the_year(self):
        found = read("US (ESPN+ 001) | Main Feed Jun 07 7:30AM ET (2026-06-07 07:30:00)", now=self.NOW, eastern=True)
        self.assertEqual(found.start_epoch, epoch("2026-06-07T11:30:00Z"))

    def test_new_year_rolls_over_only_for_a_known_new_name(self):
        name = "Red vs Blue 02/01 19:00 UK"
        self.assertEqual(read(name, now=self.NOW).status, "open")

    def test_two_orders_of_a_numeric_date(self):
        now = epoch("2026-09-01T10:00:00Z")
        age = {"seen": now, "absent": now - 3600}
        self.assertEqual(read("Red vs Blue 09/11 8pm ET", now=now, eastern=True, **age).start_epoch,
                         epoch("2026-09-12T00:00:00Z"))
        # The 9th of November or the 11th of September: not said.
        self.assertEqual(read("Red vs Blue 09/11 8pm ET", now=now, **age).status, "open")

    def test_season_bound_zone_words_must_fit_the_season(self):
        self.assertEqual(read("Red vs Blue Sat 26 Dec 2026 3pm EDT", now=self.NOW).status, "open")
        self.assertEqual(read("Red vs Blue Sat 26 Dec 2026 3pm EST", now=self.NOW).start_epoch,
                         epoch("2026-12-26T20:00:00Z"))

    def test_a_past_date_needs_no_zone(self):
        self.assertEqual(read("Red vs Blue | 11-09-2023 9:00pm", now=self.NOW).status, "past")

    def test_clocks_that_disagree_give_no_start(self):
        found = read("Red vs Blue // UK Sat 26 Dec 7:45pm // ET Sat 26 Dec 1:45pm", now=self.NOW)
        self.assertEqual((found.status, found.start_epoch), ("open", None))


class FittingMomentTests(unittest.TestCase):
    """At which moments the event of a name can begin, before anybody knows its day."""

    # Friday, 25 December 2026, noon in New York.
    FIRST = epoch("2026-12-25T17:00:00Z")

    def moments(self, name, days=7, zone="America/New_York"):
        found = clock.fitting_moments(
            clock.read_name_times(name), first=self.FIRST, last=self.FIRST + days * 86400, default_zone=zone)
        return [datetime.fromtimestamp(moment, timezone.utc).strftime("%d %H:%M") for moment in sorted(found)]

    def test_an_hour_alone_fits_every_day(self):
        self.assertEqual(self.moments("NFL  | 11 - 1pm Panthers at Steelers", days=3), ["25 18:00", "26 18:00", "27 18:00"])

    def test_what_the_name_says_of_the_day_must_fit(self):
        for name, moments in {
            "NFL  | 16 - MNF 8:15pm Giants at Lions": ["29 01:15"],
            "NFL  | 05 - 12/26 4:30pm Bengals at Colts": ["26 21:30"],
            "LOI 10: Sligo Rovers FC vs Bohemian FC // UK Sat 7:45pm // ET Sat 2:45pm": ["26 19:45"],
            "| 27/12/26 | St Patrick's VS Killeavy | 7:15 PM": ["28 00:15"],
            "WSL 04 | Charlton vs Arsenal (Sun 12:00 UK)": ["27 12:00"],
        }.items():
            with self.subTest(name=name):
                self.assertEqual(self.moments(name), moments)

    def test_what_no_moment_fits(self):
        for name in (
            "04. 3rd Test | Australia vs New Zealand (Fri-Tue 22:30 UK)",  # a start on each day
            "LIVE EVENT 08 - 6:30/8pm Davis v Albright 2",                 # which of the two?
            "Sligo Rovers FC vs Bohemian FC // UK 7:45pm // ET 3:45pm",    # an hour apart
            "| 16/08/24 | St Patrick's VS Killeavy | 7:15 PM",             # two years ago
            "Mumbai Indians vs Gujarat Titans 8pm IST",                    # India, Israel or Ireland
            "Anthony Joshua vs. Kristian Prenga (Sat)",
            "Ajax vs Getafe",
        ):
            with self.subTest(name=name):
                self.assertEqual(self.moments(name), [])
        self.assertEqual(self.moments("UEFA | 01 - Ajax vs Getafe 8:00 PM", zone=""), [])


class EventNameTests(unittest.TestCase):
    def test_ordinary_channels_are_not_events(self):
        for name in (
            "UK: BBC ONE HD", "24/7: FRIENDS", "US | ABC 7 NEWS", "NDTV 24x7", "ITV2 +1", "RADIO 98.5 FM",
            "US: NBC 4 (WRC) WASHINGTON", "FOX 32 CHICAGO", "Studio 10.30", "4K 2160P TEST", "SUN TV HD",
            "THE SUN CHANNEL", "1:1 SPORTS", "MAY TV", "MARCH MADNESS 24/7", "SAT 1 GOLD", "DE: SAT.1 HD",
        ):
            with self.subTest(name=name):
                self.assertFalse(clock.names_an_event(name))

    def test_a_day_with_a_clock_is_an_event(self):
        for name in (
            "WRC: Rally Italia Sardegna: Stage 16 Oct 04 05:43 AM", "Red vs Blue (Sat 15:00 UK)",
            "TrillerTV-CMLL CMLL: World Womens Championship 2025 - Fri,17 Oct 22:10 ET",
        ):
            with self.subTest(name=name):
                self.assertTrue(clock.names_an_event(name))

    def test_an_hour_between_two_teams(self):
        """Server 2 writes its list of the English Football League so."""
        for name, title, words in (
            ("EFL01: (CH) Bolton 12:30 Burnley 26/12", "(CH) Bolton vs Burnley", "26/12 12:30"),
            ("EFL06: (CH) Lincoln 15:00 West Brom 26/12", "(CH) Lincoln vs West Brom", "26/12 15:00"),
            ("EFL26: (L2) Bristol R 15:00 Walsall 26/12", "(L2) Bristol R vs Walsall", "26/12 15:00"),
            ("Shrewsbury 3pm UK Swindon 26 Dec", "Shrewsbury vs Swindon", "26 Dec 3 PM UK"),
            # Not between two teams.
            ("MotoGP: Qualifying 15:00 Sky Sports 26/12", "MotoGP: Qualifying Sky Sports", "26/12 15:00"),
            ("UFC 325: Volkanovski vs Lopes 10PM Prelims 26/12", "UFC 325: Volkanovski vs Lopes Prelims", "26/12 10 PM"),
            ("DARTS | 19:00 Final 26/12", "DARTS | Final", "26/12 19:00"),
        ):
            with self.subTest(name=name):
                times = clock.read_name_times(name)
                self.assertEqual(clock.event_title(name, times), title)
                self.assertEqual([time.words for time in times][0], words)

    def test_numbers_behind_the_hour_that_are_no_date(self):
        for name in ("20:00 FRIENDS 24/7", "19:00 Stage 5.1", "8PM Matchday 3rd"):
            with self.subTest(name=name):
                self.assertFalse(any(time.has_day for time in clock.read_name_times(name)))

    def test_the_list_that_a_name_belongs_to(self):
        for name, series in (
            ("EFL01: (CH) Bolton 12:30 Burnley 26/12", "efl"), ("EFL 35: (L2) Shrewsbury 15:00 Swindon 26/12", "efl"),
            ("Paramount+ 08: 12PM Ararat vs. AZ Alkmaar", "paramount+"),
            ("Islanders @ Bruins 7pm :TSN+  11", ":tsn+"),
            # Its own words, not the label of a list.
            ("Bolton vs Burnley 12:30 26/12", ""), ("12:30 Bolton vs Burnley", ""),
        ):
            with self.subTest(name=name):
                self.assertEqual(clock.series_of(name), series)

    def test_titles(self):
        for name, title in (
            ("UFC 325: Volkanovski vs Lopes (Sat 10PM)", "UFC 325: Volkanovski vs Lopes"),
            ("PPV EVENT 01: Red vs Blue (Sat 10PM)", "Red vs Blue"),
            ("BTN+ 1 HD (D): B1G+ | Field Hockey | Ball State at Michigan State | Tue 14 Oct 13:00",
             "B1G+ | Field Hockey | Ball State at Michigan State"),
            ("NHL NY ISLANDERS - NASHVILLE | Sun 01 Feb 01:05 | 8K EXCLUSIVE | SE: VIAPLAY PPV 50",
             "NHL NY ISLANDERS - NASHVILLE"),
        ):
            with self.subTest(name=name):
                self.assertEqual(clock.event_title(name, clock.read_name_times(name)), title)


if __name__ == "__main__":
    unittest.main()
