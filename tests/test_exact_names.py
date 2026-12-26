"""A listing with the channel's very name goes before one whose name says less, or more."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import provider_list_profile as profile

INDIA = ("Asianet", "Surya TV", "Mazhavil Manorama", "Udaya TV", "Zee Marathi", "Gemini TV")
CANADA = ("Cottage Life", "Much Music", "Slice Canada", "Teletoon", "Noovo", "RDS Info")
BRITAIN = ("Dave", "Challenge TV", "Film4", "Sky Atlantic", "Pick TV", "Quest Red")
MALAYSIA = ("Astro Vaanavil", "TV3", "NTV7", "Astro Ria", "Astro Warna", "Astro Ceria")
ATN = (  # The feed that puts ATN before every name
    "Aastha", "ABP.Sanjha", "ARY.Digital", "ARY.News", "Bangla", "Brit.Asia", "Colors.Bangla", "Cricket.Plus", "DD.India",
    "DD.News", "Food.Food", "Gujarati", "Jaya.TV", "Life", "Movies", "News.18", "PM.One", "Punjabi", "SAB.TV", "Sony.Max",
    "B4U.Movies", "B4U.Music", "B4U.Plus")
AMERICA = ("Bravo", "Lifetime", "Paramount Network", "Freeform", "Newsy", "Grit")
CATALOG = (
    *(f"{name.replace(' ', '.')}.{country}" for country, names in (
        ("in", INDIA), ("ca2", CANADA), ("us2", AMERICA), ("uk", BRITAIN), ("my", MALAYSIA)) for name in names),
    *(f"ATN.{name}.ca" for name in ATN), "B4U.Canada.ca2", "ICI.Tele.ca2", "ICI.Tele.HD.ca2",
    "CBFT-DT.ca2", "CBS.Sports.Network.HD.us2", "CBS.Sports.HQ.us2", "Tennis.Channel.HD.us2", "Tennis.TV.us",
    "NBC.Sports.Now.us2", "NBC.Sports.4K.us2", "France.24.us", "France.24.Arabic.ae", "Al.Arabiya.HD.ae", "LBC.ae",
    "E!.HD.gr", "E.ΤV.gr", "Alpha.TV.gr", "Star.gr", "Mega.gr", "Discovery.HD.(niem.).pl", "Discovery.Channel.HD.pl",
    "TVN.24.pl", "Polsat.News.pl", "MTV.Sub.fi", "MTV.fi", "Yle.TV1.fi", "Ava.fi", "Colors.Tamil.in", "Colors.Tamil.HD.my",
    "COLORS.GUJARATI.in", "ColorsGujarati.uk",
    "BBC.One.ScotHD.uk", "BBC.One.EastHD.uk", "SkySp.PL.HD.uk", "Sky.Sports.Premier.League.HD.ie", "COLORS.in",
    "COLORS.MARATHI.in", "TV5.KANNADA.in", "TV.5.Kannada.in", "TV.5.News.in", "NEWS.24.in", "Twenty.Four.News.in",
    "Zee.TV.HD.uk", "Zee.TV.HD.UK.in", "Star.Life.HD.za", "Star.Life.HD.pt", "SIC.pt", "RTP1.pt", "TRAVEL.XP.(SD).in",
    "Travelxp.uk", "MTV.us2", "MTV.de", "MTV.uk", "МТВ.(Волгоград).ru", "7.канал.(Нефтеюганск).ru", "Домашний.ru",
    "Союз.(Екатеринбург).ru", "Пятница.ru", "Россия.К.ru",
)
# The list's own labels, each in front of channels that show which country it means.
LABELS = (
    ("CA ", "CANADA", CANADA), ("CA (Asian) ", "CANADA", CANADA), ("CA (FR) ", "CA | General", CANADA),
    ("US ", "US | News", AMERICA), ("US (Arabic) ", "US | Asian", ("Al Arabiya", "LBC")),
    ("GR - ", "|GR| Γενικά", ("Alpha TV", "Star", "Mega")), ("PL | ", "EUROPE | POLAND", ("TVN 24", "Polsat News")),
    ("FI: ", "EUROPE | FINLAND", ("Yle TV1", "Ava")), ("MY ", "MALAYSIA", MALAYSIA),
    ("UK-", "UK | Entertainment", BRITAIN), ("UK: ", "UK| GENERAL", BRITAIN),
    ("Kand: ", "KANNADA", INDIA), ("MAL | ", "MALAYALAM | NEWS", INDIA), ("MLY - ", "|AS| MALAYALAM", INDIA),
    ("Marathi:", "MARATHI", INDIA), ("IN - ", "|AS| INDIA", INDIA), ("RU: ", "EUROPE | RUSSIA", ("Домашний", "Пятница")),
)


def learn():
    rows = [(label + name, category) for label, category, names in LABELS for name in names]
    return profile.ListProfile(rows, profile.GuideCatalog.from_ids(CATALOG))


class ExactNameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.learned = learn()

    def assertMoves(self, rows):
        for name, category, present, better in rows:
            with self.subTest(name=name):
                offered = self.learned.foreign_guide(name, category, present)[0] or self.learned.own_listing(
                    name, category, present).better
                self.assertEqual(offered[:1], (better,) if better else ())

    def test_a_guide_whose_name_says_less_makes_way(self):
        self.assertMoves((
            ("CA (Asian) B4U MUSIC (E)", "CANADA", "B4U.Canada.ca2", "ATN.B4U.Music.ca"),
            ("CA (Asian) B4U PLUS", "CANADA", "B4U.Canada.ca2", "ATN.B4U.Plus.ca"),
            ("US CBS Sports HQ", "US | News", "CBS.Sports.Network.HD.us2", "CBS.Sports.HQ.us2"),
            ("US Tennis TV (HD)", "US | News", "Tennis.Channel.HD.us2", "Tennis.TV.us"),
            ("GR - E TV", "|GR| Γενικά", "E!.HD.gr", "E.ΤV.gr"),
            ("US France 24 (Arabic)", "US | News", "France.24.us", "France.24.Arabic.ae"),
        ))

    def test_a_guide_whose_name_says_more_makes_way(self):
        self.assertMoves((
            ("PL | Discovery HD", "EUROPE | POLAND", "Discovery.HD.(niem.).pl", "Discovery.Channel.HD.pl"),
            ("FI: MTV HD [SUB FI]", "EUROPE | FINLAND", "MTV.Sub.fi", "MTV.fi"),
        ))

    def test_a_listing_that_goes_by_another_channels_name_makes_way(self):
        for name in ("CA (FR) ICI Tele", "CA (FR) ICI Tele 2 HD"):
            for present in ("ICI.Tele.ca2", "ICI.Tele.HD.ca2"):
                with self.subTest(name=name, present=present):
                    self.assertEqual(
                        self.learned.own_listing(name, "CA | General", present), (("CBFT-DT.ca2",), False, ()))
        self.assertTrue(self.learned.own_listing("CA ICI TV Montreal", "CANADA", "ICI.Tele.ca2").stays)

    def test_the_labels_country_goes_before_a_language_in_the_name(self):
        self.assertMoves((
            ("MY Colors Tamil", "MALAYSIA", "Colors.Tamil.in", "Colors.Tamil.HD.my"),
            ("UK-Colors Gujarati", "IN | Entertainment", "COLORS.GUJARATI.in", "ColorsGujarati.uk"),
        ))

    def test_news_channels_that_leave_their_language_out(self):
        self.assertMoves((
            ("Kand: TV5 News HD", "KANNADA", "TV.5.News.in", "TV5.KANNADA.in"),
            ("MAL | NEWS 24", "MALAYALAM | NEWS", "NEWS.24.in", "Twenty.Four.News.in"),
        ))
        reading = self.learned.read("MLY - 24 NEWS", "|AS| MALAYALAM")
        self.assertEqual(self.learned.candidates(reading), ("Twenty.Four.News.in",))
        self.assertMoves((("IN - NEWS 24", "|AS| INDIA", "NEWS.24.in", ""),))

    def test_what_is_right_stays(self):
        self.assertMoves((
            ("UK: SKY SPORTS PREMIER LEAGUE FHD", "UK| GENERAL", "SkySp.PL.HD.uk", ""),
            ("UK: BBC ONE (SCOTLAND)", "UK| GENERAL", "BBC.One.ScotHD.uk", ""),
            ("US NBC Sports", "US | News", "NBC.Sports.Now.us2", ""),  # not the 4K feed that shows single games
            ("US CBS Sports HD", "US | News", "CBS.Sports.Network.HD.us2", ""),
            ("Marathi:Colors:Marathi", "MARATHI", "COLORS.MARATHI.in", ""),
            ("IN - ZEE TV UK", "|AS| INDIA", "Zee.TV.HD.uk", ""),
            ("CA (Asian) B4U MOVIES", "CANADA", "ATN.B4U.Movies.ca", ""),
        ))

    def test_a_towns_station_is_nobody_elses(self):
        def find(name):
            return self.learned.candidates(self.learned.read(name, "EUROPE | RUSSIA"))

        self.assertEqual(find("RU: MTV"), ())
        self.assertEqual(find("RU: 7 Канал"), ())
        self.assertEqual(find("RU: Союз HD"), ("Союз.(Екатеринбург).ru",))


if __name__ == "__main__":
    unittest.main()
