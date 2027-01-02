"""Channels that the guide source lists under another name than viewers use."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import provider_list_profile as profile
import second_guide_source
import station_names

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
    "Sky.News.HD.uk", "HUM.Masala.uk", "Cartoon.Network.HD.us2", "France.24.HD.be", "France24.id",
    # Networks that are listed once, and stations with a listing of their own
    "ITV1.HD.uk", "ITV1+1.uk", "Channel.4.HD.uk", "Channel.4+1.uk", "BBC.One.EastHD.uk", "BBC.One.Lon.HD.uk", "UTV.uk",
    "WDR.de", "RTL.de", "RTL.Living.de", "SWR/SR.de", "[SVT1HD].SVT1.HD.se", "NRK1.Norway.(NO,nb-NO).no", "Globo.br",
    "São.Paulo/SP..Globo.br", "Globo.News.br", "Canal.Azteca.Uno.mx", "Canal.Azteca.Uno.-2.Horas.mx",
    "CNN.HD.uk", "[TV4].TV4.HD.se", "beIN.SPORTS.(HD).sg", "beIN.SPORTS.2.(HD).sg",
    "ORF.1.at", "ORF.2.at", "ORF.2.ch", "БНТ1.bg", "БНТ2.bg", "БНТ.HD.bg", "БНТ.Свят.bg", "България.он.еър.bg",
    "Евроком.НКТВ.bg",
    # Neighbours in the source's list of American stations, and channels with an everyday name
    "CHEK-DT.us_locals1", "XHCTNL-TDT.us_locals1", "XHCTTI-TDT.us_locals1", "XHTJB-TDT.us_locals1",
    "XEWT-TDT.us_locals1", "CFCF.ca2", "CBAT.ca2", "CHNM-DT.ca2", "Citytv.Toronto.HD.ca2", "Citytv.Montreal.ca2",
    "CBUFT.ca2", "CTV.Two.Alberta.ca2", "CTV.Two.-.Vancouver/Victoria.ca2",
    "Telelatino.Network.ca2", "WPCH.Cable.HD.ca2", "YTV.ca2", "YTVP.ca2", "Crave1.ca2", "Crave2.ca2", "TSC.ca2", "WPIX.ca2",
    "Canal.11.de.México.mx", "Canal.22.de.México.mx",
    "France.3.fr", "France.3.-.Haute-Normandie.fr", "France.3.-.Paris.Ile-de-France.fr", "France.3.-.Languedoc.fr",
    "France.3.-.Via.Stella.fr",
    "Polsat.Sport.HD.pl", "Polsat.Sport.Extra.HD.pl", "Polsat.Sport.News.HD.pl", "Polsat.Viasat.History.HD.pl",
    "CANAL+.KUCHNIA.HD.pl", "Play.be", "Play.Fictie.be", "Play.Actie.be", "TV.MIDTVEST.dk", "Kosmopol.dk", "Iris.it",
    "Real.Time.it", "3HD.th", "ONE.th", "360.HD.tr", "24.TV.HD.tr", "São.Paulo/SP..Record.HD.br",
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

    def test_canadas_places_with_their_province(self):
        self.assertGuides("CANADA | TV", {
            "CA: CTV Ottawa Ontario HD": "CJOH-DT.ca2", "CA: CTV Montreal Quebec HD": "CFCF.ca2",
            "CA: CBC Fredericton NB": "CBAT.ca2", "CA: CITY TORONTO": "Citytv.Toronto.HD.ca2", "CA: OMNI BC": "CHNM-DT.ca2",
            "CA: CTV 2 VANCOUVER": "CTV.Two.-.Vancouver/Victoria.ca2", "CA: ICI Vancouver (FR)": "CBUFT.ca2",
            "CA: CTV Ottawa Quebec": "", "CA: ICI Montreal": "",  # ICI Télé or the station ICI Télévision
        })

    def test_canadas_channels_by_their_everyday_or_former_name(self):
        self.assertGuides("CANADA | TV", {
            "CA: TLN": "Telelatino.Network.ca2", "CA: PEACHTREE TV": "WPCH.Cable.HD.ca2", "CA: YTV West": "YTVP.ca2",
            "CA: YTV": "YTV.ca2", "CA: CRAVE 1 / TMN 1": "Crave1.ca2", "CA: TMN 2": "Crave2.ca2",
            "CA: SHOPPING HD": "TSC.ca2", "CA: WPIX 11 New York": "WPIX.ca2", "CA: SHOPPING TVA": "",
        })

    def test_a_neighbours_station_in_the_list_of_american_ones(self):
        self.assertGuides("CANADA | TV", {"CA: CHEK TV": "CHEK-DT.us_locals1", "CA: CHEK Victoria": "CHEK-DT.us_locals1"})
        self.assertGuides("AMERICA | LATIN", {"MX: Imagen TV": "XHCTNL-TDT.us_locals1"})
        self.assertGuides("USA", {"US: CHEK TV": "", "US: Imagen TV": ""})

    def test_austrias_nine_regional_programmes(self):
        self.assertGuides("|EU| AUSTRIA HD", {
            "AU - ORF2W HD": "ORF.2.at", "AU - ORF2St HD": "ORF.2.at", "AU - ORF 2 TIROL": "ORF.2.at",
            "AU - ORF1 HD": "ORF.1.at", "AU - ORF2X HD": "",
        })

    def test_bulgarias_channels_in_latin_letters(self):
        self.assertGuides("|EU| BULGARIA", {
            "BG - BNT 1": "БНТ1.bg", "BG - BNT 2 UHD": "БНТ2.bg", "BG: Bg On Air": "България.он.еър.bg",
            "BG: Evrokom Tv": "Евроком.НКТВ.bg",
            "BG: Bnt 3": "БНТ.HD.bg", "BG - BNT 4": "БНТ.Свят.bg",  # called BNT HD and BNT World until 2018
        })

    def test_ici_tele_is_radio_canada_and_ici_tv_a_station_in_montreal(self):
        """The source writes "ICI Tele" on the listing of the small one."""
        self.assertGuides("CANADA | TV", {
            "CA: ICI Tele": "CBFT-DT.ca2", "CA: ICI TV Montreal": "ICI.Tele.ca2",
        })
        self.assertTrue(station_names.misleading("ca", ("ici", "tele")))

    def test_hum_news_stands_in_the_british_listing_under_hum_masala(self):
        self.assertGuides("UK | ASIAN", {"UK: Hum News": "HUM.Masala.uk", "UK: Hum Masala": ""})
        self.assertFalse(LEARNED.own_listing("UK: Hum Masala", "UK | ASIAN", "HUM.Masala.uk").stays)

    def test_channels_that_the_source_calls_by_another_name(self):
        """By today's name where the list still has the former one, or the other way round."""
        for category, expected in {
            "|EU| POLAND": {
                "PL - POLSAT SPORT 2": "Polsat.Sport.Extra.HD.pl", "PL - POLSAT SPORT 3 HD": "Polsat.Sport.News.HD.pl",
                "PL - KUCHNIA+": "CANAL+.KUCHNIA.HD.pl", "PL - VIASAT HISTORY": "Polsat.Viasat.History.HD.pl",
                "PL - POLSAT SPORT 1": "Polsat.Sport.HD.pl"},
            "|EU| BELGIUM": {"BE - PLAY 5": "Play.Fictie.be", "BE - PLAY 4": "Play.be", "BE - PLAY FICTIE": "Play.Fictie.be"},
            "|EU| DENMARK": {"DK - TV2 MIDTVEST": "TV.MIDTVEST.dk", "DK - TV2 LORRY": "Kosmopol.dk", "DK - TV2 NEWS": ""},
            "|EU| ITALY": {"IT - IRIS MEDIASET": "Iris.it", "IT - SKY REAL TIME": "Real.Time.it", "IT - SKY ARTE": ""},
        }.items():
            self.assertGuides(category, expected)

    def test_channels_that_are_listed_by_a_number(self):
        self.assertGuides("ASIA", {
            "TH: CHANNEL 3 HD": "3HD.th", "TH: ONE 31": "ONE.th", "TH: CHANNEL 5": "", "TR: 360 TV HD": "360.HD.tr",
            "TR: KANAL 24 HD": "24.TV.HD.tr", "TR: TV 24": "",
        })

    def test_australias_channels_without_their_city(self):
        self.assertGuides("ASIA | AUSTRALIA", {
            "|AU| 7 MATE HD": "7mateSydney.au", "|AU| ABC News 24 HD": "ABCNewsSydney.au",
            "|AU| SBS Food Melbourne": "SBSFoodMelbourne.au", "|AU| 10 Shake Adelaide HD": "NickelodeonAdelaide.au",
            "|AU| 9 Life HD": "",  # Sydney and Melbourne differ
            "|AU| 9 Life Adelaide": "9LifeAdelaide.au",
        })


