"""What the guide sources write around a channel's name: country codes, languages of the titles, parts of the world."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import edition_names
import provider_list_profile as profile
import second_guide_source


def found(ids, name, category):
    with second_guide_source.with_its_countries():
        learned = profile.ListProfile([(name, category)], profile.GuideCatalog.from_ids(ids))
        return learned.candidates(learned.read(name, category))


class CountryCodeTests(unittest.TestCase):
    def test_a_code_around_the_name(self):
        for epg_id, at_home in (
                ("ID.-.BabyTV.id", "BabyTV.id"), ("MYF.-.Astro.Ria.my", "Astro.Ria.my"), ("CY.-.Sigma.TV.gr", "Sigma.TV.cy"),
                ("TV3.EE.ru", "TV3.ee"), ("8.канал.(Беларусь).HD.[CIS].ua", "8.канал.HD.by"), ("STV.(KZ).ru", "STV.kz"),
                # A league or a company in the same place, and words that only look like a country's code.
                ("NHL.-.Boston.Bruins.us", "NHL.-.Boston.Bruins.us"), ("UK.-.BBC.News.us", "UK.-.BBC.News.us"),
                ("Первый.TV.ru", "Первый.TV.ru"), ("Discovery.HD.ru", "Discovery.HD.ru")):
            with self.subTest(epg_id=epg_id):
                self.assertEqual(edition_names.at_home(epg_id), at_home)
        # EPGShare's list alone knows Belarus only as one of three countries: "BY" and "BELARUS" mean all of them there.
        self.assertEqual(profile.guide_market("8.канал.(Беларусь).[CIS].ua"), "cis")
        with second_guide_source.with_its_countries():
            self.assertEqual(profile.guide_market("8.канал.(Беларусь).[CIS].ua"), "by")
        self.assertTrue(edition_names.from_a_neighbour("TV3.EE.ru"))
        self.assertFalse(edition_names.from_a_neighbour("ID.-.BabyTV.id"))

    def test_a_list_writes_the_name_without_the_code_or_with_it(self):
        ids = ("ID.-.BabyTV.id", "CA.-.SSTV.ca", "CA.-.Travelxp.ca")
        self.assertEqual(found(ids, "ID - BABY TV", "INDONESIA"), ("ID.-.BabyTV.id",))
        self.assertEqual(found(ids, "CA: SSTV", "CANADA"), ("CA.-.SSTV.ca",))
        with second_guide_source.with_its_countries():  # "CA (Asian) CA SS TV"
            self.assertEqual(profile.GuideCatalog.from_ids(ids).also_named("ca", ("ca", "ss", "tv")), {"CA.-.SSTV.ca"})

    def test_the_countrys_own_listing_comes_before_its_neighbours(self):
        ids = ("TV3.ee", "TV3.EE.ru", "Kanal.11.EE.ru", "TV3.LT.ru")
        self.assertEqual(found(ids, "EE: TV3", "ESTONIA"), ("TV3.ee", "TV3.EE.ru"))
        self.assertEqual(found(ids, "EE: KANAL 11", "ESTONIA"), ("Kanal.11.EE.ru",))


class LanguageTests(unittest.TestCase):
    def test_one_channel_with_its_titles_in_two_languages(self):
        ids = ("HBO.CJK.hk", "HBO.English.hk", "Discovery.Rus.lv", "Discovery.Eng.lv")
        self.assertEqual(found(ids, "HK: HBO", "HONG KONG"), ("HBO.English.hk", "HBO.CJK.hk"))
        self.assertEqual(found(ids, "LV: DISCOVERY", "LATVIA"), ("Discovery.Eng.lv", "Discovery.Rus.lv"))

    def test_a_channel_in_english_is_another_one(self):
        ids = ("EBS.English.Korean.kr", "EBS.1.kr", "EBS.Korean.kr", "EBS.English.kr")
        self.assertEqual(found(ids, "KR: EBS ENGLISH", "KOREA")[:1], ("EBS.English.kr",))
        self.assertNotIn("EBS.English.kr", found(ids, "KR: EBS", "KOREA"))
        # India's Discovery in English stands beside those in Hindi and Tamil.
        self.assertEqual(edition_names.with_english_titles(
            [("Discovery.English.in", "in", ("discovery", "english")), ("Discovery.in", "in", ("discovery",))]), set())


class PartsOfTheWorldTests(unittest.TestCase):
    ELSEWHERE = tuple(f"{name}.{country}" for name in ("CNBC", "MTV", "Vox", "Trace") for country in ("uk", "de", "es", "it", "pl", "fr"))

    def test_the_plain_name_means_the_only_edition_there(self):
        self.assertEqual(found((*self.ELSEWHERE, "CNBC.Africa.za"), "ZA: CNBC", "SOUTH AFRICA"), ("CNBC.Africa.za",))
        self.assertEqual(found(("TV5MONDE.ASIE.hk", *(f"TV5MONDE.{c}" for c in ("uk", "de", "es", "it", "pl"))), "HK: TV5 MONDE", "HONG KONG"),
                         ("TV5MONDE.ASIE.hk",))

    def test_two_editions_or_a_channel_of_its_own(self):
        both = (*self.ELSEWHERE, "MTV.Europe.ro", "MTV.Global.ro", "Vox.Africa.za", "Trace.Africa.za")
        self.assertEqual(found(both, "ZA: VOX", "SOUTH AFRICA"), ())
        self.assertEqual(found(both, "ZA: TRACE", "SOUTH AFRICA"), ())
        # The country's own channel of that name is the one.
        self.assertEqual(found((*both, "MTV.za", "MTV.Africa.za"), "ZA: MTV", "SOUTH AFRICA"), ("MTV.za",))

    def test_a_name_that_only_one_country_knows(self):
        self.assertEqual(found(("Kalemdo.Africa.za",), "ZA: KALEMDO", "SOUTH AFRICA"), ())


if __name__ == "__main__":
    unittest.main()
