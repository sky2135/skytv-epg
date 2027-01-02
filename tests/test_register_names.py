from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import auto_match_inventory as automatch
import guide_repair
import provider_list_profile as profile
import register_names
import second_guide_source
import shortened_names


def channel(channel_id, name, *further, **fields):
    return {"id": channel_id, "name": name, "alt_names": list(further),
            "country": channel_id.rpartition(".")[2].upper().replace("UK", "GB"), "categories": [], **fields}


REGISTER = (
    channel("MGMPlus.us", "MGM+", "EPIX", "Epix East"),
    channel("MGMPlusHits.us", "MGM+ Hits", "Epix 2 East"),
    channel("BravoCanada.ca", "Bravo Canada"),
    channel("OLN.ca", "OLN", "Outdoor Life Network", closed="2024-09-01", replaced_by="BravoCanada.ca@East"),
    channel("Temoin.ca", "Témoin", "MOI et CIE"),
    channel("CMoreSport1.fi", "C More Sport 1", closed="2023-10-01", replaced_by="MTVUrheilu1.fi"),
    channel("MTVSport1.fi", "MTV Sport 1", closed="2017-03-01", replaced_by="CMoreSport1.fi"),
    channel("MTVUrheilu1.fi", "MTV Urheilu 1"),
    channel("SkySciFi.uk", "Sky Sci-Fi", "Syfy"),
    channel("MATV.mg", "MATV"),
    channel("MaurienneTV.fr", "Maurienne TV", "MATV"),
    channel("SonySportsTen1.in", "Sony Sports Ten 1", "Ten 1", "Ten Sports"),
    channel("SonySportsTen5.in", "Sony Sports Ten 5", "Sony Six"),
    channel("TenSportsPakistan.pk", "Ten Sports Pakistan"),
    channel("SonyEntertainmentTelevision.in", "Sony Entertainment Television", "SET", "Sony TV"),
    channel("StarVijay.in", "Star Vijay", "Vijay TV"),
    channel("VijayTVAsia.in", "Vijay TV Asia", "Star Vijay"),
    channel("WarnerTV.ro", "Warner TV", "TNT Romania"),
    channel("ShansonTV.ru", "Shanson TV", "Шансон ТВ"),
    channel("FoxLife.ru", "Fox Life", closed="2023-02-01", replaced_by="Saphire.ru"),
    channel("Saphire.ru", "Saphire", "Сапфир"),
)
CATALOG = (
    "MGM+.HD.us2", "MGM+.Hits.HD.us2", "Bravo.Canada.ca2", "TÉMOIN.ca2", "MTV.Urheilu.1.fi", "Sky.Sci-Fi.HD.uk",
    "Maurienne.TV.fr", "SONY.SPORTS.TEN.1.HD.in", "SONY.SPORTS.TEN.5.HD.in", "SET.HD.in", "SET.in", "SET.Asia.pt",
    "VIJAY.TV.in", "Warner.TV.ro", "Шансон.ТВ.International.[RU].ua",
    "Сапфир.[RU].ua",
)


def names(*channels):
    """{(country, "old name"): "name of today"}"""
    return {(market, " ".join(old)): " ".join(now.words)
            for (market, old), now in register_names.today(channels).items() if now.words}


def further_names(market, name, *channels):
    """What the living channel of this name is called besides."""
    now = register_names.today(channels).get((market, shortened_names.tokens(tuple(name.split()))))
    return [" ".join(words) for words in now.further] if now else []


