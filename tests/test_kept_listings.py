from __future__ import annotations

import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_epg_streaming as builder  # noqa: E402
import kept_listings  # noqa: E402
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row  # noqa: E402
from tests.test_source_clock import DAY, GAMES, HOUR, MIDNIGHT, OTHER_SOURCES, schedule  # noqa: E402

# The afternoon in North America, the evening in Mecca.
NOW = MIDNIGHT + 21 * HOUR


def kept(rows):
    return [(start, stop, title, "", "", "[]", 0, "{}") for start, stop, title in rows]


class KeptListingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.db = builder.create_database(self.folder / "test.sqlite")
        self.addCleanup(self.db.close)

    def insert(self, channel, rows):
        self.db.executemany(
            "INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)",
            [("epgshare01", channel, *programme) for programme in kept(rows)],
        )

    def rows(self, channel):
        return self.db.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes WHERE channel_key = ? ORDER BY start_epoch",
            (channel,),
        ).fetchall()

    def bridge(self, listings, *channels):
        return kept_listings.bridge(
            self.db, {channel: kept(rows) for channel, rows in listings.items()}, channels or set(listings), now=NOW)

    def test_the_older_listing_fills_the_time_until_the_new_one_begins(self):
        older = schedule("One", "Arsenal vs Chelsea", "Miami vs Boston")
        renewed = [row for row in older if row[0] >= NOW + 4 * HOUR] + [(older[-1][1], older[-1][1] + HOUR, "Late show")]
        self.insert("One.bein", renewed)
        added = self.bridge({"One.bein": older})
        shown = self.rows("One.bein")
        self.assertEqual(shown, [row for row in older if row[1] > NOW - 6 * HOUR] + renewed[-1:])
        self.assertEqual(added, {"One.bein": len(shown) - len(renewed)})
        self.assertTrue(any(start <= NOW < stop for start, stop, _ in shown))

    def test_the_last_older_programme_ends_where_the_new_listing_begins(self):
        self.insert("One.bein", [(NOW + 2 * HOUR, NOW + 4 * HOUR, "News")])
        self.bridge({"One.bein": [(NOW - HOUR, NOW + 3 * HOUR, "Talk"), (NOW - HOUR, NOW + 5 * HOUR, "Talk")]})
        self.assertEqual(self.rows("One.bein"), [
            (NOW - HOUR, NOW + 2 * HOUR, "Talk"), (NOW + 2 * HOUR, NOW + 4 * HOUR, "News")])

    def test_listings_that_do_not_agree_are_not_joined(self):
        """One of the two stands on the wrong day."""
        older = schedule("One", "Arsenal vs Chelsea", "Miami vs Boston")
        renewed = [(start + DAY, stop + DAY, title) for start, stop, title in older if start + DAY >= NOW + 4 * HOUR]
        self.insert("One.bein", renewed)
        self.assertEqual(self.bridge({"One.bein": older}), {})
        self.assertEqual(self.rows("One.bein"), renewed)

    def test_a_channel_without_a_proven_listing_keeps_the_older_one_to_its_end(self):
        older = schedule("One", "Arsenal vs Chelsea")
        self.bridge({"One.bein": older, "Unwanted.bein": older}, "One.bein")
        self.assertEqual(self.rows("One.bein"), [row for row in older if row[1] > NOW - 6 * HOUR])
        self.assertEqual(self.rows("Unwanted.bein"), [])
        # Days later nothing of it is left.
        self.assertEqual(kept_listings.bridge(self.db, {"Two.bein": kept(older)}, {"Two.bein"}, now=NOW + 4 * DAY), {})

    def test_the_file_holds_what_is_still_to_come(self):
        self.db.executemany("INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)", [
            ("epgshare01", "One.bein", NOW - 2 * HOUR, NOW, "Over", "", "", "[]", 0, "{}"),
            ("epgshare01", "One.bein", NOW, NOW + HOUR, "سباق الخيل", "Final", "Live.", '["الرياضة"]', 60, '{"icon":"https://example.org/x.png"}'),
            ("panel:server_2", "One.bein", NOW, NOW + HOUR, "A provider's", "", "", "[]", 0, "{}"),
        ])
        content = kept_listings.listing_bytes(self.db, {"One.bein", "Empty.bein"}, now=NOW)
        self.assertEqual(content, kept_listings.listing_bytes(self.db, {"One.bein"}, now=NOW))
        path = self.folder / kept_listings.FILE_NAME
        path.write_bytes(content)
        self.assertEqual(kept_listings.read(path), {"One.bein": [
            (NOW, NOW + HOUR, "سباق الخيل", "Final", "Live.", '["الرياضة"]', 60, '{"icon":"https://example.org/x.png"}')]})

    def test_an_unreadable_file_counts_as_none(self):
        path = self.folder / kept_listings.FILE_NAME
        self.assertEqual(kept_listings.read(None), {})
        self.assertEqual(kept_listings.read(path), {})
        good = [NOW, NOW + HOUR, "News", "", "", [], 0, {}]
        for payload in ([], {}, {"schemaVersion": 2, "listings": {}}, {"schemaVersion": 1, "listings": []},
                        {"schemaVersion": 1, "listings": {"One.bein": [good[:5]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [good, [NOW, NOW, "News", "", "", [], 0, {}]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [[NOW, NOW + HOUR, None, "", "", [], 0, {}]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [[NOW, NOW + HOUR, "News", "", "", {}, 0, {}]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [[NOW, NOW + HOUR, "News", "", "", [5], 0, {}]]}},
                        # Details that this build doesn't know would stop it later.
                        {"schemaVersion": 1, "listings": {"One.bein": [good[:7] + [{"former": "x"}]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [good[:7] + [{"icon": "file:///x"}]]}}):
            with self.subTest(payload=payload):
                path.write_bytes(gzip.compress(json.dumps(payload).encode()))
                self.assertEqual(kept_listings.read(path), {})
        whole = gzip.compress(json.dumps({"schemaVersion": 1, "listings": {"One.bein": [good]}}).encode())
        path.write_bytes(whole)
        self.assertEqual(list(kept_listings.read(path)), ["One.bein"])
        for broken in (b"", b"<html>404</html>", whole[:-12]):
            with self.subTest(broken=broken[:10]):
                path.write_bytes(broken)
                self.assertEqual(kept_listings.read(path), {})


class RenewedSourceBuildTests(unittest.TestCase):
    CHANNELS = {
        "One.bein": ("Arsenal vs Chelsea", "Miami vs Boston", "Genoa vs Torino"),
        "Two.bein": ("Leeds vs Everton", "Hull City vs Liverpool"),
        "Three.bein": ("Fulham vs Burnley", "Lazio vs Napoli"),
        "Four.bein": ("Sunderland vs Derby",),
    }

    def source(self, path, listings):
        moment = lambda epoch: datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y%m%d%H%M%S +0000")
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            handle.write("<tv>")
            for channel in listings:
                handle.write(f'<channel id="{channel}"><display-name>{channel}</display-name></channel>')
            for channel, rows in listings.items():
                for start, stop, title in rows:
                    handle.write(f'<programme start="{moment(start)}" stop="{moment(stop)}" channel="{channel}">'
                                 f"<title>{title}</title></programme>")
            handle.write("</tv>")

    def test_a_build_after_the_renewal_still_knows_what_is_on(self):
        real = {channel: schedule(channel, *games) for channel, games in self.CHANNELS.items()}
        others = {f"Sports.{source}": [
            (MIDNIGHT + start, MIDNIGHT + start + 2 * HOUR, game) for game, start in GAMES.items()
        ] for source in OTHER_SOURCES}
        # The faults of beIN's listing: Mecca times under another time zone.
        early = lambda rows: [(start + 2 * HOUR, stop + 2 * HOUR, title) for start, stop, title in rows]
        renewed = {channel: [row for row in rows if channel != "One.bein" or row[0] >= NOW + 5 * HOUR]
                   for channel, rows in real.items()}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mapping = root / "mapping.csv"
            mapping.write_bytes(_mapping_bytes([
                _mapping_row(server_id="server_1", stream_id=str(number), channel_name=name,
                             category_name="Sports", epg_id=name)
                for number, name in enumerate([*real, *others], start=1)
            ]))

            def build(name, listings, now, *more):
                self.source(root / f"{name}.xml.gz", {**{c: early(rows) for c, rows in listings.items()}, **others})
                with mock.patch.object(builder, "download_panel_xmltv", side_effect=AssertionError("unexpected download")):
                    self.assertEqual(builder.main([
                        "--mapping-file", str(mapping), "--all-source-file", str(root / f"{name}.xml.gz"),
                        "--public-dir", str(root / name), "--work-dir", str(root / f"work-{name}"),
                        "--icon-config", str(root / "no-icons.csv"), "--servers", "server_1",
                        "--now-epoch", str(now), *more,
                    ]), 0)
                with gzip.open(root / name / "EPG" / "server_1_epg_v2.json.gz", "rt", encoding="utf-8") as handle:
                    programmes = json.load(handle)["programmes"].get("ALL_SOURCES1::One.bein", [])
                return [row["title"] for row in programmes if row["start"] <= now < row["stop"]]

            on = [title for start, stop, title in real["One.bein"] if start <= NOW < stop]
            self.assertEqual(build("before", real, NOW - HOUR), [
                title for start, stop, title in real["One.bein"] if start <= NOW - HOUR < stop])
            self.assertEqual(build("alone", renewed, NOW), [])
            memory = root / "before" / "EPG" / kept_listings.FILE_NAME
            self.assertEqual(build("after", renewed, NOW, "--kept-listings", str(memory)), on)
            # What was filled in is remembered too, until the new listing begins.
            memory = root / "after" / "EPG" / kept_listings.FILE_NAME
            self.assertIn(on[0], [row[2] for row in kept_listings.read(memory)["One.bein"]])


if __name__ == "__main__":
    unittest.main()
