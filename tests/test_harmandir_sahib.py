from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
import harmandir_sahib as temple
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

DAY = 86400


def moment(*parts, zone=temple.INDIA):
    return int(datetime(*parts, tzinfo=zone).timestamp())


def on_day(year, month, day):
    """The day's programmes, from the opening of the doors to the next one, as (start, title)."""
    start = moment(year, month, day, 1)
    return [(f"{datetime.fromtimestamp(item.start, temple.INDIA):%H:%M}", item.title)
            for item in temple.programmes(start, start + DAY) if item.start >= start]


class RoutineTests(unittest.TestCase):
    def test_a_winter_day_is_the_one_sgpc_publishes(self):
        day = on_day(2026, 12, 25)
        self.assertEqual(day[:7], [
            ("03:00", "Kirtan"), ("04:00", "Asa di Var"), ("05:00", "Palki Sahib"), ("05:30", "First Hukamnama"),
            ("05:45", "Asa di Var"), ("07:00", "Ardas and Hukamnama"), ("07:30", "Kirtan")])
        self.assertEqual([item for item in day if item[1] != "Kirtan"][5:], [
            ("17:40", "Rehras Sahib"), ("18:00", "Aarti and Kirtan"), ("21:30", "Last Hukamnama"), ("21:45", "Sukhasan"),
            ("22:15", "Night in Amritsar")])
        self.assertIn(("08:00", "Kirtan"), day)  # Another group of singers comes every hour.

    def test_viewers_see_it_in_their_own_time(self):
        eastern = timezone(timedelta(hours=-5))
        now = moment(2026, 12, 25, 19, 5, zone=eastern)
        self.assertEqual([item.title for item in temple.programmes(now, now + 60)], ["First Hukamnama"])

    def test_the_day_moves_with_the_months_and_with_the_sun(self):
        self.assertEqual(on_day(2026, 6, 21)[0], ("02:00", "Kirtan"))
        self.assertIn(("19:50", "Rehras Sahib"), on_day(2026, 6, 21))
        self.assertIn(("22:30", "Last Hukamnama"), on_day(2026, 6, 21))
        self.assertEqual([on_day(2027, month, day)[0][0] for month, day in ((1, 1), (2, 17), (2, 18), (10, 16), (10, 17))],
                         ["03:00", "03:00", "02:45", "02:30", "03:00"])
        for day, clock in ((date(2026, 12, 25), time(17, 33)), (date(2026, 6, 21), time(19, 38)), (date(2026, 9, 23), time(18, 27))):
            self.assertLess(abs(temple.sunset(day) - datetime.combine(day, clock, temple.INDIA)), timedelta(minutes=2))

    def test_a_year_has_no_gap(self):
        start = moment(2026, 1, 1)
        year = temple.programmes(start, start + 400 * DAY)
        self.assertLessEqual(year[0].start, start)
        self.assertGreaterEqual(year[-1].stop, start + 400 * DAY)
        self.assertEqual([item.stop for item in year[:-1]], [item.start for item in year[1:]])

    def test_only_a_channel_of_sri_harmandir_sahib_is_one(self):
        for name in ("SGPC Sri Amritsar", "SGPC Golden Temple Live", "Sri Harmandir Sahib", "Golden Temple", "Darbar Sahib Amritsar HD"):
            self.assertTrue(temple.shown_on(name), name)
        for name in ("Gurdwara Kalgidhar Darbar Sahib BC", "Dashmesh Darbar Brampton", "Amritsar Khabarnama", "Sri Hazur Sahib",
                     "Bangla Sahib", "SGPC Sri Anandpur Sahib", "Golden TV", "Gurbani", "Amritsar", "Temple TV", ""):
            self.assertFalse(temple.shown_on(name), name)


class BuilderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = builder.create_database(Path(temporary.name) / "test.sqlite")
        self.addCleanup(self.db.close)

    def rows(self, *channels):
        """Rows of (name, action, guide, why the guide is not used)."""
        raws = []
        for number, (name, action, guide, _why) in enumerate(channels, 1):
            raws.append(_mapping_row(
                server_id="server_2", stream_id=str(number), channel_name=f"PB: {name}", category_name="Punjabi",
                epg_id=guide or "Synthetic.Channel.local", source="panel" if guide else "dummy",
                epg_feed="PANEL" if guide else "DUMMY_CHANNELS") | {"action": action})
        parsed = builder.parse_mapping_csv(_mapping_bytes(raws), {"server_2"}, require_enabled_servers=False)
        return [replace(row, display_name=channel[0], runtime_synthetic_reason=channel[3])
                for row, channel in zip(parsed, channels)]

    def test_a_channel_without_its_own_guide_gets_the_routine(self):
        start = moment(2026, 12, 25)
        rows = self.rows(
            ("SGPC Sri Amritsar", "AUTO_DUMMY", "", ""),
            ("SGPC Golden Temple Live", "KEEP_PANEL", "PTC.Punjabi.Gold.in", builder.FOREIGN_GUIDE_RUNTIME_REASON),
            ("Golden Temple Live", "KEEP_PANEL", "Golden.Temple.in", ""),
            ("Sri Harmandir Sahib", "APPROVED", "", ""), ("Chardikla", "AUTO_DUMMY", "", ""))
        output, counts = builder.connect_harmandir_sahib(rows, self.db, window_start=start, window_end=start + 3 * DAY)
        self.assertEqual(counts, {"server_2": 2})
        self.assertEqual([row.schedule_channel_key == temple.GUIDE_ID for row in output], [True, True, False, False, False])
        self.assertEqual([(row.metadata.genre, row.metadata.religions) for row in output[:2]], [("religion", ["sikhism"])] * 2)
        self.assertEqual(output[2:], rows[2:])
        shown = list(builder.iter_schedule_rows(self.db, "epgshare01", temple.GUIDE_ID, window_start=start, window_end=start + 3 * DAY))
        self.assertEqual([item[:3] for item in shown], [item[:3] for item in temple.programmes(start, start + 3 * DAY)])
        self.assertEqual(builder.source_channel_info(self.db, "epgshare01", temple.GUIDE_ID)[0], "Sri Harmandir Sahib")

    def test_nothing_is_stored_when_no_channel_shows_it(self):
        rows = self.rows(("Chardikla", "AUTO_DUMMY", "", ""))
        self.assertEqual(builder.connect_harmandir_sahib(rows, self.db, window_start=0, window_end=DAY), (rows, {}))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM programmes").fetchone(), (0,))


if __name__ == "__main__":
    unittest.main()
