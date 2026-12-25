from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
import provider_guide_owner as owner
import provider_list_profile as profile
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

CATALOG = (
    "PTC.Punjabi.Gold.in", "PTC.Punjabi.in", "Amar.Bangla.TV.in", "TV9.Bangla.in", "Surya.Comedy.in",
    "Zee.Bangla.in", "Sun.Music.HD.in", "Colors.Tamil.in", "BT.Sport.1.uk",
)
# A list shows by its other rows that "BD" and "IN-PUNJ" are labels.
NEIGHBOURS = [
    (f"{label} | {name}", category)
    for label, category in (("BD", "INR | Bangla"), ("IN-PUNJ", "INR | Punjabi"), ("IN", "IN | Movies"))
    for name in ("Chardikla", "Fateh", "Zoom", "Ndtv", "Epic", "Raftaar", "Sanskar")
]


def related(name, epg_id):
    return owner.related(owner.identity(name), owner.identity(owner.id_name(epg_id)))


class NameTests(unittest.TestCase):
    def test_a_short_or_changed_name_may_still_be_the_same_channel(self):
        for name, epg_id in (
            ("H2 CANADA", "History2.ca"), ("ID CANADA", "InvestigationDiscovery.ca"),
            ("NGC", "NationalGeographic.rs"), ("NAT GEO", "NationalGeographic.dk"),
            ("FETV", "FamilyEntertainment.us"), ("UP TV", "UpliftingEntertainment.us"),
            ("DIY", "US-Do It Yourself Network (USA) - East"), ("GSN", "ca.Game Show Network - East"),
            ("BNN", "BusinessNewsNetworkBloomberg.ca"), ("BTV 1", "BenficaTV.pt"),
            ("CANAL+ PL", "CanalPlusPremierLeague.fr"), ("LCN", "LeCanalNouvelles.ca"),
            ("HRT 1", "Htv1.hr"), ("BTV", "bTV.bg"), ("N-TV", "ntv.de"), ("TV 8.5", "TV85.tr"),
            ("7/8 TV", "TV78.bg"), ("V SPORT 1", "ViasatSport.se"), ("CHANNEL 9 SYDNEY", "Channel9.au"),
            ("CHANNEL 12", "12Keshet.il"), ("NEWS18 EU", "News18India.in"), ("1 MUSIC CHANNEL", "MusicChannel.ro"),
            ("DAS ERSTE", "ARD.de"), ("JEDNOTKA", "STV1.sk"), ("SS Cricket", "SuperSportCricket.za"),
            ("ΣΚΑΪ", "Alpha.gr"),
        ):
            with self.subTest(name):
                self.assertIsNot(related(name, epg_id), False)

    def test_names_without_anything_in_common_are_told_apart(self):
        for name, epg_id in (
            ("SGPC GOLDEN TEMPLE LIVE", "PTC.Punjabi.Gold..in"), ("RATWARA SAHIB", "Punjabi.Hits.in"),
            ("PREET PUNJABI", "PTC.Punjabi.in"), ("ATN Bangla", "TV9.Bangla.in"),
            ("Jamuna TV", "Amar.Bangla.TV.in"), ("VH1", "Sun.Music.HD.in"),
            ("Comedy Central", "Surya.Comedy.in"), ("CGTN News", "AccringtonStanleyFC.efl"),
            ("MLS Pass 06", "AustinFC.mls"), ("SPORT TV 7", "Canal11.pt"), ("ccHD", "CMT.us"),
            ("DISCOVERY ID", "CrimeInvestigation.us"), ("VTM GOLD", "KetnetOp12.be"),
        ):
            with self.subTest(name):
                self.assertIs(related(name, epg_id), False)

    def test_an_id_may_name_no_channel(self):
        for epg_id in ("ts943", "1069", "CheckFixtures.bossdummy", "PPV.EVENTS.Dummy.us"):
            self.assertEqual(owner.id_name(epg_id), "")
        self.assertEqual(owner.id_name("ca.Game Show Network - East"), "Game Show Network - East")
        self.assertEqual(owner.guide_country("ca.Game Show Network - East"), "ca")


