from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

NOW = 1_800_000_000


def real(name, sid, epg_id, server="server_1", action="APPROVED", category=None):
    raw = _mapping_row(server_id=server, stream_id=sid, channel_name=name,
                       category_name="UK | Sports", epg_id=epg_id)
    raw["action"] = action
    if category is not None:
        raw["category_id"] = category
    return raw


def dummy(name, sid, server="server_2", action="AUTO_DUMMY", category=None):
    raw = _mapping_row(server_id=server, stream_id=sid, channel_name=name,
                       category_name="UK | Sports", epg_id="Generic.Dummy.us",
                       source="dummy", epg_feed="DUMMY_CHANNELS")
    raw["action"] = action
    if category is not None:
        raw["category_id"] = category
    return raw


class SameNameGuideReuseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = builder.create_database(Path(self.temp.name) / "test.sqlite")
        self.addCleanup(self.db.close)

    def schedule(self, channel, titles=("Golf live", "Golf highlights")):
        self.db.execute("INSERT OR IGNORE INTO channels VALUES(?,?,?,?,?)",
                        ("epgshare01", channel, channel, channel, ""))
        start = NOW - 600
        for index, title in enumerate(titles):
            stop = start + (4 * 3600 if index < len(titles) - 1 else 8 * 3600)
            self.db.execute("INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)",
                            ("epgshare01", channel, start, stop, title, "", "", "[]", 0, "{}"))
            start = stop

    def rows(self, *raws):
        servers = {raw["server_id"] for raw in raws}
        return builder.parse_mapping_csv(_mapping_bytes(list(raws)), servers,
                                         require_enabled_servers=False)

    def reuse(self, rows):
        return builder.apply_same_name_guide_reuse(rows, self.db, now_epoch=NOW)

    def test_key_keeps_feed_boundaries_and_drops_only_presentation(self):
        key = builder.same_name_reuse_key
        self.assertEqual(key("UK: SKY SPORTS GOLF"), key("UK | Sky Sports Golf HD"))
        self.assertEqual(key("BE - CANVAS UHD"), key("BE: Canvas"))
        self.assertEqual(key("Guj: Colors_Gujarati"), key("GUJ | Colors Gujarati FHD"))
        self.assertNotEqual(key("UK: ITV +1"), key("UK: ITV 1"))
        self.assertNotEqual(key("UK: ITV 1"), key("UK: ITV 2"))
        self.assertNotEqual(key("UK: Sky Sports Golf"), key("IE: Sky Sports Golf"))
        self.assertNotEqual(key("IN: Colors"), key("IN-GUJ: Colors"))
        for unsafe in ("Sky Sports Golf", "UK: HD", "UK: 24", "UK: TV"):
            self.assertIsNone(key(unsafe))

    def test_placeholder_gets_unique_same_name_real_schedule(self):
        self.schedule("SkySportsGolf.uk")
        rows = self.rows(real("UK: SKY SPORTS GOLF", "1", "SkySportsGolf.uk"),
                         dummy("UK | Sky Sports Golf HD", "2"))
        output, stats = self.reuse(rows)
        self.assertEqual(stats["connectedRows"], 1)
        row = output[1]
        self.assertTrue(row.runtime_eligible)
        self.assertFalse(row.uses_local_synthetic)
        self.assertEqual((row.source_key, row.epg_id), ("epgshare01", "SkySportsGolf.uk"))
        self.assertEqual(row.schedule_key, output[0].schedule_key)
        self.assertIn("guideReuse", row.metadata_evidence)
        self.assertEqual(output[0], rows[0])

    def test_conflicting_donors_leave_placeholder(self):
        self.schedule("SkySportsGolf.uk")
        self.schedule("SkyGolf.uk")
        rows = self.rows(real("UK: Sky Sports Golf", "1", "SkySportsGolf.uk"),
                         real("UK | Sky Sports Golf", "3", "SkyGolf.uk", server="server_3"),
                         dummy("UK: Sky Sports Golf", "2"))
        output, stats = self.reuse(rows)
        self.assertEqual(output, rows)
        self.assertEqual(stats["ambiguousRows"], 1)

    def test_agreeing_donors_on_two_servers_still_connect(self):
        self.schedule("SkySportsGolf.uk")
        rows = self.rows(real("UK: Sky Sports Golf", "1", "SkySportsGolf.uk"),
                         real("UK | Sky Sports Golf FHD", "3", "SkySportsGolf.uk", server="server_3"),
                         dummy("UK: Sky Sports Golf", "2"))
        _, stats = self.reuse(rows)
        self.assertEqual(stats["connectedRows"], 1)

    def test_donor_without_current_informative_schedule_is_not_used(self):
        self.schedule("SkySportsGolf.uk", titles=("No information", "No information"))
        self.schedule("Single.uk", titles=("Only one show",))
        rows = self.rows(real("UK: Sky Sports Golf", "1", "SkySportsGolf.uk"),
                         real("UK: Single", "3", "Single.uk"),
                         dummy("UK: Sky Sports Golf", "2"), dummy("UK: Single", "4"))
        output, stats = self.reuse(rows)
        self.assertEqual(output, rows)
        self.assertEqual(stats["noCurrentScheduleRows"], 2)

    def test_reviewer_choices_and_unsafe_rows_are_never_changed(self):
        self.schedule("SkySportsGolf.uk")
        base = self.rows(real("UK: Sky Sports Golf", "1", "SkySportsGolf.uk"))
        recipients = self.rows(
            dummy("UK: Sky Sports Golf", "2", action="MANUAL"),
            dummy("UK: Sky Sports Golf", "3", action="REVIEW"),
            dummy("UK: Sky Sports Golf", "4"),
            dummy("UK: Sky Sports Golf", "5"),
            dummy("UK: Sky Sports Golf", "6"),
        )
        recipients[2] = replace(recipients[2], reason=builder.EFFECTIVE_QUARANTINE_REASON)
        recipients[3] = replace(recipients[3], runtime_synthetic_reason="panelOutage")
        recipients[4] = replace(recipients[4], metadata=replace(
            recipients[4].metadata, channel_role="event"))
        rows = base + recipients
        output, stats = self.reuse(rows)
        self.assertEqual(output, rows)
        self.assertEqual(stats["connectedRows"], 0)

    def test_quarantined_or_review_donor_is_not_a_source(self):
        self.schedule("SkySportsGolf.uk")
        rows = self.rows(real("UK: Sky Sports Golf", "1", "SkySportsGolf.uk", action="REVIEW"),
                         dummy("UK: Sky Sports Golf", "2"))
        output, stats = self.reuse(rows)
        self.assertEqual(output, rows)
        self.assertEqual(stats["consideredRows"], 0)


    def test_unprefixed_name_reuses_only_within_same_server_and_category(self):
        self.schedule("SkySportsGolf.uk")
        rows = self.rows(
            real("Sky Sports Golf", "1", "SkySportsGolf.uk", server="server_2", category="7"),
            dummy("SKY SPORTS GOLF HD", "2", server="server_2", category="7"),
            dummy("Sky Sports Golf", "3", server="server_2", category="8"),
            dummy("Sky Sports Golf", "4", server="server_3", category="7"),
        )
        output, stats = self.reuse(rows)
        self.assertEqual(stats["connectedRows"], 1)
        self.assertEqual((output[1].source_key, output[1].epg_id),
                         ("epgshare01", "SkySportsGolf.uk"))
        self.assertEqual(output[1].metadata_evidence["guideReuse"]["method"],
                         "same-server-same-category-same-name-unique-real-mapping")
        self.assertEqual(output[2:], rows[2:])

    def test_unprefixed_name_never_pairs_with_market_prefixed_name(self):
        self.schedule("SkySportsGolf.uk")
        rows = self.rows(
            real("UK: Sky Sports Golf", "1", "SkySportsGolf.uk", server="server_2", category="7"),
            dummy("Sky Sports Golf", "2", server="server_2", category="7"),
        )
        output, stats = self.reuse(rows)
        self.assertEqual(output, rows)
        self.assertEqual(stats["consideredRows"], 0)

    def test_unprefixed_short_or_conflicting_names_stay_placeholders(self):
        self.schedule("Movies.one")
        self.schedule("Movies.two")
        self.schedule("Golf.tv")
        rows = self.rows(
            real("Movies", "1", "Movies.one", server="server_2", category="7"),
            real("Movies HD", "2", "Movies.two", server="server_2", category="7"),
            dummy("Movies", "3", server="server_2", category="7"),
            real("Golf", "4", "Golf.tv", server="server_2", category="7"),
            dummy("Golf HD", "5", server="server_2", category="7"),
        )
        output, stats = self.reuse(rows)
        self.assertEqual(output, rows)
        self.assertEqual(stats["ambiguousRows"], 1)
        self.assertEqual(stats["connectedRows"], 0)

    def test_lookup_key_shapes(self):
        rows = self.rows(real("UK: Sky Sports Golf", "1", "X.uk", category="7"),
                         real("Sky Sports Golf HD", "2", "X.uk", category="7"),
                         real("Sky Sports Golf", "3", "X.uk", category=""))
        key = builder.same_name_reuse_lookup_key
        self.assertEqual(key(rows[0]), ("market", "UK", "sky sports golf"))
        self.assertEqual(key(rows[1]), ("category", "server_1", "7", "sky sports golf"))
        self.assertIsNone(key(rows[2]))

if __name__ == "__main__":
    unittest.main()
