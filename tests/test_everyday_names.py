"""The names that playlists use for channels whose listing is called something else."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import everyday_names
import provider_list_profile as profile
import second_guide_source


def found(ids, name, category):
    with second_guide_source.with_its_countries():
        learned = profile.ListProfile([(name, category)], profile.GuideCatalog.from_ids(ids))
        return learned.candidates(learned.read(name, category))


class TableTests(unittest.TestCase):
    def test_every_name_says_something(self):
        """An empty name once made every row of a country "found"."""
        for country, channels in everyday_names.CHANNELS.items():
            self.assertRegex(country, r"\A[a-z]{2}\Z")
            for listed, names in channels.items():
                with self.subTest(country=country, listed=listed):
                    self.assertEqual(listed, listed.casefold().strip())
                    self.assertGreaterEqual(min(len(profile._words(name)) for name in (listed, *names.split("|"))), 1)
                    self.assertEqual(len({*names.split("|")}), names.count("|") + 1)

    def test_a_listings_name_is_written_as_the_reader_reads_it(self):
        """"Кіно TV" is found under "kinotv" only if both sides take the marks off the letters."""
        for country, channels in everyday_names.by_listing().items():
            for listed, names in channels.items():
                with self.subTest(country=country, listed=listed):
                    self.assertEqual(listed, "".join(profile._words(profile._plain(listed))))
                    self.assertTrue(all(name == everyday_names.plain(name) for name in names))


class NamesInListsTests(unittest.TestCase):
    def test_a_listing_under_the_name_that_lists_write(self):
        for ids, name, category in (
                (("NFL.RedZone.us2",), "US: REDZONE", "USA"), (("NHK総合1.東京.jp", "NHK総合1.jp"), "JP: NHK G", "JAPAN"),
                (("SBS.Biz.kr",), "KR: SBS CNBC", "KOREA"), (("Boomerang.Network.Canada.ca2",), "CA: BOOMERANG", "CANADA")):
            with self.subTest(name=name):
                self.assertIn(found(ids, name, category)[:1], [(epg_id,) for epg_id in ids])

    def test_a_channels_own_name_comes_first(self):
        ids = ("TV3.ng", "NDTV2.us", "NDTV.us")
        self.assertEqual(found(ids, "US: NDTV", "USA"), ("NDTV.us", "NDTV2.us"))

    def test_a_name_counts_in_its_country_only(self):
        self.assertEqual(found(("NFL.RedZone.us2",), "UK: REDZONE", "UNITED KINGDOM"), ())


if __name__ == "__main__":
    unittest.main()