class RegionalStationTests(NamesTestCase):
    """Stations that show their network's programmes all day but for the local news."""

    def test_a_region_gets_the_guide_of_its_network(self):
        self.assertGuides("UK | GENERAL", {
            "UK: ITV Granada HD": "ITV1.HD.uk", "UK: ITV Central West": "ITV1.HD.uk", "UK: ITV 1 Yorkshire East": "ITV1.HD.uk",
            "UK: ITV +1 London": "ITV1+1.uk", "UK: Channel 4 South & East": "Channel.4.HD.uk",
            "UK: Channel 4 Scotland +1": "Channel.4+1.uk", "UK: BBC One Cambridge": "BBC.One.EastHD.uk",
        })
        self.assertGuides("DE | REGIONAL", {
            "DE: WDR Fernsehen Köln": "WDR.de", "DE: WDR Düsseldorf FHD": "WDR.de", "DE: SR Fernsehen": "SWR/SR.de",
            "DE: RTL Hamburg & Schleswig-Holstein": "RTL.de", "DE: RTL Hamburg und Schleswig-Holstein": "RTL.de",
        })
        self.assertGuides("EU | NORDIC", {
            "SE: SVT 1 Gävleborg": "[SVT1HD].SVT1.HD.se", "NO: NRK1 Møre og Romsdal": "NRK1.Norway.(NO,nb-NO).no",
        })
        self.assertGuides("AMERICA | LATIN", {
            "BR: Globo Minas": "Globo.br", "BR: Globo EPTV Campinas": "São.Paulo/SP..Globo.br",
            "BR: Globo HD": "Globo.br", "BR: Record SP": "São.Paulo/SP..Record.HD.br",
            "MX: Azteca Uno San Luis Potosí": "Canal.Azteca.Uno.mx",
        })

    def test_another_clock_needs_its_own_feed(self):
        self.assertGuides("AMERICA | LATIN", {
            "MX: Azteca Uno Tijuana": "Canal.Azteca.Uno.-2.Horas.mx",
            "MX: Azteca Uno Ciudad Juárez": "", "MX: Azteca Uno Hermosillo": "", "BR: Globo Morena": "",
            "MX: Imagen TV Acapulco": "XHCTNL-TDT.us_locals1", "MX: Imagen TV Tijuana": "XHCTTI-TDT.us_locals1",
            "MX: Imagen TV Cancún": "", "MX: Canal 22 Puebla": "Canal.22.de.México.mx", "MX: Canal 22 Tijuana": "",
        })

    def test_a_border_town_by_its_own_station(self):
        self.assertGuides("AMERICA | LATIN", {
            "MX: Once TV Acapulco": "Canal.11.de.México.mx", "MX: Once TV Tijuana": "XHTJB-TDT.us_locals1",
            "MX: Once TV Ciudad Juárez": "", "MX: Imagen TV Ciudad Juárez": "",
            "MX: Canal 12 de Tijuana (Ensenada)": "XEWT-TDT.us_locals1",
        })

    def test_france_3s_regions_in_short(self):
        self.assertGuides("|EU| FRANCE", {
            "FR - F3 HNORMANDIE HD": "France.3.-.Haute-Normandie.fr",
            "FR - F3 PARIS IDF HD": "France.3.-.Paris.Ile-de-France.fr",
            "FR - F3 LANGUEDOCROU HD": "France.3.-.Languedoc.fr", "FR - F3 CORSEVIASTELLA HD": "France.3.-.Via.Stella.fr",
            "FR - FRANCE 3 HD": "France.3.fr", "FR - F3 NOWHERE HD": "",
        })

    def test_other_channels_of_the_network_stay_without(self):
        self.assertGuides("UK | GENERAL", {
            "UK: ITV Be": "", "UK: ITV Signed": "", "UK: ITV Gold": "", "UK: Channel 4 News": "", "UK: BBC One Alba": "",
        })
        self.assertGuides("DE | REGIONAL", {
            "DE: RTL Shine": "", "DE: WDR Event": "", "DE: RTL Living": "RTL.Living.de",
            "DE: SWR BW": "",  # the source has Saarland's edition only
        })
        self.assertGuides("AMERICA | LATIN", {"BR: Globo Internacional": "", "BR: Globo News": "Globo.News.br"})


