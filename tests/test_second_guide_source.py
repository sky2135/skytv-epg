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
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
import provider_list_profile
import provider_list_profile as profile
import register_names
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
        def file(right=0, late=0, wrong=0):
            rows = [guide()] * right + [guide(late=1)] * late + [other()] * wrong
            listings = {f"Channel.{number}.pl": programmes for number, programmes in enumerate(rows)}
            return second.Clocks(listings, second.Known(same=dict.fromkeys(listings, ("Our.Channel.pl",))), {"Our.Channel.pl": guide()})
        self.assertEqual({"compared": 4, "same": 3, "otherClock": 0, "other": 1}, file(3, wrong=1).counts)
        # Translated titles and another edition's programmes are no fault, most of the file is.
        for listings, moved in (((3, 0, 1), 0), ((0, 3, 1), -HOUR), ((2, 0, 0), None), ((3, 0, 3), 0), ((3, 0, 4), None), ((), None),
                                # Serbia's file has several clocks. One listing of five can have its own, with more to go by one of ten.
                                ((3, 1), None), ((4, 1), 0), ((8, 2), None), ((9, 1), 0)):
            self.assertEqual(moved, file(*listings).of_file, listings)

    def test_guides_without_an_hour_in_common_prove_nothing(self):
        """India's serials are repeated in the morning. A listing's last evening fitted another guide's first morning."""
        evening, morning = guide(count=10), guide(first=-5, count=40, late=13)
        self.assertEqual((13 * HOUR,), second.guide_lengthening.hours_that_fit(evening, morning))
        for listing, compared, error in ((evening, 0, None), (guide(count=24), 1, 13 * HOUR)):
            clocks = second.Clocks({"Serials.in": listing}, second.Known(same={"Serials.in": ("Serials.pk",)}), {"Serials.pk": morning})
            self.assertEqual((compared, error), (clocks.counts["compared"], clocks.of("Serials.in")))

    def test_our_guides_from_the_site_itself_prove_nothing(self):
        """Once it was at a wrong hour, it would confirm that hour itself from then on."""
        with tempfile.TemporaryDirectory() as directory:
            live = Path(directory)
            (live / "EPG").mkdir()
            for server_id in second.SERVERS:
                for name, content in (
                        ("epg", {"streamToEpg": {"1": "a", "2": "b", "3": "b"}, "programmes": {"a": guide(count=2), "b": guide(count=3)}}),
                        ("metadata", {"streamMetadata": {number: {
                            "channelName": f"PL: TELE {number}", "providerCategory": None, "channelRole": "linear"} for number in "123"}})):
                    (live / "EPG" / f"{server_id}_{name}.json.gz").write_bytes(gzip.compress(json.dumps(content).encode()))
                report = live / "reports" / server_id / f"{server_id}_guide_link_health.csv"
                report.parent.mkdir(parents=True)
                report.write_text("stream_id,guide_kind,epg_id\n1,real,Tele.1.pl\n2,real,Tele.2.pl.openepg\n3,placeholder,Tele.3.pl\n")
            self.assertEqual([2, 0, 0] * 3, [len(channel.programmes) for channel in second.read_channels(live)])


class CountryTests(unittest.TestCase):
    def test_its_countries_are_known_only_while_its_guides_are_looked_for(self):
        """Every label is read with them, so a list would be read otherwise depending on what came before."""
        def read():
            rows = [("ZW - ZTV", "AF | ZIMBABWE"), ("PL - TVN", "EU | POLAND")]
            profile = provider_list_profile.ListProfile(rows, provider_list_profile.GuideCatalog.from_ids(("TVN.pl", "ZTV.zw")))
            return [provider_list_profile.known_markets(word) for word in ("moldova", "zimbabwe", "poland")], [
                profile.read(*row).markets for row in rows]
        before = read()
        self.assertEqual([("cis",), (), ("pl",)], before[0])
        with self.assertRaises(ZeroDivisionError), second.with_its_countries():
            self.assertEqual([("md",), ("zw",), ("pl",)], read()[0])
            raise ZeroDivisionError
        self.assertEqual(before, read())


