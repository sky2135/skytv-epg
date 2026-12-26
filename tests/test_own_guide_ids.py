from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import auto_match_inventory as automatch
import guide_repair
import own_guide_ids
import provider_list_profile as profile
import shortened_names


def parts(name, guide_id):
    """The two witnesses as ``GuideFinder`` compares them: the name's words, the ID's words and its country."""
    market, words = profile.parse_guide_id(guide_id, by_capitals=True)
    return shortened_names.tokens(profile._name_words(name)), shortened_names.tokens(words), market


def same(name, guide_id, **options):
    said, guide, market = parts(name, guide_id)
    return own_guide_ids.same_channel(said, guide, market, **options)


class NameAndOwnIdTests(unittest.TestCase):
    def test_general_words_prove_it_when_both_write_them(self):
        for name, guide_id in (
            ("KANAL 5", "Kanal5.se"), ("SPORT 1 HD", "Sport1.hu"), ("ONE 2 UHD", "ONE2.il"), ("ONE TV", "ONE.mt"),
            ("CANAL SONY UHD", "Sony.br"), ("11 UHD", "Canal11.pt"), ("PLUS CYPRUS", "PlusTV.cy"),
        ):
            with self.subTest(name=name):
                self.assertTrue(same(name, guide_id))
        for name, guide_id in (("KANAL 5", "TV5.se"), ("SPORT 1", "Sport2.hu"), ("SPORT 1", "Film1.hu")):
            with self.subTest(name=name, guide_id=guide_id):
                self.assertFalse(same(name, guide_id))

    def test_the_first_channel_of_a_name_may_lack_its_number(self):
        self.assertTrue(same("TVM 1", "TVM.mt"))
        self.assertTrue(same("RTS UHD", "RTS1.rs"))
        self.assertFalse(same("POLSAT SPORT 2", "PolsatSport.pl"))
        self.assertFalse(same("POLSAT SPORT 3", "PolsatSportNews.pl"))

    def test_the_country_and_its_area_are_no_other_edition(self):
        self.assertTrue(same("NICKTOONS SCANDINAVIA", "Nicktoons.se"))
        for name, guide_id in (("NICKELODEON EUROPE", "Nickelodeon.hu"), ("KTV EU", "KTV.in"),
                               ("ABC WEST", "ABCNewsLive.us")):
            with self.subTest(name=name):
                self.assertFalse(same(name, guide_id))

    def test_one_misspelled_word(self):
        for name, guide_id in (("SKY CRIM", "SkyCrime.de"), ("TRACE CARRIBEAN", "TraceCaribbean.fr"),
                               ("NAUTICA CHANNEL", "NauticalChannel.gr")):
            with self.subTest(name=name):
                self.assertTrue(same(name, guide_id))
        for name, guide_id in (("FOX LIFE", "FoxLive.gr"), ("SKY CINEMA", "SkyCinemax.it"), ("NOVA SPORT", "NovaStart.cz")):
            with self.subTest(name=name):
                self.assertFalse(same(name, guide_id))

    def test_the_label_may_be_a_part_of_the_name(self):
        self.assertTrue(same("MANIA TV", "RomaniaTv.ro", label="ro"))
        self.assertFalse(same("MANIA TV", "RomaniaTv.ro", label="hu"))

    def test_initials(self):
        self.assertTrue(same("ID CANADA HD", "InvestigationDiscovery.ca"))
        self.assertTrue(same("VM 2 FHD", "VirginMediaTwo.ie"))
        self.assertFalse(same("VM 2 FHD", "VirginMediaOne.ie"))
        self.assertFalse(same("ID EXTRA", "InvestigationDiscovery.ca"))

    def test_the_id_may_say_more_than_the_name(self):
        for name, guide_id in (("BBC EARTH UHD", "SonyBBCEarth.in"), ("CTV PRINCE", "CTV.Prince.Albert.ca2"),
                               ("SOL", "SolMusica.es")):
            with self.subTest(name=name):
                self.assertTrue(same(name, guide_id))
                self.assertFalse(same(name, guide_id, listed=True))  # the country has a channel with just this name
        self.assertFalse(same("ABC", "ABCNewsLive.us"))
        self.assertFalse(same("SKY HISTORY", "SkyHistory+1.uk"))

    def test_the_name_may_not_say_more_than_the_id(self):
        for name, guide_id in (("AAJ TAK TEZ", "AajTak.in"), ("AL ARABIYA HADATH", "AlArabiya.sa"),
                               ("REPUBLIC BHARAT", "RepublicTV.in"), ("COLORS TAMIL", "Colors.in"),
                               ("TASTEMADE+", "Tastemade.us")):
            with self.subTest(name=name):
                self.assertFalse(same(name, guide_id))