class ForeignGuideTests(unittest.TestCase):
    def found(self, *carried, listed=()):
        """{channel name: proof} for (name, category, provider's EPG ID)."""
        rows = [owner.ProviderGuideRow(("server_2", str(number)), *row) for number, row in enumerate(carried)]
        names = [(row.name, row.category) for row in rows] + list(listed) + NEIGHBOURS
        reader = profile.ListProfile(names, profile.GuideCatalog.from_ids(CATALOG))
        foreign = owner.foreign_guides(rows, {"server_2": names}, {"server_2": reader}, frozenset(CATALOG))
        return {row.name: foreign[row.key] for row in rows if row.key in foreign}

    def test_the_rightful_channel_is_in_the_list(self):
        self.assertEqual(self.found(
            ("IN-PUNJ | SGPC GOLDEN TEMPLE LIVE", "INR | Punjabi", "PTC.Punjabi.Gold..in"),
            ("HU - PAX TV", "|EU| HUNGARY", "Story4.hu"),
            listed=[("IN-PUNJ | PTC Punjabi Gold", "INR | Punjabi"), ("HU - STORY4 HD", "|EU| HUNGARY")],
        ), {"IN-PUNJ | SGPC GOLDEN TEMPLE LIVE": "owner", "HU - PAX TV": "owner"})

    def test_several_channels_share_one_guide(self):
        bangla = [(f"BD | {name}", "INR | Bangla", "Mon.TV.Bangla.in") for name in ("Bijoy TV", "Somoy News TV")]
        self.assertEqual(self.found(*bangla), {"BD | Bijoy TV": "shared", "BD | Somoy News TV": "shared"})
        # Two pictures of one channel are not two channels.
        self.assertEqual(self.found(
            ("NRL | NRL TV HD", "LIVE | AFL / NRL", "NSW-SydneyFOXLEAGUE.au"),
            ("NRL | NRL TV FHD", "LIVE | AFL / NRL", "NSW-SydneyFOXLEAGUE.au")), {})

    def test_where_a_search_dumped_channels_a_vague_name_is_no_excuse(self):
        dumped = [(f"IN-PUNJ | {name}", "INR | Punjabi", "Live.Punjabi.TV.in")
                  for name in ("HAMDARD TV", "PARDESI TV", "SSTV HD", "PUNJAB STAR")]
        self.assertEqual(set(self.found(*dumped)), {name for name, _, _ in dumped})
        self.assertEqual(self.found(dumped[3]), {})

    def test_the_id_is_a_known_channel(self):
        self.assertEqual(self.found(
            ("IN | Comedy Central FHD", "IN | Movies", "Surya.Comedy.in"),
            ("MLS Pass 06 (MATCH-TIME ONLY)", "LIVE | MLS Pass", "AustinFC.mls"),
        ), {"IN | Comedy Central FHD": "catalog", "MLS Pass 06 (MATCH-TIME ONLY)": "catalog"})

    def test_the_id_is_another_countrys(self):
        self.assertEqual(self.found(
            ("IT | Sky Sports Max FHD", "IT | Sports", "SuperSport1.al"),
            ("USA - CW 11 (KPLR) ST LOUIS", "|NA| USA CW & MY", "100NLTV.nl"),
        ), {"IT | Sky Sports Max FHD": "country", "USA - CW 11 (KPLR) ST LOUIS": "country"})

    def test_different_names_alone_prove_nothing(self):
        self.assertEqual(self.found(
            ("UK | TNT Sports 1", "UK | Sports", "BTSport1.uk"),              # renamed
            ("UK | SyFy", "UK | Entertainment", "SCIFI.uk"),
            ("AEW: Dynamite (Wed)", "LIVE | Wrestling", "TBS.us"),            # a programme on its network
            ("US | TBS", "US | Entertainment", "TBS.us"),
            ("USA - AMERICATEVE", "|NA| USA GENERAL", "WJAN.us"),             # a station's call sign
            ("F1 Helmet Cam | Lando Norris - McLaren", "LIVE | F1", "F1TV.us"),
            ("F1 Helmet Cam | Pierre Gasly - Alpine", "LIVE | F1", "F1TV.us"),
            ("F1 Helmet Cam | Esteban Ocon - Haas", "LIVE | F1", "F1TV.us"),
            ("F1 Helmet Cam | Alexander Albon - Williams", "LIVE | F1", "F1TV.us"),
            ("F1 Helmet Cam | Carlos Sainz - Williams", "LIVE | F1", "F1TV.us"),
            ("F1 TV", "LIVE | F1", "F1TV.us"),
            ("TSN+ 04 :", "SPORTS | TSN+", "CheckFixtures.bossdummy"),
            ("BD | Time TV Usa", "INR | Bangla", "ts207"),
        ), {})


