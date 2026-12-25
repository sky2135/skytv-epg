"""Event channels change their name every match week and still have a guide."""
import csv
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from scripts import build_epg_streaming as runner
from scripts import event_name_history as history
from tests.test_build_epg_streaming import _mapping_row, _quarantined_snapshot_row
from tests.test_build_epg_streaming import _snapshot_mapping_bytes as _mapping_bytes

# Friday, 25 December 2026, 5:06 UTC: the owner's photo of server 2.
NOW = int(datetime(2026, 12, 25, 5, 6, tzinfo=timezone.utc).timestamp())
DAY = 86400
EPL = "LIVE | EPL Events"


def sheet_row(stream_id, name, category, epg_id="Old.Channel.uk", **changes):
    row = _mapping_row(server_id="server_2", stream_id=stream_id, channel_name=name,
                       category_name=category, epg_id=epg_id)
    row.update(action="AUTO_EPGSHARE", logo_url="https://example.org/old.png")
    row.update(changes)
    return row


def inventory(rows):
    output = io.StringIO(newline="")
    fields = ("server_id", "stream_id", "channel_name", "category_id", "category_name", "channel_number")
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for stream_id, name, category in rows:
        writer.writerow({"server_id": "server_2", "stream_id": stream_id, "channel_name": name,
                         "category_id": "900", "category_name": category, "channel_number": "7"})
    return output.getvalue().encode("utf-8")


def build(sheet, listed, *, withheld):
    """The rows after the title step, from a Sheet and the provider's present list."""
    effective = [_quarantined_snapshot_row(row) if row["stream_id"] in withheld else row for row in sheet]
    validation = runner.validate_private_mapping_snapshots(
        _mapping_bytes(sheet), _mapping_bytes(effective), {"server_2"})
    rows, stats = runner.apply_provider_event_title_overrides(
        runner.parse_mapping_csv(_mapping_bytes(effective), {"server_2"}, require_enabled_servers=False),
        inventory(listed), {"server_2"}, withheld_keys=validation["withheld_keys"])
    return {row.stream_id: row for row in rows}, stats


class RenamedChannelTests(unittest.TestCase):
    def test_a_renamed_event_channel_returns_under_its_present_name(self):
        rows, stats = build(
            [sheet_row("1", "EPL 01 | Arsenal vs Everton (Sun 14:00 UK)", EPL, epg_id="Arsenal.epl")],
            [("1", "03. EPL 01 | Brentford vs Newcastle United (Sat 12:30 UK)", EPL)], withheld={"1"},
        )
        self.assertEqual(stats["inventoryServers"], ["server_2"])
        row = rows["1"]
        self.assertTrue(row.runtime_eligible)
        self.assertEqual(row.channel_name, "03. EPL 01 | Brentford vs Newcastle United (Sat 12:30 UK)")
        self.assertEqual((row.category_name, row.category_id, row.channel_number), (EPL, "900", "7"))
        self.assertEqual(stats["renamedRows"], {"server_2": 1})
        # Nothing of the earlier channel is kept.
        self.assertNotIn("Arsenal", json.dumps(row.__dict__, default=str))
        self.assertEqual((row.logo_url, row.requested_source), ("", "dummy"))
        self.assertTrue(row.uses_local_synthetic)
        self.assertEqual(
            runner.synthetic_programme_title(row, reference_epoch=NOW),
            "Brentford vs Newcastle United (Sat 12:30 UK, date not given)",
        )

    def test_a_renamed_ordinary_channel_starts_as_a_placeholder_that_may_find_its_guide(self):
        rows, _ = build([sheet_row("1", "UK: SKY ARTS HD", "UK | Entertainment", epg_id="Sky.Arts.HD.uk")],
                        [("1", "UK: SKY MIX HD", "UK | Entertainment")], withheld={"1"})
        row = rows["1"]
        self.assertEqual((row.channel_name, row.action), ("UK: SKY MIX HD", "AUTO_DUMMY"))
        self.assertNotEqual(row.epg_id, "Sky.Arts.HD.uk")
        self.assertTrue(runner._placeholder_guide_recipient(row))

    def test_only_streams_that_the_name_change_took_out_return(self):
        sheet = [
            sheet_row("ignored", "UK: OLD NAME", "UK", action="IGNORE", enabled="FALSE"),
            sheet_row("review", "UK: OLD NAME 2", "UK", action="REVIEW", enabled="FALSE"),
            sheet_row("gone", "UK: OLD NAME 3", "UK"),
        ]
        rows, stats = build(sheet, [("ignored", "UK: NEW NAME", "UK"), ("review", "UK: NEW NAME 2", "UK")],
                            withheld={"ignored", "review", "gone"})
        self.assertEqual(stats["renamedRows"], {})
        self.assertFalse(any(row.runtime_eligible for row in rows.values()))

    def test_the_adult_boundary_holds_in_both_directions(self):
        rows, _ = build(
            [sheet_row("was", "XXX: ADULT ONE", "ADULT XXX"), sheet_row("is", "UK: MOVIES 5", "UK | MOVIES")],
            [("was", "UK: MOVIES 9", "UK | MOVIES"), ("is", "XXX: ADULT TWO", "ADULT XXX")],
            withheld={"was", "is"},
        )
        self.assertFalse(rows["was"].runtime_eligible)
        self.assertTrue(rows["is"].runtime_eligible)
        self.assertEqual(rows["is"].metadata.content_rating, "adult")

    def test_a_known_slot_keeps_its_own_path(self):
        rows, stats = build(
            [sheet_row("1", "PPV EVENT 01: Red vs Blue (12.19 4:00 PM ET)", "PPV", epg_id="PPV.EVENTS.Dummy.us",
                       source="dummy", epg_feed="DUMMY_CHANNELS", action="AUTO_DUMMY")],
            [("1", "PPV EVENT 01: Green vs White (12.26 4:00 PM ET)", "PPV")], withheld={"1"},
        )
        self.assertEqual(stats["renamedRows"], {})
        self.assertEqual(stats["runtimeSyntheticRows"], 1)
        self.assertIn("Green vs White", rows["1"].channel_name)

    def test_without_withheld_keys_nothing_changes(self):
        effective = _mapping_bytes([_quarantined_snapshot_row(sheet_row("1", "UK: OLD", "UK"))])
        parsed = runner.parse_mapping_csv(effective, {"server_2"}, require_enabled_servers=False)
        rows, stats = runner.apply_provider_event_title_overrides(
            parsed, inventory([("1", "UK: NEW", "UK")]), {"server_2"})
        self.assertEqual(rows, parsed)
        self.assertEqual(stats["renamedRows"], {})


