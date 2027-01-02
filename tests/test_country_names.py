"""What people write for a country, in their languages."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import channel_countries
import country_names
import provider_list_profile as profile
import second_guide_source


class CountryNameTests(unittest.TestCase):
    def test_folders_in_english(self):
        for folder, english in (
                ("Royaume-Uni | Infos", "United Kingdom | Infos"), ("Vereinigtes Königreich", "United Kingdom"), ("İngiltere", "United Kingdom"),
                ("Allemagne | Sport", "Germany | Sport"), ("Немецкие | Спорт", "German | Спорт"), ("Турция", "Turkey"),
                ("États-Unis", "United States"), ("EE UU | Deportes", "United States | Deportes"), ("SUA | Filme", "United States | Filme"),
                ("تركيا", "Turkey"), ("ไทย", "Thailand"), ("भारत", "India"), ("日本频道", "Japan 频道"), ("中國香港特別行政區", "Hong Kong 特別行政區"),
                ("Canales mexicanos", "Canales Mexico"), ("Lateinamerika", "Latin"), ("Küba", "Cuba"),
                # the steps know these already
                ("TURKEY", "TURKEY"), ("Deutschland", "Deutschland"), ("Sports | UK", "Sports | UK"),
                # words that only look like a country's name
                ("A sua TV", "A sua TV"), ("Service", "Service"), ("Belgesel", "Belgesel"), ("Kids Island", "Kids Island"),
                ("", "")):
            with self.subTest(folder=folder):
                self.assertEqual(english, country_names.in_english(folder))

    def test_the_country_of_a_folder(self):
        for folder, code in (("MEXICO | SPORTS", "MX"), ("MX | SPORTS", "MX"), ("VIP UK", "GB"), ("GBR", "GB"), ("UK | USA", ""), ("Sports", "")):
            with self.subTest(folder=folder):
                self.assertEqual(code, getattr(country_names.country_of(folder), "code", ""))

    def test_codes_and_adjectives(self):
        self.assertEqual(["United Kingdom", "United Kingdom", "United Kingdom", ""], [*map(country_names.name_of, ("GB", "UK", "gbr", "xx"))])
        self.assertTrue(country_names.is_adjective("american"))
        self.assertFalse(country_names.is_adjective("america") or country_names.is_adjective("italy"))

    def test_every_country_is_one_for_the_steps_that_read_a_list(self):
        """They know it by the name that the table gives it, and mean the same one."""
        places = {place for place in country_names._table().codes.values() if place.kind == "country"}
        self.assertGreater(len(places), 180)
        for place in places:
            key = profile.label_key(place.name)
            with self.subTest(name=place.name), second_guide_source.with_its_countries():
                self.assertEqual(place.code, channel_countries._Folder(f"{place.name} | Sports").country)
                market = {"GB": "uk", "XK": "al", "BY": "cis", "KZ": "cis"}.get(
                    place.code, "ae" if place.code in channel_countries.ARAB else place.code.casefold())
                self.assertIn(profile.known_markets(key), ((), (market,), second_guide_source.AREAS.get(key)))  # Mali has Senegal's guide

    def test_no_name_stands_for_two_places(self):
        seen = {}
        for place in {*country_names._table().codes.values()}:
            self.assertEqual(place, seen.setdefault(profile.label_key(place.name), place))


if __name__ == "__main__":
    unittest.main()