class TodaysNamesTests(unittest.TestCase):
    def test_further_names_of_a_channel_lead_to_its_own(self):
        self.assertEqual(names(channel("BigTenNetwork.us", "Big Ten Network", "BTN")), {("us", "btn"): "big ten network"})
        self.assertEqual(names(channel("SkySciFi.uk", "Sky Sci-Fi", "Syfy")), {("uk", "syfy"): "sky sci fi"})

    def test_a_closed_channel_leads_to_the_one_in_its_place(self):
        found = names(*REGISTER)
        self.assertEqual(found["ca", "oln"], "bravo canada")
        self.assertEqual(found["ca", "outdoor life network"], "bravo canada")
        self.assertEqual((found["fi", "mtv sport 1"], found["fi", "c more sport 1"]), ("mtv urheilu 1",) * 2)
        self.assertEqual(found["ca", "moi et cie"], "temoin")

    def test_the_name_of_a_living_channel_stays_its_own(self):
        for own in (channel("Teletoon.ca", "Télétoon"), channel("Teletoon.ca", "Teletoon TV"),
                    channel("Teletoon.ca", "Teletoon Canada")):
            with self.subTest(own=own["name"]):
                self.assertEqual(names(own, channel("CartoonNetwork.ca", "Cartoon Network", "Teletoon")), {})

    def test_a_name_that_leads_nowhere_or_to_two_channels(self):
        now = channel("Now.es", "Now TV")
        for register in (
            (channel("Old.es", "Old", closed="2020-01-01"),),
            (channel("Old.es", "Old", closed="2020-01-01"), channel("Now.es", "Now TV", "Old")),
            (channel("One.es", "One", "Old"), channel("Two.es", "Two", "Old")),
            (channel("Old.es", "Old", closed="2020-01-01", replaced_by="Gone.es"),
             channel("Gone.es", "Gone", closed="2021-01-01")),
            (channel("Old.es", "Old", closed="2020-01-01", replaced_by="Missing.es"),),
            (channel("Old.es", "Old", replaced_by="New.es"), channel("New.es", "New", replaced_by="Old.es")),
            (channel("Old.pt", "Old", closed="2020-01-01", replaced_by="Now.es"), now),       # another country's
            (channel("Old.es", "Old", closed="2020-01-01", replaced_by="Now.es"),             # joined into one
             channel("Older.es", "Older", closed="2020-01-01", replaced_by="Now.es"), now),
        ):
            with self.subTest(register=[entry["id"] for entry in register]):
                self.assertEqual(names(*register), {})

    def test_a_childrens_channel_that_made_room_for_another_kind(self):
        self.assertEqual(names(
            channel("CanalPanda.es", "Canal Panda", categories=["kids"], closed="2022-12-15", replaced_by="Enfamilia.es"),
            channel("Enfamilia.es", "Enfamilia", closed="2025-06-30", replaced_by="VinTV.es"),
            channel("VinTV.es", "VinTV", categories=["series"])), {("es", "enfamilia"): "vintv"})

    def test_a_living_channels_own_name_leads_to_its_further_ones(self):
        for name, found in (("star vijay", ["vijay tv"]), ("sony entertainment television", ["set", "sony tv"]),
                            ("bravo", ["oln", "outdoor life network"])):  # the channel whose place it took
            with self.subTest(name=name):
                self.assertEqual(further_names("ca" if name == "bravo" else "in", name, *REGISTER), found)
        self.assertEqual(further_names("in", "vijay tv asia", *REGISTER), [])  # "Star Vijay" is another channel's own
        self.assertEqual(further_names("my", "tv 1", channel("TV1.my", "TV1", "RTM1")), [])  # any country has one

    def test_a_further_name_without_the_country_at_its_end(self):
        self.assertEqual(names(*REGISTER)["ro", "tnt"], "warner tv")
        self.assertEqual(names(channel("OmegaChannel.cy", "Omega Channel", "Mega Channel")),
                         dict.fromkeys((("cy", "mega channel"), ("cy", "mega")), "omega channel"))
        self.assertEqual(names(channel("Yesterday.uk", "Yesterday", "UK History")), {("uk", "uk history"): "yesterday"})

    def test_without_a_register_the_names_written_down_are_known(self):
        alone = register_names.read(None)
        self.assertEqual(alone.of("us", ("tvg",)).words, ("fanduel", "tv"))
        self.assertEqual((alone.countries, alone.of("us", ("epix",))), ({}, None))
        feeds = [{"channel": "MGMPlus.us", "id": "Plus1", "name": "+1"}, {"channel": "OLN.ca", "id": "HD", "name": "HD"}]
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "channels.json").write_text(json.dumps(REGISTER), encoding="utf-8")
            (Path(directory) / "feeds.json").write_text(json.dumps(feeds), encoding="utf-8")
            both = register_names.read(directory)
        self.assertEqual([epg_id for epg_id in ("MGM+.HD.us2", "OLN.ca2", "MGM+.Hits.us2") if both.sent_again(epg_id)],
                         ["MGM+.HD.us2"])
        self.assertEqual(both.of("us", ("epix",)), register_names.today(REGISTER).of("us", ("epix",)))
        self.assertEqual(both.of("us", ("tvg",)), alone.of("us", ("tvg",)))


