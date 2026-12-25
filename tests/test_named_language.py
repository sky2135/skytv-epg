from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import named_language
import provider_list_profile as profile

KNOWN = ("Zee Keralam", "Asianet", "Surya", "Mazhavil Manorama", "Kairali", "Jaihind", "Janam", "Safari")
CATALOG = (
    *(f"{name.replace(' ', '.')}.in" for name in KNOWN),
    "REPUBLIC.TV.in", "R.Bangla.in", "R.Kannada.in", "Zee.News.in", "Zee.Kannada.News.in", "ZEE.TELUGU.NEWS.in",
    "Zee.Tamil.in", "Zee.Punjabi.in", "Shemaroo.TV.in", "Shemaroo.Marathibana.in", "DISCOVERY.KIDS.in",
    "Discovery.Kids.Tamil.in", "Discovery.in", "DISCOVERY.HD.WORLD.in", "Aaj.Tak.HD.in", "NAT.GEO.WILD.HD.in",
    "Channel.Vision.in", "TV24.in", "NEWS.24.in", "NTV.in", "ETV.HD.in", "Global.Punjab.in", "IBC24.in",
    "JUSPunjabi.in", "Mh.One.News.in", "NEWS18.INDIA.in", "NEWS18.NORTH.EAST.in", "The.Q.in", "PTC.NEWS.in",
    "PTC.Punjabi.in", "24.GHANTA.in", "NEWS.TIME.BANGLA.in", "Star.ca2", "Star.gr", "Story.us2", "Dhamaal.TV.in",
    "1TV.cz", "TV3.cz", "Sport1.cz", "3HD.th", "5LIVE.HD.il",
)


# The list's own labels, each in front of channels that show which country it means.
LABELS = (
    ("BD: ", "BANGLA"), ("BGL - ", "|AS| BANGLA"), ("MARATHI: ", "MARATHI"), ("PB: ", "PUNJABI"), ("PJB - ", "|AS| PUNJABI"),
    ("TAM - ", "|AS| TAMIL"), ("TLG - ", "|AS| TELUGU"), ("IN-TM | ", "INR | Tamil"), ("IN-NEWS | ", "INR | Punjabi"),
    ("IN-ASAM | ", "INR | Assamese"), ("IN-MAR | ", "INR | Marathi"))


def learn():
    rows = [(label + name, category) for label, category in LABELS for name in KNOWN]
    return profile.ListProfile(rows, profile.GuideCatalog.from_ids(CATALOG))


class NameTests(unittest.TestCase):
    def test_a_name_is_split_into_its_language_and_the_rest(self):
        for words, joined, language, rest in (
            (("republic", "bangla"), False, {"bengali"}, ("republic",)),
            (("global", "punjab"), False, {"punjabi"}, ("global",)),
            (("justpunjabi",), False, set(), ("justpunjabi",)),
            (("justpunjabi",), True, {"punjabi"}, ()),
            (("shemaroo", "marathibana"), True, {"marathi"}, ("shemaroo",)),
            (("star", "sports", "english"), True, set(), ("star", "sports", "english")),
        ):
            with self.subTest(words=words):
                self.assertEqual(named_language.languages("in", words, joined=joined), language)
                self.assertEqual(named_language.without_language("in", words, joined=joined), rest)
        self.assertEqual(named_language.languages("uk", ("zee", "punjabi")), frozenset())

    def test_channel_counts_in_front_of_a_name_and_not_behind_it(self):
        same = named_language.same_network
        self.assertTrue(same(("discovery", "channel"), ("discovery",)))
        self.assertTrue(same(("republic",), ("r",)))
        self.assertTrue(same(("shemaroo",), ("shemaroo", "tv")))
        self.assertFalse(same(("vision",), ("channel", "vision")))
        self.assertFalse(same(("zee", "news"), ("zee",)))
        self.assertFalse(same(("ibc",), ("ibc", "24")))

    def test_bangladeshs_stations_are_known_however_a_list_writes_them(self):
        for words in (("bangla", "vision"), ("globaltv",), ("etv", "tv"), ("bd", "channel", "24"), ("news", "24", "tv"), ("ntv",)):
            self.assertTrue(named_language.bangladeshi(words), words)
        for words in (("24", "ghanta"), ("news", "time"), ("star", "jalsha"), ("zee", "bangla")):
            self.assertFalse(named_language.bangladeshi(words), words)


