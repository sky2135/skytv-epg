from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import home_country
import provider_list_profile as profile

NEIGHBOURS = {"be": ("fr", "nl"), "ie": ("uk",)}


class HomeTests(unittest.TestCase):
    def test_the_one_country_that_has_the_channel(self):
        self.assertEqual(home_country.find({"in"}, {"in"}, NEIGHBOURS), "in")
        self.assertEqual(home_country.find({"be", "uk"}, {"uk"}, NEIGHBOURS), "uk")  # the register goes first
        self.assertEqual(home_country.find({"uk", "ie"}, (), NEIGHBOURS), "uk")      # Ireland's guide repeats Britain's
        self.assertEqual(home_country.find({"gr"}, {"gr", "np"}, NEIGHBOURS), "")
        self.assertEqual(home_country.find((), (), NEIGHBOURS), "")

    def test_a_label_about_what_the_channels_show(self):
        for label, folder in (("epl", ()), ("4k uhd", ()), ("cr", ("world", "cricket"))):
            self.assertTrue(home_country.says_topic(label, folder), label)
        for label, folder in (("npl", ("football",)), ("vexo", ("kids",)), ("k", ("kids",))):
            self.assertFalse(home_country.says_topic(label, folder), label)


class FolderWithoutCountryTests(unittest.TestCase):
    """"FOOTBALL", "KIDS" and "4K UHD" hold channels of many countries."""

    CATALOG = profile.GuideCatalog.from_ids((
        "Super.Hungama.in", "Hungama.in", "TNT.Sports.Ultimate.uk", "TNT.Sports.2.uk", "TNT.Sports.2.cl", "Sky.Sports.Golf.uk",
        "Sky.Sports.News.uk", "Mega.TV.gr", "Baby.TV.uk", "Baby.TV.pl", "Baby.TV.gr", "Golf.TV.us2", "MGM+.HD.us2",
        "Private.TV.nl", "Court.TV.us2", "Court.TV.uk", "Vevo.Pop.us2", "UK:.Vevo.Pop.be", "Ziggo.Sport.1.nl",
        "Qello.Concerts.es", "plex.tv.Qello.Concerts.plex"))
    NAMES = profile.TodaysNames(
        {("us", ("epix",)): profile.TodaysName(("mgm", "plus"), True),
         ("nl", ("ziggo", "sport")): profile.TodaysName((), True, (("ziggo", "sport", "1"),))},
        countries={("super", "hungama"): {"in"}, ("mega", "tv"): {"gr", "np"}, ("epix",): {"us"}, ("court", "tv"): {"us"},
                   ("vevo", "pop"): {"us"}, ("ziggo", "sport"): {"nl"}})

    def guides(self, name, folder, *others):
        listed = profile.ListProfile([(name, folder), *((other, folder) for other in others)], self.CATALOG)
        reading = listed.read(name, folder)
        return (*listed.candidates(reading), *listed.renamed(reading, self.NAMES))

    def test_the_channels_name_tells_its_country(self):
        for name, folder, guide in (
            ("SUPER HUNGAMA HD", "KIDS", ("Super.Hungama.in",)),
            ("4K | TNT SPORTS ULTIMATE", "4K UHD", ("TNT.Sports.Ultimate.uk",)),
            ("EPIX FHD", "MOVIES", ("MGM+.HD.us2",)),      # which has another name today
            ("4K | EPIX UHD", "4K UHD", ()),               # a 4K channel of a network had its own programmes
            ("4K | ZIGGO SPORT UHD", "4K UHD", ("Ziggo.Sport.1.nl",)),
            ("VEVO POP", "MUSIC", ("Vevo.Pop.us2",)), ("VEVO POP", "UK | Music", ()),  # Britain has its own
            ("QELLO CONCERTS", "MUSIC", ()),               # a streaming channel with other hours in each country
            ("MEGA TV", "FOOTBALL", ()),                   # Nepal has one as well
            ("NPL | SUPER HUNGAMA", "FOOTBALL", ()),       # a label that could be a country's
            ("BABY TV", "KIDS", ()), ("GOLF TV", "GOLF", ()), ("PRIVATE TV", "XXX", ()),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.guides(name, folder), guide)

    def test_the_folders_other_channels_choose_between_two_countries(self):
        british = ("TNT SPORTS ULTIMATE", "SKY SPORTS GOLF", "SKY SPORTS NEWS")
        names = profile.TodaysNames(countries={("tnt", "sports", "2"): {"uk", "cl"}})
        for others, guide in (((), ()), (british, ("TNT.Sports.2.uk",))):
            listed = profile.ListProfile([(name, "FOOTBALL") for name in ("TNT SPORTS 2", *others)], self.CATALOG)
            self.assertEqual(listed.renamed(listed.read("TNT SPORTS 2", "FOOTBALL"), names), guide)

    def test_listings_of_several_countries_that_the_programmes_may_tell_apart(self):
        listed = profile.ListProfile([("COURT TV", "NEWS")], self.CATALOG)
        reading = listed.read("COURT TV", "NEWS")
        self.assertEqual(listed.alike(reading, self.NAMES), (("Court.TV.us2",), ("Court.TV.uk",)))  # its own country first
        elsewhere = profile.TodaysNames(countries={("court", "tv"): {"us", "za"}})
        self.assertEqual(listed.alike(reading, elsewhere), ())


if __name__ == "__main__":
    unittest.main()