class WrittenDownTests(unittest.TestCase):
    """``config/channel_names.csv``: names that neither the register nor a rule knows."""

    def names(self, *rows, register=()):
        return register_names.with_written_down(
            register_names.today(register), [dict(zip(("country", "name", "listed_as"), row)) for row in rows])

    def test_a_name_and_the_beginning_of_a_name(self):
        names = self.names(("us", "Bay News 9", "Spectrum Bay News 9 Tampa"), ("za", "SS *", "SuperSport *"))
        self.assertEqual(names.of("us", ("bay", "news", "9")).words, ("spectrum", "bay", "news", "9", "tampa"))
        self.assertEqual(names.of("za", ("ss", "la", "liga")).words, ("supersport", "la", "liga"))
        self.assertEqual((names.of("za", ("ss",)), names.of("uk", ("ss", "1"))), (None, None))

    def test_it_goes_before_the_registers_names(self):
        names = self.names(("us", "EPIX", "MGM Plus Original"), register=REGISTER)
        self.assertEqual(names.of("us", ("epix",)).words, ("mgm", "plus", "original"))
        self.assertIn(("mgm", "plus"), names.of("us", ("epix",)).further)

    def test_the_channel_one_hour_later_has_the_same_other_names(self):
        names = self.names(("uk", "Gold", "U and GOLD"))
        self.assertEqual(names.of("uk", ("gold", "plus", "1")).words, ("u", "and", "gold", "plus", "1"))

    def test_the_table_can_be_read(self):
        with register_names.WRITTEN_DOWN.open(encoding="utf-8", newline="") as table:
            rows = list(csv.DictReader(table))
        keys = [(row["country"], row["name"], row["listed_as"]) for row in rows]
        self.assertEqual(len(keys), len(set(keys)))
        with second_guide_source.with_its_countries():
            known = {*profile._COUNTRY_WORDS}
        for country, name, listed_as in keys:
            with self.subTest(name=name):
                self.assertTrue(country in known, country)
                self.assertEqual(name.endswith("*"), listed_as.endswith("*"))
                self.assertTrue(register_names._words(listed_as.removesuffix("*")))
                # A name as short as "TN", or as general as "Šport TV 1", is believed because it stands here.
                self.assertTrue(name != listed_as or len(name) < 3 or name.endswith("*"))