class CaribbeanTests(unittest.TestCase):
    """The islands' channels, which the source lists for Jamaica and Barbados."""

    AMERICAN = (
        "ESPN", "ESPN2", "FX", "TNT", "Bravo", "Lifetime", "Syfy", "HGTV", "USA Network", "Food Network",
        "Travel Channel", "National Geographic", "Discovery Channel", "Comedy Central", "Nickelodeon", "Freeform",
        "Cartoon Network", "Paramount Network", "Animal Planet", "Disney Channel", "Disney Junior", "Golf Channel",
        "Hallmark Channel", "Oxygen")
    ONLY_THERE = ("Freeform", "Hallmark Channel", "Oxygen")
    CATALOG = profile.GuideCatalog.from_ids((
        *(f"{name.replace(' ', '.')}.HD.us2" for name in AMERICAN),
        *(f"{name.replace(' ', '.')}.au" for name in sorted({*AMERICAN} - {*ONLY_THERE})),
        "ESPN.Caribbean.jm", "ESPN2.Caribbean.jm",
        "Television.Jamaica.jm", "TVJ.Sports.jm", "CVM.Television.Limited.jm", "Rush.Sports.bb", "Rush.Sports.2.bb",
        "Canal.ESPN.(República.Dominicana).do", "Euronews.uk"))

    def guides(self, rows):
        learned = profile.ListProfile(rows, self.CATALOG)
        return {name: learned.candidates(learned.read(name, category))[:1] for name, category in rows}

    def test_an_area_in_front_of_the_name(self):
        found = self.guides([
            *((f"Carib {name} (D)", "AFRICA | CARIBBEAN") for name in self.AMERICAN),
            *((name, "AFRICA | CARIBBEAN") for name in (
                "Carib TVJ", "Carib TVJ_Sports_Network", "Carib CVMTV", "Carib Rush Sports 2", "Carib Euronews")),
        ])
        self.assertEqual({name: guide for name, guide in found.items() if guide}, {
            "Carib ESPN (D)": ("ESPN.Caribbean.jm",), "Carib ESPN2 (D)": ("ESPN2.Caribbean.jm",),
            "Carib TVJ": ("Television.Jamaica.jm",), "Carib TVJ_Sports_Network": ("TVJ.Sports.jm",),
            "Carib CVMTV": ("CVM.Television.Limited.jm",), "Carib Rush Sports 2": ("Rush.Sports.2.bb",),
            "Carib Euronews": ("Euronews.uk",),
            # Channels that nobody but the United States has. FX has editions in other countries.
            **{f"Carib {name} (D)": (f"{name.replace(' ', '.')}.HD.us2",) for name in self.ONLY_THERE},
        })

    def test_the_area_only_in_the_category(self):
        rows = [(f"CAR - {name}", "|SA| CARRIBEAN") for name in (
            "ESPN", "ESPN2", "TVJ", "CVM TV", "RUSH SPORTS", "RUSH SPORTS 2", "FX")]
        self.assertEqual({name: guide for name, guide in self.guides(rows).items() if guide}, {
            "CAR - ESPN": ("ESPN.Caribbean.jm",), "CAR - ESPN2": ("ESPN2.Caribbean.jm",),
            "CAR - TVJ": ("Television.Jamaica.jm",), "CAR - CVM TV": ("CVM.Television.Limited.jm",),
            "CAR - RUSH SPORTS": ("Rush.Sports.bb",), "CAR - RUSH SPORTS 2": ("Rush.Sports.2.bb",)})

    def test_a_few_names_make_no_label(self):
        """"Latin Jazz" is a channel, and so is "Balkan Trip"."""
        for area in ("Latin", "Balkan", "Carib"):
            rows = [(f"{area} {name}", "MUSIC") for name in self.AMERICAN[:15]]
            learned = profile.ListProfile(rows, self.CATALOG)
            self.assertEqual(learned.read(*rows[0]).words, (area.casefold(), "espn"))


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

    def test_sky_news_in_an_arab_list_is_sky_news_arabia(self):
        """The second source has Britain's among the Emirates' channels, and Arabia's in the list with Arabic titles."""
        catalog = profile.GuideCatalog.from_ids(("Sky.News.ae", "Sky.News.Arabia.Arabic.sa", *CATALOG))
        learned = profile.ListProfile([("AR - SKY NEWS LQ", "ARABIC"), ("UK - SKY NEWS", "UK")], catalog)
        self.assertEqual([learned.candidates(learned.read(*row)) for row in (
            ("AR - SKY NEWS LQ", "ARABIC"), ("UK - SKY NEWS", "UK"))],
            [("Sky.News.Arabia.Arabic.sa",), ("Sky.News.HD.uk",)])

    def test_a_call_sign_tells_a_neighbours_station(self):
        for epg_id, station in {
            "CHEK-DT.us_locals1": ("ca", "chek"), "XEWT-TDT.us_locals1": ("mx", "xewt"),
            "XHAQ-TDT.us_locals1": ("mx", "xhaq"), "KDBC-DT.us_locals1": None, "WCVB-DT2.us_locals1": None, "CHEK-DT.ca2": None,
        }.items():
            with self.subTest(guide=epg_id):
                self.assertEqual(station_names.across_the_border(epg_id), station)

    def test_main_channels_by_the_names_that_lists_have(self):
        """Main channels of a country that no rule could find, seen when about 4,000 names of 44 countries were tried."""
        found = {
            "RTLZWEI.de": "DE: RTL 2 HD", "ONE.de": "DE: ONE HD", "SWR.Baden-Württemberg.de": "DE: SWR HD",
            "BR.Fernsehen.Süd.de": "DE: BR FERNSEHEN", "ProSieben.MAXX.de": "DE: PRO7 MAXX", "5.uk": "UK: 5 HD",
            "TCM.Cinéma.fr": "FR: TCM", "13ème.Rue.fr": "FR: 13 RUE", "La.1.es": "ES: TVE 1", "20.Mediaset.it": "IT: 20 HD",
            "TVCine.TOP.HD.pt": "PT: TVCINE 1", "TVP.3.Łódź.pl": "PL: TVP LODZ", "Polsat.JimJam.pl": "PL: JIMJAM",
            "360.tr": "TR: 360 HD", "ANT1.gr": "GR: ANTENNA TV", "SLO.1.si": "SI: TV SLOVENIJA 1", "N1.HD.(RS).rs": "RS: N1 SRBIJA",
            "BN.HD.(BIH).ba": "BA: BN TV", "bTV.Story.bg": "BG: BTV LADY", "VTM.2.be": "BE: Q2", "Jednotka.HD.sk": "SK: STV 1",
            "Canal.9.de.México.(XEQ-TDT).mx": "MX: NU9VE", "Canal.15.(Digital.Quince.Telemicro).(República.Dominicana).do": "DO: DIGITAL 15",
            "CANAL.12.HD.uy": "UY: TELEDOCE", "L1.TV.nl": "NL: L1MBURG TV", "SAT.1.ch": "CH: SAT.1 SCHWEIZ",
        }
        rows = [(name, "REPUBLICA DOMINICANA" if name.startswith("DO:") else "EUROPE") for name in found.values()]
        with second_guide_source.with_its_countries():
            learned = profile.ListProfile(rows, profile.GuideCatalog.from_ids((*found, "TCM.Anglais.fr", "ProSieben.de", "SAT.1.de")))
            for (epg_id, name), row in zip(found.items(), rows):
                with self.subTest(channel=name):
                    self.assertEqual(learned.candidates(learned.read(*row)), (epg_id,))

    def test_supersport_is_listed_as_ss_in_africa(self):
        """And Britain's "SS" is Sky Sports."""
        listed = ("SS.Variety.1.za", "SS.Variety.1.ng", "[230].SS.Variety.1.ke", "SS.Football.ng", "SuperSport.1.al")
        with second_guide_source.with_its_countries():
            catalog = profile.GuideCatalog.from_ids(listed)
            for name, category, found in (
                    ("ZA: SUPERSPORT VARIETY 1", "SOUTH AFRICA", "SS.Variety.1.za"), ("NG: SUPERSPORT VARIETY 1", "NIGERIA", "SS.Variety.1.ng"),
                    ("UK - SUPERSPORT VARIETY 1 HD", "|UK| SPORTS", "SS.Variety.1.za"), ("UK - SS VARIETY 1", "|UK| SPORTS", ""),
                    ("NG: SUPERSPORT FOOTBALL", "NIGERIA", "SS.Football.ng"), ("AL: SUPERSPORT 1", "ALBANIA", "SuperSport.1.al")):
                with self.subTest(name=name):
                    learned = profile.ListProfile([(name, category)], catalog)
                    self.assertEqual(next(iter(learned.candidates(learned.read(name, category))), ""), found)

    def test_multimedios_has_other_programmes_in_each_city(self):
        """Altamira's Canal 6 makes its own news and shows in Tampico; a list that names no city may mean Monterrey's."""
        rows = [(f"(MX) Canal 6{city}", "Latin") for city in (" (Ecatepec)", " (METRO)", " (Altamira)", " (Monterrey)", "")]
        learned = profile.ListProfile(rows, profile.GuideCatalog.from_ids(("Canal.6.CDMX.mx", "Canal.5.de.México.(XHGC).mx")))
        self.assertEqual([learned.candidates(learned.read(*row)) for row in rows], [("Canal.6.CDMX.mx",)] * 2 + [()] * 3)

    def test_nu9ve_in_the_cities_with_mexico_citys_clock(self):
        catalog = profile.GuideCatalog.from_ids(("Canal.9.de.México.(XEQ-TDT).mx", "Canal.5.de.México.(XHGC).mx"))
        rows = [(f"MX - Nu9ve ({city})", "MEXICO") for city in ("Guadalajara", "Monterrey", "Mexicali", "Cancun")]
        learned = profile.ListProfile(rows, catalog)
        self.assertEqual([learned.candidates(learned.read(*row)) for row in rows], [
            ("Canal.9.de.México.(XEQ-TDT).mx",), ("Canal.9.de.México.(XEQ-TDT).mx",), (), ()])

    def test_a_city_that_a_list_puts_behind_every_channel_still_counts_for_a_network(self):
        """"Golden (Tijuana)" has the country's hours and needs no city; "Las Estrellas (Tijuana)" comes two hours later."""
        others = ("Golden", "Golden Edge", "De Película", "Unicable", "Distrito Comedia", "Bandamax", "TLNovelas", "Ritmoson",
                  "Telehit", "Telehit Urbano")
        country, later = "Canal.2.de.México.(Canal.Las.Estrellas.-.XEW).mx", "Canal.de.las.Estrellas.-2.Horas.-.México.(XEW).mx"
        catalog = profile.GuideCatalog.from_ids(
            (*(name.replace(" ", ".") + ".mx" for name in others), country, later, "Canal.6.CDMX.mx", "El.Nu9ve.mx"))
        rows = [(f"(MX) {name} ({city})", "Latin") for city in ("Tijuana", "METRO", "Altamira")
                for name in (*others, "Las Estrellas", "Canal 6", "Nu9ve")]
        learned = profile.ListProfile(rows, catalog)
        found = {name: learned.candidates(learned.read(name, folder)) for name, folder in rows}
        self.assertEqual(found["(MX) Golden (Tijuana)"], ("Golden.mx",))
        self.assertEqual([found[f"(MX) Las Estrellas ({city})"] for city in ("Tijuana", "METRO", "Altamira")],
                         [(later,), (country,), (country,)])
        self.assertEqual([found[f"(MX) Canal 6 ({city})"] for city in ("Tijuana", "METRO", "Altamira")],
                         [(), ("Canal.6.CDMX.mx",), ()])
        self.assertEqual([found[f"(MX) Nu9ve ({city})"] for city in ("Tijuana", "METRO", "Altamira")],
                         [(), ("El.Nu9ve.mx",), ("El.Nu9ve.mx",)])  # nobody lists the edition of Tijuana

    def test_a_channel_with_one_feed_for_south_east_asia(self):
        """A country without a listing of its own takes a neighbour's, and its own one comes first.

        But Vietnam's stand at a wrong hour. A listing in English goes before one with Chinese titles.
        """
        listed = ("AXN.sg", "AXN.ph", "AXN.ro", "Cartoon.Network.my", "Cartoon.Network.uk", "TLC.my", "HISTORY.ph",
                  "DMAX.vn", "DMAX.CJK.hk", "DMAX.English.hk", "Animal.Plannet.HD.vn", "Animal.Planet.sg", "DW-HD.vn",
                  "DW.English.sg", "VTV1.vn")
        with second_guide_source.with_its_countries():
            catalog = profile.GuideCatalog.from_ids(listed)
            for name, category, guides in (
                    ("TH: AXN HD", "THAILAND", ("AXN.sg", "AXN.ph")), ("PH: AXN", "PHILIPPINES", ("AXN.ph", "AXN.sg")),
                    ("VN: AXN ASIA", "VIETNAM", ("AXN.sg", "AXN.ph")), ("VN: HISTORY CHANNEL", "VIETNAM", ("HISTORY.ph",)),
                    ("MY: DMAX", "MALAYSIA", ("DMAX.English.hk", "DMAX.CJK.hk")), ("VN: DMAX", "VIETNAM", (
                        "DMAX.English.hk", "DMAX.CJK.hk")), ("VN: ANIMAL PLANET", "VIETNAM", ("Animal.Planet.sg",)),
                    ("VN: DW", "VIETNAM", ("DW.English.sg",)), ("VN: VTV1", "VIETNAM", ("VTV1.vn",)),
                    ("TW: CARTOON NETWORK", "TAIWAN", ()),  # has programmes of its own there
                    ("ID: TLC", "INDONESIA", ()), ("JP: AXN", "JAPAN", ()), ("DE: AXN", "GERMANY", ())):
                with self.subTest(name=name):
                    learned = profile.ListProfile([(name, category)], catalog)
                    self.assertEqual(learned.candidates(learned.read(name, category)), guides)


if __name__ == "__main__":
    unittest.main()
