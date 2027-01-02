from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import provider_list_profile as profile
import second_guide_source
import worldwide_channels

CATALOG = (
    "Ginx.TV.mt", "RIK.Sat.ch", "Martinique.1ère.fr", "Arewa.24.ke", "Cubavisión.Internacional.es", "Peace.TV.al", "Peace.TV.in",
    "CLAN.es", "TVE.Clan.Internacional.mx", "Clan.mx", "Zee.News.in", "RT.Documentary.rs", "SuperSport.La.Liga.za",
    "CNN.HD.uk", "CNN.TÜRK.tr", "MBC.4.ae", "MBC.Drama.ae", "MBC.2.ae", "Maghribia.ma", "KTO.fr", "i24.News.English.us2", "Canal.24.Horas.(Chile).cl", "Canal.24.Horas.es",
)


class WorldwideTests(unittest.TestCase):
    """A channel with the same programmes at the same minute wherever it is sold."""

    def guide(self, name, category):
        with second_guide_source.with_its_countries():  # Pakistan is one of those
            listed = profile.ListProfile([(name, category)], profile.GuideCatalog.from_ids(CATALOG))
            return next(iter(listed.candidates(listed.read(name, category))), "")

    def assertGuides(self, *expected):
        for name, category, guide in expected:
            with self.subTest(name=name, category=category):
                self.assertEqual(self.guide(name, category), guide)

    def test_a_country_without_a_listing_of_it(self):
        self.assertGuides(
            ("PT | Ginx", "INT | Portuguese", "Ginx.TV.mt"),
            ("GR - RIK SAT CYPRUS", "|GR| GREECE", "RIK.Sat.ch"),
            ("US: AREWA 24", "USA", "Arewa.24.ke"),
            ("UK - I24NEWS EN", "|UK| NEWS", "i24.News.English.us2"),
            ("UK - SUPERSPORT LIGA UHD", "|UK| SPORTS", "SuperSport.La.Liga.za"),
            ("LAT - CUBAVISION INT.", "|AM| PANAMA", "Cubavisión.Internacional.es"),
            ("KE: MBC 4", "KENYA", "MBC.4.ae"), ("KE: MBC 2", "KENYA", ""))  # Malawi has an MBC 2 of its own

    def test_an_island_written_with_its_country(self):
        """"France" in front is no other edition, and what a network has in one country only isn't taken apart."""
        self.assertGuides(("FR| FRANCE MARTINIQUE 1ERE 4K", "REAL 4K | 2160P", "Martinique.1ère.fr"))
        self.assertTrue(worldwide_channels.is_one("cnn"))
        self.assertTrue(worldwide_channels.is_one("cnbc"))  # "CNBC Indonesia" isn't the CNBC of Indonesia's operators
        self.assertFalse(worldwide_channels.is_one("martinique1ere"))

    def test_a_country_with_an_edition_of_its_own(self):
        self.assertGuides(
            ("IN: PEACE TV", "INDIA", "Peace.TV.in"), ("PK: PEACE TV", "PAKISTAN", ""),
            ("PK: PEACE TV ENGLISH", "PAKISTAN", ""),  # Albania's listing has each programme an hour later than America's
            ("UK: ZEE NEWS", "UNITED KINGDOM", ""), ("AU: ZEE NEWS", "AUSTRALIA", "Zee.News.in"),
            ("CL: CANAL 24 HORAS", "CHILE", "Canal.24.Horas.(Chile).cl"), ("TR: CNN", "TURKEY", "CNN.TÜRK.tr"),
            ("KR: MBC DRAMA", "KOREA", ""))

    def test_the_tables_can_be_read(self):
        seen = {}
        for channel in worldwide_channels._CHANNELS:
            self.assertTrue(channel.names)
            for name in channel.names:
                with self.subTest(name=name):
                    self.assertRegex(name, r"^\w+$")
                    self.assertNotIn(name, seen)  # one name, one channel
                    seen[name] = channel


if __name__ == "__main__":
    unittest.main()
