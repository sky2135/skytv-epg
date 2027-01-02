from __future__ import annotations

import csv
import itertools
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import auto_match_inventory as automatch
import build_epg_streaming as builder
import guide_repair
import provider_list_profile
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

NOW = 1_800_000_000
HOUR = 3600
STATIONS = ("KHQA-DT", "KHQA-DT2", "KYUR-DT", "KTVB-DT", "WPLG-DT")
CATALOG = tuple(f"{station}.us_locals1" for station in STATIONS) + (
    "CNN.uk", "CNN.HD.uk", "TV6.lv", "TV6.lt", "Sky.Drama.HD.uk", "Sky.Comedy.HD.uk", "Kanal.D.tr",
    "Rai.1.it", "Rai.1.HD.it", "Rai.2.it", "Canale.5.it", "Italia.1.it",
)


def networks_of(stations=12):
    """Guides of so many ABC and CBS stations, with what only their network shows."""
    abc = {"Good Morning America", "General Hospital", "Nightline", "Local News"}
    cbs = {"CBS Mornings", "The Price Is Right", "Let's Make a Deal", "Local News"}
    titles = {f"A{number}": abc for number in range(stations)} | {f"C{number}": cbs for number in range(stations)}
    return [(guide, "abc" if guide[0] == "A" else "cbs") for guide in titles], titles


