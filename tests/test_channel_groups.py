from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_epg_streaming as builder
import channel_groups as groups
import provider_list_profile as profile
from tests.test_build_epg_streaming import FIXED_NOW, _mapping_bytes, _mapping_row, _read_gzip_json

CASES = json.loads((ROOT / "contracts" / "channel_groups_cases.json").read_text(encoding="utf-8"))


def joined(rows, catalog=CASES["guideCatalog"]):
    learned = profile.ListProfile(
        [(row.name, row.category) for row in rows], profile.GuideCatalog.from_ids(catalog))
    return groups.group_channels(rows, learned)


def by_group(result):
    found = {}
    for stream_id, group in result.items():
        found.setdefault(group.group_id, []).append((group.order, stream_id))
    return {key: [stream_id for _, stream_id in sorted(value)] for key, value in found.items()}


class ChannelGroupTests(unittest.TestCase):
    def test_shared_cases(self) -> None:
        rows = [groups.SourceRow(
            item["streamId"], item["name"], item["category"], item.get("role", "linear"),
            real_guide=item.get("realGuide", "")) for item in CASES["rows"]]
        self.assertEqual(sorted(by_group(joined(rows)).values()), sorted(CASES["expected"]))

    def test_a_repeated_channel_gets_a_clean_name_and_its_picture_quality(self) -> None:
        found = joined([
            groups.SourceRow("1", "UK: SKY SPORTS NEWS ᶠᴴᴰ", "UK | NEWS"),
            groups.SourceRow("2", "[UK] Sky Sports News HD", "UK | NEWS"),
        ])
        self.assertEqual({item.name for item in found.values()}, {"Sky Sports News"})
        self.assertEqual((found["1"].quality, found["2"].quality), ("fhd", "hd"))

    def test_an_adult_row_never_joins_an_ordinary_one(self) -> None:
        self.assertEqual(joined([
            groups.SourceRow("1", "UK: Night Show", "UK"),
            groups.SourceRow("2", "UK: Night Show", "UK", adult=True),
        ]), {})

    def test_an_unknown_country_code_keeps_its_own_feed(self) -> None:
        self.assertEqual(joined([
            groups.SourceRow("1", "FR - TV5 MONDE", "FRANCE", real_guide="TV5.Monde.fr"),
            groups.SourceRow("2", "HT - TV5 MONDE", "FRANCE", real_guide="TV5.Monde.fr"),
        ]), {})

    def test_the_order_of_the_list_does_not_matter(self) -> None:
        rows = [groups.SourceRow(item["streamId"], item["name"], item["category"],
                                 real_guide=item.get("realGuide", "")) for item in CASES["rows"]]
        self.assertEqual(joined(rows), joined(rows[::-1]))


class PublishedChannelGroupTests(unittest.TestCase):
    def test_only_the_metadata_changes(self) -> None:
        rows = builder.parse_mapping_csv(_mapping_bytes([
            _mapping_row(server_id="server_1", stream_id=stream_id, channel_name=name,
                         category_name="UK | NEWS", epg_id="Sky.Sports.News.HD.uk")
            for stream_id, name in (("1", "UK: SKY SPORTS NEWS HD"), ("2", "UK: Sky Sports News FHD"),
                                    ("3", "UK: Another Channel"))
        ]), {"server_1"})
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            connection = builder.create_database(root / "stage.db")
            try:
                output, stats = builder.apply_channel_groups(
                    rows, connection, catalog_ids=CASES["guideCatalog"], now_epoch=FIXED_NOW)
                builder.write_metadata_json(
                    destination=root / "metadata.json.gz", rows=output, connection=connection,
                    generated_at=FIXED_NOW, mapping_sha256="fixture",
                    icon_overrides=builder.empty_icon_overrides())
            finally:
                connection.close()
            streams = _read_gzip_json(root / "metadata.json.gz")["streamMetadata"]
        self.assertEqual(builder.server_mapping_sha256(rows), builder.server_mapping_sha256(output))
        self.assertEqual([row.schedule_key for row in rows], [row.schedule_key for row in output])
        self.assertEqual(stats["servers"]["server_1"], {"streams": 3, "groupedStreams": 2, "groups": 1})
        self.assertEqual(streams["2"]["channelGroup"], {
            "id": "uk:sky sports news", "name": "Sky Sports News", "quality": "fhd", "order": 1, "size": 2})
        self.assertEqual(streams["1"]["channelGroup"]["order"], 2)
        self.assertNotIn("channelGroup", streams["3"])


if __name__ == "__main__":
    unittest.main()
