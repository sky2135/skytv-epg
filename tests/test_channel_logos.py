"""Logos found by a channel's own name: examples from three real lists."""
from __future__ import annotations

import csv
import gzip
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_epg_streaming as builder
import channel_logos
import generate_missing_icon_overrides as generator
import logo_enrichment as logos
from channel_metadata_enrichment import ChannelRegistry
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row
from tests.test_generate_missing_icon_overrides import MAPPING_COLUMNS

CATALOG = (
    "Rai.1.HD.it", "Rai.2.HD.it", "Italia.1.HD.it", "Canale.5.HD.it", "Cine34.HD.it", "TF1.fr", "M6.fr", "France.2.fr",
    "Trace.Urban.fr", "W9.fr", "TMC.fr", "Gulli.fr",
    "TVP.1.HD.pl", "TVP.2.HD.pl", "Polsat.HD.pl", "MBC.1.ae", "MBC.2.ae", "Rotana.Cinema.ae", "MBC.Action.ae",
    "UTV.uk", "ITV1.HD.uk", "BBC.One.HD.uk", "Sky.News.HD.uk",
)
# A real list teaches its codes by the many names behind each.
BACKDROP = {
    ("IT - ", "|IT| GENERALE"): "Rai 1|Rai 2|Italia 1|Canale 5|Rete 4|La7",
    ("FR - ", "|EU| FRANCE HD"): "TF1|M6|France 2|France 3|W9|TMC",
    ("PL - ", "|PL| OGOLNE"): "TVP 1|TVP 2|Polsat|TVN|TV4|Puls 2",
    ("AR - ", "|AR| MBC"): "MBC 1|MBC 2|Rotana Cinema|MBC Action",
    ("UK: ", "UK | GENERAL"): "BBC One|ITV1|Sky News|Channel 4|Film4",
}


def _rows(*asked, backdrop=BACKDROP):
    listed = [*asked, *((lead + name, folder) for (lead, folder), names in backdrop.items() for name in names.split("|"))]
    return [{"server_id": "server_1", "stream_id": str(number), "channel_name": name, "category_name": folder}
            for number, (name, folder) in enumerate(listed)]


class OwnNameTests(unittest.TestCase):
    def test_a_row_gives_its_plain_name_its_country_and_its_listings(self):
        found = channel_logos.read_names(_rows(
            ("IT - CINE 34 ᴴᴰ", "|IT| CINEMA"), ("AR - ROTANA CLIP HD", "|AR| ROTANA"),
            ("##### SPORT #####", "|IT| CINEMA"), ("MYSTERY", "VIP"),
        ), CATALOG)
        cine, rotana = (found["server_1", number] for number in "01")
        self.assertEqual((cine.name, cine.countries, cine.listings), ("cine 34", ("IT",), ("Cine34.HD.it",)))
        self.assertEqual(rotana.name, "rotana clip")
        self.assertIn("SA", rotana.countries)  # an Arabic channel may be any Arab country's
        self.assertNotIn(("server_1", "2"), found)  # a heading
        self.assertNotIn(("server_1", "3"), found)  # no country

    def test_a_feed_that_runs_hours_later_has_no_guide_but_the_same_logo(self):
        found = channel_logos.read_names(_rows(backdrop={
            ("FR (C+CAR) ", "AFRICA | CARIBBEAN"): "TF1|France 2|Trace Urban|TMC|Gulli",
            ("FR (C+CAR) ", "FRANCE | TV"): "TF1|France 2"}), CATALOG)
        tf1 = found["server_1", "0"]
        self.assertEqual((tf1.name, tf1.countries, tf1.listings), ("tf1", ("FR",), ("TF1.fr",)))

    def test_what_stands_in_front_besides_a_country_and_what_names_only_an_area(self):
        found = channel_logos.read_names(_rows(
            ("US Music Choice: Blues", "US | Entertainment"), ("EX-YU PINK: EXTRA", "EUROPE | EX-YU"),
            ("CAR - CNBC", "|SA| CARRIBEAN"), ("IT - CINE 34", "|IT| CINEMA"),
            backdrop={**BACKDROP, ("US Music Choice: ", "US | Entertainment"): "Rock|Jazz|Rap|Metal|Reggae",
                      ("EX-YU PINK: ", "EUROPE | EX-YU"): "Film|Folk|Kids|Action|Horror",
                      ("EX-YU: ", "EUROPE | EX-YU"): "RTS 1|HRT 1|Fox Life|Prva|Happy",
                      ("CAR - ", "|SA| CARRIBEAN"): "TNT|TBS|AMC|HGTV|TVJ"}), CATALOG)
        blues, extra, cnbc, cine = (found["server_1", number] for number in "0123")
        self.assertEqual((blues.name, blues.label, blues.countries, blues.area), ("blues", "music choice", ("US",), ()))
        self.assertEqual((extra.name, extra.label, extra.countries, extra.listings), ("extra", "pink", (), ()))
        self.assertEqual((extra.area[:3], extra.carried_from), (("RS", "HR", "BA"), ""))
        self.assertEqual((cnbc.name, cnbc.label, cnbc.area[0], cnbc.carried_from), ("cnbc", "car", "JM", "US"))
        self.assertEqual((cine.label, cine.area, cine.carried_from), ("", (), ""))

    def test_only_names_that_can_be_a_brand_count_as_worldwide(self):
        def names(name, *countries):
            return [channel_logos.ListedName(name, (country,), ()) for country in countries]
        arab = tuple(sorted(channel_logos.channel_countries.ARAB))
        many = channel_logos.in_many_countries([
            *names("animal planet", "PL", "DE", "FR", "IT", "RO", "RO"), *names("sport 1", "PL", "DE", "FR", "IT", "RO"),
            *names("one tv", "PL", "DE", "FR", "IT", "RO"), *names("cine 34", "IT", "IT"),
            *names("al aoula", "MA", "QA", "EG", "DZ", "TN", "IQ"), channel_logos.ListedName("al aoula", arab, ())])
        self.assertEqual(many, {"animal planet": 5})


