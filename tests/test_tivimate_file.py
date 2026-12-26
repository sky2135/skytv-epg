"""TiviMate's file: every ID and name with all of its programmes, packed small."""
from __future__ import annotations

import gzip
import random
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

NOW = 1_798_200_000


class TivimateFileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db = builder.create_database(self.root / "guide.sqlite3")
        self.addCleanup(self.db.close)

    def guide(self, key, titles, description=lambda number: ""):
        self.db.executemany(
            "INSERT INTO programmes VALUES('epgshare01',?,?,?,?,'',?,'[\"News\"]',0,'{}')",
            [(key, NOW + n * 1800, NOW + (n + 1) * 1800, title, description(n)) for n, title in enumerate(titles)])

    def write(self, channels):
        """``channels``: ID -> (guide, names). Returns the packed size and each ID's programmes."""
        path = self.root / "guide.xml.gz"
        result = builder.write_tivimate_xmltv(
            destination=path, connection=self.db, window_start=NOW - 1, entries={
                channel_id: builder.XmlEntry(channel_id, set(names), "epgshare01", key, "", (), "channel_name", 0)
                for channel_id, (key, names) in channels.items()})
        self.assertEqual(result["programmeRows"], builder.validate_xmltv(path)["programmeRows"])
        found = defaultdict(list)
        for item in ET.fromstring(gzip.decompress(path.read_bytes())).findall("programme"):
            found[item.get("channel")].append((item.get("start"), item.findtext("title"), item.findtext("desc")))
        return path.stat().st_size, dict(found)

    def test_every_channel_has_all_programmes_of_its_guide_in_order(self):
        words = random.Random(1)
        self.guide("Long.us", [f"Show {n}" for n in range(300)], lambda n: words.randbytes(150).hex())
        self.guide("Twin.uk", [f"Show {n}" for n in range(3)])
        self.guide("Twin.ie", [f"Show {n}" for n in range(3)])
        names = {f"US | Long {n}": ("Long.us", [f"US | Long {n}"]) for n in range(10)}
        one, found = self.write({"Long.us": ("Long.us", ["Long"])})
        long = found["Long.us"]
        self.assertEqual([title for _, title, _ in long], [f"Show {n}" for n in range(300)])
        size, found = self.write({
            "Long.us": ("Long.us", ["Long"]), **names, "Twin.uk": ("Twin.uk", ["Twin"]), "Ämne & <1>": ("Twin.ie", ["Twin"])})
        self.assertEqual(len(found), 13)
        self.assertTrue(all(found[channel_id] == long for channel_id in ("Long.us", *names)))
        self.assertEqual(found["Twin.uk"], found["Ämne & <1>"])
        self.assertEqual(len(found["Twin.uk"]), 3)
        # Eleven copies of a guide of 100 KB, far longer than the packer's reach.
        self.assertLess(size, 1.5 * one)

    def test_a_game_is_named_in_the_title_as_in_the_app(self):
        """TiviMate's rows show the title alone, and "Live: NHL Hockey" doesn't say who plays."""
        says = ["The Calgary Flames play host to the Vancouver Canucks in NHL regular-season play at Scotiabank Saddledome.",
                "LIVE coverage of Match Week 17: Everton v Sunderland.", "News and weather."]
        self.guide("Sport", ["Live: NHL Hockey", "Premier League: Everton v Sunderland", "Sport Tonight"], lambda n: says[n])
        _, found = self.write({"A": ("Sport", ["Alpha Sport"]), "B": ("Sport", ["Beta Sport"])})
        self.assertEqual([title for _, title, _ in found["A"]], [
            "Live: NHL Hockey: Calgary Flames v Vancouver Canucks", "Live: Premier League: Everton v Sunderland", "Sport Tonight"])
        self.assertEqual([text for _, _, text in found["A"]], says)
        self.assertEqual(found["A"], found["B"])

    def test_a_name_keeps_the_spaces_that_the_playlist_has(self):
        """Without an ID TiviMate looks for the playlist's name, "UK: BBC  3 HD"."""
        self.guide("BBCThree.uk", ["News", "Weather"])
        row = _mapping_row(server_id="server_1", stream_id="7", channel_name="UK: BBC  3 HD",
                           category_name="UK | ENTERTAINMENT", epg_id="BBCThree.uk")
        entries, _, _ = builder.build_xml_entries(
            rows=builder.parse_mapping_csv(_mapping_bytes([row]), {"server_1"}), connection=self.db,
            schedule_stats=builder.load_schedule_stats(self.db, NOW), icon_overrides=builder.empty_icon_overrides())
        path = self.root / "guide.xml.gz"
        builder.write_tivimate_xmltv(destination=path, entries=entries, connection=self.db, window_start=NOW - 1)
        names = {channel.get("id"): {name.text for name in channel.findall("display-name")}
                 for channel in ET.fromstring(gzip.decompress(path.read_bytes())).findall("channel")}
        self.assertEqual(set(names), {"UK: BBC  3 HD", "BBCThree.uk"})
        for found in names.values():
            self.assertLessEqual({"UK: BBC  3 HD", "UK: BBC 3 HD"}, found)

    def test_the_retired_title_still_takes_each_channels_own_name(self):
        self.guide("Old", ["Schedule unavailable", "Late News"])
        _, found = self.write({"A": ("Old", ["Alpha TV"]), "B": ("Old", ["Beta TV"])})
        self.assertIn("Alpha TV", found["A"][0][1])
        self.assertIn("Beta TV", found["B"][0][1])
        self.assertEqual(found["A"][1:], found["B"][1:])


if __name__ == "__main__":
    unittest.main()