class OwnListingTests(unittest.TestCase):
    def test_a_name_with_a_language_never_gets_another_channels_guide(self):
        learned = learn()
        for name, category, present, better, stays, siblings in (
            ("BD: Republic Bangla", "BANGLA", "REPUBLIC.TV.in", ("R.Bangla.in",), True, ("R.Kannada.in",)),
            ("MARATHI: SHEMAROO MARATHI", "MARATHI", "Shemaroo.TV.in", ("Shemaroo.Marathibana.in",), True, ()),
            ("IN-TM | Zee News Tamil", "INR | Tamil", "Zee.News.in", (), True, ("ZEE.TELUGU.NEWS.in", "Zee.Kannada.News.in")),
            ("IN | Discovery Kids Hindi", "INDIA", "DISCOVERY.KIDS.in", (), True, ("Discovery.Kids.Tamil.in",)),
            ("IN | Discovery World Hindi", "INDIA", "Discovery.in", ("DISCOVERY.HD.WORLD.in",), False, ()),
            ("IN-ASAM | News18 Assam North East", "INR | Assamese", "NEWS18.INDIA.in", ("NEWS18.NORTH.EAST.in",), False, ()),
            ("PB: Vision Punjab", "PUNJABI", "Channel.Vision.in", (), False, ()),
            ("IN-TM | Ibc Tamil", "INR | Tamil", "IBC24.in", (), False, ()),
            ("IN-NEWS | MH1 Prime Punjabi News", "INR | Punjabi", "Mh.One.News.in", (), False, ()),
            ("PJB - JUS HINDI", "|AS| PUNJABI", "JUSPunjabi.in", (), False, ()),
            # Right as they are.
            ("IN: Aaj Tak Hindi News", "INDIA", "Aaj.Tak.HD.in", (), True, ()),
            ("TAM - NAT GEO WILD TAMIL UHD", "|AS| TAMIL", "NAT.GEO.WILD.HD.in", (), True, ()),
            ("PJB - GLOBAL PUNJABI UHD", "|AS| PUNJABI", "Global.Punjab.in", (), True, ()),
            ("IN-NEWS | PTC News Punjabi FHD", "INR | Punjabi", "PTC.NEWS.in", (), True, ()),
        ):
            with self.subTest(name=name):
                self.assertEqual(learned.own_listing(name, category, present), (better, stays, siblings))

    def test_a_station_of_bangladesh_never_gets_an_indian_guide(self):
        learned = learn()
        for name, category, namesake in (
            ("BD: BANGLA VISION", "BANGLA", "Channel.Vision.in"), ("BGL - CHANNEL 24", "|AS| BANGLA", "TV24.in"),
            ("BD: News 24 Tv", "BANGLA", "NEWS.24.in"), ("BGL - NTV HD", "|AS| BANGLA", "NTV.in"),
            ("BD : ETV TV", "BANGLA", "ETV.HD.in"),
        ):
            with self.subTest(name=name):
                self.assertEqual(learned.own_listing(name, category, namesake), ((), False, ()))
                self.assertEqual(learned.candidates(learned.read(name, category)), ())
        self.assertTrue(learned.own_listing("TLG - NTV", "|AS| TELUGU", "NTV.in").stays)
        self.assertTrue(learned.own_listing("BD: 24 Ghanta SD", "BANGLA", "24.GHANTA.in").stays)
        self.assertTrue(learned.own_listing("BD: NEWS TIME", "BANGLA", "NEWS.TIME.BANGLA.in").stays)

    def test_a_missing_guide_is_found_by_name_and_language(self):
        learned = learn()

        def find(name, category):
            return learned.candidates(learned.read(name, category))

        self.assertEqual(find("IN: Republic Kannada", "KANNADA"), ("R.Kannada.in",))
        # Without a listing in that language nothing says that it is the same channel.
        self.assertEqual(find("IN-MAR | THE Q MARATHI", "INR | Marathi"), ())
        self.assertEqual(find("PB : Zee Punjabi News", "PUNJABI | TV"), ())
        self.assertEqual(find("IN: Punjabi Movies", "PUNJABI"), ())

    def test_a_number_or_a_word_of_many_countries_proves_nothing(self):
        learned = learn()
        for name, category, present, better, stays in (
            ("CZ - SPORT 1 UHD", "|EU| CZECH", "1TV.cz", ("Sport1.cz",), False),
            ("CZ - SPORT 3 UHD", "|EU| CZECH", "TV3.cz", (), False),
            ("CRI: Star 4K", "CRICKET", "Star.ca2", (), False),
            ("BD_CHANNEL 24 HD", "MIX", "TV24.in", (), False),
            ("TH - CHANNEL 3", "|TH| THAILANDE", "3HD.th", (), True),
            ("IS - SPORT LIVE 5 UHD", "|EU| ISRAEL", "5LIVE.HD.il", (), True),
            ("KIDS-STORY", "KIDS", "Story.us2", (), True),
            ("BHO - DHAMAAL UHD", "|AS| BHOJPURI", "Dhamaal.TV.in", (), True),
        ):
            with self.subTest(name=name):
                self.assertEqual(learned.own_listing(name, category, present), (better, stays, ()))


if __name__ == "__main__":
    unittest.main()