class RegistryBrandTests(unittest.TestCase):
    """Channels as the public list has them: ID, name, owners, network, other names."""

    def index(self, *channels):
        registry = ChannelRegistry([
            {"id": channel, "name": name, "country": channel.rsplit(".", 1)[1].upper(), "owners": owners, "network": network,
             "alt_names": others} for channel, name, owners, network, others in channels
        ], [], [{"code": code, "name": code} for code in "US UK FR DE PL ES RU IN BR CA NL".split()])
        return logos.RegistryLogoIndex(registry, [
            {"channel": channel[0], "feed": None, "in_use": True, "url": f"https://logos.test/{channel[0]}.png"} for channel in channels])

    def brand(self, index, name, countries, *home):
        found = index.brand(name, countries, home)
        return found and found[0]

    def test_one_company_in_two_countries_makes_a_brand(self):
        index = self.index(
            ("TNT.ru", "TNT", ["Gazprom Media"], None, []), ("TNT.us", "TNT", ["Warner"], None, []),
            ("WarnerTV.es", "Warner TV", ["Warner"], None, ["TNT"]),
            ("NickJr.de", "Nick Jr.", ["Paramount Germany"], "Nickelodeon", []), ("NickJr.pl", "Nick Jr.", [], "Nickelodeon", []),
            ("NTV.de", "NTV", ["RTL"], None, []), ("NTV.nl", "NTV", ["RTL"], None, []), ("NTV.ru", "NTV", ["Gazprom Media"], None, []),
            ("NTV.in", "NTV", ["NTV Bengal"], None, []), ("NTV.us", "NTV", ["Nebraska TV"], None, []),
            ("AE.us", "A&E", ["A+E Global"], None, []), ("AE.ca", "A&E", ["Foxtel"], None, []),
            ("AMCBreak.es", "AMC Break", ["AMC Iberia"], None, ["A&E"]), ("AMCBreak.br", "AMC Break", ["AMC Iberia"], None, ["A&E"]))
        self.assertEqual(self.brand(index, "tnt", 5), "TNT.us")
        self.assertEqual(self.brand(index, "nick jr", 5), "NickJr.de")
        self.assertIsNone(self.brand(index, "ntv", 7))  # more companies have an NTV than RTL has countries
        self.assertIsNone(self.brand(index, "a and e", 7))  # and not the logo of the channel it became in Spain
        self.assertEqual(self.brand(index, "a and e", 8), "AE.us")

    def test_a_common_name_of_several_companies_is_no_brand(self):
        index = self.index(("UTV.uk", "UTV", ["ITV"], None, []), ("UTV.in", "UTV", ["UTV Software"], None, []),
                           ("ATV.de", "ATV", ["ProSieben"], None, []), ("ATV.ru", "ATV", ["ATV Media"], None, []))
        self.assertIsNone(self.brand(index, "utv", 7))
        self.assertIsNone(self.brand(index, "atv", 12))

    def test_a_numbered_channel_must_be_of_the_company_that_owns_the_brand(self):
        index = self.index(
            ("FoxSports.br", "Fox Sports", ["Disney"], None, []), ("FoxSports.nl", "Fox Sports", ["Disney"], None, []),
            ("FoxSports2.us", "Fox Sports 2", ["Fox Sports Media"], None, []),
            ("HBO.us", "HBO", ["Warner"], None, []), ("HBO.pl", "HBO", ["Warner"], None, []), ("HBO3.pl", "HBO 3", ["Warner"], None, []))
        self.assertEqual(self.brand(index, "fox sports", 6), "FoxSports.br")
        self.assertIsNone(self.brand(index, "fox sports 2", 6))
        self.assertEqual(self.brand(index, "hbo 3", 6), "HBO3.pl")

    def test_a_logo_from_the_same_part_of_the_world_comes_first(self):
        index = self.index(*((f"TravelChannel.{country}", "Travel Channel", ["Warner"], None, []) for country in ("us", "pl", "in")))
        self.assertEqual(self.brand(index, "travel channel", 9, "DE"), "TravelChannel.pl")
        self.assertEqual(self.brand(index, "travel channel", 9, "CA"), "TravelChannel.us")
        self.assertEqual(self.brand(index, "travel channel", 9, "BR"), "TravelChannel.us")

    def test_the_only_known_owner_or_a_name_that_very_many_countries_have(self):
        index = self.index(
            ("AMC.fr", "AMC", [], None, []), ("AMC.us", "AMC", ["AMC Global"], None, []),
            ("Euronews.pl", "Euronews", [], None, []),
            ("NationalGeographic.fr", "National Geographic", ["Disney France"], None, ["Nat Geo"]),
            ("NationalGeographic.us", "National Geographic", ["National Geographic Partners"], None, ["Nat Geo"]))
        self.assertEqual(self.brand(index, "amc", 5), "AMC.us")
        self.assertIsNone(self.brand(index, "euronews", 7))
        self.assertEqual(self.brand(index, "euronews", 8), "Euronews.pl")
        self.assertIsNone(self.brand(index, "nat geo", 7))
        self.assertEqual(self.brand(index, "nat geo", 8), "NationalGeographic.us")
        self.assertIsNone(self.brand(index, "nobody knows it", 20))