class LearnedNetworkTests(unittest.TestCase):
    def test_a_guide_shows_the_network_whose_own_programmes_it_lists(self):
        claims, titles = networks_of()
        titles |= {"second": titles["A1"], "local": {"Local News", "Paid Programming"},
                   "both": titles["A1"] | titles["C1"]}
        networks, recognised = guide_repair.learn_networks(claims, titles)
        self.assertEqual((networks["C3"], networks["second"]), ("cbs", "abc"))
        self.assertFalse({"local", "both"} & set(networks))
        self.assertEqual(recognised, {"abc", "cbs"})

    def test_a_network_is_recognised_although_some_stations_have_left_it(self):
        claims, titles = networks_of()
        for number in range(2):
            titles[f"A{number}"] = {"Local News", "Old Series"}
        networks, recognised = guide_repair.learn_networks(claims, titles)
        self.assertIn("abc", recognised)
        self.assertNotIn("A0", networks)
        for number in range(2, 4):  # and two more list only one of its programmes
            titles[f"A{number}"] = {"Local News", "Nightline"}
        self.assertNotIn("abc", guide_repair.learn_networks(claims, titles)[1])

    def test_a_few_wrong_names_teach_nothing(self):
        claims, titles = networks_of()
        claims[0] = ("A0", "cbs")
        claims.append(("A1", "cbs"))  # named after both, so it counts for neither
        networks, _ = guide_repair.learn_networks(claims, titles)
        self.assertEqual((networks["A0"], networks["A1"]), ("abc", "abc"))


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = builder.create_database(Path(self.temp.name) / "test.sqlite")
        self.addCleanup(self.db.close)
        self.catalog = CATALOG
        self.streams = itertools.count(1)

    def schedule(self, channel, titles=("Morning", "Noon", "Evening"), source="epgshare01", hours=6):
        self.db.executemany(
            "INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)",
            [(source, channel, NOW - HOUR + index * hours * HOUR, NOW - HOUR + (index + 1) * hours * HOUR,
              title, "", "", "[]", 0, "{}") for index, title in enumerate(titles)])

    def row(self, name, epg_id="", source="panel", category="UK | General"):
        placeholder = not epg_id
        raw = _mapping_row(
            server_id="server_2", stream_id=str(next(self.streams)), channel_name=name,
            category_name=category, epg_id=epg_id or "Generic.Dummy.us",
            source="dummy" if placeholder else source,
            epg_feed="DUMMY_CHANNELS" if placeholder else "PANEL" if source == "panel" else "ALL_SOURCES1")
        raw["action"] = "AUTO_DUMMY" if placeholder else "KEEP_PANEL" if source == "panel" else "AUTO_EPGSHARE"
        return raw

    def repair(self, *raws, names=provider_list_profile.NO_NAMES):
        rows = builder.parse_mapping_csv(_mapping_bytes(list(raws)), {"server_2"}, require_enabled_servers=False)
        finders = builder.guide_finders(rows, self.catalog, names)
        output, counts = builder.apply_guide_repairs(rows, self.db, finders=finders, now_epoch=NOW)
        return [("" if row.uses_local_synthetic else row.schedule_channel_key) for row in output], counts, output

    def italian(self):
        """Enough of a list to learn that IT stands for Italy."""
        return [self.row(f"IT: {name}", guide, "epgshare01", "ITALY")
                for name, guide in (("Rai 2", "Rai.2.it"), ("Canale 5", "Canale.5.it"), ("Italia 1", "Italia.1.it"))]

    def test_an_empty_provider_guide_gives_way_to_the_same_channel(self):
        for guide in ("Rai.1.HD.it", "Rai.2.it", "Canale.5.it", "Italia.1.it"):
            self.schedule(guide)
        guides, counts, output = self.repair(self.row("IT: Rai 1", "Rai1.it", category="ITALY"), *self.italian())
        self.assertEqual(guides[0], "Rai.1.HD.it")
        self.assertEqual(counts, {"server_2": {"own-country-same-name": 1}})
        self.assertEqual(output[0].metadata_evidence["guideConnection"]["replacedGuide"], "PANEL::Rai1.it")

    def test_a_working_provider_guide_stays(self):
        self.schedule("Rai.1.HD.it")
        self.schedule("Rai1.it", source="panel:server_2")
        guides, counts, _ = self.repair(self.row("IT: Rai 1", "Rai1.it", category="ITALY"), *self.italian())
        self.assertEqual((guides[0], counts), ("Rai1.it", {}))

    def test_a_listing_that_the_source_calls_something_else_now(self):
        """Of India's two listings the one with titles in Latin letters, if both show the same."""
        self.catalog = (*CATALOG, "SET.HD.in", "SET.in")
        titles = ("Morning News", "Debate", "Headlines", "Weather", "Sports News", "Evening News", "Late News")
        self.schedule("SET.HD.in", ("सुबह की खबरें", "बहस", "सुर्खियां", "मौसम", "खेल समाचार", "शाम की खबरें", "रात की खबरें"))
        sony = self.row("IN: SONY HD", "Sony.Entertainment.Television.in", "epgshare01", "INDIAN SD")
        names = provider_list_profile.TodaysNames(
            {("in", ("sony", "entertainment", "tv")): provider_list_profile.TodaysName((), True, (("set",),))})
        self.assertEqual(self.repair(sony, names=names)[0], ["SET.HD.in"])
        self.schedule("SET.in", titles)
        guides, counts, _ = self.repair(sony, names=names)
        self.assertEqual((guides, counts), (["SET.in"], {"server_2": {"renamed-channel": 1}}))
        self.assertEqual(self.repair(sony)[0], ["Sony.Entertainment.Television.in"])

    def test_a_team_that_plays_next_week_has_a_guide(self):
        until_then = ["Next game: Buffalo Bills at Miami Dolphins at 01/03/2027 01:00 PM EST"] * 28
        self.schedule("NFL-BuffaloBills.us", [*until_then, "Buffalo Bills at Miami Dolphins"])
        self.schedule("NFL-ChicagoBears.us", until_then)  # says nothing else, ever
        self.assertEqual(builder.usable_epgshare_schedule_ids(
            self.db, ("NFL-BuffaloBills.us", "NFL-ChicagoBears.us"), now_epoch=NOW), {"NFL-BuffaloBills.us"})

    def test_another_countrys_guide_under_the_same_name_is_no_help(self):
        self.schedule("TV6.lv")
        self.assertEqual(self.repair(self.row("LT - TV6", "TV6.lv", "epgshare01", "LITHUANIA"))[0], ["TV6.lv"])
        self.assertEqual(self.repair(self.row("LT - TV6", "TV6.lt", category="LITHUANIA"))[0], ["TV6.lt"])

    def test_a_film_channel_takes_the_short_name_only_when_that_shows_films(self):
        self.schedule("Sky.Drama.HD.uk", ("A Film", "Second Film", "Third Film", "Fourth Film"), hours=2)
        self.schedule("Sky.Comedy.HD.uk", [f"Episode {number}" for number in range(20)], hours=0.5)
        rows = [self.row(f"UK: SKY CINEMA {name}", category="UK | MOVIES") for name in ("DRAMA", "COMEDY")]
        self.assertEqual(self.repair(*rows)[0], ["Sky.Drama.HD.uk", ""])

    def stations(self):
        """KHQA is CBS and its second channel ABC; KYUR is ABC; WPLG lost ABC."""
        claims, titles = networks_of()
        network = dict(claims)
        known = []
        for guide, shown in titles.items():
            sign = "W" + ("A" if network[guide] == "abc" else "C") + "XYZQJKVBGHM"[int(guide[1:]) % 11] + (
                "B" if int(guide[1:]) < 11 else "C")
            known.append((sign, network[guide]))
            self.schedule(f"{sign}-DT.us_locals1", sorted(shown))
        self.catalog = CATALOG + tuple(f"{sign}-DT.us_locals1" for sign, _ in known)
        for station, shown in (("KHQA-DT", titles["C1"]), ("KHQA-DT2", titles["A1"]), ("KYUR-DT", titles["A1"]),
                               ("KTVB-DT", {"Idaho News", "Quiz", "Boise Today"}),
                               ("WPLG-DT", {"Miami News", "Talk", "Weather"})):
            self.schedule(f"{station}.us_locals1", sorted(shown))
        return [self.row(f"US {network.upper()} ({sign})", f"{sign}-DT.us_locals1", "epgshare01", "US | Locals")
                for sign, network in known]

    def test_a_station_shows_the_network_in_its_name(self):
        other_stations = self.stations()
        guides, counts, output = self.repair(*(
            self.row(name, station and f"{station}.us_locals1", "epgshare01", "US | Locals") for name, station in (
                ("US ABC 7 (KHQA) Quincy", "KHQA-DT"), ("US CBS 7 (KHQA) Quincy", "KHQA-DT"),
                ("US CW 13 (KYUR) Anchorage", "KYUR-DT"), ("US ABC 13 (KYUR) Anchorage", "KYUR-DT"),
                ("US NBC 7 (KTVB) Boise", "KYUR-DT"), ("US ABC 10 (WPLG) Miami", "WPLG-DT"),
                ("US ABC 10 (WPLG) Miami HD", ""),
            )), *other_stations)
        self.assertEqual(guides[:7], [
            "KHQA-DT2.us_locals1",   # the station's other channel carries ABC
            "KHQA-DT.us_locals1",
            "",                      # ABC's programmes, and the list has KYUR's own row
            "KYUR-DT.us_locals1",
            "KTVB-DT.us_locals1",    # another station's guide
            "WPLG-DT.us_locals1",    # no longer ABC, but still this station
            "",                      # so it isn't given to a new row either
        ])
        self.assertEqual(output[2].runtime_synthetic_reason, builder.SISTER_GUIDE_RUNTIME_REASON)
        self.assertEqual(counts, {"server_2": {"none-for-this-network": 1, "other-station": 2}})


    def locals(self, **titles):
        """The guides of these stations; each shows programmes of its own unless it is said which."""
        self.catalog = (*CATALOG, "Court.TV.us2", "COZI.TV.us2", "Me.TV.Network.us2",
                        *(f"{sign}-DT.us_locals1" for sign in titles))
        for sign, shown in titles.items():
            self.schedule(f"{sign}-DT.us_locals1", shown or (f"{sign} News", f"{sign} Talk", f"{sign} Weather"))

    def test_a_station_is_known_by_its_city_or_by_its_call_sign_alone(self):
        self.locals(KTVI=(), WJBK=(), WHDH=(), KPLC=(), WGN=(), WAVE=(), WKRC=())
        self.schedule("WJBK.us", source="panel:server_2")
        self.schedule("KPLC.us", source="panel:server_2")
        self.schedule("loc.CBS (WKRC) Cincinnati, OH", source="panel:server_2")
        names = {
            "US FOX 2 (KTVI) St. Louis, MO": "KTVI-DT.us_locals1",
            "US FOX 2 (WJBK) Detroit, MI": "WJBK-DT.us_locals1",
            "US WAVE (WAVE) Louisville": "WAVE-DT.us_locals1",
        }
        guides, counts, _ = self.repair(
            *(self.row(name, guide, "epgshare01", "US | Locals") for name, guide in names.items()),
            self.row("USA - FOX 2 SAINT LOUIS", "WJBK.us", category="US | FOX"),
            self.row("USA - 7NEWS BOSTON (WHDH)", "KPLC.us", category="US | NEWS"),
            self.row("CA: WGN 9", category="CA | Canada"),
            self.row("US FOX 2 SAINT LOUIS HD", category="US | FOX"),
            self.row("US WAVE TV", category="US | Music"),                 # not the station WAVE
            self.row("UK: WGN", category="UK | General"),                  # call signs are America's
            self.row("USA - CBS 12 CINCINNATI (WXYZ)", "loc.CBS (WKRC) Cincinnati, OH", category="US | CBS"),
        )
        self.assertEqual(guides[3:], [
            "KTVI-DT.us_locals1", "WHDH-DT.us_locals1", "WGN-DT.us_locals1", "KTVI-DT.us_locals1", "", "",
            "loc.CBS (WKRC) Cincinnati, OH"])
        self.assertEqual(counts, {"server_2": {"other-station": 2, "own-call-sign": 2}})

    def test_a_station_by_its_network_and_city_without_a_channel_number(self):
        """The call signs come from the other names; New York's Telemundo is at home in Norwalk."""
        self.locals(WSCV=(), WNJU=(), KSTS=(), WXTV=(), KDTV=(), KLKN=(), WHUT=(), WLTV=(), WTTG=())
        for name, sign in {
            "US Telemundo 51 (WSCV) Miami": "WSCV", "US Telemundo (WNJU) Norwalk": "WNJU",
            "US Telemundo 48 (KSTS) San Jose": "KSTS", "US Univision 41 (WXTV) New York": "WXTV",
            "US Univision 14 (KDTV) San Francisco": "KDTV", "US ion Mystery (KLKN)": "KLKN",
            "US PBS 32 (WHUT) Washington DC": "WHUT", "US Univision 23 (WLTV) Miami": "WLTV",
            "US FOX 5 News (WTTG)": "WTTG",
        }.items():
            self.named = {**getattr(self, "named", {}), name: f"{sign}-DT.us_locals1"}
        wanted = {
            "LAT - TELEMUNDO MIAMI UHD": "WSCV-DT.us_locals1", "LAT - TELEMUNDO NEW YORK UHD": "WNJU-DT.us_locals1",
            "LAT - TELEMUNDO SAN FRANSISCO UHD": "KSTS-DT.us_locals1", "LAT - UNIVISION NEW YORK UHD": "WXTV-DT.us_locals1",
            "LAT - UNIVISION FORT LAUDERDALE UHD": "WLTV-DT.us_locals1",
            "LAT - UNIVISION HOUSTON UHD": "",    # no name says which station that is
            "LAT - ION MYSTERY": "",              # no city
            "LAT - PBS WASHINGTON DC": "",        # it has two
            "LAT - FOX NEWS": "",                 # another channel
            "PH - UNIVISION MIAMI": "",           # not in the Americas
        }
        guides, _, _ = self.repair(
            *(self.row(name, guide, "epgshare01", "US | Locals") for name, guide in self.named.items()),
            *(self.row(name, category="|SA| LATINO") for name in wanted))
        self.assertEqual(dict(zip(wanted, guides[len(self.named):])), wanted)

    def test_a_neighbours_station_by_its_call_sign(self):
        self.catalog = (*CATALOG, "CHOT-DT.ca2", "CHOT-DT.us_locals1", "CITY-DT.ca2", "XHIJ-TDT.us_locals1",
                        "XHILA-TDT.us_locals1", "Discovery.Channel.ca2")
        for guide in self.catalog[len(CATALOG):]:
            self.schedule(guide)
        guides, counts, _ = self.repair(*(
            self.row(name, category=category) for name, category in (
                ("CA: TVA Hull (CHOT)", "CANADA | TV"),
                ("MX: 44 XHIJ TV Juarez (Camargo)", "MEXICO"),
                ("MX: Canal 66 XHILA TV Delay -2 hr (Mexicali)", "MEXICO"),   # the same programmes, but later
                ("CA: Discovery CITY (FHD)", "CANADA | TV"),                       # no call sign without brackets
                ("UK: CHOT (CHOT)", "UK | General"),
            )))
        self.assertEqual(guides, ["CHOT-DT.ca2", "XHIJ-TDT.us_locals1", "", "", ""])
        self.assertEqual(counts, {"server_2": {"own-call-sign": 2}})

    def test_a_small_network_on_a_station_shows_its_own_programmes(self):
        westerns = ("Bonanza", "Gunsmoke", "Wagon Train", "Maverick")
        self.locals(KSWB=(), WYFF=(), KYAZ=(*reversed(westerns), "Local News"), KSHB=(), KSMO=())
        self.schedule("Court.TV.us2", ("Trial", "Verdict", "Judge"))
        self.schedule("COZI.TV.us2", ("The Nanny", "Frasier", "Little House"))
        self.schedule("Me.TV.Network.us2", westerns)
        guides, counts, _ = self.repair(*(
            self.row(name, station and f"{station}-DT.us_locals1", "epgshare01", "US | Locals")
            for name, station in (
                ("US Court TV (KSWB) San Diego", "KSWB"),
                ("US MeTV (WYFF)", "WYFF"),
                ("US MeTV 51 (KYAZ) Houston", "KYAZ"),       # the network itself, at Houston's hours
                ("US Cozi (KSHB-DT2) Kansas City", ""),
                ("US IND (KSMO-DT1) Kansas City", ""),        # no network, but the main channel by its number
                ("US NBC 4 (WYFF) Greenville", "WYFF"),
            )))
        self.assertEqual(guides, [
            "Court.TV.us2", "Me.TV.Network.us2", "KYAZ-DT.us_locals1", "COZI.TV.us2", "KSMO-DT.us_locals1",
            "WYFF-DT.us_locals1"])
        self.assertEqual(counts, {"server_2": {"network-on-a-station": 3, "own-call-sign": 1}})


