"""Lists that never name a country."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import provider_list_profile as profile
import unnamed_countries as unnamed
from unnamed_countries import Listed

BRITAIN = ("Sky Sports Golf", "Dave", "Yesterday", "Film4", "Gold", "Alibi", "Eden", "BBC Alba", "ITV2", "Quest Red", "Sky News",
           "Channel 5", "More4", "E4", "Really", "Drama", "Challenge", "Pick", "Sky Arts", "Sky Atlantic", "Sky Crime", "Sky Nature",
           "Sky Witness", "Sky Max", "TNT Sports 1", "TNT Sports 2")
TURKEY = ("Kanal D", "Show TV", "Star TV", "TRT Belgesel", "TRT Spor", "Halk TV", "Tele 1", "Haber Global", "Teve2", "Beyaz TV",
          "Kanal 7", "Tivibu Spor", "A Haber", "ATV", "TGRT Haber", "Ulke TV", "TV 8", "TV 100", "Minika Cocuk", "Dream Turk",
          "Power Turk", "Kral Pop", "TRT 1", "TRT Haber", "TRT Avaz", "TJK TV")
# What nearly every country has.
EVERYWHERE = ("Discovery Channel", "Eurosport 1", "Nickelodeon", "Cartoon Network", "MTV", "Disney Channel")


def ids(names, country):
    return [f"{name.replace(' ', '.')}.{country}" for name in names]


CATALOG = profile.GuideCatalog.from_ids((
    *ids((*BRITAIN, *EVERYWHERE), "uk"), *ids((*TURKEY, *EVERYWHERE), "tr"), *ids(("Kanal 5", *EVERYWHERE), "se"),
    *ids(("La 1", "Antena 3", *EVERYWHERE), "es"), *ids(("Azteca 7", "Canal Once", "Las Estrellas", *EVERYWHERE), "mx")))


def listed(names, folder="General", guide_id=""):
    return [Listed(f"{name} HD", folder, guide_id) for name in names]


def folders(channels, *others):
    return unnamed.folders(channels, CATALOG, *others)


class CompanyTests(unittest.TestCase):
    """The list as a whole tells which country it is made for."""

    def test_a_list_of_one_country(self):
        channels = listed((*BRITAIN, *EVERYWHERE), "Channels")
        self.assertEqual({"Channels | United Kingdom"}, set(folders(channels)))
        self.assertEqual({"Channels | Turkey"}, set(folders(listed((*TURKEY, *EVERYWHERE), "Channels"))))

    def test_a_list_with_folders_by_kind_or_without_any(self):
        channels = [Listed(name, ("Sports", "News", "")[number % 3]) for number, name in enumerate((*TURKEY, *EVERYWHERE))]
        self.assertEqual({"Sports | Turkey", "News | Turkey", "Turkey"}, set(folders(channels)))

    def test_channels_that_no_source_knows_are_from_there_too(self):
        channels = listed((*TURKEY, "Derya Yayin", "Bizim Ekran"))
        self.assertEqual(["General | Turkey"] * 2, folders(channels)[-2:])

    def test_the_guide_that_is_found_then(self):
        channels = listed(("Cartoon Network", *TURKEY))
        rows = [(channel.name, folder) for channel, folder in zip(channels, folders(channels))]
        for reading, found in (([channel[:2] for channel in channels], ()), (rows, ("Cartoon.Network.tr",))):
            learned = profile.ListProfile(reading, CATALOG)
            self.assertEqual(found, learned.candidates(learned.read(*reading[0]))[:1])

    def test_a_list_of_two_countries(self):
        """A name that both have stays open, unless its folder is clearly one's."""
        channels = [*listed((*BRITAIN, "MTV"), "Package 1"), *listed(TURKEY, "Package 2"), *listed(EVERYWHERE, "Kids")]
        found = folders(channels)
        self.assertEqual({"Package 1 | United Kingdom"}, set(found[:27]))
        self.assertEqual({"Package 2 | Turkey"}, set(found[27:53]))
        self.assertEqual({"Kids"}, set(found[53:]))

    def test_a_folder_of_another_country(self):
        foreign = [Listed(name, "World") for name in ("La 1", "Antena 3", "Azteca 7", "Canal Once", "Las Estrellas", "Nobody knows")]
        self.assertEqual(["World"] * 6, folders([*listed((*BRITAIN, *EVERYWHERE)), *foreign])[-6:])

    def test_a_list_of_the_whole_world_stays_open(self):
        channels = [*listed(BRITAIN[:5]), *listed(TURKEY[:5]), *listed(EVERYWHERE),
                    *listed(("Kanal 5", "La 1", "Antena 3", "Azteca 7", "Canal Once", "Las Estrellas"))]
        self.assertEqual([channel.folder for channel in channels], folders(channels))

    def test_few_names_prove_nothing(self):
        for names in ((), TURKEY[:3], EVERYWHERE, ("Derya Yayin", "Bizim Ekran")):
            with self.subTest(names=names):
                self.assertEqual(["General"] * len(names), folders(listed(names)))

    def test_a_numbered_series_is_one_name(self):
        games = [Listed(f"Azteca 7 {number}", "Games") for number in range(60)]
        found = folders([*listed((*BRITAIN, *EVERYWHERE)), *games])
        self.assertEqual({"General | United Kingdom"}, set(found[:-60]))

    def test_a_source_that_lists_neighbours_does_not_hide_the_country(self):
        """The second source has Turkey's channels in two countries' files. EPGShare knows better."""
        both = profile.GuideCatalog.from_ids((*ids((*TURKEY, *EVERYWHERE), "tr"), *ids((*TURKEY, *EVERYWHERE), "de")))
        channels = listed((*TURKEY, *EVERYWHERE))
        self.assertEqual({"General"}, set(unnamed.folders(channels, both)))
        self.assertEqual({"General | Turkey"}, set(unnamed.folders(channels, both, CATALOG)))

    def test_sources_that_disagree(self):
        britain = profile.GuideCatalog.from_ids(ids((*TURKEY, *EVERYWHERE), "uk"))
        self.assertEqual({"General"}, set(folders(listed((*TURKEY, *EVERYWHERE)), britain)))


