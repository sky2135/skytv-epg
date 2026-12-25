import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import broadcaster_listing  # noqa: E402
import provider_list_profile as profile  # noqa: E402

LISTING = (
    "beIN_SPORTS1_DIGITAL_Mono_AR.bein", "beIN_SPORTS1_DIGITAL_Mono_EN.bein",
    "beIN_SPORTS6_DIGITAL_Mono-d-1_AR.bein", "logos-_beINSPORTS8_AR.bein",
    "beIN_SPORTS1_ENGLISH_Digital_Mono_AR.bein", "beIN_SPORTS1_ENGLISH_Digital_Mono_EN.bein",
    "beIN_SPORTS2_FRENCH_Digital_Mono_AR.bein", "NEW_beIN-SPORTS-MAX-05_AR.bein",
    "beIN_SPORTS_XTRA1_Digital_Mono_AR.bein", "beIN_SPORTS_XTRA_Digital_09_Bein.com_AR.bein",
    "logos-_beINSPORTSXTRA3_AR.bein", "NEWS_DIGITAL_Mono_AR.bein", "4k_DIGITAL_Mono_AR.bein",
    "bein_SPORTS_FTA_DIGITAL_Mono_AR.bein", "Alkass_1_AR.bein", "Alkass_1_EN.bein",
)
ELSEWHERE = (
    "beIN.SPORTS.1.fr", "beIN.SPORTS.MAX.4.fr", "Beinsports.tr", "Beinsports.2.tr", "beIN.Sports.USA.HD.us2",
    "beIN.SPORTS.1.my",
)


class ListingTests(unittest.TestCase):
    def test_logo_file_names_become_channels(self):
        read = {epg_id: broadcaster_listing.channel_of_guide(epg_id) for epg_id in LISTING}
        self.assertEqual(read["beIN_SPORTS6_DIGITAL_Mono-d-1_AR.bein"], {"6"})
        self.assertEqual(read["logos-_beINSPORTS8_AR.bein"], {"8"})
        self.assertEqual(read["NEW_beIN-SPORTS-MAX-05_AR.bein"], {"max", "5"})
        self.assertEqual(read["beIN_SPORTS_XTRA_Digital_09_Bein.com_AR.bein"], {"xtra", "9"})
        self.assertEqual(read["logos-_beINSPORTSXTRA3_AR.bein"], {"xtra", "3"})
        self.assertEqual(read["NEWS_DIGITAL_Mono_AR.bein"], {"news"})
        self.assertIsNone(read["4k_DIGITAL_Mono_AR.bein"])  # "4K" on a channel is its picture
        self.assertIsNone(broadcaster_listing.channel_of_guide("beIN.SPORTS.1.fr"))

    def test_the_fuller_copy_comes_first_and_al_kass_in_latin_letters(self):
        listing = broadcaster_listing.index(LISTING)
        self.assertEqual(listing[frozenset({"1"})], (
            "beIN_SPORTS1_DIGITAL_Mono_AR.bein", "beIN_SPORTS1_DIGITAL_Mono_EN.bein"))
        self.assertEqual(listing[frozenset({"alkass", "1"})], ("Alkass_1_EN.bein", "Alkass_1_AR.bein"))


class ProviderNameTests(unittest.TestCase):
    ROWS = [(f"FR: {name}", "FRANCE") for name in ("TF1", "M6", "W9", "Arte", "TMC", "Gulli")]

    def guide(self, name, category="SPORTS | BEIN"):
        catalog = profile.GuideCatalog.from_ids([*LISTING, *ELSEWHERE])
        learned = profile.ListProfile([*self.ROWS, (name, category)], catalog)
        return next(iter(learned.candidates(learned.read(name, category))), "")

    def test_every_spelling_reaches_the_channel(self):
        for name, epg_id in {
            "Bein Sport HD1 1080": "beIN_SPORTS1_DIGITAL_Mono_AR.bein",
            "Bein Sport  SD1": "beIN_SPORTS1_DIGITAL_Mono_AR.bein",
            "beIN SPORTS 1 (N) - HEVC": "beIN_SPORTS1_DIGITAL_Mono_AR.bein",
            "BEIN SPORTS1 \u1d41\u1d34\u1d308K": "beIN_SPORTS1_DIGITAL_Mono_AR.bein",
            "BEIN SPORTS 1 ULTRA FHD": "beIN_SPORTS1_DIGITAL_Mono_AR.bein",
            "beIN SPORTS 4K 6": "beIN_SPORTS6_DIGITAL_Mono-d-1_AR.bein",
            "8K - BEIN SPORTS 8 \u1d34\u1d30": "logos-_beINSPORTS8_AR.bein",
            "BEIN SPORTS 1 EN 4K": "beIN_SPORTS1_ENGLISH_Digital_Mono_AR.bein",
            "Bein Sport English 1 SD": "beIN_SPORTS1_ENGLISH_Digital_Mono_AR.bein",
            "Bein Sports French HD2 1080": "beIN_SPORTS2_FRENCH_Digital_Mono_AR.bein",
            "Bein Xtra HD1 720": "beIN_SPORTS_XTRA1_Digital_Mono_AR.bein",
            "BEIN SPORTS 1 XTRA HEVC": "beIN_SPORTS_XTRA1_Digital_Mono_AR.bein",
            "Bein Sport News HD": "NEWS_DIGITAL_Mono_AR.bein",
            "BeIN Alkass 1 4K": "Alkass_1_EN.bein",
            "AL KASS 1 HEVC": "Alkass_1_EN.bein",
        }.items():
            with self.subTest(name=name):
                self.assertEqual(self.guide(name), epg_id)

    def test_other_beins_and_unknown_editions_get_nothing(self):
        for name in ("beIN Sports 1 ID", "Bein Sport AFC 1 4K", "BEIN SPORTS AR 4K [EVENT]", "Bein Sports Global 4K",
                     "BeIN Movies 1 HD", "Bein Sport HD5 720", "4K | BEIN SPORTS UHD", "beIN SPORTS (F) - HD"):
            with self.subTest(name=name):
                self.assertEqual(self.guide(name), "")

    def test_a_named_country_decides(self):
        self.assertEqual(self.guide("AR - BEIN SPORTS 8 HD", "|AR| SPORT"), "logos-_beINSPORTS8_AR.bein")
        self.assertEqual(self.guide("FRA | beIN SPORTS 1 HD", "FRANCE"), "beIN.SPORTS.1.fr")
        for name in ("US beIN SPORTS 8", "USA : BeIN SPORTS 1 English", "TRK | beIN SPORTS 8 HD", "MY beIN Sports 6"):
            with self.subTest(name=name):
                self.assertEqual(self.guide(name, "SPORTS"), "")

    def test_uk_is_the_language_where_bein_has_no_channels(self):
        self.assertEqual(self.guide("UK | beIN Sports 1 English"), "beIN_SPORTS1_ENGLISH_Digital_Mono_AR.bein")
        self.assertEqual(self.guide("UK - BEIN SPORTS 1 HD"), "")


if __name__ == "__main__":
    unittest.main()