class EventNameOutranksOrdinaryGuideTests(unittest.TestCase):
    def test_a_rally_is_not_a_station_with_the_same_call_sign(self):
        """"WRC: Rally Italia" once took the guide of WRC, NBC's Washington station."""
        name = "(UK) Dazn  04: WRC: Rally Italia Sardegna: Stage 16 Oct 04 05:43 AM"
        rows, stats = build([sheet_row("1", name, "NFL | LIVE ONLY", epg_id="WRC-DT.us_locals1"),
                             sheet_row("2", "US NBC 4 (WRC) Washington", "US | NBC", epg_id="WRC-DT.us_locals1")],
                            [("1", name, "NFL | LIVE ONLY"), ("2", "US NBC 4 (WRC) Washington", "US | NBC")],
                            withheld=set())
        self.assertEqual(stats["eventNameRows"], 1)
        self.assertTrue(rows["1"].uses_local_synthetic)
        self.assertEqual(rows["2"].epg_id, "WRC-DT.us_locals1")


class NameHistoryTests(unittest.TestCase):
    NAME = "03. EPL 01 | Ipswich Town vs Brentford (Sat 15:00 UK)"
    KICK_OFF = int(datetime(2026, 12, 26, 15, tzinfo=timezone.utc).timestamp())

    def rows(self, name=NAME):
        return list(build([sheet_row("1", "EPL 01 | Old vs Older (Sun 14:00 UK)", EPL)],
                          [("1", name, EPL)], withheld={"1"})[0].values())

    def date_names(self, rows, previous, *, now, read_servers=("server_2",)):
        return history.date_names(rows, previous, now=now, read_servers=read_servers)

    def published(self, payload):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / history.FILE_NAME
            path.write_bytes(history.history_bytes(payload))
            return history.read_history(path, now=NOW + 10 * DAY)

    def title(self, row, at):
        return runner.synthetic_programme_title(row, reference_epoch=at)

    def test_a_first_build_knows_no_age_and_gives_no_time(self):
        dated, payload = self.date_names(self.rows(), None, now=NOW)
        self.assertEqual((dated[0].name_seen_epoch, dated[0].name_absent_epoch), (NOW, None))
        self.assertEqual(self.title(dated[0], NOW), "Ipswich Town vs Brentford (Sat 15:00 UK, date not given)")
        # The names of the channels stay out of the file.
        self.assertNotIn(b"Brentford", history.history_bytes(payload))

    def test_a_new_name_gets_its_day_and_keeps_it(self):
        _, monday = self.date_names(self.rows("EPL 01 | Old vs Older (Sun 14:00 UK)"), None, now=NOW - 4 * DAY)
        rows, friday = self.date_names(self.rows(), self.published(monday), now=NOW)
        self.assertEqual(self.title(rows[0], NOW),
                         "Next game: Ipswich Town vs Brentford on Dec 26, 2026 10:00 AM EST")
        event = runner.decode_synthetic_event_title(rows[0], reference_epoch=NOW)
        self.assertEqual((event.start_epoch, event.timing_status), (self.KICK_OFF, "scheduled"))
        # A week later the same name still means the game that has been played.
        later, _ = self.date_names(self.rows(), self.published(friday), now=NOW + 6 * DAY)
        event = runner.decode_synthetic_event_title(later[0], reference_epoch=NOW + 6 * DAY)
        self.assertEqual(event.start_epoch, self.KICK_OFF)
        self.assertEqual(self.title(later[0], NOW + 6 * DAY), "No upcoming event announced")

    def test_a_name_that_stays_for_more_than_a_week_is_over(self):
        for name in (self.NAME, "NCAAB 10 Utah at California 10PM"):
            with self.subTest(name=name):
                _, payload = self.date_names(self.rows(name), None, now=NOW)
                sixth, payload = self.date_names(self.rows(name), self.published(payload), now=NOW + 6 * DAY)
                self.assertIn("date not given", self.title(sixth[0], NOW + 6 * DAY))
                ninth, _ = self.date_names(self.rows(name), self.published(payload), now=NOW + 9 * DAY)
                self.assertEqual(self.title(ninth[0], NOW + 9 * DAY), "No upcoming event announced")

    def test_a_provider_that_does_not_answer_teaches_nothing(self):
        """The build then has the Sheet's names only and leaves renamed channels out.

        The name below may have stood there all the time, so it is not new in the
        next build that reads the list again.
        """
        _, first = self.date_names(self.rows(), None, now=NOW - 3 * DAY)
        silent, second = self.date_names(
            self.rows("NFL | 14 - 4:25pm 49ers at Chiefs"), self.published(first), now=NOW - DAY, read_servers=())
        self.assertEqual((silent[0].name_seen_epoch, silent[0].name_absent_epoch), (None, None))
        self.assertEqual(second, first)
        rows, _ = self.date_names(self.rows(), self.published(second), now=NOW)
        self.assertEqual((rows[0].name_seen_epoch, rows[0].name_absent_epoch), (NOW - 3 * DAY, None))
        _, never_read = self.date_names(self.rows(), None, now=NOW - DAY, read_servers=())
        rows, _ = self.date_names(self.rows(), self.published(never_read), now=NOW)
        self.assertEqual((rows[0].name_seen_epoch, rows[0].name_absent_epoch), (NOW, None))

    def test_unreadable_history_counts_as_none(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "event_names.json"
            self.assertIsNone(history.read_history(path, now=NOW))
            for text in ("", "[]", "{}", '{"schemaVersion":2,"listReadAt":5,"names":{}}',
                         '{"schemaVersion":2,"listReadAt":{"server_2":%d},"names":{"server_2":{}}}' % (NOW + 5),
                         '{"schemaVersion":2,"listReadAt":{},"names":{"server_2":{}}}',
                         '{"schemaVersion":2,"listReadAt":{"server_2":5},"names":{"server_2":{"1":["x"]}}}',
                         '{"schemaVersion":2,"listReadAt":{"server_2":5},"names":{"server_2":{"1":["x",5,9]}}}'):
                with self.subTest(text=text):
                    path.write_text(text)
                    self.assertIsNone(history.read_history(path, now=NOW))

    def test_only_names_that_need_an_age_are_remembered(self):
        for name, needed in ((self.NAME, True), ("NFL | 06 - 12/26 8pm Commanders at Vikings", True),
                             ("NFL | 14 - 4:25pm 49ers at Chiefs", True),
                             ("Red vs Blue Sat 26 Dec 3pm UK", False), ("UK: BBC ONE HD", False),
                             ("US (ESPN+ 001) | Red vs Blue (2026-12-26 19:00:00)", False)):
            with self.subTest(name=name):
                self.assertEqual(history.needs_age(name), needed)


if __name__ == "__main__":
    unittest.main()
