from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import provider_list_profile as profile
import shortened_names


def words(name):
    return shortened_names.tokens(profile._name_words(shortened_names.split_capitals(name)))


def same(name, guide, **options):
    return shortened_names.same_channel(words(name), words(guide), generic=profile.GENERIC_WORDS, **options)


class SameChannelTests(unittest.TestCase):
    def test_one_side_shortens_the_other(self):
        for name, guide in (
            ("Sky Sports Main Event", "SkySpMainEvHD"), ("SKY SPORTS PL", "SkySp.PL.HD"),
            ("NICK JUNIOR", "Nick.Jr"), ("NAT GEO WILD", "National.Geographic.Wild"),
            ("NG WILD", "National.Geographic.Wild.HD"), ("Crime Inv", "Crime+Inv.HD"),
            ("BBC ONE CHANNEL ISLAND", "BBC.One.CI.HD"), ("bein sports 1 en", "beIN SPORTS1 ENGLISH"),
            ("AL KASS 1", "Alkass.One.HD"), ("Russia Today Arabic", "RT.Arabic"),
            ("RTP INT", "RTP.Internacional"), ("MBC MASER 2", "MBC.Masr.2.HD"), ("City Saskatchewan", "Citytv.Saskatchewan"),
            # The two Spanish listings show the same programmes at the same times.
            ("DAZN FORMULA1", "DAZN.F1"), ("SKY SPORTS FORMULA 1", "SkySp.F1.HD"),
            ("NGC", "National.Geographic"), ("NGC WILD", "Nat.Geo.Wild"), ("NATIONAL GEO", "National.Geographic"),
            ("DISCOVERY ID", "Investigation.Discovery"), ("ID INVESTIGATION DISCOVERY", "Discovery.Investigation"),
            ("RTL TELEVIZIJA", "RTL.TV"), ("TELEWIZJA TVT", "TV.TVT"),
            ("ID", "Investigation.Discovery"), ("Discovery ID", "ID.Investigation.Discovery"), ("ID DISCOVERY", "ID.HD"),
            ("DISNEY JR", "DISNEY.JUNIOR"), ("Disney Junior", "Disney.Jr."), ("KABEL EINS", "Kabel.1"),
        ):
            with self.subTest(name=name):
                self.assertTrue(same(name, guide))

    def test_alike_names_of_other_channels(self):
        for name, guide in (
            ("SKY SPORTS PL", "SkySp+HD"), ("ABC ME MELBOURNE", "ABCMelbourne"), ("BBC Wales", "BBC.WS"),
            ("TGRT Belgesel", "TRT.BELGESEL"), ("CNBC ARABIC", "CN.Arabic"), ("metv", "MeTV.Plus"),
            ("SONY LIFE", "SonLife"), ("CTV MONTREAL", "Citytv.Montreal"), ("MBC DRAMA", "MBC.Drama+"),
            ("News 12+ Bronx", "News.12.Bronx"), ("TVP NA", "TVP.Nauka"), ("RTL TELEKIDS", "RTL.Tele"),
            ("Animal Planet +1", "Animal.Plnt+1"), ("ESPN 2", "ESPN.Deportes"), ("STAR", "STARZ"),
            ("DISCOVERY", "Investigation.Discovery"), ("ID", "Discovery.HD"), ("DISNEY JR", "Disney.XD"), ("E!", "E4"),
            ("KABEL EINS", "Kabel.1.Doku"),
        ):
            with self.subTest(name=name):
                self.assertFalse(same(name, guide))

    def test_words_that_the_caller_lets_a_side_leave_out(self):
        film = {"spare": {"cinema"}}
        self.assertTrue(same("SKY CINEMA DRAMA", "Sky.Drama.HD", **film))
        self.assertFalse(same("SKY CINEMA DRAMA", "Sky.Family.HD", **film))
        self.assertFalse(same("SKY CINEMA DRAMA", "Sky.Drama.HD"))


class TypingMistakeTests(unittest.TestCase):
    def test_one_letter_inside_the_word(self):
        for right, wrong in (("pravah", "parvah"), ("jazeera", "jazera"), ("central", "cetral"), ("amrita", "amritha"),
                             ("sharqiya", "shqrqiya")):
            self.assertTrue(shortened_names.typing_mistake(wrong, right), (wrong, right))
        for one, other in (("mexicana", "mexicanal"), ("cinema", "minema"), ("jazeera", "jazeera"), ("prvaah", "pravha"),
                           ("music", "magic")):
            self.assertFalse(shortened_names.typing_mistake(one, other), (one, other))
        # Where nothing else proves the channel, only a vowel may be another.
        self.assertTrue(shortened_names.another_vowel("masr", "maser"))
        self.assertTrue(shortened_names.another_vowel("noticas", "noticias"))
        self.assertFalse(shortened_names.another_vowel("hayah", "hawyah"))
        self.assertFalse(shortened_names.another_vowel("sun", "sin"))


class CatalogueTests(unittest.TestCase):
    catalog = profile.GuideCatalog.from_ids([
        "SkySp.PL.HD.uk", "SkySp.F1.HD.uk", "Film4.HD.uk", "M6.fr", "M6.Music.fr", "Paramount.Network.(pl).cz",
        "Star.Gold.HD.in", "Star.Gold.2.in", "News.12.Bronx.us2", "News.12.Brooklyn.us2", "E!.Entertainment.HD.ro",
        "Kanal.D.ro",
    ])

    def find(self, market, name):
        return sorted(self.catalog.shortened(market, profile._name_words(name)))

    def test_finds_short_and_general_names_in_the_known_country(self):
        self.assertEqual(self.find("uk", "SKY SPORTS PL"), ["SkySp.PL.HD.uk"])
        self.assertEqual(self.find("uk", "FILM 4"), ["Film4.HD.uk"])
        self.assertEqual(self.find("fr", "M6"), ["M6.fr"])
        self.assertEqual(self.find("ro", "E!"), ["E!.Entertainment.HD.ro"])

    def test_answers_nothing_where_the_name_is_unclear_or_another_edition(self):
        self.assertEqual(self.find("uk", "M6"), [])
        self.assertEqual(self.find("us", "NEWS 12"), [])
        self.assertEqual(self.find("cz", "PARAMOUNT NETWORK"), [])
        self.assertEqual(self.find("uk", "24/7"), [])
        self.assertEqual(self.find("ro", "Entertainment"), [])

    def test_same_name_lists_every_spelling_of_a_guide(self):
        catalog = profile.GuideCatalog.from_ids(["Zee.News.in", "ZEE.NEWS.HD.in", "Zee.News.uk", "Zee.Cinema.in"])
        self.assertEqual(sorted(catalog.same_name("ZEE.NEWS.in")), ["ZEE.NEWS.HD.in", "Zee.News.in"])


if __name__ == "__main__":
    unittest.main()