class HabitTests(unittest.TestCase):
    greek = [("OTE SPORT 1HD", "CosmoteSport1.gr"), ("OTE SPORT 4SD", "CosmoteSport4.gr"),
             ("OTE CINEMA 2HD", "CosmoteCinema2.gr")]

    def learn(self, channels):
        return own_guide_ids.learn_habits(
            (market, said, guide) for said, guide, market in (parts(*channel) for channel in channels))

    def test_a_word_the_list_writes_otherwise_for_three_channels(self):
        habits = self.learn(self.greek)
        self.assertEqual(habits, {("gr", ("ote",), ("cosmote",))})
        self.assertTrue(same("OTE HISTORY HD", "CosmoteHistory.gr", habits=habits))
        self.assertFalse(same("OTE HISTORY HD", "CosmoteCinema1.gr", habits=habits))
        self.assertFalse(same("OTE HISTORY HD", "CosmoteHistory.gr"))
        self.assertFalse(self.learn([*self.greek[:2], *self.greek[:2]]))  # twice the same two channels

    def test_a_word_in_front_of_what_a_service_sells(self):
        habits = self.learn([("SKY CIELO", "Cielo.it"), ("SKY FOOD NETWORK", "FoodNetwork.it"),
                             ("SKY COMEDY CENTRAL", "ComedyCentral.it")])
        self.assertTrue(same("SKY SUPER TENNIS", "SuperTennis.it", habits=habits))
        self.assertFalse(same("SKY SUPER TENNIS", "SuperTennis.es", habits=habits))

    def test_another_edition_is_never_a_habit(self):
        self.assertFalse(self.learn([("KTV EU", "KTV.in"), ("ZING EU", "Zing.in"), ("ZEE TV EU", "ZeeTV.in")]))
        self.assertFalse(self.learn([("DRAMA+", "Drama.uk"), ("GOLD+", "Gold.uk"), ("DAVE+", "Dave.uk")]))
        self.assertFalse(self.learn([("NICK TAMIL", "Nick.ca"), ("SONIC TAMIL", "Sonic.ca"), ("POGO TAMIL", "Pogo.ca")]))

    def test_a_provider_with_the_wrong_ids_teaches_nothing(self):
        self.assertFalse(self.learn([("SOMOY NEWS TV", "MonTV.in"), ("BIJOY TV", "MonTV.in"), ("MY TV", "MonTV.in")]))


class FinderTests(unittest.TestCase):
    catalog = ("COSMOTE.Sport.1.HD.gr", "COSMOTE.History.HD.gr", "Cielo.it", "SONY.BBC.EARTH.in", "KTV.in")
    rows = [("server_3", f"GR - OTE {name}", "|GR| Αθλητικά", guide_id) for name, guide_id in (
        ("SPORT 1HD", "CosmoteSport1.gr"), ("SPORT 2HD", "CosmoteSport2.gr"), ("CINEMA 1HD", "CosmoteCinema1.gr"),
        ("HISTORY HD", "CosmoteHistory.gr"))]

    def candidates(self, name, category, guide_id, *, native=True, own_ids=True):
        finders = guide_repair.finders_by_server(
            [row[:3] for row in self.rows] + [("server_3", name, category)], self.catalog,
            own_ids=self.rows if own_ids else ())
        return list(finders["server_3"].candidates(name, category, guide_id, native=native))

    def test_the_providers_own_id_finds_the_listing(self):
        history = self.rows[3][1:]
        self.assertEqual(self.candidates(*history), ["COSMOTE.History.HD.gr"])
        self.assertEqual(self.candidates(*history, own_ids=False), [])
        self.assertEqual(self.candidates("IN - BBC EARTH UHD", "|AS| INDIA", "SonyBBCEarth.in"), ["SONY.BBC.EARTH.in"])

    def test_not_when_the_countries_or_the_names_differ(self):
        self.assertEqual(self.candidates("TR - OTE HISTORY", "|AS| TURKEY", "CosmoteHistory.gr"), [])
        self.assertEqual(self.candidates("IN - KTV EU", "|AS| INDIA - EU", "KTV.in"), [])

    def test_the_listings_are_asked_for_before_the_source_is_read(self):
        listed = [{"server_id": server_id, "channel_name": name, "category_name": category, "epg_id": guide_id,
                   "enabled": "TRUE", "action": "KEEP_PANEL"} for server_id, name, category, guide_id in self.rows]
        self.assertEqual(automatch.learned_list_connection_ids(listed, self.catalog),
                         {"COSMOTE.Sport.1.HD.gr", "COSMOTE.History.HD.gr"})


if __name__ == "__main__":
    unittest.main()
