"""The second guide source: which of its files are right, and which channels take a listing."""
from __future__ import annotations

import csv
import gzip
import io
import json
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
import provider_list_profile
import second_guide_source as second
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row
from tests.test_guide_times import HOUR, NOW, SHOWS, guide

PLAYS = [f"{show} at Home" for show in reversed(SHOWS)]


def stamp(at):
    return time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(at))


def xmltv(listings, *, late=0):
    """An XMLTV file of {ID: programmes}, ``late`` seconds after they are really on."""
    return ("<tv>" + "".join(f'<channel id="{own_id}"><display-name>{own_id}</display-name></channel>' for own_id in listings)
            + "".join(f'<programme start="{stamp(start + late)}" stop="{stamp(stop + late)}" channel="{own_id}">'
                      f"<title>{title}</title><desc>About it.</desc></programme>\r\n"
                      for own_id, rows in listings.items() for start, stop, title in rows) + "</tv>").encode()


def other(turn=0, *, count=60):
    """Another channel's programmes, others for each turn."""
    return guide(count=count, titles=[f"{play} {turn}" if turn else play for play in PLAYS])


class FileTests(unittest.TestCase):
    def test_names_are_written_like_the_present_source_writes_its_ids(self):
        found = second.read_names("ARYDigital.pk;ARY Digital.pk\r\n8kanal.ru;8  канал.RU\r\nbroken\r\n;.pk\r\n".encode(), "x")
        self.assertEqual({"ARY.Digital.pk": "ARYDigital.pk", "8.канал.ru": "8kanal.ru"},
                         {epg_id: listing.own_id for epg_id, listing in found.items()})

    def test_only_the_asked_listings_are_read(self):
        text = xmltv({"A&amp;E.us": guide(count=2), "B.us": guide(count=2)})
        found = second.read_listings(io.BytesIO(text), {"A&E.us"})
        self.assertEqual(["A&E.us"], list(found))
        self.assertEqual((NOW - 2 * HOUR, NOW - HOUR, guide()[0][2], b"<title>"), (*found["A&E.us"][0][:3], found["A&E.us"][0][3][:7]))

    def test_a_file_must_be_proven(self):
        right = [second.clock_error(guide(), [guide()])] * 3
        late = [second.clock_error(guide(late=1), [guide()])] * 3
        wrong = [second.clock_error(other(), [guide()])]
        self.assertEqual((0, {"compared": 4, "same": 3, "otherClock": 0, "other": 1}), second.file_clock([*right, *wrong]))
        self.assertEqual(-HOUR, second.file_clock([*late, *wrong])[0])
        self.assertIsNone(second.file_clock(right[:2])[0])
        # Translated titles and another edition's programmes are no fault, most of the file is.
        self.assertEqual(0, second.file_clock([*right, *wrong * 3])[0])
        self.assertIsNone(second.file_clock([*right, *wrong * 4])[0])
        # Serbia's file has several clocks.
        self.assertIsNone(second.file_clock([*right, late[0]])[0])
        self.assertIsNone(second.file_clock([])[0])


