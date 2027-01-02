"""Channels by the names that they have in their own script."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import channel_metadata_enrichment as metadata
import native_names
import provider_list_profile as profile
import register_names
import second_guide_source


def channel(channel_id, name, *further, **fields):
    return {"id": channel_id, "name": name, "alt_names": list(further), "country": channel_id.rpartition(".")[2].upper(),
            "categories": [], "closed": None, **fields}


def listing(channel_id, site_name, feed=None):
    return {"channel": channel_id, "feed": feed, "site_name": site_name}


REGISTER = (
    channel("BSAsahi.jp", "BS Asahi"), channel("CBC.eg", "CBC"), channel("MBC3.ae", "MBC 3"),
    channel("AlHayat2.eg", "Al Hayat 2", "Al Hayah 2"), channel("Kanal4.bg", "Kanal 4"), channel("KanalD.tr", "Kanal D"),
)


class TableTests(unittest.TestCase):
    def test_the_table_can_be_read(self):
        with native_names.PATH.open(encoding="utf-8", newline="") as table:
            rows = [(row["channel"], row["name"]) for row in csv.DictReader(table)]
        self.assertEqual(rows, sorted(set(rows)))
        self.assertEqual(sum(map(len, native_names.read().values())), len(rows))
        for channel_id, name in rows:
            with self.subTest(channel=channel_id, name=name):
                self.assertRegex(channel_id, r"\A[0-9A-Za-z]+\.[a-z]{2}\Z")
                self.assertTrue(native_names.in_another_script(name))
                self.assertEqual(name, " ".join(name.split()))

    def test_they_are_further_names_of_the_registers_channels(self):
        with mock.patch.object(native_names, "read", return_value={"AlHayat2.eg": ("الحياة 2",), "Gone.eg": ("ذهب",)}):
            self.assertEqual([row["alt_names"] for row in native_names.with_them(REGISTER[1:4])],
                             [[], [], ["Al Hayah 2", "الحياة 2"]])
            self.assertEqual(REGISTER[3]["alt_names"], ["Al Hayah 2"])  # the register itself stays as it is
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "channels.json"
                path.write_text(json.dumps(REGISTER[3:4]), encoding="utf-8")
                (read,) = metadata._read_catalog(Path(folder), "channels.json")
        self.assertEqual(read["alt_names"], ["Al Hayah 2", "الحياة 2"])


    def test_names_that_many_countries_have(self):
        for name, little in ((("الاولي",), True), (("الأولى",), False), (("افلام", "1"), True), (("الرياضية",), True), (("tv", "الثانية"), True),
                             (("الحياة",), False), (("دبي", "الرياضية"), False), (("sports",), False), ((), False)):
            with self.subTest(name=name):  # as the reader leaves them: without marks, and "الأولى" is "الاولى"
                self.assertEqual(native_names.says_little(name), little)


class ListedAbroadTests(unittest.TestCase):
    def names(self, *guides, feeds=()):
        return native_names.listed_abroad(REGISTER, feeds, guides)

    def test_names_in_other_scripts_only(self):
        self.assertEqual(self.names(
            listing("BSAsahi.jp", "ＢＳ朝日１"), listing("BSAsahi.jp", "BS朝日1"),  # the same in letters of half the width
            listing("BSAsahi.jp", "BS Asahi 1"), listing("KanalD.tr", "Kanal D Türkiye"), listing("KanalD.tr", "ＫＡＮＡＬ Ｄ"),
            listing("Unknown.jp", "朝日"), listing(None, "朝日"), listing("MBC3.ae", None),
        ), [("BSAsahi.jp", "ＢＳ朝日１")])

    def test_the_quality_is_no_part_of_the_name(self):
        self.assertEqual(self.names(listing("MBC3.ae", "إم بي سي 3 HD"), listing("MBC3.ae", "إم بي سي 3")), [("MBC3.ae", "إم بي سي 3")])

    def test_both_scripts_in_one_name(self):
        self.assertEqual(self.names(listing("Kanal4.bg", "Kanal 4 (Канал 4)"), listing("AlHayat2.eg", "الحياة 2 (مصر)")),
                         [("AlHayat2.eg", "الحياة 2 (مصر)"), ("Kanal4.bg", "Kanal 4 (Канал 4)"), ("Kanal4.bg", "Канал 4")])

    def test_a_feed_for_another_region_and_a_closed_channel(self):
        feeds = [{"channel": "MBC3.ae", "id": feed, "is_main": feed == "SD"} for feed in ("SD", "HD", "Maghreb")]
        self.assertEqual(self.names(
            listing("MBC3.ae", "إم بي سي 3", "HD"), listing("MBC3.ae", "إم بي سي 3 المغرب", "Maghreb"), feeds=feeds),
            [("MBC3.ae", "إم بي سي 3")])
        both = [channel("BSAsahi.jp", "BS Asahi"), channel("BSAsahi4K.jp", "BS Asahi 4K")]
        self.assertEqual(native_names.listed_abroad(both, (), [listing("BSAsahi4K.jp", "BS朝日 4K")]), [("BSAsahi.jp", "BS朝日")])
        closed = [channel("CBC.eg", "CBC", closed="2020-01-01")]
        self.assertEqual(native_names.listed_abroad(closed, (), [listing("CBC.eg", "سي بي سي")]), [])


class GuideTests(unittest.TestCase):
    """The same names lead to the guide, in whichever script the list and the guide have them."""

    listed = ("ＢＳ朝日１.jp", "CBC.ae", "MBC.3.ae", "Al.Hayat.2.ae", "Канал.4.bg", "CBC.ca2")

    def guide(self, name, category):
        known = {"BSAsahi.jp": ("ＢＳ朝日１",), "CBC.eg": ("سي بي سي",), "MBC3.ae": ("إم بي سي 3",), "AlHayat2.eg": ("الحياة 2",),
                 "Kanal4.bg": ("Канал 4",)}
        with mock.patch.object(native_names, "read", return_value=known), second_guide_source.with_its_countries():
            names = register_names.today(native_names.with_them(REGISTER))
            learned = profile.ListProfile([(name, category)], profile.GuideCatalog.from_ids(self.listed))
            reading = learned.read(name, category)
            return next(iter((*learned.candidates(reading), *learned.renamed(reading, names))), "")

    def test_a_guide_in_the_other_script(self):
        for name, category, guide in (
                ("JP: BS ASAHI", "JAPAN", "ＢＳ朝日１.jp"), ("EG: سي بي سي", "EGYPT", "CBC.ae"), ("AE: إم بي سي 3", "UAE", "MBC.3.ae"),
                ("EG: الحياة 2 HD", "EGYPT", "Al.Hayat.2.ae"), ("BG: KANAL 4", "BULGARIA", "Канал.4.bg")):
            with self.subTest(name=name):
                self.assertEqual(self.guide(name, category), guide)

    def test_a_name_that_says_something_else(self):
        for name, category in (("JP: BS ASAHI 2", "JAPAN"), ("EG: سي بي سي سفرة", "EGYPT"), ("FR: سي بي سي", "FRANCE")):
            with self.subTest(name=name):
                self.assertEqual(self.guide(name, category), "")


if __name__ == "__main__":
    unittest.main()