class NamedTests(unittest.TestCase):
    """A list that names its countries is left alone."""

    def test_labels_and_folders(self):
        for name, folder in (("TR: {}", "General"), ("{}", "TURKEY | ULUSAL"), ("{} (TR)", "General"), ("🇹🇷 {}", "General"),
                             ("QX7: {}", "Pack QX7")):
            channels = [Listed(name.format(channel), folder, f"{channel.replace(' ', '')}.uk") for channel in TURKEY]
            channels += listed(BRITAIN[:12], "Unknown")
            with self.subTest(name=name, folder=folder):
                self.assertEqual([channel.folder for channel in channels], folders(channels))

    def test_a_few_named_channels_keep_what_they_say(self):
        channels = [*listed((*BRITAIN, *EVERYWHERE)), Listed("TR: Discovery Channel", "General"), Listed("MTV", "SWEDEN")]
        found = folders(channels)
        self.assertEqual(("General | United Kingdom", ["General", "SWEDEN"]), (found[0], found[-2:]))

    def test_what_the_builder_asks_first(self):
        self.assertTrue(unnamed.names_its_countries([Listed("TR: ATV", "General"), Listed("Dave", "General")]))
        self.assertFalse(unnamed.names_its_countries(
            [Listed("TR: ATV", "General"), *listed(("Dave", "MTV")), Listed("La 1", "Spanish"), Listed("RTS 1", "EX-YU")]))