def _own(name, *countries, **more):
    return channel_logos.ListedName(name, countries, more.pop("listings", ()), **more)


class NearNameTests(unittest.TestCase):
    """Names that the public list writes a little differently."""

    def near(self, *channels, lists=()):
        registry = ChannelRegistry(
            [{"id": channel, "name": name, "country": channel.rsplit(".", 1)[1].upper(), "alt_names": others}
             for channel, name, *others in channels],
            [], [{"code": code, "name": code} for code in "AF AU GB JM MK PK PL RS SR US".split()])
        index = logos.RegistryLogoIndex(registry, [
            {"channel": channel[0], "feed": None, "in_use": True, "url": f"https://logos.test/{channel[0]}.png"}
            for channel in channels if channel[0] != "Without.pk"])
        return channel_logos.NearNames(index, lists)

    def find(self, near, name, *countries, **more):
        found = near.find(_own(name, *countries, **more))
        return found and found[0]

    def test_a_word_that_only_says_it_is_a_channel_may_be_missing_on_one_side(self):
        near = self.near(
            ("SamaaTV.pk", "Samaa TV"), ("Apna.pk", "Apna Channel"), ("TheParliament.pk", "The Parliament Channel"),
            ("TVIslam.pk", "TV Islam"), ("Channel24.pk", "Channel 24"), ("NewsTV.pk", "News TV"), ("Without.pk", "Ruby TV"),
            ("SamaaTV.af", "Samaa TV"), ("OneTV.af", "Gold TV"), ("OtherOne.af", "Gold Network"))
        self.assertEqual(self.find(near, "samaa", "PK"), "SamaaTV.pk")
        self.assertEqual(self.find(near, "apna tv", "PK"), None)  # Apna TV is not Apna Channel for certain
        self.assertEqual(self.find(near, "apna", "PK"), "Apna.pk")
        self.assertEqual(self.find(near, "parliament channel", "PK"), "TheParliament.pk")
        for name in ("islam channel", "24", "24 tv", "news", "ruby", "sama"):
            self.assertIsNone(self.find(near, name, "PK"), name)
        self.assertIsNone(self.find(near, "samaa", "RS"))
        self.assertIsNone(self.find(near, "gold", "AF"))  # which of the two?

    def test_a_place_behind_the_name_is_learned_from_the_lists(self):
        channels = [("9Gem.au", "9Gem"), ("9Life.au", "9Life"), ("10Bold.au", "10 Bold"), ("SBS.au", "SBS"), ("Sky.au", "Sky Racing")]
        lists = [_own(f"{name} perth", "AU") for name in ("9gem", "9life", "10 bold", "sbs")]
        near = self.near(*channels, lists=[*lists, _own("sky racing extra", "AU"), _own("9gem rush", "AU")])
        self.assertEqual(near.editions, {("AU", "perth")})
        self.assertEqual(self.find(near, "sky racing perth", "AU"), "Sky.au")
        self.assertIsNone(self.find(near, "9gem rush", "AU"))  # one name with that word may be a channel of its own
        self.assertEqual(self.near(*channels, lists=lists[:3]).editions, frozenset())

    def test_a_label_that_belongs_to_the_names_is_no_company_that_sells_them(self):
        lists = [
            *(_own(name, label="pink", area=("RS", "MK")) for name in ("film", "hits", "folk")),
            *(_own(name, "PL", label="canal plus") for name in ("tvn", "stopklatka", "film"))]
        near = self.near(
            ("PinkFilm.rs", "Pink Film"), ("PinkHits.rs", "Pink Hits"), ("FolkTV.mk", "Folk TV"), ("FilmTV.mk", "Film Plus"),
            ("TVN.pl", "TVN"), ("Stopklatka.pl", "Stopklatka TV"), ("CanalPlusFilm.pl", "Canal+ Film", "Canal Plus Film"), lists=lists)
        self.assertEqual(near.parts_of_names, {(("RS", "MK"), "pink")})
        self.assertEqual(self.find(near, "film", label="pink", area=("RS", "MK")), "PinkFilm.rs")
        self.assertIsNone(self.find(near, "folk", label="pink", area=("RS", "MK")))
        self.assertEqual(self.find(near, "folk", area=("RS", "MK")), "FolkTV.mk")
        self.assertEqual(self.find(near, "stopklatka", "PL", label="canal plus"), "Stopklatka.pl")
        self.assertEqual(self.find(near, "film", "PL", label="canal plus"), "CanalPlusFilm.pl")

    def test_an_area_has_its_own_channels_and_those_that_its_cable_carries(self):
        near = self.near(
            ("TVJ.jm", "TVJ"), ("TBNTV.sr", "TBN TV"), ("ZIZTV.jm", "ZIZ TV"), ("TBN.us", "TBN"), ("CNBC.us", "CNBC"),
            ("CTV.us", "CTV"), lists=[_own("tbn", "US"), _own("cnbc", "US"), _own("ctv", "GB")])
        area = {"area": ("JM", "SR"), "carried_from": "US"}
        self.assertEqual(self.find(near, "tvj", **area), "TVJ.jm")
        self.assertEqual(self.find(near, "ziz", **area), "ZIZTV.jm")
        self.assertEqual(self.find(near, "cnbc", **area), "CNBC.us")
        self.assertEqual(self.find(near, "tbn", **area), "TBN.us")  # not TBN TV of Suriname
        self.assertIsNone(self.find(near, "ctv", **area))  # no list has it among the American channels
        self.assertIsNone(self.find(near, "cnbc", area=("RS", "MK")))