class JobTests(unittest.TestCase):
    """The day's work, with a site that has a right, a late and a wrong file."""

    KNOWN = ("Alfa", "Bravo", "Charlie", "Delta")

    def setUp(self):
        self.enterContext(second.with_its_countries())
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

    def own(self, name, **options):
        """The programmes of a channel that EPGShare has too."""
        turn = 3 * (ord(name[0]) - ord("A"))
        return guide(**{"count": 60, "titles": [*SHOWS[turn:], *SHOWS[:turn]], **options})

    def build(self, channels, files, late=(), shared=None):
        """What the job says, and the listings; ``chosen`` has what a build then takes for each of the channels."""
        shared = shared or {f"{name}.{code}": self.own(name) for code in ("ru", "pl", "co") for name in self.KNOWN}
        channels = [second.Channel("server_3", *channel) for channel in channels]
        with mock.patch("builtins.print"):
            about, text = second.build(channels, list(shared), lambda: io.BytesIO(xmltv(shared)), self.site(files, late), NOW)
        rows = [channel.row for channel in channels]
        taken, _ = second.choose(rows, rows, about["listings"], list(shared))
        about["chosen"] = {number: taken[row].removesuffix(".openepg") for number, row in enumerate(rows) if row in taken}
        return about, second.etree.fromstring(text)

    def test_channels_take_the_listing_of_their_name(self):
        known = {name: self.own(name) for name in self.KNOWN}
        channels = [("RUS - DOM KINO", "|EU| RUSSIA"), ("RUS - VIJU SERIAL FHD", "|EU| RUSSIA"),
                    ("PL - TELE LAS", "|EU| POLAND"), ("PL - TELE GORY", "|EU| POLAND"), ("PL - TELE RZEKA", "|EU| POLAND")]
        about, listings = self.build(channels, {
            "russia": ("ru", {**known, "Dom Kino": other(), "viju Serial": other(1), "Not Ours": other(2)}),
            "poland": ("pl", {**dict.fromkeys(known, other(3)), "Tele Las": other(4), "Tele Gory": other(5), "Tele Rzeka": other(6)})})
        # Poland's file shows other programmes than we know of its channels.
        self.assertEqual({0: "Dom.Kino.ru", 1: "viju.Serial.ru"}, about["chosen"])
        self.assertEqual((0, None), tuple(about["files"][country]["movedSeconds"] for country in ("russia", "poland")))
        # Every listing of a proven file is kept, whoever may ask for it one day.
        usable = {f"{name}.ru.openepg" for name in (*self.KNOWN, "Dom.Kino", "viju.Serial", "Not.Ours")}
        self.assertEqual(usable, {channel.get("id") for channel in listings.iter("channel")})
        self.assertEqual(usable, {second.listing_id(epg_id) for epg_id, can_be_used in about["listings"].items() if can_be_used})
        self.assertEqual(14, len(about["listings"]))
        self.assertEqual(stamp(NOW - 0), min(row.get("start") for row in listings.iter("programme")))
        self.assertEqual(len(self.asked), len(set(self.asked)))

    def test_a_file_that_is_an_hour_late_is_moved(self):
        known = {name: self.own(name) for name in self.KNOWN}
        about, listings = self.build(
            [("RUS - DOM KINO", "|EU| RUSSIA"), ("RUS - VIJU SERIAL", "|EU| RUSSIA")],
            {"russia": ("ru", {**known, "Dom Kino": other(), "viju Serial": other(1)})}, late=("russia",))
        self.assertEqual(-HOUR, about["files"]["russia"]["movedSeconds"])
        self.assertEqual({(stamp(start), title) for start, stop, title in other() if stop > NOW}, {
            (row.get("start"), row.findtext("title")) for row in listings.iter("programme")
            if row.get("channel") == "Dom.Kino.ru.openepg"})

    def test_a_country_that_epgshare_writes_many_hours_late(self):
        """Vietnam's stands 13 hours late there, as "Bản tin 9h" shows. The site's is right."""
        def news(name, late=0):
            return [(start + late, stop + late, title if n % 5 else f"Bản tin {(start // HOUR + 7) % 24}h")
                    for n, (start, stop, title) in enumerate(self.own(name))]

        shared = {f"{name}.vn": news(name, late=13 * HOUR) for name in self.KNOWN}
        shared["QuangNgaiTV2.vn"] = second.moved(other(2), 13 * HOUR)
        about, listings = self.build(
            [("VN - CAN THO", "|AS| VIETNAM"), ("VN - TRA VINH", "|AS| VIETNAM"), ("VN - KON TUM", "|AS| VIETNAM")],
            {"vietnam": ("vn", {**{name: news(name) for name in self.KNOWN}, "Can Tho": other(), "Tra Vinh": other(1), "KonTum TV": other(2)})},
            shared=shared)
        self.assertEqual(0, about["files"]["vietnam"]["movedSeconds"])
        self.assertEqual({0, 1}, set(about["chosen"]))  # Kon Tum has Quảng Ngãi's programmes
        self.assertEqual({"KonTum.TV.vn": "QuangNgaiTV2.vn"}, about["leftOut"])
        self.assertIn(next((stamp(start), title) for start, _, title in other() if start >= NOW), {
            (row.get("start"), row.findtext("title")) for row in listings.iter("programme")})

    def test_a_listing_of_epgshare_that_stands_at_a_wrong_hour(self):
        """Lithuania's stood two hours early on 1 January 2027. The same channels elsewhere tell, and the site's is right."""
        shared = {f"{name}.{code}": self.own(name, late=-2 if code == "lt" else 0)
                  for code in ("lt", "lv", "pl", "se") for name in self.KNOWN}
        shared["Kita.lt"] = second.moved(other(2), -2 * HOUR)
        about, listings = self.build(
            [("LT - TV MAGIJA", "|EU| LITHUANIA"), ("LT - TV DZUKIJA", "|EU| LITHUANIA"), ("LT - TV ZARA", "|EU| LITHUANIA")],
            {"lithuania": ("lt", {**{name: self.own(name) for name in self.KNOWN},
                                  "TV Magija": other(), "TV Dzukija": other(1), "TV Zara": other(2)})}, shared=shared)
        self.assertEqual({".lt": {"seconds": 2 * HOUR, "confirming": 4, "compared": 4, "right": []}}, about["wrongHours"])
        self.assertEqual(0, about["files"]["lithuania"]["movedSeconds"])
        self.assertEqual({0, 1}, set(about["chosen"]))  # TV Zara has Kita's programmes

    def test_a_single_channel_of_epgshare_that_stands_at_a_wrong_hour(self):
        """Another one has its own hours at home, as a station says that no name tells."""
        shared = {f"{name}.{code}": self.own(name) for code in ("de", "fr", "sg", "my", "au", "it") for name in ("Echo", "Alfa")}
        shared |= {"Echo.tr": self.own("Echo", late=-3), "Alfa.us": self.own("Alfa", late=-4),
                   "WYDN-DT.us_locals1": self.own("Alfa", late=-4)}
        about, _ = self.build([], {"turkey": ("tr", {"Echo": self.own("Echo")})}, shared=shared)
        self.assertEqual({"Echo.tr": {"seconds": 3 * HOUR, "confirming": 6, "compared": 6}}, about["wrongHours"])

    def test_a_channel_of_a_wrong_listing_with_an_error_of_its_own(self):
        names = (*self.KNOWN, "Golf")
        for late, right, more in ((-9, [], {"Golf.lt": {"seconds": 9 * HOUR, "confirming": 3, "compared": 3}}), (0, ["Golf.lt"], {})):
            shared = {f"{name}.{code}": self.own(name, late=(late if name == "Golf" else -2) if code == "lt" else 0)
                      for code in ("lt", "lv", "pl", "se") for name in names}
            about, _ = self.build([], {"lithuania": ("lt", {name: self.own(name) for name in names})}, shared=shared)
            self.assertEqual({".lt": {"seconds": 2 * HOUR, "confirming": 4, "compared": 5, "right": right}, **more}, about["wrongHours"])

    def test_each_websites_listings_in_a_file_have_their_own_clock(self):
        """What begins at the same hour was taken from the same website."""
        first = {name: self.own(name) for name in self.KNOWN}
        second_site = {name: self.own(name, first=-5, late=1) for name in ("Echo", "Foxtrot", "Golf")}
        shared = {f"{name}.pl": self.own(name, first=-8, count=70) for name in (*first, *second_site)}
        channels = [("PL - TELE LAS", "|EU| POLAND"), ("PL - TELE GORY", "|EU| POLAND")]
        gory = [(start + HOUR, stop + HOUR, title) for start, stop, title in guide(first=-5, count=60, titles=PLAYS)]

        def build(**late):
            return self.build(channels, {"poland": ("pl", {**first, "Tele Las": other(1), "Tele Gory": gory, **second_site, **late})},
                              shared=shared)

        about, listings = build()
        self.assertEqual({"0": 5, "-3600": 4}, about["files"]["poland"]["clocks"])
        self.assertEqual({stamp(start) for start, stop, _ in guide(first=-5, count=60) if stop > NOW}, {
            row.get("start") for row in listings.iter("programme") if row.get("channel") == "Tele.Gory.pl.openepg"})
        # Two of three are not enough, and one that stands at another hour is no reason to take the file's.
        for late in ({"Golf": self.own("Golf", first=-5)}, {"Foxtrot": other(3), "Golf": other(4)}):
            self.assertEqual({0}, set(build(**late)[0]["chosen"]))
        # One of five doesn't count against the clock that most of the file has.
        self.assertEqual({0, 1}, set(build(Hotel=self.own("Hotel", late=2))[0]["chosen"]))

    def test_one_broadcaster_alone_gives_no_other_clock_to_what_begins_with_it(self):
        """Three of UKTV's channels stood an hour late on 31 December 2026, but not ITV1, which begins at their hour."""
        def ids(names, rows):
            return {f"{name.replace(' ', '.')}.uk": rows for name in names}
        right = ids((f"Tele {number}" for number in range(50)), self.own("Alfa"))
        for names, moved in ((("U&Laughs", "U&Dave", "U&Yesterday"), None), (("U&Laughs", "Sky Arts", "Quest"), -HOUR),
                             (("U&Laughs", "U&Dave", "U&Yesterday", "U&Drama", "U&Gold"), -HOUR)):
            late = ids(names, self.own("Echo", first=-6, late=1))
            shared = {**right, **dict.fromkeys(late, self.own("Echo", first=-8, count=70))}
            clocks = second.Clocks({**right, **late, "ITV1.UTV.uk": guide(first=-5, count=60, titles=PLAYS)},
                                   second.Known(same={epg_id: (epg_id,) for epg_id in shared}), shared)
            self.assertEqual((0, {-HOUR}, moved), (clocks.of_file, {clocks.of(epg_id) for epg_id in late}, clocks.of("ITV1.UTV.uk")))

    def test_the_name_in_other_countries_tells_when_enough_agree(self):
        """Another hour can be a feed of its own. On 31 December 2026 nine other countries had BBC World News an hour later
        than Poland, whose listing was right. Several listings of the file have to show that hour."""
        known = {name: self.own(name) for name in self.KNOWN}
        kids = guide(first=1, count=60, titles=[*SHOWS[20:], *SHOWS[:20]])
        names = ("Kids", "Uno", "Due", "Tre", "Quattro", "Cinque")
        for countries, count, clocks in ((("fr",), 1, {"0": 6}), (("fr", "de", "ae", "it"), 1, {"0": 5}), (("fr", "de"), 5, {"0": 5}),
                                         (("fr", "de"), 6, {"0": 5, str(3 * HOUR): 6})):
            shared = {f"{name}.tr": rows for name, rows in known.items()} | {
                f"Planeta.{name}.{code}": kids for code in countries for name in names[:count]}
            about, _ = self.build([("TR - TELE ADA", "|AS| TURKEY")], {"turkey": ("tr", {
                **known, **{f"Planeta {name}": second.moved(kids, -3 * HOUR) for name in names[:count]}, "Tele Ada": other(1)})}, shared=shared)
            self.assertEqual(clocks, about["files"]["turkey"]["clocks"], (countries, count))

    def test_a_country_whose_list_has_ended(self):
        """EPGShare's Thai list ended on 31 December 2026. The same channels in other countries tell from then on."""
        known = {name: self.own(name) for name in self.KNOWN}
        ended = {f"{name}.th": self.own(name, first=-50, count=45) for name in known}
        for codes, chosen in (((), {}), (("sg", "my"), {0: "Tele.Siam.th"})):
            about, _ = self.build([("TH - TELE SIAM", "|AS| THAILAND")], {"thailand": ("th", {**known, "Tele Siam": other(1)})}, shared={
                **ended, **{f"{name}.{code}": rows for code in codes for name, rows in known.items()}, "Any.pl": other(2)})
            self.assertEqual(chosen, about["chosen"])

    def test_programmes_on_every_hour_prove_no_clock_without_titles(self):
        """Egypt's drama channels were two hours early, and in Arabic letters that fitted as well as the right hour."""
        names = ("Nahar Drama", "Cairo Drama", "Nile Drama")
        arabic = [(start, stop, "زلزال" if number % 2 else "بكار") for number, (start, stop, _) in enumerate(guide(count=60))]
        quarters = [(start + 900 * (number % 3), stop, title) for number, (start, stop, title) in enumerate(arabic)]
        for programmes, clocks in ((arabic, {}), (quarters, {"0": 5})):
            about, _ = self.build([("EG - TELE NIL", "|AR| EGYPT"), ("EG - TELE ASWAN", "|AR| EGYPT")], {
                "egypt": ("eg", {**dict.fromkeys(names, programmes), "Tele Nil": other(1), "Tele Aswan": other(2)})},
                shared={f"{name}.ae": [(*times[:2], title) for times, (*_, title) in zip(programmes, guide(count=60))]
                        for name in names})
            self.assertEqual(clocks, about["files"]["egypt"]["clocks"])

    def test_another_country_with_the_name_is_not_enough(self):
        known = {name: self.own(name) for name in self.KNOWN}
        channels = [("LAT - TVC HD", "|AM| HONDURAS"), ("LAT - CANAL UNO", "|AM| COLOMBIA"), ("LAT - TELE ISLAS", "|AM| COLOMBIA")]
        about, _ = self.build(channels, {"colombia": ("co", {**known, "TVC": other(), "Canal Uno": other(1), "Tele Islas": other(2)})})
        self.assertEqual({1, 2}, set(about["chosen"]))

    def test_a_listing_that_is_no_valid_xml_is_left_out(self):
        self.assertIn(b'channel="A.B.ru.openepg"', second.listing_text("A.B.ru", [(NOW, NOW + HOUR, "", b"<title>News</title>")], NOW))
        self.assertEqual(b"", second.listing_text("A.B.ru", [(NOW, NOW + HOUR, "", b"<title>Tom & Jerry</title>")], NOW))
        self.assertEqual(b"", second.listing_text("A.B.ru", [(NOW - HOUR, NOW, "", b"<title>News</title>")], NOW))

    def test_a_country_that_fails_does_not_stop_the_others(self):
        known = {name: self.own(name) for name in self.KNOWN}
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
            about, _ = self.build(channels, files)
        self.assertEqual((["russia"], {0, 1}), (list(about["files"]), set(about["chosen"])))

    def test_channels_that_show_the_same_in_other_countries_prove_a_file(self):
        """EPGShare has none of the country's channels, but some of their names elsewhere."""
        named = {name: guide(count=60, titles=[*SHOWS[turn:], *SHOWS[:turn]])
                 for turn, name in enumerate(("Geo News", "Hum Pashto", "Aplus TV", "Wasaib"))}
        shared = {f"{name.replace(' ', '.')}.{code}": rows for name, rows in named.items() for code in ("uk", "ca2")}
        shared["Sindh.Star.uk"] = guide(count=60)  # another channel with the name, which proves nothing
        channels = [("PK - DUNYA MOVIES", "|AS| PAKISTAN"), ("PK - ARY DIGITAL", "|AS| PAKISTAN")]
        files = {"pakistan": ("pk", {**named, "Sindh Star": other(), "Dunya Movies": other(1), "ARY Digital": other(2)})}
        for late, moved in (((), 0), (("pakistan",), -HOUR)):
            about, _ = self.build(channels, files, late, shared)
            self.assertEqual((moved, 4, 4), tuple(about["files"]["pakistan"][key] for key in ("movedSeconds", "compared", "same")))
            self.assertEqual({0, 1}, set(about["chosen"]))
        del named["Hum Pashto"], named["Wasaib"]  # two are not enough
        shared = {epg_id: rows for epg_id, rows in shared.items() if epg_id.startswith(("Geo", "Aplus", "Sindh"))}
        self.assertEqual({}, self.build(channels, files, (), shared)[0]["chosen"])

    @staticmethod
    def shown_on(name):
        """Programmes that no other channel has: "CrimeGarden", "CrimeQuiz Night"."""
        return guide(count=60, titles=[name.split()[-1] + show for show in SHOWS])

    def test_a_file_that_only_the_sites_other_files_can_judge(self):
        """Nobody else lists Egypt's channels by these names. Saudi Arabia's file has three of them, and is right."""
        films = {name: self.shown_on(name) for name in ("Rotana Cinema", "OSN Crime", "Al Hayat")}
        files = {"saudiarabia": ("sa", {**{name: self.own(name) for name in self.KNOWN}, **films}),
                 "egypt": ("eg", {**films, "DMC": self.shown_on("DMC")})}
        shared = {f"{name}.sa": self.own(name) for name in self.KNOWN}
        channels = [("EG - DMC", "|AR| EGYPT")]
        about, listings = self.build(channels, files, ("egypt",), shared)
        self.assertEqual((0, -HOUR), tuple(about["files"][country]["movedSeconds"] for country in ("saudiarabia", "egypt")))
        self.assertEqual({0: "DMC.eg"}, about["chosen"])
        self.assertEqual({(stamp(start), title) for start, stop, title in self.shown_on("DMC") if stop > NOW}, {
            (row.get("start"), row.findtext("title")) for row in listings.iter("programme")
            if row.get("channel") == "DMC.eg.openepg"})
        # A listing that was looked at and is another channel's is no witness, and two are not enough.
        with mock.patch.object(second, "read_reviewed", return_value={"OSN.Crime.sa": "another one's"}):
            about, _ = self.build(channels, files, ("egypt",), shared)
        self.assertEqual((None, {}), (about["files"]["egypt"]["movedSeconds"], about["chosen"]))

    def test_a_file_with_mixed_up_names_is_not_proven_by_the_sites_others(self):
        """Qatar's "HGTV" has a children's channel's programmes, and its "TLC" has HGTV's."""
        names = ("HGTV", "TLC", "Star Life", "Baraem", "Jeem", "Fox Movies")
        right = {name: self.shown_on(name) for name in names}
        for shuffled, moved in ((1, 0), (2, None)):  # of six names so many stand beside one another's programmes
            mixed = dict(zip(names, [*(right[name] for name in names[1:shuffled + 1]), right[names[0]],
                                     *(right[name] for name in names[shuffled + 1:])]))
            about, _ = self.build([("QA - AL RAYYAN", "|AR| QATAR")], {
                "saudiarabia": ("sa", {**{name: self.own(name) for name in self.KNOWN}, **right}),
                "qatar": ("qa", {**mixed, "Al Rayyan": self.shown_on("Al Rayyan")})}, shared={f"{name}.sa": self.own(name) for name in self.KNOWN})
            self.assertEqual(moved, about["files"]["qatar"]["movedSeconds"])

    def test_a_listing_with_another_channels_programmes_is_left_out(self):
        known = {name: self.own(name) for name in self.KNOWN}
        channels = [(f"CA - {name}", "|AM| CANADA") for name in (
            "DISNEY XD", "COTTAGE LIFE", "MAKEFUL", "BNN BLOOMBERG", "FX", "BOOMERANG", "ICI ONTARIO", "FAMILY JR")]
        listings = {
            "Disney XD Canada": other(), "Cottage Life": other(),     # EPGShare calls these programmes Cottage Life's
            "Makeful": other(1), "BNN Bloomberg": other(1),           # and these BNN's
            "FX": other(2), "TESTE 7": other(2),                      # a name of the site alone proves nothing
            "Boomerang": other(3), "Cartoonito": other(3),            # one channel, renamed
            "ICI Ontario": other(4), "CBLFT": other(4),               # its station
            "Family Jr": guide(count=60, titles=["Botched"] * 9 + ["Talk"])}
        shared = {f"{name}.ca2": self.own(name) for name in self.KNOWN} | {
            "Cottage.Life.HD.ca2": other(), "BNN.Bloomberg.ca2": other(1), "Cartoonito.uk": other(3), "CBLFT-DT.us_locals1": other(4),
            "E!.Entertainment.ca2": listings["Family Jr"], "Makeful.us2": guide(count=60)}
        about, _ = self.build(channels, {"canada": ("ca", {**known, **listings})}, shared=shared)
        self.assertEqual({"BNN.Bloomberg.ca", "FX.ca", "Boomerang.ca", "ICI.Ontario.ca", "Cottage.Life.ca"},
                         set(about["chosen"].values()))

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

    def test_a_listing_that_lost_its_letters_is_left_out(self):
        """Korea's file has listings in Korean that were read with the wrong table: "吏?援ъ??"."""
        known = {name: self.own(name) for name in self.KNOWN}
        broken = [(start, stop, f"吏?援ъ?? {number}") for number, (start, stop, _) in enumerate(other(1))]
        about, _ = self.build([("RUS - DOM KINO", "|EU| RUSSIA"), ("RUS - LOST", "|EU| RUSSIA")],
                              {"russia": ("ru", {**known, "Dom Kino": other(), "Lost": broken})})
        self.assertEqual({0: "Dom.Kino.ru"}, about["chosen"])
        self.assertIs(False, about["listings"]["Lost.ru"])
        for titles, lost in ((["Who?", "What now?", "Why?"], False), (["?\ufffd", "a\ufffd", "\ufffdb"], True), (["Is it? No", "News"], False)):
            self.assertEqual(lost, second.lost_its_letters([(0, 1, title) for title in titles]), titles)

    def test_a_file_that_prints_one_day_again_and_again(self):
        """Nobody had tomorrow's programmes of beIN's channels, so Qatar's file has today's for every day."""
        def one_day(turn):
            return [(start + day * second.DAY, stop + day * second.DAY, title)
                    for day in range(3) for start, stop, title in other(turn, count=24)]
        known = {name: self.own(name) for name in self.KNOWN}
        rows = [("RUS - DOM KINO", "|EU| RUSSIA"), ("RUS - KINO 1", "|EU| RUSSIA")]
        for copies, chosen in ((len(known) + 1, {0: "Dom.Kino.ru"}),
                               (2, {0: "Dom.Kino.ru", 1: "Kino.1.ru"})):  # news and music channels have days that are alike
            about, _ = self.build(rows, {"russia": ("ru", {
                **known, "Dom Kino": other(), **{f"Kino {turn}": one_day(turn) for turn in range(1, copies + 1)}})})
            self.assertEqual(chosen, about["chosen"], copies)
            self.assertIs(1 in chosen, about["listings"]["Kino.1.ru"])
        self.assertIs(True, second.one_day_again(one_day(1)))
        self.assertIs(False, second.one_day_again(other(1)))
        self.assertIsNone(second.one_day_again(other(1, count=24)))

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
        known = {name: self.own(name) for name in self.KNOWN}
        channels = [("PL - ALFA", "|EU| POLAND", tuple(known["Alfa"][:30])), ("PL - ALFA SD", "|EU| POLAND"),
                    ("PL - BRAVO", "|EU| POLAND", tuple(known["Bravo"][:30])), ("PL - TELE LAS", "|EU| POLAND")]
        late = [(start + HOUR, stop + HOUR, title) for start, stop, title in known["Bravo"]]
        about, listings = self.build(channels, {
            "poland": ("pl", {**known, "Bravo": late, "Charlie": other(), "Delta": other(1), "Tele Las": other(2)})},
            shared={f"{name}.pl": rows for name, rows in known.items()})
        self.assertIsNone(about["files"]["poland"]["movedSeconds"])
        self.assertEqual({0: "Alfa.pl", 1: "Alfa.pl", 2: "Bravo.pl"}, about["chosen"])
        self.assertEqual({stamp(start) for start, stop, _ in known["Bravo"] if stop > NOW}, {
            row.get("start") for row in listings.iter("programme") if row.get("channel") == "Bravo.pl.openepg"})

    def test_programmes_at_a_known_hour_prove_a_country_that_nobody_else_lists(self):
        def day_of(titles, east=5):  # hours in Pakistan
            return [(day * 24 * HOUR + (hour - east) * HOUR, day * 24 * HOUR + (hour - east + 1) * HOUR, title)
                    for day in range(NOW // (24 * HOUR) - 1, NOW // (24 * HOUR) + 3) for hour, title in titles.items()]
        files = {"pakistan": ("pk", {
            "ARY Digital": day_of({9: "Good Morning Pakistan", 20: "Mera Ghar", 21: "Lagan Lagi"}),
            "PTV Global": day_of({3: "Khabarnama(Live)", 20: "Nizaam", 21: "Khabarnama(Live)"}),
            "PTV Sports": day_of({9: "Kick Off (21-11-2025)", 20: "Game On (21-11-2025)", 21: "The Ashes"})})}
        channels = [("PK - ARY DIGITAL", "|AS| PAKISTAN"), ("PK - PTV GLOBAL", "|AS| PAKISTAN"), ("PK - PTV SPORTS", "|AS| PAKISTAN")]
        for late, moved in (((), 0), (("pakistan",), -HOUR)):
            about, _ = self.build(channels, files, late=late)
            self.assertEqual((moved, {0, 1}), (about["files"]["pakistan"]["movedSeconds"], set(about["chosen"])))
        for country, code, east, news in (("thailand", "th", 7, ("ข่าวในพระราชสำนัก", "ข่าวในพระราชสำนัก (สด)")),
                                          ("china", "cn", 8, ("新闻联播", "转播中央台新闻联播"))):
            hour = second.FIXED_HOURS[country][1]["新闻联播" if code == "cn" else news[0]]
            shown = {f"Tele {number}": day_of({8: f"Show {number}", hour: title, 22: f"Film {number}"}, east) for number, title in enumerate(news)}
            shown["Tele 2"] = day_of({8: "Garden", hour: "Football", 22: "Jazz Club"}, east)
            for late, moved in (((), 0), ((country,), -HOUR)):
                about, _ = self.build([], {country: (code, shown)}, late=late)
                self.assertEqual((moved, 3), (about["files"][country]["movedSeconds"], about["files"][country]["listings"]))
            del shown["Tele 1"]  # one channel alone can have the news at another hour
            self.assertIsNone(self.build([], {country: (code, shown)})[0]["files"][country]["movedSeconds"])

    def test_a_channel_listed_in_both_alphabets_is_one(self):
        known = {name: self.own(name) for name in self.KNOWN}
        about, _ = self.build([("RUS - DOM KINO", "|EU| RUSSIA"), ("RUS - KINOSERIJA", "|EU| RUSSIA")], {
            "russia": ("ru", {**known, "Дом кино": other(), "Dom Kino": other(), "Киносерия": other(1), "KinoSeriya": other(1)})})
        self.assertEqual({0, 1}, set(about["chosen"]))

    def test_the_builds_learn_which_listings_stand_at_a_wrong_hour(self):
        errors = {"zee5.com": {"seconds": 19800, "confirming": 4, "compared": 4}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            self.assertEqual({}, second.read_wrong_hours(path, NOW))
            about = {"schemaVersion": second.SCHEMA_VERSION, "fetchedAt": NOW, "wrongHours": errors}
            (path / second.CHANNELS).write_text(json.dumps(about), encoding="utf-8")
            self.assertEqual(errors, second.read_wrong_hours(path, NOW + 30 * HOUR))
            self.assertEqual({}, second.read_wrong_hours(path, NOW + 40 * HOUR))  # the websites may have changed
            (path / second.CHANNELS).write_text(json.dumps({**about, "schemaVersion": 1}), encoding="utf-8")
            self.assertEqual({}, second.read_wrong_hours(path, NOW))
            self.assertEqual({}, second.read_kept(path).listings)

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

    def rows(self, *channels, category="|EU| RUSSIA"):
        raws = []
        for stream_id, name, epg_id in channels:
            raw = _mapping_row(
                server_id="server_3", stream_id=stream_id, channel_name=name, category_name=category,
                epg_id=epg_id or "Generic.Dummy.us", source="epgshare01" if epg_id else "dummy",
                epg_feed="ALL_SOURCES1" if epg_id else "DUMMY_CHANNELS")
            raw["action"] = "AUTO_EPGSHARE" if epg_id else "AUTO_DUMMY"
            raws.append(raw)
        return list(builder.parse_mapping_csv(_mapping_bytes(raws), {"server_3"}, require_enabled_servers=False))

    def keep(self, listings, unusable=()):
        """What the daily job kept: {listing: its programmes}, and the names of those that can't be used."""
        (self.folder / second.CHANNELS).write_text(json.dumps({
            "schemaVersion": second.SCHEMA_VERSION, "fetchedAt": NOW, "wrongHours": {},
            "listings": {**dict.fromkeys(listings, True), **dict.fromkeys(unusable, False)}}))
        (self.folder / second.LISTINGS).write_bytes(gzip.compress(xmltv(
            {second.listing_id(epg_id): programmes for epg_id, programmes in listings.items()})))

    def take(self, rows, shared_ids=("Known.ru",), **options):
        with mock.patch("builtins.print"):
            return builder.take_second_source(
                rows, self.connection, second=second.read_kept(self.folder), catalog_ids=shared_ids,
                window_start=NOW - 24 * HOUR, now_epoch=NOW, **options)

    def test_only_a_channel_without_a_guide_takes_the_listing(self):
        builder._add_programmes(self.connection, "epgshare01", "Known.ru", [(*row, "", "", "[]", 0, "{}") for row in guide(count=60)])
        rows = self.rows(("1", "RUS - DOM KINO", ""), ("2", "RUS - KNOWN", "Known.ru"), ("3", "RUS - DOM KINO HD", "Empty.ru"),
                         ("4", "RUS - NOTHING ON", ""), ("5", "RUS - WRONG HOUR", ""), ("6", "RUS - NOT LISTED", ""))
        self.keep({"Dom.Kino.ru": other(), "Known.ru": other(1),
                   "Nothing.On.ru": [(start, stop, "No Game Today") for start, stop, _ in guide()]}, unusable=["Wrong.Hour.ru"])
        found, counts = self.take(rows)
        listing = "OPEN_EPG::Dom.Kino.ru.openepg"
        self.assertEqual([listing, "ALL_SOURCES1::Known.ru", listing], [row.schedule_key for row in found[:3]])
        self.assertEqual(rows[3:], found[3:])
        self.assertEqual({"server_3": {"connectedChannels": 2}}, counts)
        self.assertEqual("second-source", found[0].metadata_evidence["guideConnection"]["method"])

    def test_a_channel_under_another_of_its_names(self):
        """Viasat's channels in Russia are called viju today. A listing under the channel's own name goes first."""
        names = register_names.with_written_down(
            register_names.today([]), [{"country": "ru", "name": "Viasat *", "listed_as": "viju *"}])
        rows = self.rows(("1", "RUS - VIASAT SERIAL", ""), ("2", "RUS - VIASAT SPORT", ""), ("3", "RUS - VIASAT NATURE", ""))
        self.keep({"viju.Serial.ru": other(), "Viasat.Sport.ru": other(1), "viju.Sport.ru": other(2)}, unusable=["viju.Nature.ru"])
        self.assertEqual({"server_3": {"connectedChannels": 1}}, self.take(rows)[1])
        found, _ = self.take(rows, names=names)
        self.assertEqual(["OPEN_EPG::viju.Serial.ru.openepg", "OPEN_EPG::Viasat.Sport.ru.openepg", rows[2].schedule_key],
                         [row.schedule_key for row in found])

    def test_an_empty_listing_hides_no_full_one_of_the_same_channel(self):
        rows = self.rows(("1", "CA: CTV LIFE", ""), ("2", "CA: BOLD", ""), ("3", "CA: WEATHER", ""), category="CANADA")
        self.keep({"CTV.Life.Channel.ca": other(), "Bold.Gold.ca": other(1)}, unusable=["CTV.Life.ca", "Bold.ca", "Weather.ca"])
        found, _ = self.take(rows, shared_ids=("Known.ru", "WEATHER.TV.ca"))  # one that only EPGShare has
        self.assertEqual(["OPEN_EPG::CTV.Life.Channel.ca.openepg", rows[1].schedule_key, rows[2].schedule_key],
                         [row.schedule_key for row in found])

    def test_a_channel_that_several_countries_of_its_area_list(self):
        """"Carib TCM" stands in Jamaica's file and in Trinidad's. Their programmes tell whether that is one channel."""
        since_yesterday = guide(-20, 40)
        builder._add_programmes(self.connection, "epgshare01", "HGTV.jm", [(*row, "", "", "[]", 0, "{}") for row in other(3)])
        self.keep({
            "TCM.jm": guide(), "TCM.tt": guide(), "TCM.do": other(1),  # the Dominican Republic gets it in Spanish
            "CNN.jm": guide(), "CNN.tt": other(1),
            "AXN.jm": since_yesterday[:20], "AXN.tt": since_yesterday,  # the one is over, but showed the same until then
            "HLN.jm": guide(-20, 20, titles=PLAYS), "HLN.tt": since_yesterday,
            "OWN.tt": guide(), "HGTV.tt": other(3), "TVJ.Sports.Network.tt": guide()},
            unusable=["OWN.jm", "A&E.jm", "A&E.tt", "TVJ.Sports.jm"])
        names = "TCM", "CNN", "AXN", "HLN", "OWN", "HGTV", "A&E", "TVJ SPORTS NETWORK"
        rows = self.rows(*((str(at), f"CARIB: {name}", "") for at, name in enumerate(names)), category="AFRICA | CARIBBEAN")
        found, counts = self.take(rows, shared_ids=("HGTV.jm", "Known.ru"))
        listing = "OPEN_EPG::{}.openepg".format
        self.assertEqual(
            [listing("TCM.jm"), rows[1].schedule_key, listing("AXN.tt"), rows[3].schedule_key, listing("OWN.tt"),
             "ALL_SOURCES1::HGTV.jm", rows[6].schedule_key, listing("TVJ.Sports.Network.tt")], [row.schedule_key for row in found])
        self.assertEqual({"server_3": {"connectedChannels": 5}}, counts)
        self.assertEqual("same-in-the-area", found[0].metadata_evidence["guideConnection"]["method"])

    def test_a_channel_that_the_country_has_itself_is_no_other_countrys(self):
        """The islands have a "Love TV" that nobody lists, and America's channel is called LOVE."""
        names = profile.TodaysNames(countries={("love",): {"jm", "us"}})
        self.keep({"LOVE.us": other(), "Jewelry.TV.us": other(1)})
        rows = self.rows(("1", "CARIB: LOVE TV", ""), ("2", "CARIB: Jewelry TV", ""), category="AFRICA | CARIBBEAN")
        found, _ = self.take(rows, names=names)
        self.assertEqual([rows[0].schedule_key, "OPEN_EPG::Jewelry.TV.us.openepg"], [row.schedule_key for row in found])

    def test_a_lists_own_mark_behind_a_channel_of_an_area(self):
        """"(APP)" says how the provider gets it. Jamaica's file and Trinidad's agree, so it is one channel."""
        self.keep({"RUSH.SPORTS.jm": guide(), "RUSH.SPORTS.tt": guide()})
        rows = self.rows(("1", "CARIB: Rush Sports (APP)", ""), category="AFRICA | CARIBBEAN")
        self.assertEqual(["OPEN_EPG::RUSH.SPORTS.jm.openepg"], [row.schedule_key for row in self.take(rows)[0]])

    def test_the_offer_for_french_speaking_africa(self):
        """Canal+ sells the same channels in all those countries, and the site has two of their files."""
        self.keep({"Novelas.TV.ci": other(), "Novelas.TV.sn": other(), "A+.Ivoire.ci": other(1), "Maisha.Magic.tz": other(2)})
        rows = self.rows(("1", "NOVELAS TV", ""), ("2", "A+ IVOIRE", ""), category="|AF| C+ AFRIQUE")
        found, _ = self.take([*rows, *self.rows(("3", "MAISHA MAGIC", ""), category="|AF| AZAM NETWORK")])
        self.assertEqual(["OPEN_EPG::Novelas.TV.ci.openepg", "OPEN_EPG::A+.Ivoire.ci.openepg", "OPEN_EPG::Maisha.Magic.tz.openepg"],
                         [row.schedule_key for row in found])

    def test_the_network_on_an_american_stations_side_channel(self):
        self.keep({"CW.KTVL-DT2.Medford.OR.us": other(), "CBS.KTVL.Medford.OR.us": other(1)})
        rows = self.rows(("1", "US CW 10 (KTVL) Medford", ""), category="US | Locals")
        self.assertEqual(["OPEN_EPG::CW.KTVL-DT2.Medford.OR.us.openepg"], [row.schedule_key for row in self.take(rows)[0]])

    def test_an_american_station_in_its_neighbours_package(self):
        """Nogales and the islands receive Tucson's and Miami's stations."""
        self.keep({"ABC.9.KGUN.Tucson.AZ.us": other(), "My.33.WBFS.Miami.FL.us": other(1), "Azteca.7.mx": other(2)})
        rows = [*self.rows(("1", "(MX) ABC Channel 9 KGUN Tucson (Nogales)", ""), ("2", "(MX) Azteca 7", ""), category="Latin"),
                *self.rows(("3", "Carib MY 33 (WBFS) Miami", ""), category="CARIBBEAN")]
        self.assertEqual({"1": "ABC.9.KGUN.Tucson.AZ.us", "2": "Azteca.7.mx", "3": "My.33.WBFS.Miami.FL.us"}, {
            row.stream_id: row.schedule_key.removeprefix("OPEN_EPG::").removesuffix(".openepg") for row in self.take(rows)[0]})

    def test_any_listing_of_a_country_can_confirm_another_countrys(self):
        """EPGShare's Serbian and Bosnian listings of Pink's channels write the titles in two ways: "Džo Kid", "Joe Kidd"."""
        for epg_id, programmes in (("Pink.Kids.rs", guide()), ("Pink.Kids.ba", other())):
            builder._add_programmes(self.connection, "epgshare01", epg_id, [(*row, "", "", "[]", 0, "{}") for row in programmes])
        self.keep({"Pink.Kids.rs": other(1), "Pink.Kids.ba": guide()})
        rows = self.rows(("1", "EX-YU: PINK KIDS", ""), category="EUROPE | EX-YU")
        found, _ = self.take(rows, shared_ids=("Pink.Kids.rs", "Pink.Kids.ba"))
        self.assertEqual(["ALL_SOURCES1::Pink.Kids.rs"], [row.schedule_key for row in found])

    def test_one_country_alone_proves_nothing_outside_the_islands(self):
        self.keep({"Cinestar.rs": guide(), "Cinestar.ba": guide(), "Hayat.hr": guide(), "Hayat.ba": [],
                   "TVN.cl": guide(), "TVN.co": guide()})
        rows = self.rows(("1", "EX-YU: CINESTAR", ""), ("2", "EX-YU: HAYAT", ""), category="EUROPE | EX-YU")
        self.assertEqual(["OPEN_EPG::Cinestar.rs.openepg", rows[1].schedule_key], [row.schedule_key for row in self.take(rows)[0]])
        rows = self.rows(("1", "LAT - TVN", ""), category="|AM| PANAMA")  # a channel of its own in Panama
        self.assertEqual(rows, self.take(rows)[0])

    def test_channels_of_events_and_around_the_clock_ask_for_nothing(self):
        rows = self.rows(("1", "RUS - DOM KINO", ""), ("2", "RUS - DOM KINO 24/7", ""), ("3", "RUS - DOM KINO EVENT", ""))
        rows[0] = replace(rows[0], metadata=replace(rows[0].metadata, channel_role="event"))
        self.keep({"Dom.Kino.ru": other()})
        self.assertEqual((rows, {}), self.take(rows))

    def test_a_circle_behind_a_name_is_no_heading(self):
        """A server marks the channels that can be recorded so."""
        rows = self.rows(("1", "RUS - DOM KINO ◉", ""), ("2", "◉ DOM KINO ◉", ""))
        self.keep({"Dom.Kino.ru": other()})
        self.assertEqual(["OPEN_EPG::Dom.Kino.ru.openepg", rows[1].schedule_key], [row.schedule_key for row in self.take(rows)[0]])

    def test_a_channel_one_hour_later_has_a_listing_of_its_own(self):
        rows = self.rows(("1", "RUS - DOM KINO +1", ""), ("2", "RUS - DOM KINO", ""))
        self.assertEqual("timeshift", rows[0].metadata.channel_role)
        self.keep({"Dom.Kino.+1.ru": other()})
        found, _ = self.take(rows)
        self.assertEqual(["OPEN_EPG::Dom.Kino.+1.ru.openepg", rows[1].schedule_key], [row.schedule_key for row in found])

    def test_the_last_hours_of_a_file_count_until_the_next_one(self):
        """On 26 December 2026 20 channels had no guide from 9 AM on, though the site's file went on until 2:30 PM."""
        rows = self.rows(("1", "RUS - ROSSIYA 24", ""), ("2", "RUS - ENDS NOW", ""))
        self.keep({"Rossiya.24.ru": [(NOW - HOUR, NOW + HOUR, "News"), (NOW + HOUR, NOW + 2 * HOUR, "Weather")],
                   "Ends.Now.ru": [(NOW - HOUR, NOW + HOUR // 4, "News"), (NOW + HOUR // 4, NOW + HOUR // 2, "Weather")]})
        found, _ = self.take(rows)
        self.assertEqual(["OPEN_EPG::Rossiya.24.ru.openepg", rows[1].schedule_key], [row.schedule_key for row in found])

    def test_a_guide_that_ends_soon_goes_on_with_the_same_programmes_only(self):
        for name, titles in (("Same.ru", SHOWS), ("Different.ru", [f"{show} Live" for show in PLAYS])):
            builder._add_programmes(self.connection, "epgshare01", name, [
                (*row, "", "", "[]", 0, "{}") for row in guide(count=12, titles=titles)])
        rows = self.rows(("1", "RUS - SAME", "Same.ru"), ("2", "RUS - DIFFERENT", "Different.ru"))
        self.keep({"Same.ru": guide(count=60), "Different.ru": guide(count=60)})
        found, counts = self.take(rows)
        self.assertEqual(rows, found)
        self.assertEqual({"server_3": {"lengthenedGuides": 1, "addedProgrammes": 26, "differentProgrammes": 1}}, counts)
        ends = dict(self.connection.execute("SELECT channel_key, MAX(stop_epoch) FROM programmes GROUP BY channel_key"))
        self.assertEqual((NOW + 36 * HOUR, NOW + 10 * HOUR), (ends["Same.ru"], ends["Different.ru"]))

    def test_without_the_files_nothing_changes(self):
        rows = self.rows(("1", "RUS - DOM KINO", ""))
        self.assertEqual((rows, {}), self.take(rows))
        self.keep({"Dom.Kino.ru": other()})
        (self.folder / second.LISTINGS).write_bytes(b"<html>")
        self.assertEqual((rows, {}), self.take(rows))
        (self.folder / second.LISTINGS).unlink()
        self.assertEqual((rows, {}), self.take(rows))

    def test_the_listings_of_a_guide_store_stand_in_the_database(self):
        for source_key in (second.SOURCE, "epgshare01"):
            self.connection.execute("INSERT INTO channels VALUES (?, 'Other.ru.openepg', 'Other.ru.openepg', 'Other', '')", (source_key,))
        self.connection.execute("INSERT INTO channels VALUES (?, 'Dom.Kino.ru.openepg', 'Dom.Kino.ru.openepg', 'Dom Kino', '')", (second.SOURCE,))
        builder._add_programmes(self.connection, second.SOURCE, "Dom.Kino.ru.openepg", [(*row, "", "", "[]", 0, "{}") for row in other()])
        rows = self.rows(("1", "RUS - DOM KINO", ""))
        found, counts = builder.take_second_source(
            rows, self.connection, second=second.Kept({"Dom.Kino.ru": True}), catalog_ids=("Known.ru",), window_start=NOW - 24 * HOUR, now_epoch=NOW)
        self.assertEqual("OPEN_EPG::Dom.Kino.ru.openepg", found[0].schedule_key)
        self.assertEqual({"server_3": {"connectedChannels": 1}}, counts)
        self.assertEqual(60, len(builder._schedule(self.connection, "epgshare01", "Dom.Kino.ru.openepg")))

    def test_the_app_and_tivimate_get_the_listing(self):
        rows = {"1": ("RUS - DOM KINO", "Дом.кино.ru.openepg"), "2": ("RUS - KNOWN", "")}
        self.keep({"Дом.кино.ru": other()})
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