class GuideIdTests(unittest.TestCase):
    def test_the_country_at_the_end_of_a_guide_id(self):
        for guide_id, name, country in (
                ("DasErste.de@HD", "Das Erste", "DE"), ("BBCOne.uk@NorthWest", "BBC One North West", "GB"), ("TSN1.ca2", "TSN 1", "CA"),
                ("Canal5.mx", "Canal 5", "MX"), ("CNN.us", "CNN", "US"), ("TVJamaica.jm", "TV Jamaica", "JM"),
                ("TV5Monde.fr", "TV5 Monde", "FR"),
                # An edition for another country.
                ("MTV.us@DK", "MTV", "DK"), ("Eurosport1.fr@Portugal", "Eurosport 1 Portugal", "PT"), ("Eurosport1.fr@RomaniaHD", "Eurosport 1", "RO"),
                ("Film.us@4KCzechRepublic", "Film", "CZ"),
                ("DW.de@Arabic", "DW", ""), ("CNN.us@Europe", "CNN", ""), ("MTV.us@LatAm", "MTV", ""), ("BBCNews.uk@NorthAmerica", "BBC News", "US"),
                ("DW.de@Espanol", "DW Espanol", ""), ("DW.de@German", "DW", "DE"), ("AlJazeera.qa@Arabic", "Al Jazeera", "QA"),
                ("France24.fr@EnglishHD", "France 24", ""), ("ABCTV.au@SA", "ABC TV SA", "AU"),
                ("GODTV.uk@UKEurope", "GOD TV", "GB"), ("GODTV.uk@Asia", "GOD TV Asia", ""),
                ("CNNInternational.us@NorthAmerica", "CNN International North America", "US"),
                # A region of its own country, or the picture's size.
                ("AMC.us@Pacific", "AMC", "US"), ("TSN1.ca@SD", "TSN 1", "CA"), ("TSN1.ca@4K", "TSN 1", "CA"), ("ABC.us@KRGVTV", "ABC", "US"),
                # It names another channel, or no country.
                ("Eurosport1.fr", "Eurosport 1 Portugal", ""), ("2MMaroc.fr", "2M Maroc", "FR"),
                ("DasErste.de", "ZDF", ""), ("kanald", "Kanal D", ""), ("tr", "tr", ""), ("Kanal.D", "Kanal D", ""), ("", "ATV", ""),
                ("4512", "ATV", "")):
            with self.subTest(guide_id=guide_id, name=name):
                self.assertEqual(country, unnamed.country_in_id(guide_id, name))

    def test_an_id_of_our_own_guides(self):
        """It means the country that it has there. Another list's "Ten.ae" would be the Emirates'."""
        ours = ("ТНТ4.[RU].ua", "CBC.Sofra.ae", "Беларусь.24.[CIS].ua", "TSN.1.ca2", "BBC.One.uk")
        catalog = profile.GuideCatalog.from_ids(ours)
        for guide_id, name, country in (
                ("ТНТ4.[RU].ua", "TNT4", "RU"), ("CBC.Sofra.ae", "CBC Sofra", "ae"), ("CBC.Sofra.ae", "CBC Sofra Egypt", "ae"),
                ("Беларусь.24.[CIS].ua", "Belarus 24", ""),  # one of three countries
                ("TSN.1.ca2", "TSN 1", "CA"), ("BBC.One.uk", "BBC One", "GB"), ("BBC.One.uk", "ITV", ""), ("Ten.ae", "Ten", "AE")):
            with self.subTest(guide_id=guide_id, name=name):
                self.assertEqual(country, unnamed.country_in_id(guide_id, name, catalog))

    def test_each_channel_of_a_list_of_the_whole_world(self):
        channels = [Listed("Kanal 5", "General", "Kanal5.se@SD"), Listed("La 1", "News;Public", "La1.es@HD"),
                    Listed("Azteca 7", "", "Azteca7.mx"), Listed("Star TV", "General", "someone.tr"), Listed("Dave", "General")]
        self.assertEqual(["General | Sweden", "News;Public | Spain", "Mexico", "General", "General"], folders(channels))

    def test_a_language_is_no_country(self):
        channels = [Listed("Azteca 7", "Spanish", "Azteca7.mx@SD"), Listed("La 1", "News | Spanish", "La1.es@SD"),
                    Listed("Antena 3", "Spanish"), Listed("TSN 1", "English", "TSN1.ca"), Listed("Canal 11", "Spanish", "Canal11.hn")]
        self.assertEqual(["Mexico", "News | Spain", "Spanish", "Canada", "Honduras"], folders(channels))

    def test_the_company_gives_no_country_to_a_language(self):
        found = folders([*listed((*BRITAIN, *EVERYWHERE)), *listed(("Nickelodeon", "MTV"), "Spanish")])
        self.assertEqual(("General | United Kingdom", ["Spanish"] * 2), (found[0], found[-2:]))


if __name__ == "__main__":
    unittest.main()