class RenamedChannelTests(unittest.TestCase):
    catalog = profile.GuideCatalog.from_ids(CATALOG)
    names = register_names.today(REGISTER)

    def guides(self, name, *markets, named=False, labels=(), **reading):
        """The guides of a row with this name, in a list whose labels lead to these countries."""
        words = tuple(name.split())
        return profile.ListProfile([], self.catalog).renamed(profile.ChannelReading(
            labels=labels, words=words, joined=words, markets=markets, evidence="", quality=frozenset(), named=named,
            **reading), self.names)

    def test_the_guide_under_the_name_of_today(self):
        for name, category, guide in (
            ("US: EPIX", "USA | TV", "MGM+.HD.us2"),
            ("USA - EPIX 2 HD", "|NA| USA MOVIES", "MGM+.Hits.HD.us2"),
            ("CA - OLN HD", "|AM| CANADA", "Bravo.Canada.ca2"),
            ("FIN - MTV SPORT 1 HD", "|EU| FINLAND HD", "MTV.Urheilu.1.fi"),
            ("UK - SYFY FHD", "|UK| DOCUMENTARY", "Sky.Sci-Fi.HD.uk"),
            ("IN - STAR VIJAY HD", "|AS| INDIA", "VIJAY.TV.in"),
            ("RO - TNT", "|EU| ROMANIA", "Warner.TV.ro"),
        ):
            with self.subTest(name=name):
                listed = profile.ListProfile([(name, category)], self.catalog)
                reading = listed.read(name, category)
                self.assertEqual((listed.candidates(reading), listed.renamed(reading, self.names)), ((), (guide,)))

    def test_a_row_that_names_no_country_needs_a_name_that_is_nowhere_else(self):
        self.assertEqual(self.guides("sony six", "in"), ("SONY.SPORTS.TEN.5.HD.in",))
        self.assertEqual(self.guides("ten sports", "in"), ())  # Pakistan has one too
        self.assertEqual(self.guides("ten sports", "in", named=True), ("SONY.SPORTS.TEN.1.HD.in",))
        self.assertEqual(self.guides("matv", "fr"), ())        # "MG - MATV" in "|AF| C+ AFRIQUE"
        self.assertEqual(self.guides("matv", "fr", named=True), ("Maurienne.TV.fr",))
        self.assertEqual(self.guides("matv", "fr", named=True, labels=("fr", "ca")), ())

    def test_a_mark_for_the_language_is_no_other_country(self):
        self.assertEqual(self.guides("moi et cie", "ca", named=True, labels=("ca", "fr")), ("TÉMOIN.ca2",))

    def test_a_written_name_that_nobody_else_has(self):
        """"AR: SAUDIA SBC" names the whole Arab world. Only one channel is called that, and SBC alone is Peru's as well."""
        names = register_names.with_written_down(register_names.today([channel("SBC.pe", "SBC")]), [
            {"country": "ae", "name": "Saudia SBC", "listed_as": "SBC"}, {"country": "ae", "name": "SBC", "listed_as": "SBC"}])
        called = {name: names.of("ae", tuple(name.split())).only_here for name in ("saudia sbc", "sbc")}
        self.assertEqual(called, {"saudia sbc": True, "sbc": False})

    def test_a_written_name_in_a_row_without_a_country(self):
        """Nobody but the Arab world has "Shahid Aflam". "Sport Klub 5" is Serbia's and Croatia's, with other programmes."""
        names = register_names.with_written_down(register_names.today([]), [
            {"country": country, "name": name, "listed_as": listed_as} for country, name, listed_as in (
                ("ae", "Shahid Aflam", "Aflam"), ("us", "Keeping Up", "Keeping Up TV"),
                ("hr", "Sport Klub 5", "SK 5 HR"), ("rs", "Sport Klub 5", "SK 5"))])
        catalog = profile.GuideCatalog.from_ids(("Aflam.ae", "Keeping.Up.TV.us2", "SK.5.HR.hr"))
        rows = [("SHAHID AFLAM", "SHAHED BOX"), ("KEEPING UP", "TV SHOWS"), ("SPORT KLUB 5", "SPORTS"),
                ("KEEPING UP", "24/7 CINEMANIA")]  # the show that the provider repeats there is no channel
        listed = profile.ListProfile(rows, catalog)
        self.assertEqual([listed.renamed(listed.read(*row), names) for row in rows], [
            ("Aflam.ae",), ("Keeping.Up.TV.us2",), (), ()])

    def test_a_written_name_for_one_coast(self):
        """Canada's "ABC East" is Boston's station. A row that is only called "ABC" can be Buffalo's or Seattle's."""
        names = register_names.with_written_down(
            register_names.today([]), [{"country": "ca", "name": "ABC East", "listed_as": "WCVB DT"}])
        catalog = profile.GuideCatalog.from_ids(("WCVB-DT.ca2", "CTV.ca2"))
        rows = [("CA - ABC EAST HD", "|NA| CANADA"), ("CA - ABC HD", "|NA| CANADA")]
        listed = profile.ListProfile(rows, catalog)
        self.assertEqual([listed.renamed(listed.read(*row), names) for row in rows], [("WCVB-DT.ca2",), ()])

    def test_a_company_in_front_of_the_name(self):
        """"(AR) Claro HBO FAMILY ESTE": the table has the name without the seller."""
        names = register_names.with_written_down(
            register_names.today([]), [{"country": "ar", "name": "HBO Family Este", "listed_as": "HBO Family"}])
        channels = ("HBO FAMILY ESTE", "AXN", "SPACE", "TNT", "CINECANAL", "FILM AND ARTS", "GOURMET", "GARAGE")
        catalog = profile.GuideCatalog.from_ids(("Canal.HBO.Family.(Argentina).ar", *(
            f"{name.title().replace(' ', '.')}.ar" for name in channels[1:])))
        rows = [(f"(AR) Claro {name}", "Argentina") for name in channels]
        listed = profile.ListProfile(rows, catalog)
        self.assertEqual(listed.renamed(listed.read(*rows[0]), names), ("Canal.HBO.Family.(Argentina).ar",))

    def test_the_edition_for_abroad_has_other_hours(self):
        self.assertEqual(self.guides("fox life", "ru", named=True), ("Сапфир.[RU].ua",))
        self.assertEqual(self.guides("shanson tv", "ru", named=True), ())  # "Шансон.ТВ.International" isn't it

    def test_the_arab_countries_share_one_feed(self):
        """Egypt's CBC is "CBC.ae" in the guide, and its names count there. Canada's has nothing to do with it."""
        names = register_names.today([
            channel("CBC.eg", "CBC", "Cairo Broadcasting"), channel("CBC.ca", "CBC Television", "CBC"),
            channel("OmanSports.om", "Oman Sports", "Oman Riyadiya"), channel("KTVSports.kw", "KTV Sports", "Kuwait Riyadiya")])
        called = {market: " ".join(now.words) for market in ("ae", "eg", "sa", "ca") if (
            now := names.get((market, ("cairo", "broadcasting"))))}
        self.assertEqual(called, {"ae": "cbc", "eg": "cbc"})
        self.assertEqual(names["ae", ("oman", "riyadiya")].words, ("oman", "sports"))
        self.assertNotIn(("sports",), names.countries)  # not without "Oman", which tells it from Kuwait's
        self.assertEqual(names.countries_of(("cairo", "broadcasting")), {"ae"})
        catalog = profile.GuideCatalog.from_ids(("CBC.ae", "CBC.ca2", "Oman.Sports.ae"))
        for name, category, guide in (("EG: CAIRO BROADCASTING", "EGYPT", "CBC.ae"), ("OM: OMAN RIYADIYA", "OMAN", "Oman.Sports.ae")):
            with self.subTest(name=name), second_guide_source.with_its_countries():
                listed = profile.ListProfile([(name, category)], catalog)
                self.assertEqual(listed.renamed(listed.read(name, category), names), (guide,))

    def test_a_row_of_the_arab_feed_gets_the_channel_of_its_own_country(self):
        """"النهار" is Egypt's Al Nahar and Algeria's Ennahar, and "الأولى" ("the first") any country's."""
        names = register_names.today([
            channel("AlNahar.eg", "Al-Nahar", "النهار"), channel("EnnaharTV.dz", "Ennahar TV", "النهار تي في"),
            channel("AlAoula.ma", "Al Aoula", "الأولى المغربية", "الأولى"), channel("MBC1.ae", "MBC 1", "إم بي سي ١")])
        catalog = profile.GuideCatalog.from_ids(("Al.Nahar.TV.ae", "Ennahar.TV.ae", "Al.Aoula.ae", "MBC.1.ae"))
        for name, category, guide in (
                ("EG: النهار", "EGYPT", ("Al.Nahar.TV.ae",)), ("DZ: النهار", "ALGERIA", ("Ennahar.TV.ae",)),
                ("قناة النهار", "Egypt | News", ("Al.Nahar.TV.ae",)), ("AR: النهار", "ARABIC", ()), ("JO: النهار", "JORDAN", ()),
                ("MA: الأولى", "MAROC", ("Al.Aoula.ae",)), ("EG: الأولى", "EGYPT", ()), ("AR: الأولى", "ARABIC", ()),
                ("EG: إم بي سي 1", "EGYPT", ("MBC.1.ae",)), ("AR: إم بي سي ١ HD", "ARABIC", ("MBC.1.ae",))):
            with self.subTest(name=name, category=category):
                listed = profile.ListProfile([(name, category)], catalog)
                self.assertEqual(listed.renamed(listed.read(name, category), names), guide)

    def test_what_is_written_down_for_the_arab_feed_counts_beside_the_countrys_own_names(self):
        """"KTV 1" is the register's name of the channel, and "Kuwait TV 1" the guides'."""
        names = register_names.with_written_down(register_names.today([channel("KTV1.kw", "KTV 1", "القناة الأولى الكويتية")]),
                                                 [{"country": "ae", "name": "KTV 1", "listed_as": "Kuwait TV 1"}])
        catalog = profile.GuideCatalog.from_ids(("Kuwait.TV.1.ae", "MBC.1.ae"))
        for name, category in (("KW: KTV 1", "KUWAIT"), ("AR: KTV 1", "ARABIC"), ("القناة الأولى الكويتية", "KUWAIT")):
            with self.subTest(name=name):
                listed = profile.ListProfile([(name, category)], catalog)
                self.assertEqual(listed.renamed(listed.read(name, category), names), ("Kuwait.TV.1.ae",))

    def test_a_written_down_name_of_another_edition_says_nothing(self):
        """The register's Atreseries Internacional was called "A3Series". In Spain's lists that is Atreseries."""
        names = register_names.with_written_down(
            register_names.today([channel("Atreseries.es", "Atreseries"), channel("AtreseriesInternacional.es", "Atreseries Internacional", "A3Series")]),
            [{"country": "es", "name": "A3 Series", "listed_as": "Atreseries"}])
        catalog = profile.GuideCatalog.from_ids(("Atreseries.es", "La.Sexta.es"))
        for name, guide in (("ES: A3 SERIES", ("Atreseries.es",)), ("ES: ATRESERIES INTERNACIONAL", ())):
            with self.subTest(name=name):
                listed = profile.ListProfile([(name, "SPAIN")], catalog)
                self.assertEqual(listed.renamed(listed.read(name, "SPAIN"), names), guide)

    def test_rows_without_a_guide_of_their_own(self):
        for mark in ("no_guide", "unique_only", "shared_initials", "resold"):
            with self.subTest(mark=mark):
                self.assertEqual(self.guides("epix", "us", named=True, **{mark: True}), ())

    def test_the_build_tries_it_last_and_asks_for_the_listing_in_time(self):
        rows = [("server_2", "US: EPIX", "US | Movies"), ("server_2", "US: MGM+", "US | Movies")]
        finder = guide_repair.finders_by_server(rows, CATALOG, names=register_names.today(REGISTER))["server_2"]
        self.assertEqual(finder.candidates("US: EPIX", "US | Movies", "Epix.us", native=True),
                         {"MGM+.HD.us2": "renamed-channel"})
        self.assertEqual(finder.candidates("US: MGM+", "US | Movies", "Epix.us", native=True),
                         {"MGM+.HD.us2": "own-country-same-name"})
        self.assertEqual(finder.candidates("IN: SONY HD", "INDIA", "Sony.Entertainment.Television.in", native=False),
                         dict.fromkeys(("SET.HD.in", "SET.in"), "renamed-channel"))
        self.assertEqual(finder.candidates("AF: RUMBA", "AFRICA", "Sony.Entertainment.Television.in", native=True), {})
        inventory = [{"server_id": server, "enabled": "TRUE", "channel_name": name, "category_name": category,
                      "action": "AUTO_DUMMY"} for server, name, category in rows[:1]]
        self.assertEqual(automatch.learned_list_connection_ids(inventory, CATALOG), frozenset())
        self.assertEqual(automatch.learned_list_connection_ids(inventory, CATALOG, register_names.today(REGISTER)),
                         {"MGM+.HD.us2"})


if __name__ == "__main__":
    unittest.main()
