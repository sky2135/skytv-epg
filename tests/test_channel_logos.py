"""Logos found by a channel's own name: examples from three real lists."""
from __future__ import annotations

import csv
import gzip
import json
import sys
import tempfile
import unittest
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

    def test_the_published_data_says_where_the_logo_is_from(self):
        def told(note):
            found = logos.logo_provenance("https://logos.test/a.png", override_notes=f"OWN_NAME_LOGO: {note}")
            return found["kind"], found["source"], found["match"], found["brandVerified"]
        self.assertEqual(told("epgshare: the listing of its own name and country"),
                         ("source_channel_logo", "epgshare", "own_name_and_country", False))
        self.assertEqual(told("iptv-org: Cine34.it, its own name in its country; https://logos.test"),
                         ("source_channel_logo", "iptv-org", "own_name_and_country", False))
        self.assertEqual(told("iptv-org: TLC.us, the same name in 31 countries; https://logos.test"),
                         ("source_channel_logo", "iptv-org", "own_name_in_many_countries", False))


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


if __name__ == "__main__":
    unittest.main()