class WrittenDownStationTests(unittest.TestCase):
    """``config/american_stations.csv``, for a list that names few call signs or none."""

    setUp, schedule, row, repair, locals = (
        BuilderTests.setUp, BuilderTests.schedule, BuilderTests.row, BuilderTests.repair, BuilderTests.locals)

    def guides(self, **names):
        """What rows with these names get: {name: guide without its ending}."""
        found, _, _ = self.repair(*(self.row(name, category=category) for name, category in names["rows"]))
        return [guide.removesuffix(".us_locals1") for guide in found]

    def test_a_station_by_its_network_and_city(self):
        self.locals(WABC=(), KABC=(), WSB=(), WNBC=())
        self.assertEqual(self.guides(rows=(
            ("US: ABC 7 NEW YORK", "USA"), ("US: ABC LOS ANGELES HD", "USA"), ("US: NBC 4 NEW YORK NY", "USA"),
            ("US: ABC 7 BOISE", "USA"), ("UK: ABC NEW YORK", "UK | General"))),
            ["WABC-DT", "KABC-DT", "WNBC-DT", "", ""])

    def test_a_city_in_mexico_that_receives_an_american_station(self):
        """"Aereo" is over the air. Victoria is in Texas, too, and its stations are not meant."""
        self.locals(KGTV=(), KGUN=(), KFOX=(), KYMA=(), KAVU=())
        self.assertEqual(self.guides(rows=(
            ("(MX) (IZ) ABC Aereo (Tijuana)", "Mexico"), ("(MX) (IZ) ABC Channel 9 Tucson (Nogales)", "Mexico"),
            ("(MX) (IZ) Fox Aire HD (Ciudad Juarez)", "Mexico"), ("(MX) (IZ) NBC Aereo (Mexicali)", "Mexico"),
            ("(MX) (IZ) ABC (Victoria)", "Mexico"), ("(MX) (IZ) Azteca Uno (Tijuana)", "Mexico"))),
            ["KGTV-DT", "KGUN-DT", "KFOX-DT", "KYMA-DT", "", ""])

    def test_public_television_under_the_name_of_its_state(self):
        self.locals(KETS=(), WDSE=(), WUNC=(), WNPT=(), WBRA=(), KUSD=(), WETA=())
        self.assertEqual(self.guides(rows=(
            ("US PBS Arkansas", "US | Locals"), ("PBS North Duluth", "US | Locals"), ("US: PBS North Carolina", "USA"),
            ("US: PBS Nashville Public Television", "USA"), ("US: Blue Ridge PBS Roanoke", "USA"),
            ("US: PBS Kids", "USA"), ("UK: PBS America", "UK | Documentary"), ("US: PBS Atlantis", "USA"))),
            ["KETS-DT", "WDSE-DT", "WUNC-DT", "WNPT-DT", "WBRA-DT", "", "", ""])

    def test_the_lists_own_names_go_first_unless_the_programmes_speak_against_them(self):
        abc = ("Good Morning America", "General Hospital", "Nightline")
        signs = [sign for sign, network in guide_repair.claims_written_down().items() if network == "abc"][:12]
        self.locals(**dict.fromkeys((*signs, "WABC"), abc), WXXA=())
        found, _, _ = self.repair(
            self.row("US: ABC 7 NEW YORK (WXXA)", category="USA"), self.row("US: ABC 7 NEW YORK HD", category="USA"))
        self.assertEqual(found[1], "WABC-DT.us_locals1")

    def test_one_call_sign_among_other_words(self):
        self.locals(KTLA=(), KNSN=(), KVDA=(), KYAZ=(), WAVE=())
        self.assertEqual(self.guides(rows=(
            ("US: KTLA 5 Los Angeles", "USA"), ("US: Reno, NV KNSN IND 21", "USA"), ("US: NBC (KVDA) Telemundo", "USA"),
            ("US: Court TV KYAZ", "USA"), ("US: WAVE Music", "USA"), ("UK: KTLA 5 Los Angeles", "UK | General"))),
            ["KTLA-DT", "KNSN-DT", "KVDA-DT", "", "", ""])

    def test_a_list_with_a_single_station_knows_what_the_networks_show(self):
        """Learned from the stations of the table, so a list of twelve names reads like one of ten thousand."""
        shows = {"abc": ("Good Morning America", "General Hospital", "Nightline", "Judge"),
                 "cbs": ("CBS Mornings", "The Talk", "Evening News", "Quiz"),
                 "cw": ("All American", "Judge", "Quiz")}  # mostly what other networks' stations show as well
        signs = {network: [] for network in shows}
        for sign, network in guide_repair.claims_written_down().items():
            if network in shows and len(signs[network]) < 12 and sign != "WEWS":
                signs[network].append(sign)
        self.locals(**{sign: shows[network] for network, mine in signs.items() for sign in mine}, WEWS=shows["cbs"])
        rows = builder.parse_mapping_csv(
            _mapping_bytes([self.row("US: ABC 5 CLEVELAND", category="USA")]), {"server_2"}, require_enabled_servers=False)
        finders = builder.guide_finders(rows, self.catalog)
        shown = builder.learn_station_networks(rows, self.db, finders)
        for network in ("abc", "cbs"):
            self.assertEqual({shown["epgshare01", f"{sign}-DT.us_locals1"] for sign in signs[network]}, {network})
        self.assertEqual(finders["server_2"].recognised, {"abc", "cbs"})
        # Cleveland's station shows CBS now, so a channel called ABC doesn't get its guide.
        self.assertEqual(shown["epgshare01", "WEWS-DT.us_locals1"], "cbs")
        self.assertEqual(builder.apply_guide_repairs(rows, self.db, finders=finders, now_epoch=NOW)[1], {})

    def test_the_table_can_be_read(self):
        with guide_repair.WRITTEN_DOWN.open(encoding="utf-8", newline="") as table:
            rows = [tuple(row.values()) for row in csv.DictReader(table)]
        self.assertEqual(len(rows), len({row[:3] for row in rows}))
        for network, number, city, sign in rows:
            with self.subTest(network=network, city=city):
                self.assertIn(network, {"abc", "cbs", "cw", "fox", "ion", "my", "nbc", "pbs", "telemundo", "unimas", "univision"})
                self.assertRegex(f"{number}|{city}|{sign}", r"^\d{0,2}\|[a-z0-9 ]+\|[KW][A-Z]{2,3}$")

    def test_a_number_may_be_left_out_unless_two_cities_have_that_name(self):
        found = guide_repair.written_down()
        self.assertEqual((found["abc", "7", "newyork"], found["abc", "", "newyork"]), ("WABC", "WABC"))
        self.assertEqual((found["abc", "2", "portland"], found["abc", "8", "portland"]), ("KATU", "WMTW"))  # Oregon, Maine
        self.assertNotIn(("abc", "", "portland"), found)