class OrderTests(unittest.TestCase):
    OWN = channel_logos.ListedName("cine 34", ("IT",), ("Cine34.HD.it",))

    def test_the_listing_comes_before_the_country_and_the_country_before_the_brand(self):
        registry = mock.Mock()
        registry.named.return_value = ("Cine34.it", "https://logos.test/country.png")
        registry.brand.return_value = ("Cine34.us", "https://logos.test/brand.png")
        listing = {"Cine34.HD.it": "https://logos.test/listing.png"}
        def logo(icons, countries=6):
            return generator.own_name_logo(self.OWN, icons, {}, registry, countries)
        self.assertEqual(logo(listing)[1], "https://logos.test/listing.png")
        self.assertEqual(logo({})[1], "https://logos.test/country.png")
        registry.named.return_value = None
        note, url = logo({})
        self.assertEqual((note.split(";")[0], url), ("iptv-org: Cine34.us, the same name in 6 countries", "https://logos.test/brand.png"))
        self.assertIsNone(logo({}, countries=0))
        self.assertIsNone(generator.own_name_logo(self.OWN, {}, {}, None))

    def test_a_name_like_it_comes_after_the_own_one_and_before_the_brand(self):
        registry, near = mock.Mock(), mock.Mock()
        registry.named.return_value = ("Samaa.pk", "https://logos.test/country.png")
        registry.brand.return_value = ("Samaa.us", "https://logos.test/brand.png")
        near.find.return_value = ("SamaaTV.pk", "https://logos.test/near.png")
        def logo(own):
            return generator.own_name_logo(own, {}, {}, registry, 6, near)
        own = channel_logos.ListedName("samaa", ("PK",), ())
        self.assertEqual(logo(own)[1], "https://logos.test/country.png")
        registry.named.return_value = None
        note, url = logo(own)
        self.assertEqual((note.split(";")[0], url), (
            "iptv-org: SamaaTV.pk, a name like its own in its country", "https://logos.test/near.png"))
        near.find.return_value = None
        self.assertEqual(logo(own)[1], "https://logos.test/brand.png")
        # Without a country a name that only one channel of the world has proves nothing.
        registry.named.reset_mock()
        logo(channel_logos.ListedName("smile", (), (), area=("JM", "SR")))
        registry.named.assert_not_called()

    def test_a_label_that_belongs_to_some_names_keeps_no_known_brand_from_its_logo(self):
        """OSN's own channels have its name, "OSN Movies". TLC, which it sells as well, does not."""
        gulf = ("AE", "SA")
        own = {name: _own(name, label="osn", area=gulf) for name in ("movies", "series", "living", "tlc")}
        registry = ChannelRegistry(
            [{"id": channel, "name": name, "country": channel[-2:].upper()} for channel, name in (
                ("OSNMovies.ae", "OSN Movies"), ("OSNSeries.ae", "OSN Series"), ("Living.sa", "Living"), ("TLC.us", "TLC"))],
            [], [{"code": code, "name": code} for code in ("AE", "SA", "US")])
        index = logos.RegistryLogoIndex(registry, [
            {"channel": channel, "feed": None, "in_use": True, "url": f"https://logos.test/{channel}.png"}
            for channel in ("OSNMovies.ae", "OSNSeries.ae", "Living.sa", "TLC.us")])
        near = channel_logos.NearNames(index, own.values())
        self.assertEqual(near.parts_of_names, {(gulf, "osn")})
        def logo(name, countries=0):
            found = generator.own_name_logo(own[name], {}, {}, index, countries, near)
            return found and found[1].rsplit("/", 1)[1]
        self.assertEqual(logo("movies"), "OSNMovies.ae.png")
        self.assertIsNone(logo("living"))  # Living of another company
        self.assertEqual(logo("tlc", countries=31), "TLC.us.png")

    def test_it_only_fills_a_gap(self):
        note, own, provider = "OWN_NAME_LOGO: iptv-org: Alpha.us, its own name in its country", "https://logos.test/own.png", "https://logos.test/provider.png"
        row = builder.parse_mapping_csv(_mapping_bytes([_mapping_row(
            server_id="server_1", stream_id="1", channel_name="Alpha", category_name="News", epg_id="Alpha.us")]), {"server_1"})[0]
        overrides = builder.empty_icon_overrides()
        item = builder.IconOverride("server_1", "1", "", "", own, 5, note)
        overrides.rows.append(item)
        overrides.by_stream["server_1", "1"] = [item]
        with tempfile.TemporaryDirectory() as directory:
            connection = builder.create_database(Path(directory) / "guide.sqlite3")
            try:
                self.assertEqual(builder.resolve_row_icon(row, connection, overrides), own)
                overrides.verification = {own: {"status": "http_error"}}
                self.assertEqual(builder.resolve_row_icon(row, connection, overrides), "")
                overrides.verification = {}
                overrides.provider_logos = {("server_1", "1"): provider}
                self.assertEqual(builder.resolve_row_icon(row, connection, overrides), provider)
                row.logo_url = "https://logos.test/sheet.png"
                self.assertEqual(builder.resolve_row_icon(row, connection, overrides), row.logo_url)
            finally:
                connection.close()

    def test_the_spare_logo_counts_when_every_other_fails(self):
        spare, listed, guide = (f"https://logos.test/{name}.png" for name in ("spare", "listed", "guide"))
        note = "SPARE_LOGO: iptv-org: Alpha.uk, the same name in 9 countries; https://logos.test"
        row = builder.parse_mapping_csv(_mapping_bytes([_mapping_row(
            server_id="server_1", stream_id="1", channel_name="AL: Alpha", category_name="ALBANIA", epg_id="Alpha.us")]), {"server_1"})[0]
        index = mock.Mock()
        index.lookup.return_value = ("Alpha.us", listed)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "icons.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=generator.CONFIG_COLUMNS)
                writer.writeheader()
                writer.writerow({"enabled": "true", "server_id": "server_1", "stream_id": "1", "channel_name": "AL: Alpha",
                                 "icon_url": spare, "priority": "5", "notes": note})
            overrides = builder.load_icon_overrides(path, repository_root=ROOT, staging_public=Path(directory), public_base_url="")
            connection = builder.create_database(Path(directory) / "guide.sqlite3")
            connection.execute("INSERT INTO channels VALUES (?, ?, 'Alpha.us', 'Alpha', ?)", (row.source_key, row.schedule_channel_key, guide))
            try:
                def shown(row=row):
                    return builder.resolve_row_icon(row, connection, overrides)
                self.assertEqual(shown(), guide)
                self.assertEqual(shown(replace(row, channel_name="AL: Alpha 2 | Duke vs. Lipscomb")), guide)
                overrides.verification = {guide: {"status": "http_error"}}
                self.assertEqual(shown(), spare)
                self.assertEqual(shown(replace(row, channel_name="AL: Alpha 2 | Duke vs. Lipscomb")), "")  # another channel now
                builder.write_metadata_json(
                    destination=Path(directory) / "metadata.json.gz", rows=[row], connection=connection, generated_at=1_790_000_000,
                    mapping_sha256="fixture", icon_overrides=overrides)
                told = json.loads(gzip.decompress((Path(directory) / "metadata.json.gz").read_bytes()))["streamMetadata"]["1"]
                self.assertEqual((told["logoUrl"], told["logoProvenance"]["match"]), (spare, "own_name_in_many_countries"))
                overrides.listed_logos = builder.find_listed_logos([row], connection, overrides, index)
                self.assertEqual(shown(), listed)  # the channel of its guide says more than its name
                gone = replace(row, action="AUTO_DUMMY", requested_source="dummy", effective_source="dummy", epg_feed="DUMMY_CHANNELS",
                               epg_id="provider.othercountry.1.local", runtime_epg_id="")
                overrides.verification, overrides.listed_logos = {}, builder.find_listed_logos([gone], connection, overrides, index)
                self.assertEqual(shown(gone), spare)  # another country's guide was taken away, and its logo with it
            finally:
                connection.close()

    def test_the_published_data_says_where_the_logo_is_from(self):
        def told(note):
            found = logos.logo_provenance("https://logos.test/a.png", override_notes=f"OWN_NAME_LOGO: {note}")
            return found["kind"], found["source"], found["match"], found["brandVerified"]
        self.assertEqual(told("epgshare: the listing of its own name and country"),
                         ("source_channel_logo", "epgshare", "own_name_and_country", False))
        self.assertEqual(told("iptv-org: Cine34.it, its own name in its country; https://logos.test"),
                         ("source_channel_logo", "iptv-org", "own_name_and_country", False))
        self.assertEqual(told("iptv-org: SamaaTV.pk, a name like its own in its country; https://logos.test"),
                         ("source_channel_logo", "iptv-org", "name_like_its_own", False))
        self.assertEqual(told("iptv-org: TLC.us, the same name in 31 countries; https://logos.test"),
                         ("source_channel_logo", "iptv-org", "own_name_in_many_countries", False))


