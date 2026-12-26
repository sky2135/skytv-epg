from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import auto_match_inventory as automatch
import build_epg_streaming as builder
import market_name_guide_connections as market
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

NOW = 1_800_000_000


def dummy(name, sid, server="server_1", action="AUTO_DUMMY", category="EUROPE | FRANCE"):
    raw = _mapping_row(server_id=server, stream_id=sid, channel_name=name,
                       category_name=category, epg_id="Synthetic.Channel.local",
                       source="dummy", epg_feed="DUMMY_CHANNELS")
    raw["action"] = action
    return raw


class KeyTests(unittest.TestCase):
    def ids(self, name, *catalog):
        return market.candidate_ids(name, market.index_epgshare_ids(catalog))

    def test_market_and_whole_name_must_both_match(self):
        catalog = ("France.4.fr", "France.4..fr", "France.5.fr", "France.4.be", "Arte.fr")
        self.assertEqual(self.ids("FRA | France 4 HD (Local)", *catalog),
                         ("France.4..fr", "France.4.fr"))
        self.assertEqual(self.ids("FR - FRANCE 4", *catalog), ("France.4..fr", "France.4.fr"))
        self.assertEqual(self.ids("BE: France 4", *catalog), ("France.4.be",))
        self.assertEqual(self.ids("DE: France 4", *catalog), ())
        self.assertEqual(self.ids("France 4", *catalog), ())
        self.assertEqual(self.ids("FRA | France 4 +1", *catalog), ())

    def test_arabic_markets_use_the_arabic_feed(self):
        catalog = ("Nile.Life.ae", "Al.Aoula.ae", "Al.Aoula.fr")
        self.assertEqual(self.ids("Eg| Nile Life \u2726", *catalog), ("Nile.Life.ae",))
        self.assertEqual(self.ids("Mor| Al Aoula HD \u2726", *catalog), ("Al.Aoula.ae",))
        # "AR" can mean Arabic or Argentina, so it never connects.
        self.assertEqual(self.ids("AR: Nile Life", *catalog), ())

    def test_id_decoration_and_regional_editions(self):
        catalog = ("[266].KASS.TV.ke", "AXN.(HD).ro", "Canal.FX.(Centro).sv",
                   "DE:.Stingray.Naturescape.be", "TLC.HD.tr")
        self.assertEqual(self.ids("DSTV: KASS TV (Kenya)", *catalog), ("[266].KASS.TV.ke",))
        self.assertEqual(self.ids("RO: AXN", *catalog), ("AXN.(HD).ro",))
        self.assertEqual(self.ids("SV: Canal FX", *catalog), ())
        self.assertEqual(self.ids("BE: Stingray Naturescape", *catalog), ())
        self.assertEqual(self.ids("TR - TLC TV UHD", *catalog), ("TLC.HD.tr",))
        self.assertEqual(self.ids("(ID) (V+) Trans TV", "Trans.TV.id"), ("Trans.TV.id",))

    def test_generic_or_other_script_names_never_connect(self):
        catalog = ("Kids.al", "Music.id", "Cinema.ro")
        self.assertEqual(self.ids("AL: Kids", *catalog), ())
        self.assertEqual(self.ids("ID: Music TV", *catalog), ())
        self.assertEqual(self.ids("RO: Cinema HD", *catalog), ())
        self.assertEqual(self.ids("RU: Kids,\u0421\u0443\u043f\u0435\u0440", "Kids.ru"), ())


class BuilderLaneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = builder.create_database(Path(self.temp.name) / "test.sqlite")
        self.addCleanup(self.db.close)

    def schedule(self, channel, titles=("Morning news", "Evening film")):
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

    def connect(self, rows):
        return builder.apply_market_name_guide_connections(rows, self.db, now_epoch=NOW)

    def test_placeholder_gets_same_market_schedule(self):
        self.schedule("France.4.fr")
        rows = self.rows(dummy("FRA | France 4 HD (Local)", "1"))
        output, stats = self.connect(rows)
        self.assertEqual(stats["connectedRows"], 1)
        row = output[0]
        self.assertTrue(row.runtime_eligible)
        self.assertFalse(row.uses_local_synthetic)
        self.assertEqual((row.source_key, row.epg_id), ("epgshare01", "France.4.fr"))
        self.assertIn("guideConnection", row.metadata_evidence)

    def test_a_guide_that_was_withheld_does_not_come_back(self):
        """Britain's "HUM Masala" listing shows Hum News, so it was taken from the channel of that name."""
        self.schedule("HUM.Masala.uk")
        row, other = self.rows(dummy("UK: Hum Masala", "1", category="UK| ASIAN"), dummy("UK: Hum Masala", "2", category="UK| ASIAN"))
        row = replace(row, metadata_evidence={"guideWithheld": {"method": "learned", "otherChannelGuide": "HUM.Masala.uk"}})
        output, _ = self.connect([row, other])
        self.assertEqual((row, "HUM.Masala.uk"), (output[0], output[1].epg_id))
        output, _ = builder.apply_same_name_guide_reuse(output, self.db, now_epoch=NOW)
        self.assertEqual(row, output[0])

    def test_usable_variant_is_chosen_and_stale_schedule_is_not_used(self):
        self.schedule("France.4..fr", titles=("No information", "No information"))
        self.schedule("France.4.fr")
        self.schedule("France.5.fr", titles=("Only one show",))
        rows = self.rows(dummy("FRA | France 4", "1"), dummy("FRA | France 5", "2"))
        output, stats = self.connect(rows)
        self.assertEqual(output[0].epg_id, "France.4.fr")
        self.assertEqual(output[1], rows[1])
        self.assertEqual(stats, {"consideredRows": 2, "connectedRows": 1,
                                 "noCurrentScheduleRows": 1})

    def test_reviewer_choices_and_unsafe_rows_are_never_changed(self):
        self.schedule("France.4.fr")
        rows = self.rows(
            dummy("FRA | France 4", "1", action="MANUAL"),
            dummy("FRA | France 4", "2", action="REVIEW"),
            dummy("FRA | France 4", "3"),
            dummy("FRA | France 4", "4"),
            dummy("FRA | France 4", "5"),
        )
        rows[2] = replace(rows[2], reason=builder.EFFECTIVE_QUARANTINE_REASON)
        rows[3] = replace(rows[3], runtime_synthetic_reason="panelOutage")
        rows[4] = replace(rows[4], metadata=replace(rows[4].metadata, channel_role="event"))
        output, stats = self.connect(rows)
        self.assertEqual(output, rows)
        self.assertEqual(stats["connectedRows"], 0)


class SpoolReservationTests(unittest.TestCase):
    def test_only_active_placeholders_reserve_candidates(self):
        catalog = ("France.4.fr", "France.5.fr", "Arte.fr")
        rows = [dummy("FRA | France 4", "1"), dummy("FRA | France 5", "2", action="REVIEW"),
                _mapping_row(server_id="server_1", stream_id="3", channel_name="FRA | Arte",
                             category_name="EUROPE | FRANCE", epg_id="Other.fr")]
        self.assertEqual(automatch.market_name_connection_ids(rows, catalog),
                         frozenset({"France.4.fr"}))


if __name__ == "__main__":
    unittest.main()