class ReserveTests(unittest.TestCase):
    def test_every_guide_a_repair_may_want_is_reserved(self):
        base = {"server_id": "server_2", "enabled": "TRUE", "category_name": "US | Locals"}
        reserved = automatch.learned_list_connection_ids([
            {**base, "channel_name": "US ABC 7 (KHQA) Quincy", "action": "AUTO_EPGSHARE",
             "epg_id": "KHQA-DT.us_locals1"},
            {**base, "channel_name": "UK: CNN", "category_name": "UK", "action": "KEEP_PANEL", "epg_id": "CNN.uk"},
            {**base, "channel_name": "UK: SKY CINEMA DRAMA", "category_name": "UK", "action": "AUTO_DUMMY"},
            {**base, "channel_name": "TR: Kanal D", "category_name": "TURKEY", "action": "MANUAL"},
            {**base, "channel_name": "US Court TV (KTVB)", "action": "AUTO_EPGSHARE", "epg_id": "KTVB-DT.us_locals1"},
        ], (*CATALOG, "Court.TV.us2"))
        self.assertEqual(reserved, {
            "KHQA-DT.us_locals1", "KHQA-DT2.us_locals1", "CNN.uk", "CNN.HD.uk", "Sky.Drama.HD.uk", "Court.TV.us2"})


    def test_both_stations_are_reserved_when_the_lists_and_the_table_disagree(self):
        """Only the programmes can tell which of them has the network now."""
        row = {"server_id": "server_2", "enabled": "TRUE", "category_name": "USA", "action": "AUTO_DUMMY"}
        reserved = automatch.learned_list_connection_ids([
            {**row, "channel_name": "US: ABC 7 NEW YORK (WPLG)"}, {**row, "channel_name": "US: ABC 7 NEW YORK HD"},
        ], (*CATALOG, "WABC-DT.us_locals1", "KABC-DT.us_locals1"))
        self.assertEqual(reserved, {"WPLG-DT.us_locals1", "WABC-DT.us_locals1"})


if __name__ == "__main__":
    unittest.main()