class BrandLogoTests(unittest.TestCase):
    """Event channels take the title of their next game after the logos were chosen by the names in the Sheet."""

    def test_a_channel_keeps_the_logo_of_its_network_under_a_new_title(self):
        old, new, espn = "US (ESPN+ 500) | Duke vs. Lipscomb", "US (ESPN+ 500) | Kansas vs. Baylor", "https://logos.test/espn.png"
        brands = {"espn": {"brand_id": "espn", "icon_url": espn, "source_page_url": "https://logos.test/"}}
        rows = builder.parse_mapping_csv(_mapping_bytes([
            _mapping_row(server_id="server_1", stream_id=str(number), channel_name=name, category_name="SPORTS | ESPN+", epg_id="ESPN.us")
            for number, name in enumerate((new, new, new, "US | Alpha", old))]), {"server_1"})
        rows[1].logo_url = "https://logos.test/sheet.png"
        overrides = builder.empty_icon_overrides()
        overrides.provider_logos = {("server_1", "2"): "https://logos.test/provider.png"}
        for stream in ("0", "4"):
            item = builder.IconOverride("server_1", stream, "", old, "https://logos.test/listed.png", 300, "BRAND_LOGO: espn; from the list")
            overrides.rows.append(item)
            overrides.by_stream["server_1", stream] = [item]
        with tempfile.TemporaryDirectory() as directory:
            connection = builder.create_database(Path(directory) / "guide.sqlite3")
            try:
                def shown():
                    return [builder.resolve_row_icon(row, connection, overrides) for row in rows]
                before = ["", rows[1].logo_url, "https://logos.test/provider.png", "", "https://logos.test/listed.png"]
                self.assertEqual(shown(), before)
                overrides.network_logos = builder.find_network_logos(rows, connection, overrides, brands)
                self.assertEqual(overrides.network_logos, {
                    ("server_1", "0"): ("BRAND_LOGO: espn; exact anchored brand family; source https://logos.test/", espn)})
                self.assertEqual(shown(), [espn, *before[1:]])
                overrides.verification = {espn: {"status": "http_error"}}
                self.assertEqual(shown(), before)
                self.assertEqual(builder.find_network_logos(rows, connection, overrides, brands), {})
            finally:
                connection.close()