class BuilderTests(unittest.TestCase):
    GOLD = "PTC.Punjabi.Gold..in"

    def rows(self, *channels):
        raws = []
        for number, (name, category, action, epg_id) in enumerate(channels, 1):
            raw = _mapping_row(
                server_id="server_2", stream_id=str(number), channel_name=name, category_name=category,
                epg_id=epg_id, source="panel", epg_feed="PANEL")
            raws.append({**raw, "action": action})
        return builder.parse_mapping_csv(_mapping_bytes(raws), {"server_2"}, require_enabled_servers=False)

    def test_only_a_guide_that_a_machine_chose_is_withheld(self):
        rows = self.rows(
            ("IN-PUNJ | PTC Punjabi Gold", "INR | Punjabi", "KEEP_PANEL", self.GOLD),
            ("IN-PUNJ | SGPC GOLDEN TEMPLE LIVE", "INR | Punjabi", "KEEP_PANEL", self.GOLD),
            ("IN-PUNJ | AAB Today", "INR | Punjabi", "APPROVED", self.GOLD),
            *((name, category, "KEEP_PANEL", "ts207") for name, category in NEIGHBOURS),
        )
        changed, counts = builder.withhold_foreign_provider_guides(rows, catalog_ids=CATALOG)
        reasons = [row.runtime_synthetic_reason for row in changed]
        self.assertEqual(reasons, ["", builder.FOREIGN_GUIDE_RUNTIME_REASON] + [""] * (len(rows) - 2))
        self.assertEqual(counts, {"server_2": {"owner": 1}})
        self.assertTrue(changed[1].uses_local_synthetic)
        self.assertEqual(replace(changed[1], runtime_synthetic_reason=""), rows[1])

    def test_the_channel_gets_its_own_guide_where_there_is_one(self):
        now = 1_800_000_000
        with tempfile.TemporaryDirectory() as folder:
            db = builder.create_database(Path(folder) / "test.sqlite")
            self.addCleanup(db.close)
            db.executemany("INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)", [
                (source, channel, now + hours * 3600, now + (hours + 6) * 3600, title, "", "", "[]", 0, "{}")
                for source, channel in (("epgshare01", "Zee.Bangla.in"), ("panel:server_2", "Mon.TV.Bangla.in"))
                for hours, title in ((-1, "Morning"), (5, "Noon"), (11, "Evening"))])
            rows = self.rows(
                ("IN | Zee Bangla", "INR | Bangla", "KEEP_PANEL", "Mon.TV.Bangla.in"),
                ("IN | Somoy News TV", "INR | Bangla", "KEEP_PANEL", "Mon.TV.Bangla.in"),
                *((name, category, "KEEP_PANEL", "ts207") for name, category in NEIGHBOURS),
            )
            rows, _ = builder.withhold_foreign_provider_guides(rows, catalog_ids=CATALOG)
            rows, _ = builder.apply_guide_repairs(
                rows, db, finders=builder.guide_finders(rows, CATALOG), now_epoch=now)
        self.assertEqual((rows[0].schedule_key, rows[0].runtime_synthetic_reason), ("ALL_SOURCES1::Zee.Bangla.in", ""))
        self.assertEqual(rows[1].runtime_synthetic_reason, builder.FOREIGN_GUIDE_RUNTIME_REASON)


if __name__ == "__main__":
    unittest.main()
