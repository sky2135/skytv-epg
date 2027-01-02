"""Which country a list means by its codes: examples from three real lists."""
from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_epg_streaming as builder
import channel_countries as countries
import provider_list_profile as profile
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

CATALOG = (
    "BBC.One.HD.uk", "ITV1.HD.uk", "Dave.HD.uk", "Sky.News.HD.uk", "Channel.4.HD.uk", "Film4.HD.uk",
    "TVP.1.HD.pl", "TVP.2.HD.pl", "Polsat.HD.pl", "TVN.HD.pl", "TV4.HD.se", "TV6.HD.se", "SVT1.HD.se", "SVT2.HD.se",
    "Rai.1.HD.it", "Rai.2.HD.it", "Italia.1.HD.it", "TVI.HD.pt", "RTP.1.HD.pt", "SIC.HD.pt",
    "Star.Plus.HD.in", "Zee.TV.HD.in", "Colors.HD.in", "MBC.1.ae", "MBC.2.ae", "MBC.Action.ae", "MBC.Max.ae",
    "MBC.Drama.ae", "MBC.4.ae", "Rotana.Cinema.ae",
)

# A real list teaches its codes by the many names behind each. These do so here; no test looks at them.
BACKDROP = {
    ("AZ - ", "|AF| AZAM NETWORK"): "Azam One|Azam Two|Azam Sports 1|Azam Sports 2|Wasafi TV|UTV",
    ("SV - ", "|AR| SHAHID VIP"): "Al Mirath|Kasr El Nil|Bab Al Hara|Stiletto|Al Thaman|Crystal",
    ("DM - ", "|AR| DRAMA PLAY"): "Lost|Vikings|Prison Break|Dexter|Banshee|Suits",
    ("CH - ", "|AR| CHRISTIAN"): "CTV|Al Karma|Sat 7|Al Hayat|Coptic|Logos",
    ("SO - ", "|AR| SOLO NETWORK"): "Solo Cinema|Solo Kids|Solo Action|Solo Comedy|Solo Turk|Solo Series",
    ("AR - ", "|AR| MBC"): "MBC 1|MBC 2|Rotana Cinema|MBC Action|MBC Max|MBC Drama",
    ("UK: ", "UK | GENERAL"): "Sky News|Channel 4|Film4|More4|Quest|Yesterday",
    ("PK: ", "UK | ASIAN"): "ARY News|Hum TV|PTV Home|Dunya News|Express News|Samaa TV",
    ("IN: ", "UK | ASIAN"): "Star Plus|Zee TV|Colors|Sony SAB|Aaj Tak|NDTV",
    ("IN (TO) ", "Asian"): "Zee TV|Colors|Sony SAB|Aaj Tak|NDTV|Star Gold",
    ("IT (TO) ", "Italian"): "Rai 2|Italia 1|Canale 5|Rete 4|La7|Cielo",
    ("US ", "US | Entertainment"): "Bravo|Syfy|TBS|truTV|HGTV|Freeform",
    ("CA ", "ASIA | PHILIPPINES"): "Kapamilya|TFC|Teleradyo|Knowledge Channel|Myx|Cine Mo",
    ("MY: ", "MALAYALAM"): "Asianet|Kairali|Surya TV|Mazhavil Manorama|Amrita TV|Jaihind",
    ("MK: ", "|BLN| MACEDONIA"): "Sitel|Kanal 5|Alfa|Telma|Alsat|MRT 1",
    ("MK: RS - ", "|BLN| SPORTS"): "Nova Sport|Arena Sport 1|Arena Sport 2|Sport Klub 1|Sport Klub 2|Sport Klub 3",
    ("MK: HR - ", "|BLN| SPORTS"): "Arena Sport 3|Arena Sport 4|Arena Sport 5",
    ("PT (TO) ", "Portugal"): "TVI|RTP 1|RTP 2|SIC Mulher|CMTV|Benfica TV",
}

