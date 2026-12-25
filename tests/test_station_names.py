"""Channels that the guide source lists under another name than viewers use."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import provider_list_profile as profile
import station_names
import worldwide_channels

CATALOG = (
    # Canada
    "CJOH-DT.ca2", "CFTM-DT.ca2", "CBFT-DT.ca2", "CBXFT-DT.ca2", "ICI.Tele.ca2", "Accessible.Media.Inc..ca2",
    "Country.Music.Television.(CMT).ca2", "Super.Écran.HD.ca2", "Super.Écran.2.HD.ca2", "BBC.News.(North.America).ca2",
    "NFL.Network.ALT.-.Canadian.Feed.HD.ca2", "Playboy.TV.ca2", "addikTV.HD.ca2", "Noovo.Montreal.ca2",
    # Australia
    *(f"{name}{city}.au" for city in ("Sydney", "Melbourne", "Adelaide")
      for name in ("7mate", "9Life", "ABCNews", "Nickelodeon", "SBSFood")),
    # Other countries
    "Canal.HISTORIA.es", "CANAL+.Sport.HD.pl", "CNN.Türk.HD.tr", "CNN.International.HD.se", "TVR.International.ro",
    "TVR.1.ro", "CNN.International.ae", "Euronews.uk", "Euronews.Albania.al", "BBC.NEWS.HD.uk", "NFL.Network.HD.us2",
    "Sky.News.HD.uk", "Cartoon.Network.HD.us2", "France.24.HD.be", "France24.id",
    "CNN.HD.uk", "[TV4].TV4.HD.se", "beIN.SPORTS.(HD).sg", "beIN.SPORTS.2.(HD).sg",
)
LEARNED = profile.ListProfile(
    [("CA: CTV Ottawa", "CANADA | TV"), ("|AU| 7 MATE HD", "ASIA | AUSTRALIA")], profile.GuideCatalog.from_ids(CATALOG))


def guides(name: str, category: str) -> tuple[str, ...]:
    return LEARNED.candidates(LEARNED.read(name, category))


def guide(name: str, category: str) -> str:
    return next(iter(guides(name, category)), "")


class NamesTestCase(unittest.TestCase):
    def assertGuides(self, category: str, expected: dict[str, str]) -> None:
        for name, epg_id in expected.items():
            with self.subTest(channel=name):
                self.assertEqual(guide(name, category), epg_id)


class StationNameTests(NamesTestCase):
    def test_canadas_stations_by_network_and_place(self):
        self.assertGuides("CANADA | TV", {
            "CA: CTV Ottawa": "CJOH-DT.ca2", "CA: (FR) TVA Montreal HD": "CFTM-DT.ca2",
            "CA: (FR) ICI Tele Alberta HD": "CBXFT-DT.ca2", "CA: AMI TV": "Accessible.Media.Inc..ca2",
            "CA: CTV Nowhere": "",
        })

    def test_ici_tele_is_radio_canada_and_ici_tv_a_station_in_montreal(self):
        """The source writes "ICI Tele" on the listing of the small one."""
        self.assertGuides("CANADA | TV", {
            "CA: ICI Tele": "CBFT-DT.ca2", "CA: ICI TV Montreal": "ICI.Tele.ca2",
        })
        self.assertTrue(station_names.misleading("ca", ("ici", "tele")))

    def test_australias_channels_without_their_city(self):
        self.assertGuides("ASIA | AUSTRALIA", {
            "|AU| 7 MATE HD": "7mateSydney.au", "|AU| ABC News 24 HD": "ABCNewsSydney.au",
            "|AU| SBS Food Melbourne": "SBSFoodMelbourne.au", "|AU| 10 Shake Adelaide HD": "NickelodeonAdelaide.au",
            "|AU| 9 Life HD": "",  # Sydney and Melbourne differ
            "|AU| 9 Life Adelaide": "9LifeAdelaide.au",
        })


class SourceSpellingTests(NamesTestCase):
    def test_short_forms_and_the_unnumbered_first_channel(self):
        self.assertGuides("CANADA | TV", {
            "CA: CMT": "Country.Music.Television.(CMT).ca2",
            "CA: (FR) Super Ecran 1 HD": "Super.Écran.HD.ca2", "CA: (FR) Super Ecran 2": "Super.Écran.2.HD.ca2",
        })
        self.assertGuides("SPORTS | Hub Sports", {
            "SG | beIN Sports 1": "beIN.SPORTS.(HD).sg", "SG | beIN Sports 2": "beIN.SPORTS.2.(HD).sg",
        })

    def test_canal_is_a_word_in_front_but_canal_plus_a_brand(self):
        self.assertEqual(guide("ES: HISTORIA FHD", "SPAIN"), "Canal.HISTORIA.es")
        self.assertEqual(guide("PL: SPORT HD", "POLAND"), "")

    def test_a_language_behind_the_name_is_no_country(self):
        self.assertEqual(guide("CA: Addik TV (FR)", "CANADA | TV"), "addikTV.HD.ca2")
        self.assertEqual(guide("(FR) (M) Playboy TV", "SK: France"), "")

    def test_glued_words_and_the_spellings_of_bein(self):
        self.assertEqual(LEARNED.read("SE: TV 4HD", "SWEDEN").words, ("tv", "4"))
        for spelling in ("beIN Sport 1", "beINSports 1", "BEIN SPORTS 1"):
            self.assertEqual(LEARNED.read(spelling, "SPORTS").words, ("bein", "sports", "1"))


class WorldwideChannelTests(NamesTestCase):
    def test_the_same_channel_everywhere_takes_another_countrys_listing(self):
        self.assertEqual(guides("DK: EURONEWS HD", "DENMARK"), ("Euronews.uk",))
        self.assertEqual(guide("SE: Cartoon Network", "SWEDEN"), "")

    def test_the_own_countrys_listing_comes_first(self):
        self.assertEqual(guides("CA: BBC World News", "CANADA | TV")[:2], ("BBC.News.(North.America).ca2", "BBC.NEWS.HD.uk"))
        self.assertEqual(guides("CA: NFL Network HD", "CANADA | TV")[:2],
                         ("NFL.Network.ALT.-.Canadian.Feed.HD.ca2", "NFL.Network.HD.us2"))
        self.assertEqual(guide("SE: CNN", "SWEDEN"), "CNN.International.HD.se")

    def test_a_countrys_own_edition_is_another_channel(self):
        self.assertEqual(guides("TR: CNN HD", "TURKEY"), ("CNN.Türk.HD.tr",))
        self.assertEqual(guide("AL: Euronews", "ALBANIA"), "Euronews.Albania.al")
        self.assertEqual(guides("|AU| Sky News", "ASIA | AUSTRALIA"), ())  # not Britain's
        self.assertEqual(guide("RO: TVR HD", "ROMANIA"), "")

    def test_a_name_without_a_country_must_be_clear_by_itself(self):
        self.assertEqual(guide("EURONEWS ENGLISH", "NEWS"), "Euronews.uk")
        self.assertEqual(guides("EURONEWS", "NEWS"), ())

    def test_listings_that_carry_another_channel_are_left_out(self):
        self.assertNotIn("CNN.International.ae", guides("AE: CNN International", "ARABIC"))

    def test_every_name_belongs_to_one_channel(self):
        listed = [name for channel in worldwide_channels._CHANNELS for name in channel.names]
        self.assertEqual(len(listed), len(set(listed)))


if __name__ == "__main__":
    unittest.main()
