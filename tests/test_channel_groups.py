from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import replace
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
            real_guide=item.get("realGuide", ""), slot=item.get("slot", False)) for item in CASES["rows"]]
        self.assertEqual(sorted(by_group(joined(rows)).values()), sorted(CASES["expected"]))

    def test_a_repeated_channel_gets_a_clean_name_and_its_picture_quality(self) -> None:
        found = joined([
            groups.SourceRow("1", "UK: SKY SPORTS NEWS ᶠᴴᴰ", "UK | NEWS"),
            groups.SourceRow("2", "[UK] Sky Sports News HD", "UK | NEWS"),
        ])
        self.assertEqual({item.name for item in found.values()}, {"Sky Sports News"})
        self.assertEqual((found["1"].quality, found["2"].quality), ("fhd", "hd"))

    def test_the_last_quality_mark_counts(self) -> None:
        # "8K" names the package here; the copy's own quality stands at the end.
        rows = [groups.SourceRow(str(index), f"8K - BEIN SPORTS 1 {mark}", "|AR| BEIN SPORTS 8K")
                for index, mark in enumerate(("LQ", "SD", "ᴴᴰ", "ʰᵉᵛᶜ"))]
        found = joined(rows)
        self.assertEqual([found[row.stream_id].quality for row in rows], ["sd", "sd", "hd", "4k"])
        self.assertEqual(by_group(found), {next(iter(by_group(found))): ["3", "2", "0", "1"]})

    def test_names_keep_the_providers_spelling(self) -> None:
        rows = [groups.SourceRow(item["streamId"], item["name"], item["category"], item.get("role", "linear"),
                                 real_guide=item.get("realGuide", "")) for item in CASES["rows"]]
        found = joined(rows)
        self.assertEqual(
            [found[stream_id].name for stream_id in ("22", "31", "200", "206", "210", "222", "230") if stream_id in found],
            ["SPORTSNET WEST", "TF 1", "&TV", "FX", "LA 1", "ABC 7 (WABC) New York"])

    def test_a_code_the_list_adds_to_every_channel_is_not_a_language(self) -> None:
        names = ("TSN 1", "SPORTSNET ONE", "HGTV", "SHOWCASE", "W NETWORK", "SLICE", "GLOBAL TORONTO", "CTV NEWS")
        rows = [groups.SourceRow(f"{index}{label}", f"{text}{name}", "CA | Canada")
                for index, name in enumerate(names) for label, text in (("1", "CA "), ("2", "CA-F | "))]
        found = joined(rows, [f"{name.replace(' ', '.')}.HD.ca2" for name in names])
        self.assertEqual({item.size for item in found.values()}, {2})
        self.assertEqual(len(found), 2 * len(names))

    def test_a_list_that_numbers_every_row_still_joins(self) -> None:
        self.assertEqual({item.name for item in joined([
            groups.SourceRow("1", "1. UK: Sky Sports News HD", "UK"),
            groups.SourceRow("2", "2. UK: Sky Sports News FHD", "UK"),
        ]).values()}, {"Sky Sports News"})

    def test_a_coast_word_or_another_network_does_not_make_a_station(self) -> None:
        self.assertEqual(joined([
            groups.SourceRow("1", "US FOX WEST HD", "USA"),
            groups.SourceRow("2", "US FOX SPORTS MID WEST", "USA"),
            groups.SourceRow("3", "US ABC 13 (KRDO) Colorado Springs", "USA", real_guide="KRDO-DT.us_locals1"),
            groups.SourceRow("4", "US Telemundo 13 (KRDO) Colorado Springs", "USA", real_guide="KRDO-DT.us_locals1"),
            groups.SourceRow("5", "US (Tubi) KRDO ABC 13 Colorado Springs", "USA", real_guide="KRDO-DT.us_locals1"),
        ]), {})

    def test_a_station_name_is_the_tidy_one(self) -> None:
        found = joined([
            groups.SourceRow("1", "US PBS (KBDI) CO | Denver", "US | Locals", real_guide="KBDI-DT.us_locals1"),
            groups.SourceRow("2", "US PBS KBDI", "US | PBS"),
            groups.SourceRow("3", "US NBC 6 (KRIS) Corp#EXTINF:-1,US Christi", "US | NBC"),
            groups.SourceRow("4", "US NBC 6 (KRIS) Corpus Christi", "US | NBC", real_guide="KRIS-DT.us_locals1"),
        ])
        self.assertEqual({item.name for item in found.values()},
                         {"PBS (KBDI) Denver", "NBC 6 (KRIS) Corpus Christi"})

    def test_the_number_of_a_spare_is_not_the_channels(self) -> None:
        found = joined([
            groups.SourceRow("1", "ES - M. LALIGA HD (BK-2)", "ES"),
            groups.SourceRow("2", "ES - M. LALIGA 2 HD", "ES"),
            groups.SourceRow("3", "ES - M. LALIGA 2 FHD", "ES"),
        ])
        self.assertEqual(sorted(found), ["2", "3"])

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
        rows = [groups.SourceRow(item["streamId"], item["name"], item["category"], item.get("role", "linear"),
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
        self.assertEqual(
            stats["servers"]["server_1"], {
                "streams": 3, "groupedStreams": 2, "groups": 1, "cleanedNames": 3, "correctedCountries": 0})
        self.assertEqual(streams["2"]["channelGroup"], {
            "id": "uk:skysportsnews", "name": "Sky Sports News", "quality": "fhd", "order": 1, "size": 2})
        self.assertEqual(streams["1"]["channelGroup"]["order"], 2)
        self.assertNotIn("channelGroup", streams["3"])
        self.assertEqual([(streams[key]["channelName"], streams[key]["displayName"]) for key in "123"], [
            ("UK: SKY SPORTS NEWS HD", "Sky Sports News"), ("UK: Sky Sports News FHD", "Sky Sports News"),
            ("UK: Another Channel", "Another Channel")])

    def test_a_stored_guess_of_radio_is_read_again(self) -> None:
        rows = builder.parse_mapping_csv(_mapping_bytes([
            _mapping_row(server_id="server_1", stream_id=stream_id, channel_name=name,
                         category_name="|AM| CANADA", epg_id="Showcase.HD.ca2")
            for stream_id, name in (("1", "CA: SHOWCASE HD"), ("2", "CA: SHOWCASE FHD"),
                                    ("3", "CA: SMOOTH RADIO"), ("4", "CA: SMOOTH RADIO HD"))
        ]), {"server_1"})
        # An older rule took "|AM| CANADA" for AM radio.
        rows[0] = replace(rows[0], metadata=replace(rows[0].metadata, channel_role="radio"))
        with tempfile.TemporaryDirectory() as temporary:
            connection = builder.create_database(Path(temporary) / "stage.db")
            try:
                output, stats = builder.apply_channel_groups(rows, connection, catalog_ids=(), now_epoch=FIXED_NOW)
            finally:
                connection.close()
        self.assertEqual(
            stats["servers"]["server_1"], {
                "streams": 4, "groupedStreams": 2, "groups": 1, "cleanedNames": 4, "correctedCountries": 0})
        self.assertEqual([row.metadata.channel_role for row in output], ["radio", "linear", "radio", "radio"])


if __name__ == "__main__":
    unittest.main()