# (name as the provider sends it, its category, what a public list or the guide says, the country it is)
ONE_LIST = (
    # the folder tells what a short code is for
    ("IS - KAN 11", "|EU| ISRAEL", ("IS",), ("IL",)),
    ("IS - KESHET 12", "|EU| ISRAEL", ("IS",), ("IL",)),
    ("CR - HRT 1", "|BLN| CROATIA", ("CR",), ("HR",)),
    ("AU - ORF 1", "|EU| AUSTRIA", ("AU",), ("AT",)),
    ("AU - 7MATE MELBOURNE", "|AU| AUSTRALIA", ("AU",), ("AU",)),
    ("AU - ABC TV", "|AU| AUSTRALIA", (), ("AU",)),
    # one code in front of several countries is a part of the world
    ("SR - ATV", "|SA| SURINAME", ("SA",), ("SR",)),
    ("HA - RADIO TELE GINEN", "|SA| HAITI", ("SA",), ("HT",)),
    ("LAT - TELE URUGUAY", "|SA| LATINO", ("SA",), ()),
    # letters of the folder's own words are no country
    ("AZ - SINEMA ZETU", "|AF| AZAM NETWORK", ("AZ",), ()),
    ("SV - AL HAYBA", "|AR| SHAHID VIP", ("SV",), ()),
    ("DM - CASTLE", "|AR| DRAMA PLAY", ("DM",), ()),
    ("CH - AGHAPY TV", "|AR| CHRISTIAN", ("CH",), ()),
    ("SO - SOLO DRAMA", "|AR| SOLO NETWORK", ("SO",), ()),
    # ... but a folder that writes its country keeps it
    ("MT - CHINGUITT", "|AR| MAURITANIA", ("MT",), ("MR",)),
    # ... and so does one named after the kind of its channels, unless the code is how that begins
    ("ALPHA TV", "GR | General", (), ("GR",)),
    ("LRT PLIUS", "LT | Live TV", (), ("LT",)),
    ("PLANET DOC", "DO | DOCUMENTARY", (), ()),
    # small countries, and those whose name holds another one's
    ("TELE TCHAD", "AFRICA | CHAD", (), ("TD",)),
    ("EM TV", "PAPUA NEW GUINEA", ("GN",), ("PG",)),
    ("SSBC", "SOUTH SUDAN", ("SD",), ("SS",)),
    ("TVGE 1", "EQUATORIAL GUINEA", (), ("GQ",)),
    ("RTG 1", "GUINEA", (), ("GN",)),
    # who sells a channel is no country, the one in front of it is
    ("IN (TO) Star Plus", "Asian", ("TO",), ("IN",)),
    ("PT (TO) SIC", "Portugal", ("TO",), ("PT",)),
    ("IT (TO) Rai 1", "Italian", ("TO",), ("IT",)),
    ("(TO) Travel XP HD", "US | Entertainment", ("TO",), ()),
    ("AR (TO) BBC Arabic", "US | Entertainment", ("US",), ()),
    ("RU (TO) Gulli Girl", "US | Entertainment", ("US",), ("RU",)),
    ("US Hallmark Channel", "US | Entertainment", (), ("US",)),
    # two countries: the one of the folder, or the one whose channel it is
    ("CA (PH) GMA Life TV (B)", "ASIA | PHILIPPINES", (), ("PH",)),
    ("MK: RS - NOVA SPORT", "|BLN| SPORTS", ("MK",), ("RS",)),
    ("MK: HR - ARENA SPORT 1 UHD", "|BLN| SPORTS", ("MK",), ("HR",)),
    ("VN - CA MAU HD", "|AS| VIETNAM", (), ("VN",)),
    # in an Arabic folder only what the channel's own name says
    ("AR - FRANCE 24", "|AR| MBC", ("FR",), ("FR",)),
    ("AR - ART AFLAM 1", "|AR| MBC", ("FR",), ()),
    ("AR - MBC 4", "|AR| MBC", ("SA",), ("SA",)),
    # a few names such as "MY TV" make no mark of "MY"
    ("IR: MY TV", "|AS| IRAN", (), ("IR",)),
    ("FR| MY ZEN TV 4K", "|EU| FRANCE", (), ("FR",)),
    ("MY: GOLF CHANNEL HD", "SPORTS | GOLF", ("MY",), ("MY",)),
    # a language is no country, the one that is written out is
    ("PB: PRIME ASIA TV", "PUNJABI | CANADA", ("CA",), ("CA",)),
    ("HINDI: STAR PLUS", "HINDI", ("IN",), ("IN",)),
    # a code the names behind it prove
    ("SW | TV6", "INT | Scandinavia", ("US",), ("SE",)),
    ("SW | TV4", "INT | Scandinavia", ("GB",), ("SE",)),
    ("SW | SVT1", "INT | Scandinavia", ("CA",), ("SE",)),
    ("SW | SVT2", "INT | Scandinavia", (), ("SE",)),
    ("UK: BBC ONE", "UK | GENERAL", (), ("GB",)),
    ("UK: ITV1", "UK | GENERAL", ("GB",), ("GB",)),
    ("UK: DAVE", "UK | GENERAL", ("US",), ("GB",)),
    ("PL - TVP 1", "|PL| POLAND", (), ("PL",)),
    # a second country in front of the name wins over the folder's
    ("IE: RTE ONE", "UK | GENERAL", ("GB",), ("IE",)),
    ("PK: GEO NEWS", "UK | ASIAN", ("PK",), ("PK",)),
    # nothing to go by: what is known stays
    ("TRACE URBAN", "MUSIC", ("FR",), ("FR",)),
    ("TRACE URBAN", "MUSIC", ("FR", "US"), ("FR", "US")),
)