class JobTests(unittest.TestCase):
    """The day's work, with a site that has a right, a late and a wrong file."""

    KNOWN = ("Alfa", "Bravo", "Charlie", "Delta")

    def setUp(self):
        tables = ("_COUNTRY_WORDS", "_MARKET_ALIASES", "_AREA_WORDS", "_NO_FEED_WORDS", "_COUNTRY_INDEX", "_LABELS_BY_MARKET")
        for name in tables:
            patch = mock.patch.object(provider_list_profile, name, getattr(provider_list_profile, name))
            patch.start()
            self.addCleanup(patch.stop)
        provider_list_profile.read_more_countries(second.COUNTRY_WORDS, aliases=second.MARKET_ALIASES, areas=second.AREAS)
        self.asked = []

    def site(self, files, late=()):
        names = {country: {name: f"{name.replace(' ', '')}.{code}" for name in listings}
                 for country, (code, listings) in files.items()}

        def get(path, limit):
            self.asked.append(path)
            if path.endswith(".php"):
                return " ".join(f'<a href="https://www.open-epg.com/merged/{country}.xml.txt">' for country in files).encode()
            country = path.split("/")[2].split(".")[0]
            code, listings = files[country]
            if path.endswith(".txt"):
                return "\r\n".join(f"{own_id};{name}.{code}" for name, own_id in names[country].items()).encode()
            return gzip.compress(xmltv({names[country][name]: rows for name, rows in listings.items()},
                                       late=HOUR if country in late else 0))
        return get

    def build(self, channels, files, late=(), shared=None):
        shared = shared or {f"{name}.{code}": guide(count=60) for code in ("ru", "pl", "co") for name in self.KNOWN}
        with mock.patch("builtins.print"):
            choices, text = second.build(
                [second.Channel("server_3", str(number), *channel) for number, channel in enumerate(channels)],
                list(shared), lambda: io.BytesIO(xmltv(shared)), self.site(files, late), NOW)
        return choices, second.etree.fromstring(text)

    def test_channels_without_a_guide_take_the_listing_of_their_name(self):
        known = {name: guide(count=60) for name in self.KNOWN}
        channels = [("RUS - DOM KINO", "|EU| RUSSIA"), ("RUS - VIJU SERIAL FHD", "|EU| RUSSIA"),
                    ("PL - TELE LAS", "|EU| POLAND"), ("PL - TELE GORY", "|EU| POLAND"), ("PL - TELE RZEKA", "|EU| POLAND"),
                    ("RUS - ALFA", "|EU| RUSSIA", tuple(guide(count=80)))]
        choices, listings = self.build(channels, {
            "russia": ("ru", {**known, "Dom Kino": other(), "viju Serial": other(1), "Not Ours": other(2)}),
            "poland": ("pl", {**dict.fromkeys(known, other(3)), "Tele Las": other(4), "Tele Gory": other(5), "Tele Rzeka": other(6)})})
        # Poland's file shows other programmes than we know of its channels.
        self.assertEqual({"0": ["RUS - DOM KINO", "|EU| RUSSIA", "Dom.Kino.ru.openepg"],
                          "1": ["RUS - VIJU SERIAL FHD", "|EU| RUSSIA", "viju.Serial.ru.openepg"]}, choices["channels"]["server_3"])
        self.assertEqual((0, None), tuple(choices["files"][country]["movedSeconds"] for country in ("russia", "poland")))
        self.assertEqual({"Dom.Kino.ru.openepg", "viju.Serial.ru.openepg"}, {channel.get("id") for channel in listings.iter("channel")})
        self.assertEqual(stamp(NOW - 0), min(row.get("start") for row in listings.iter("programme")))
        self.assertEqual(len(self.asked), len(set(self.asked)))

    def test_a_file_that_is_an_hour_late_is_moved(self):
        known = {name: guide(count=60) for name in self.KNOWN}
        choices, listings = self.build(
            [("RUS - DOM KINO", "|EU| RUSSIA"), ("RUS - VIJU SERIAL", "|EU| RUSSIA")],
            {"russia": ("ru", {**known, "Dom Kino": other(), "viju Serial": other(1)})}, late=("russia",))
        self.assertEqual(-HOUR, choices["files"]["russia"]["movedSeconds"])
        self.assertEqual({(stamp(start), title) for start, stop, title in other() if stop > NOW}, {
            (row.get("start"), row.findtext("title")) for row in listings.iter("programme")
            if row.get("channel") == "Dom.Kino.ru.openepg"})

    def test_a_country_that_epgshare_writes_many_hours_late(self):
        """Vietnam's stands 13 hours late there, as "Bản tin 9h" shows. The site's is right."""
        def news(late=0):
            return [(start + late, stop + late, title if n % 5 else f"Bản tin {(start // HOUR + 7) % 24}h")
                    for n, (start, stop, title) in enumerate(guide(count=60))]

        shared = {f"{name}.vn": news(late=13 * HOUR) for name in self.KNOWN}
        shared["QuangNgaiTV2.vn"] = second.moved(other(2), 13 * HOUR)
        choices, listings = self.build(
            [("VN - CAN THO", "|AS| VIETNAM"), ("VN - TRA VINH", "|AS| VIETNAM"), ("VN - KON TUM", "|AS| VIETNAM")],
            {"vietnam": ("vn", {**{name: news() for name in self.KNOWN}, "Can Tho": other(), "Tra Vinh": other(1), "KonTum TV": other(2)})},
            shared=shared)
        self.assertEqual(0, choices["files"]["vietnam"]["movedSeconds"])
        self.assertEqual({"0", "1"}, set(choices["channels"]["server_3"]))  # Kon Tum has Quảng Ngãi's programmes
        self.assertIn(next((stamp(start), title) for start, _, title in other() if start >= NOW), {
            (row.get("start"), row.findtext("title")) for row in listings.iter("programme")})

    def test_a_listing_of_epgshare_that_stands_at_a_wrong_hour(self):
        """Lithuania's stood two hours early on 1 January 2027. The same channels elsewhere tell, and the site's is right."""
        shared = {f"{name}.{code}": guide(count=60, late=-2 if code == "lt" else 0)
                  for code in ("lt", "lv", "pl", "se") for name in self.KNOWN}
        shared["Kita.lt"] = second.moved(other(2), -2 * HOUR)
        choices, listings = self.build(
            [("LT - TV MAGIJA", "|EU| LITHUANIA"), ("LT - TV DZUKIJA", "|EU| LITHUANIA"), ("LT - TV ZARA", "|EU| LITHUANIA")],
            {"lithuania": ("lt", {**{name: guide(count=60) for name in self.KNOWN},
                                  "TV Magija": other(), "TV Dzukija": other(1), "TV Zara": other(2)})}, shared=shared)
        self.assertEqual({".lt": {"seconds": 2 * HOUR, "confirming": 4, "compared": 4, "right": []}}, choices["wrongHours"])
        self.assertEqual(0, choices["files"]["lithuania"]["movedSeconds"])
        self.assertEqual({"0", "1"}, set(choices["channels"]["server_3"]))  # TV Zara has Kita's programmes

    def test_each_websites_listings_in_a_file_have_their_own_clock(self):
        """What begins at the same hour was taken from the same website."""
        first = {name: guide(count=60) for name in self.KNOWN}
        second_site = {name: guide(first=-5, count=60, late=1) for name in ("Echo", "Foxtrot", "Golf")}
        shared = {f"{name}.pl": guide(first=-8, count=70) for name in (*first, *second_site)}
        channels = [("PL - TELE LAS", "|EU| POLAND"), ("PL - TELE GORY", "|EU| POLAND")]
        gory = [(start + HOUR, stop + HOUR, title) for start, stop, title in guide(first=-5, count=60, titles=PLAYS)]

        def build(**late):
            return self.build(channels, {"poland": ("pl", {**first, "Tele Las": other(1), "Tele Gory": gory, **second_site, **late})},
                              shared=shared)

        choices, listings = build()
        self.assertEqual({"0": 1, "-3600": 1}, choices["files"]["poland"]["clocks"])
        self.assertEqual({stamp(start) for start, stop, _ in guide(first=-5, count=60) if stop > NOW}, {
            row.get("start") for row in listings.iter("programme") if row.get("channel") == "Tele.Gory.pl.openepg"})
        # Two of three are not enough, and one that stands at another hour is no reason to take the file's.
        right = guide(first=-5, count=60)
        for late in ({"Golf": right}, {"Foxtrot": other(3), "Golf": other(4)}):
            self.assertEqual({"0"}, set(build(**late)[0]["channels"]["server_3"]))

    def test_the_name_in_other_countries_tells_when_enough_agree(self):
        known = {name: guide(count=60) for name in self.KNOWN}
        kids = guide(first=1, count=60, titles=[*SHOWS[20:], *SHOWS[:20]])
        for countries, moved in ((("fr", "de", "it"), 3 * HOUR), (("fr", "de"), None), (("fr",), 0)):
            shared = {f"{name}.tr": rows for name, rows in known.items()} | {f"Planeta.Kids.{code}": kids for code in countries}
            choices, _ = self.build([("TR - PLANETA KIDS", "|AS| TURKEY"), ("TR - TELE ADA", "|AS| TURKEY")], {
                "turkey": ("tr", {**known, "Planeta Kids": second.moved(kids, -3 * HOUR), "Tele Ada": other(1)})}, shared=shared)
            clocks = {"0": 2} if moved == 0 else {"0": 1} if moved is None else {"0": 1, str(moved): 1}
            self.assertEqual(clocks, choices["files"]["turkey"]["clocks"])

    def test_programmes_on_every_hour_prove_no_clock_without_titles(self):
        """Egypt's drama channels were two hours early, and in Arabic letters that fitted as well as the right hour."""
        names = ("Nahar Drama", "Cairo Drama", "Nile Drama")
        arabic = [(start, stop, "زلزال" if number % 2 else "بكار") for number, (start, stop, _) in enumerate(guide(count=60))]
        quarters = [(start + 900 * (number % 3), stop, title) for number, (start, stop, title) in enumerate(arabic)]
        for programmes, clocks in ((arabic, {}), (quarters, {"0": 2})):
            choices, _ = self.build([("EG - TELE NIL", "|AR| EGYPT"), ("EG - TELE ASWAN", "|AR| EGYPT")], {
                "egypt": ("eg", {**dict.fromkeys(names, programmes), "Tele Nil": other(1), "Tele Aswan": other(2)})},
                shared={f"{name}.ae": [(*times[:2], title) for times, (*_, title) in zip(programmes, guide(count=60))]
                        for name in names})
            self.assertEqual(clocks, choices["files"]["egypt"]["clocks"])

    def test_another_country_with_the_name_is_not_enough(self):
        known = {name: guide(count=60) for name in self.KNOWN}
        channels = [("LAT - TVC HD", "|AM| HONDURAS"), ("LAT - CANAL UNO", "|AM| COLOMBIA"), ("LAT - TELE ISLAS", "|AM| COLOMBIA")]
        choices, _ = self.build(channels, {"colombia": ("co", {**known, "TVC": other(), "Canal Uno": other(1), "Tele Islas": other(2)})})
        self.assertEqual({"1", "2"}, set(choices["channels"]["server_3"]))

    def test_a_listing_that_is_no_valid_xml_is_left_out(self):
        self.assertIn(b'channel="A.B.ru.openepg"', second.listing_text("A.B.ru", [(NOW, NOW + HOUR, "", b"<title>News</title>")], NOW))
        self.assertEqual(b"", second.listing_text("A.B.ru", [(NOW, NOW + HOUR, "", b"<title>Tom & Jerry</title>")], NOW))
        self.assertEqual(b"", second.listing_text("A.B.ru", [(NOW - HOUR, NOW, "", b"<title>News</title>")], NOW))

    def test_a_country_that_fails_does_not_stop_the_others(self):
        known = {name: guide(count=60) for name in self.KNOWN}
        channels = [("RUS - DOM KINO", "|EU| RUSSIA"), ("RUS - VIJU SERIAL", "|EU| RUSSIA"),
                    ("PL - TELE LAS", "|EU| POLAND"), ("PL - TELE GORY", "|EU| POLAND"),
                    ("LAT - CANAL UNO", "|AM| COLOMBIA"), ("LAT - TELE ISLAS", "|AM| COLOMBIA")]
        files = {"russia": ("ru", {**known, "Dom Kino": other(), "viju Serial": other(1)}),
                 "poland": ("pl", {**known, "Tele Las": other(), "Tele Gory": other(1)}),
                 "colombia": ("co", {**known, "Canal Uno": other(), "Tele Islas": other(1)})}
        whole = self.site(files)

        def get(path, limit):
            if path == "/merged/poland.xml.txt":
                raise OSError("The site did not send a file (status 503).")
            content = whole(path, limit)
            return content[:900] if path == "/files/colombia.xml.gz" else content
        with mock.patch.object(self, "site", return_value=get):
            choices, _ = self.build(channels, files)
        self.assertEqual((["russia"], {"0", "1"}), (list(choices["files"]), set(choices["channels"]["server_3"])))

    def test_channels_that_show_the_same_in_other_countries_prove_a_file(self):
        """EPGShare has none of the country's channels, but some of their names elsewhere."""
        named = {name: guide(count=60, titles=[*SHOWS[turn:], *SHOWS[:turn]])
                 for turn, name in enumerate(("Geo News", "Hum Pashto", "Aplus TV", "Wasaib"))}
        shared = {f"{name.replace(' ', '.')}.{code}": rows for name, rows in named.items() for code in ("uk", "ca2")}
        shared["Sindh.Star.uk"] = guide(count=60)  # another channel with the name, which proves nothing
        channels = [("PK - DUNYA MOVIES", "|AS| PAKISTAN"), ("PK - ARY DIGITAL", "|AS| PAKISTAN")]
        files = {"pakistan": ("pk", {**named, "Sindh Star": other(), "Dunya Movies": other(1), "ARY Digital": other(2)})}
        for late, moved in (((), 0), (("pakistan",), -HOUR)):
            choices, _ = self.build(channels, files, late, shared)
            self.assertEqual((moved, 4, 4), tuple(choices["files"]["pakistan"][key] for key in ("movedSeconds", "compared", "same")))
            self.assertEqual({"0", "1"}, set(choices["channels"]["server_3"]))
        del named["Hum Pashto"], named["Wasaib"]  # two are not enough
        shared = {epg_id: rows for epg_id, rows in shared.items() if epg_id.startswith(("Geo", "Aplus", "Sindh"))}
        self.assertEqual({}, self.build(channels, files, (), shared)[0]["channels"]["server_3"])

    def test_a_listing_with_another_channels_programmes_is_left_out(self):
        known = {name: guide(count=60) for name in self.KNOWN}
        channels = [(f"CA - {name}", "|AM| CANADA") for name in (
            "DISNEY XD", "COTTAGE LIFE", "MAKEFUL", "BNN BLOOMBERG", "FX", "BOOMERANG", "ICI ONTARIO", "FAMILY JR")]
        listings = {
            "Disney XD Canada": other(), "Cottage Life": other(),     # EPGShare calls these programmes Cottage Life's
            "Makeful": other(1), "BNN Bloomberg": other(1),           # and these BNN's
            "FX": other(2), "TESTE 7": other(2),                      # a name of the site alone proves nothing
            "Boomerang": other(3), "Cartoonito": other(3),            # one channel, renamed
            "ICI Ontario": other(4), "CBLFT": other(4),               # its station
            "Family Jr": guide(count=60, titles=["Botched"] * 9 + ["Talk"])}
        shared = {f"{name}.ca2": guide(count=60) for name in self.KNOWN} | {
            "Cottage.Life.HD.ca2": other(), "BNN.Bloomberg.ca2": other(1), "Cartoonito.uk": other(3), "CBLFT-DT.us_locals1": other(4),
            "E!.Entertainment.ca2": listings["Family Jr"], "Makeful.us2": guide(count=60)}
        choices, _ = self.build(channels, {"canada": ("ca", {**known, **listings})}, shared=shared)
        self.assertEqual({"BNN.Bloomberg.ca", "FX.ca", "Boomerang.ca", "ICI.Ontario.ca", "Cottage.Life.ca"},
                         {choice[2].removesuffix(".openepg") for choice in choices["channels"]["server_3"].values()})

    def wrong(self, twins, **countries):
        return second.wrong_listings({epg_id: "" for epg_id in twins} | countries, twins)

    def test_whose_programmes_a_listing_shows(self):
        self.assertEqual({"CGTN.us": "CCTV4-China.Central.TV.us2"}, self.wrong({
            "CGTN.us": ["CCTV4-China.Central.TV.us2"],
            "Destination.America.us": ["TLC.HD.(US).us2", "Destination.America.HD.us2"],  # both show it
            "Nat.Geo.be": ["National.Geographic.HD.be"], "GSNHD.us": ["Game.Show.Network.HD.us2"], "FX.pl": ["FOX.HD.pl"],
            "Daystar.us": ["WYDN-DT.us_locals1", "K17MJ-D.us"], "Abu.Dhabi.TV.ae": ["en:.Abu.Dhabi.TV.ae"],
            "France24.uk": ["plex.tv.FRANCE.24.plex"], "Mega.ua": ["Мега.[UA-UA].ua"], "HBO.2.cz": ["HBO2.HD.sk"],
            "Boomerang.dk": ["Cartoonito.Nordic.fi"], "Sony.TV.uk": ["SET.Asia.pt"], "Rogers.TV.ca": []}))

    def test_another_countrys_edition_is_left_out(self):
        """EPGShare's Czech list marks Poland's Paramount Network. The site has its films for the Czech one."""
        self.assertEqual({"Paramount.Network.cz": "Paramount.Network.(pl).cz"}, self.wrong({
            "Paramount.Network.cz": ["Paramount.Network.pl", "Paramount.Network.(pl).cz"],
            "FILMBOX+.one.pl": ["Filmbox+.one.(pl).cz"], "TLC.us": ["TLC.HD.(US).us2"], "Bloomberg.be": ["Bloomberg.TV.HD.(UK).be"],
            "Nicktoons.cz": ["Nicktoons.(pl).cz", "Nicktoons.cz"], "TV5.HD.ba": ["TV5.HD.(BH).ba"]}))

    def test_a_feed_that_lends_programmes_confirms_nothing(self):
        """EPGShare's Arabic feed has a third of its channels with their neighbour's programmes, and the site copies them."""
        lent = {f"Channel.{word}.ae": [f"Channel.{word}.ae", "Primal.TV.ae"] for word in SHOWS[:12]}
        others = {"Al.Jazeera.English.ae": ["Payam.TV.ae", "[406].Al.Jazeera.ke"], "Abu.Dhabi.TV.ae": ["en:.Abu.Dhabi.TV.ae"]}
        self.assertEqual(dict.fromkeys(lent, "Primal.TV.ae"), self.wrong({**lent, **others}))
        self.assertEqual({}, self.wrong({**dict(list(lent.items())[2:]), **others}))  # so few can be a simulcast

    def test_in_a_file_with_wrong_listings_the_others_need_a_witness(self):
        """In Canada's, GMA News shows a Russian channel's programmes, which EPGShare has nowhere."""
        swapped = {"Disney.XD.Canada.ca": ["Cottage.Life.ca2"], "Makeful.ca": ["BNN.Bloomberg.ca2"], "TFO.ca": ["Super.Ecran.4.ca2"],
                   "ARTV.ca": ["3ABN.Canada.Network.ca2"], "WildBrainTV.ca": ["Aboriginal.Peoples.Television.Network.ca2"]}
        others = {"GMA.News.ca": [], "La.Chaine.Disney.ca": ["CKTV.ca2"], "Deja.View.ca": ["Dejaview.ca2"]}
        self.assertEqual({epg_id: twins[0] for epg_id, twins in swapped.items()} | {"GMA.News.ca": "?", "La.Chaine.Disney.ca": "?"},
                         self.wrong({**swapped, **others}))
        del swapped["TFO.ca"]
        self.assertEqual(swapped.keys(), self.wrong({**swapped, **others}).keys())

    def test_a_look_at_its_programmes_settles_a_doubt(self):
        swapped = {"Disney.XD.Canada.ca": ["Cottage.Life.ca2"], "Makeful.ca": ["BNN.Bloomberg.ca2"], "TFO.ca": ["Super.Ecran.4.ca2"],
                   "ARTV.ca": ["3ABN.Canada.Network.ca2"], "WildBrainTV.ca": ["Aboriginal.Peoples.Television.Network.ca2"]}
        others = {"TLN.West.ca": [], "GMA.News.ca": [], "CNBC.ca": [], "Makeful.West.ca": ["BNN.Bloomberg.ca2"], "Rogers.TV.ca": []}
        seen = {"TLN.West.ca": second.ITS_OWN, "GMA.News.ca": "a Russian channel", "CNBC.ca": second.UNSURE,
                "Makeful.West.ca": second.ITS_OWN}  # before the site changed it

        def left_out(twins):
            return second.wrong_listings(dict.fromkeys(twins, "canada"), twins, seen)
        self.assertEqual(
            {epg_id: twins[0] for epg_id, twins in swapped.items()} | {
                "GMA.News.ca": "a Russian channel", "CNBC.ca": "?", "Makeful.West.ca": "BNN.Bloomberg.ca2", "Rogers.TV.ca": "?"},
            left_out({**swapped, **others}))
        self.assertEqual({"GMA.News.ca": "a Russian channel"}, left_out({"GMA.News.ca": [], "CNBC.ca": [], "Rogers.TV.ca": []}))

    def test_the_table_of_what_was_looked_at(self):
        with second.REVIEWED.open(encoding="utf-8", newline="") as table:
            rows = list(csv.DictReader(table))
        listings = [row["listing"] for row in rows]
        self.assertEqual(sorted(set(listings)), sorted(listings))
        for row in rows:
            self.assertRegex(row["listing"], r"^\S+\.[a-z]{2}$")
            self.assertTrue(row["shows"])
            self.assertRegex(row["looked_at"], r"^20\d\d-\d\d-\d\d$")

    def test_a_station_with_its_city_and_a_name_in_brackets(self):
        self.assertEqual({"TFO.ca": "CHRGD.HD.ca2", "Sky.News.ca": "BBC.News.(North.America).ca2"}, self.wrong({
            "TVA.MONTREAL.ca": ["CHLT.Sherbrooke.ca2"], "V.TÉLÉ.ca": ["CFTF.Channel.29.ca2"], "TFO.ca": ["CHRGD.HD.ca2"],
            "CDN.do": ["Canal.37.de.República.Dominicana.(CDN).sv"], "Sky.News.ca": ["BBC.News.(North.America).ca2"],
            "Star.Gold.us": ["ATN.Movies.us2"], "Ciné+.Premier.fr": ["OCS.fr"]}))

    def test_what_we_know_of_one_listing_counts_more_than_its_file(self):
        known = {name: guide(count=60, titles=[show + name for show in SHOWS]) for name in self.KNOWN}
        channels = [("PL - ALFA", "|EU| POLAND", tuple(known["Alfa"][:30])), ("PL - ALFA SD", "|EU| POLAND"),
                    ("PL - BRAVO", "|EU| POLAND", tuple(known["Bravo"][:30])), ("PL - TELE LAS", "|EU| POLAND")]
        late = [(start + HOUR, stop + HOUR, title) for start, stop, title in known["Bravo"]]
        choices, listings = self.build(channels, {
            "poland": ("pl", {**known, "Bravo": late, "Charlie": other(), "Delta": other(1), "Tele Las": other(2)})},
            shared={f"{name}.pl": rows for name, rows in known.items()})
        self.assertIsNone(choices["files"]["poland"]["movedSeconds"])
        self.assertEqual({"0": "Alfa.pl.openepg", "1": "Alfa.pl.openepg", "2": "Bravo.pl.openepg"},
                         {stream: choice[2] for stream, choice in choices["channels"]["server_3"].items()})
        self.assertEqual({stamp(start) for start, stop, _ in known["Bravo"] if stop > NOW}, {
            row.get("start") for row in listings.iter("programme") if row.get("channel") == "Bravo.pl.openepg"})

    def test_programmes_at_a_known_hour_prove_a_country_that_nobody_else_lists(self):
        def day_of(titles):  # hours in Pakistan
            return [(day * 24 * HOUR + (hour - 5) * HOUR, day * 24 * HOUR + (hour - 4) * HOUR, title)
                    for day in range(NOW // (24 * HOUR) - 1, NOW // (24 * HOUR) + 3) for hour, title in titles.items()]
        files = {"pakistan": ("pk", {
            "ARY Digital": day_of({9: "Good Morning Pakistan", 20: "Mera Ghar", 21: "Lagan Lagi"}),
            "PTV Global": day_of({3: "Khabarnama(Live)", 20: "Nizaam", 21: "Khabarnama(Live)"}),
            "PTV Sports": day_of({9: "Kick Off (21-11-2025)", 20: "Game On (21-11-2025)", 21: "The Ashes"})})}
        channels = [("PK - ARY DIGITAL", "|AS| PAKISTAN"), ("PK - PTV GLOBAL", "|AS| PAKISTAN"), ("PK - PTV SPORTS", "|AS| PAKISTAN")]
        choices, _ = self.build(channels, files)
        self.assertEqual((0, {"0", "1"}), (choices["files"]["pakistan"]["movedSeconds"], set(choices["channels"]["server_3"])))
        self.assertEqual({}, self.build(channels, files, late=("pakistan",))[0]["channels"]["server_3"])

    def test_a_channel_listed_in_both_alphabets_is_one(self):
        known = {name: guide(count=60) for name in self.KNOWN}
        choices, _ = self.build([("RUS - DOM KINO", "|EU| RUSSIA"), ("RUS - KINOSERIJA", "|EU| RUSSIA")], {
            "russia": ("ru", {**known, "Дом кино": other(), "Dom Kino": other(), "Киносерия": other(1), "KinoSeriya": other(1)})})
        self.assertEqual({"0", "1"}, set(choices["channels"]["server_3"]))

    def test_the_builds_learn_which_listings_stand_at_a_wrong_hour(self):
        errors = {"zee5.com": {"seconds": 19800, "confirming": 4, "compared": 4}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            self.assertEqual({}, second.read_wrong_hours(path, NOW))
            (path / second.CHANNELS).write_text(json.dumps({"schemaVersion": 1, "fetchedAt": NOW, "wrongHours": errors}), encoding="utf-8")
            self.assertEqual(errors, second.read_wrong_hours(path, NOW + 30 * HOUR))
            self.assertEqual({}, second.read_wrong_hours(path, NOW + 40 * HOUR))  # the websites may have changed
            (path / second.CHANNELS).write_text(json.dumps({"schemaVersion": 1, "fetchedAt": NOW}), encoding="utf-8")
            self.assertEqual({}, second.read_wrong_hours(path, NOW))

    def test_the_site_is_asked_once_a_day(self):
        noon = int(datetime(2026, 12, 26, 12, 37, tzinfo=second.DAYS_IN).timestamp())
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(second.Site, "_ask", side_effect=AssertionError("asked")), \
                mock.patch("builtins.print"), mock.patch.object(second.time, "time", return_value=noon + 6 * HOUR):
            (Path(folder) / second.CHANNELS).write_text(json.dumps({"fetchedAt": noon}))
            self.assertEqual(0, second.main(["fetch", "--live-dir", folder, "--all-source-file", folder, "--all-source-catalog-file", folder,
                                             "--site-dir", str(Path(folder) / "site"), "--directory", folder]))
        self.assertFalse(second.same_day(noon - 14 * HOUR, noon))  # fetched at 10:37 PM, because noon had failed
        self.assertFalse(second.same_day(0, noon))

    def test_what_the_site_sent_is_kept_and_used_again(self):
        with tempfile.TemporaryDirectory() as folder:
            site = second.Site(Path(folder) / "site")
            self.assertIsNone(site.fetched_at())
            with mock.patch.object(second.Site, "_ask", return_value=b"abc") as ask:
                self.assertEqual([b"abc"] * 2, [site.get("/files/usa.xml.gz", 9), second.Site(site.directory).get("/files/usa.xml.gz", 9)])
                self.assertEqual(1, ask.call_count)
            self.assertAlmostEqual(time.time(), site.fetched_at(), delta=60)

    def test_a_file_that_was_unpacked_on_the_way(self):
        for content in (b"<tv></tv>", gzip.compress(b"<tv></tv>")):
            with second.opened(content) as stream:
                self.assertEqual(b"<tv></tv>", stream.read())


class GuideTests(unittest.TestCase):
    """The step in the build."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.connection = builder.create_database(self.folder / "guides.sqlite3")
        self.addCleanup(self.connection.close)

    def rows(self, *channels):
        raws = []
        for stream_id, name, epg_id in channels:
            raw = _mapping_row(
                server_id="server_3", stream_id=stream_id, channel_name=name, category_name="|EU| RUSSIA",
                epg_id=epg_id or "Generic.Dummy.us", source="epgshare01" if epg_id else "dummy",
                epg_feed="ALL_SOURCES1" if epg_id else "DUMMY_CHANNELS")
            raw["action"] = "AUTO_EPGSHARE" if epg_id else "AUTO_DUMMY"
            raws.append(raw)
        return list(builder.parse_mapping_csv(_mapping_bytes(raws), {"server_3"}, require_enabled_servers=False))

    def keep(self, choices, listings):
        (self.folder / second.CHANNELS).write_text(json.dumps({"schemaVersion": 1, "fetchedAt": NOW, "channels": {
            "server_3": {stream_id: list(choice) for stream_id, choice in choices.items()}}}))
        (self.folder / second.LISTINGS).write_bytes(gzip.compress(xmltv(listings)))

    def take(self, rows):
        with mock.patch("builtins.print"):
            return builder.take_second_source(
                rows, self.connection, directory=self.folder, window_start=NOW - 24 * HOUR, now_epoch=NOW)

    def test_only_a_channel_without_a_guide_takes_the_listing(self):
        builder._add_programmes(self.connection, "epgshare01", "Known.ru", [(*row, "", "", "[]", 0, "{}") for row in guide(count=60)])
        rows = self.rows(("1", "RUS - DOM KINO", ""), ("2", "RUS - KNOWN", "Known.ru"), ("3", "RUS - EMPTY", "Empty.ru"),
                         ("4", "RUS - NEW NAME", ""), ("5", "RUS - NOTHING ON", ""), ("6", "RUS - NOT CHOSEN", ""))
        listing = "Dom.Kino.ru.openepg"
        self.keep({**{row.stream_id: (row.channel_name, row.category_name, listing) for row in rows[:3]},
                   "4": ("RUS - OLD NAME", "|EU| RUSSIA", listing), "5": ("RUS - NOTHING ON", "|EU| RUSSIA", "Silent.ru.openepg")},
                  {listing: other(), "Silent.ru.openepg": [(start, stop, "No Game Today") for start, stop, _ in guide()]})
        found, counts = self.take(rows)
        self.assertEqual([f"OPEN_EPG::{listing}", "ALL_SOURCES1::Known.ru", f"OPEN_EPG::{listing}"], [row.schedule_key for row in found[:3]])
        self.assertEqual(rows[3:], found[3:])
        self.assertEqual({"server_3": {"connectedChannels": 2}}, counts)
        self.assertEqual("second-source", found[0].metadata_evidence["guideConnection"]["method"])

    def test_the_last_hours_of_a_file_count_until_the_next_one(self):
        """On 26 December 2026 20 channels had no guide from 9 AM on, though the site's file went on until 2:30 PM."""
        rows = self.rows(("1", "RUS - ROSSIYA 24", ""), ("2", "RUS - ENDS NOW", ""))
        self.keep({row.stream_id: (row.channel_name, row.category_name, epg_id) for row, epg_id in zip(rows, ("R.ru.openepg", "E.ru.openepg"))},
                  {"R.ru.openepg": [(NOW - HOUR, NOW + HOUR, "News"), (NOW + HOUR, NOW + 2 * HOUR, "Weather")],
                   "E.ru.openepg": [(NOW - HOUR, NOW + HOUR // 4, "News"), (NOW + HOUR // 4, NOW + HOUR // 2, "Weather")]})
        found, _ = self.take(rows)
        self.assertEqual(["OPEN_EPG::R.ru.openepg", rows[1].schedule_key], [row.schedule_key for row in found])

    def test_a_guide_that_ends_soon_goes_on_with_the_same_programmes_only(self):
        for name, titles in (("Same.ru", SHOWS), ("Different.ru", [f"{show} Live" for show in PLAYS])):
            builder._add_programmes(self.connection, "epgshare01", name, [
                (*row, "", "", "[]", 0, "{}") for row in guide(count=12, titles=titles)])
        rows = self.rows(("1", "RUS - SAME", "Same.ru"), ("2", "RUS - DIFFERENT", "Different.ru"))
        self.keep({row.stream_id: (row.channel_name, row.category_name, "Listed.ru.openepg") for row in rows},
                  {"Listed.ru.openepg": guide(count=60)})
        found, counts = self.take(rows)
        self.assertEqual(rows, found)
        self.assertEqual({"server_3": {"lengthenedGuides": 1, "addedProgrammes": 26, "differentProgrammes": 1}}, counts)
        ends = dict(self.connection.execute("SELECT channel_key, MAX(stop_epoch) FROM programmes GROUP BY channel_key"))
        self.assertEqual((NOW + 36 * HOUR, NOW + 10 * HOUR), (ends["Same.ru"], ends["Different.ru"]))

    def test_without_the_files_nothing_changes(self):
        rows = self.rows(("1", "RUS - DOM KINO", ""))
        self.assertEqual((rows, {}), self.take(rows))
        self.keep({"1": ("RUS - DOM KINO", "|EU| RUSSIA", "Dom.Kino.ru.openepg")}, {"Dom.Kino.ru.openepg": other()})
        (self.folder / second.LISTINGS).write_bytes(b"<html>")
        self.assertEqual((rows, {}), self.take(rows))
        (self.folder / second.LISTINGS).unlink()
        self.assertEqual((rows, {}), self.take(rows))

    def test_the_app_and_tivimate_get_the_listing(self):
        rows = {"1": ("RUS - DOM KINO", "Дом.кино.ru.openepg"), "2": ("RUS - KNOWN", "")}
        self.keep({stream: (name, "|EU| RUSSIA", epg_id) for stream, (name, epg_id) in rows.items() if epg_id},
                  {"Дом.кино.ru.openepg": other()})
        mapping, source = self.folder / "mapping.csv", self.folder / "source.xml.gz"
        raws = [_mapping_row(server_id="server_3", stream_id=stream, channel_name=name, category_name="|EU| RUSSIA",
                             **({"epg_id": "Synthetic.Channel.local", "source": "dummy", "epg_feed": "DUMMY_CHANNELS"} if epg_id
                                else {"epg_id": "Known.ru"})) for stream, (name, epg_id) in rows.items()]
        mapping.write_bytes(_mapping_bytes([{**raws[0], "action": "AUTO_DUMMY"}, raws[1]]))
        source.write_bytes(gzip.compress(xmltv({"Known.ru": guide(count=60)})))
        (self.folder / "source.txt").touch()
        with mock.patch.object(builder, "download_panel_xmltv", side_effect=AssertionError("unexpected download")), \
                mock.patch.object(builder, "read_guide_catalog_ids", return_value=("Known.ru",)), mock.patch("builtins.print"):
            self.assertEqual(0, builder.main([
                "--mapping-file", str(mapping), "--all-source-file", str(source),
                "--all-source-catalog-file", str(self.folder / "source.txt"), "--second-guide-dir", str(self.folder),
                "--public-dir", str(self.folder / "public"), "--work-dir", str(self.folder / "work"),
                "--icon-config", str(self.folder / "no-icons.csv"), "--servers", "server_3", "--now-epoch", str(NOW)]))
        for_the_app = json.loads(gzip.decompress((self.folder / "public/EPG/server_3_epg_v2.json.gz").read_bytes()))
        key = "OPEN_EPG::Дом.кино.ru.openepg"
        self.assertEqual({"1": key, "2": "ALL_SOURCES1::Known.ru"}, for_the_app["streamToEpg"])
        now = next(row for row in for_the_app["programmes"][key] if row["start"] <= NOW < row["stop"])
        (for_tivimate,) = self.folder.glob("public/**/*.xml.gz")
        listed = second.etree.fromstring(gzip.decompress(for_tivimate.read_bytes()))
        self.assertIn("RUS - DOM KINO", [name.text for name in listed.iter("display-name")])
        self.assertIn(now["title"], [row.findtext("title") for row in listed.iter("programme")
                                     if row.get("channel") == "Дом.кино.ru.openepg" and row.get("start") == stamp(now["start"])])


if __name__ == "__main__":
    unittest.main()