class ListedLogoTests(unittest.TestCase):
    """A channel with a guide whose own logo is missing or broken."""

    def test_the_name_or_the_guide_says_which_channel_it_is(self):
        registry = ChannelRegistry([
            {"id": f"{name.replace(' ', '')}.{country.casefold()}", "name": name, "country": country}
            for name, country in (("Pink Kuvar", "RS"), ("Canal Panda", "PT"), ("Panda", "ES"), ("TLC", "PL"), ("Rebel", "CZ"), ("Showcase", "CA"))
        ], [], [{"code": code, "name": code} for code in "RS PT ES PL CZ CA US".split()])
        index = logos.RegistryLogoIndex(registry, [
            {"channel": channel, "feed": None, "in_use": True, "url": f"https://logos.test/{channel}.png"} for channel in registry.records])
        rows = builder.parse_mapping_csv(_mapping_bytes([_mapping_row(
            server_id="server_3", stream_id=str(stream), channel_name=name, category_name=category, epg_id=epg_id)
            for stream, (name, category, epg_id) in enumerate((
                ("RS - PINK KUVAR", "SERBIA", "Pink.Kuvar.rs"),       # its guide's source names a broken picture
                ("PT: Panda", "PORTUGAL", "Canal.Panda.pt"),
                ("CZ | Bravo", "CZECH", "Rebel.cz.openepg"),          # a listing of the second source
                ("PL - TLC HD", "POLAND", "TLC.pl"),                  # has a logo
                ("USA - SHOWCASE HD", "USA MOVIES", "Showcase.ca"),   # a disputed guide says nothing
                ("PL - NOBODY KNOWS IT", "POLAND", "Nobody.Knows.It.pl")))]), {"server_3"})
        rows[4].metadata_evidence["identityReview"] = {"reason": "fixture"}
        overrides = builder.empty_icon_overrides()
        overrides.provider_logos = {("server_3", "3"): "https://logos.test/its-own.png"}
        with tempfile.TemporaryDirectory() as directory:
            connection = builder.create_database(Path(directory) / "guide.sqlite3")
            try:
                overrides.listed_logos = builder.find_listed_logos(rows, connection, overrides, index)
                self.assertEqual({stream: channel for (_, stream), (channel, _) in overrides.listed_logos.items()},
                                 {"0": "PinkKuvar.rs", "1": "CanalPanda.pt", "2": "Rebel.cz"})
                self.assertEqual(builder.resolve_row_icon(rows[1], connection, overrides), "https://logos.test/CanalPanda.pt.png")
                self.assertEqual(builder.resolve_row_icon(rows[3], connection, overrides), "https://logos.test/its-own.png")
                builder.write_metadata_json(
                    destination=Path(directory) / "metadata.json.gz", rows=rows, connection=connection, generated_at=1_790_000_000,
                    mapping_sha256="fixture", icon_overrides=overrides)
                told = json.loads(gzip.decompress((Path(directory) / "metadata.json.gz").read_bytes()))["streamMetadata"]["1"]
                self.assertEqual((told["logoUrl"], told["logoProvenance"]["source"], told["logoProvenance"]["match"]),
                                 ("https://logos.test/CanalPanda.pt.png", "iptv-org", "exact_registry_channel"))
                overrides.verification = {"https://logos.test/CanalPanda.pt.png": {"status": "http_error"}}
                self.assertEqual(builder.resolve_row_icon(rows[1], connection, overrides), "")
                self.assertNotIn(("server_3", "1"), builder.find_listed_logos(rows, connection, overrides, index))
            finally:
                connection.close()