def reader() -> countries.CountryReader:
    rows = [(name, category) for name, category, _known, _country in ONE_LIST]
    rows += [(label + name, category) for (label, category), found in BACKDROP.items() for name in found.split("|")]
    return countries.CountryReader(rows, profile.ListProfile(rows, profile.GuideCatalog.from_ids(CATALOG)))


class ChannelCountryTests(unittest.TestCase):
    def test_any_text_can_be_read(self) -> None:
        read = reader()
        for name in ("", " ", "|", "(US)", "(US) (CA)", "TV (US) (CA)", "IN (TO)", "##### UK #####", "()", "السعودية"):
            for category in ("", "|", "US", "US | CANADA", "|AR|"):
                with self.subTest(name=name, category=category):
                    self.assertIsInstance(read.country(name, category, ("US",)), tuple)

    def test_codes_mean_what_the_list_uses_them_for(self) -> None:
        read = reader()
        for name, category, known, country in ONE_LIST:
            with self.subTest(name=name, category=category, known=known):
                self.assertEqual(read.country(name, category, known), country)


class PublishedCountryTests(unittest.TestCase):
    def row(self, **choices):
        found = builder.parse_mapping_csv(_mapping_bytes([
            _mapping_row(server_id="server_1", stream_id="1", channel_name="IS - KAN 11", category_name="|EU| ISRAEL",
                         epg_id="KAN.11.il"),
        ]), {"server_1"})
        return replace(found[0], metadata=replace(found[0].metadata, countries=["IS"], region="Europe", **choices))

    def test_the_guide_gets_the_lists_country_and_its_region(self) -> None:
        metadata = builder.with_country_of_its_list(self.row(), reader())
        self.assertEqual((metadata.countries, metadata.region), (["IL"], builder.COUNTRY_REGIONS["IL"]))

    def test_choices_of_a_reviewer_and_event_channels_stay(self) -> None:
        for choice in ({"locked": True}, {"status": "approved"}, {"source": "manual"}, {"channel_role": "event"}):
            with self.subTest(choice=choice):
                row = self.row(**choice)
                self.assertIs(builder.with_country_of_its_list(row, reader()), row.metadata)


if __name__ == "__main__":
    unittest.main()