class GeneratorTests(unittest.TestCase):
    def test_a_channel_without_a_guide_gets_the_logo_of_its_name(self):
        rows = _rows(("IT - CINE 34 ᴴᴰ", "|IT| CINEMA"), ("IT - NOBODY KNOWS IT", "|IT| CINEMA"))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "logos").mkdir()
            files = {name: root / name for name in ("mapping.csv", "base.csv", "catalog.csv", "source.xml", "ids.txt", "output.csv")}
            with files["mapping.csv"].open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=MAPPING_COLUMNS)
                writer.writeheader()
                writer.writerows({**row, "enabled": "TRUE", "action": "KEEP", "source": "epgshare01", "epg_feed": "ALL_SOURCES1",
                                  "epg_id": "", "genre": "movies", "channel_role": "linear"} for row in rows)
            with files["base.csv"].open("w", encoding="utf-8", newline="") as handle:
                csv.DictWriter(handle, fieldnames=generator.CONFIG_COLUMNS).writeheader()
            files["catalog.csv"].write_text("subject_type,subject_name,asset_kind,review_status,license_id,local_file\n")
            files["source.xml"].write_text(
                '<tv><channel id="Cine34.HD.it"><display-name>Cine34 HD</display-name><icon src="https://logos.test/cine34.png"/></channel></tv>')
            files["ids.txt"].write_text("")
            listed = mock.Mock(entries=[mock.Mock(epg_id=epg_id) for epg_id in CATALOG])
            with mock.patch.object(generator, "parse_all_sources_text", return_value=listed):
                summary = generator.generate(
                    mapping_csv=files["mapping.csv"], source_xmltv=files["source.xml"], base_config=files["base.csv"],
                    output_config=files["output.csv"], logo_root=root / "logos", asset_catalog=files["catalog.csv"],
                    guide_catalog=files["ids.txt"])
            with files["output.csv"].open(encoding="utf-8", newline="") as handle:
                configured = {row["stream_id"]: row for row in csv.DictReader(handle)}
        self.assertEqual(configured["0"]["icon_url"], "https://logos.test/cine34.png")
        self.assertEqual(configured["0"]["notes"], "OWN_NAME_LOGO: epgshare: the listing of its own name and country")
        self.assertNotIn("1", configured)
        self.assertEqual(summary["own_name_logo_rows"], len([row for row in configured.values() if row["notes"].startswith("OWN_NAME")]))

    def test_a_second_logo_comes_from_the_public_list(self):
        names = ("IT - CINE 34 HD", "IT - CINE 34 UHD", "IT - NOBODY KNOWS IT", "IT - OLD NAME")
        rows = _rows(*((name, "|IT| CINEMA") for name in names))
        registry = ChannelRegistry([{"id": f"{name.replace(' ', '')}.it", "name": name, "country": "IT"} for name in ("Cine34", "La7")],
                                   [], [{"code": "IT", "name": "Italy"}])
        index = logos.RegistryLogoIndex(registry, [
            {"channel": channel, "feed": None, "in_use": True, "url": f"https://list.test/{channel}.png"} for channel in registry.records])
        listed = mock.Mock(entries=[mock.Mock(epg_id=epg_id) for epg_id in CATALOG])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "logos").mkdir()
            def write(name, fields, rows):
                with (root / name).open("w", encoding="utf-8", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
                    writer.writeheader()
                    writer.writerows(rows)
            write("mapping.csv", MAPPING_COLUMNS, (
                {**row, "enabled": "FALSE" if row is rows[3] else "TRUE", "action": "KEEP", "source": "epgshare01", "epg_feed": "ALL_SOURCES1",
                 "epg_id": "Cine34.HD.it" if row is rows[1] else "", "genre": "movies", "channel_role": "linear"} for row in rows))
            write("inventory.csv", ("server_id", "stream_id", "channel_name", "category_name"), (
                {**row, "channel_name": "IT - LA7"} if row is rows[3] else row for row in rows))
            write("base.csv", generator.CONFIG_COLUMNS, ())
            (root / "catalog.csv").write_text("subject_type,subject_name,asset_kind,review_status,license_id,local_file\n")
            (root / "source.xml").write_text(
                '<tv><channel id="Cine34.HD.it"><display-name>Cine34 HD</display-name><icon src="https://logos.test/cine34.png"/></channel></tv>')
            (root / "ids.txt").write_text("")
            with mock.patch.object(generator, "parse_all_sources_text", return_value=listed), \
                    mock.patch.object(generator.RegistryLogoIndex, "from_directory", return_value=index):
                summary = generator.generate(
                    mapping_csv=root / "mapping.csv", source_xmltv=root / "source.xml", base_config=root / "base.csv",
                    output_config=root / "output.csv", logo_root=root / "logos", asset_catalog=root / "catalog.csv",
                    guide_catalog=root / "ids.txt", channel_registry_dir=root, provider_inventory_csv=root / "inventory.csv")
            with (root / "output.csv").open(encoding="utf-8", newline="") as handle:
                given = [(row["stream_id"], row["channel_name"], row["notes"].split(":")[0], row["icon_url"])
                         for row in csv.DictReader(handle) if int(row["stream_id"]) < len(names)]
        self.assertEqual(sorted(given), [
            ("0", "IT - CINE 34 HD", "REGISTRY_LOGO", "https://list.test/Cine34.it.png"),  # has the list's already
            ("1", "IT - CINE 34 UHD", "SPARE_LOGO", "https://list.test/Cine34.it.png"),  # its guide has one
            ("3", "IT - LA7", "SPARE_LOGO", "https://list.test/La7.it.png")])  # renamed since the mapping was made
        self.assertEqual(summary["spare_logo_rows"], 2)


if __name__ == "__main__":
    unittest.main()
