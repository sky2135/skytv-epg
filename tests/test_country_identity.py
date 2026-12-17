from __future__ import annotations

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import skytv_epg_country_identity as ci  # noqa: E402

CATALOG = ci.CountryCatalog([
    "TRT.1.tr", "TRT.1.HD.tr", "HBO.2.ro", "HBO.2.HD.ro", "Polsat.Doku.pl", "[KANAL9H].Kanal.9.HD.se",
    "Comédie+.fr", "NRJ.12.be", "Sky.Sports.Golf.ie", "ITV.cz", "Pink.Hits.(RS).rs",
    "Fox.Classics.mx", "Fox.Classics.co", "Canal.5.mx", "Discovery.Channel.de", "Discovery.Channel.at",
])


class CountryIdentityTests(unittest.TestCase):
    def test_channel_keys_drop_only_decoration(self):
        for name, key in (("TR: TRT 1 HD (backup)", "trt1"), ("PL | Canal+ | Polsat Doku FHD", "polsatdoku"),
                          ("(MX) (IZ) Canal 5 HD", "canal5"), ("RO - HBO 2 UHD", "hbo2"),
                          ("FRA | Comedie+ HD (Local)", "comedieplus"), ("SE: KANAL 9 HD (A)", "kanal9"),
                          ("##### DK | KIDS #####", ""), ("Sky Sports Golf SD Hevc", "skysportsgolf")):
            with self.subTest(name=name):
                self.assertEqual(ci.channel_key(name), key)

    def test_guide_keys_and_markets(self):
        self.assertEqual(ci.guide_key("TRT.1.HD.tr"), ("trt1", "tr"))
        self.assertEqual(ci.guide_key("[KANAL9H].Kanal.9.HD.se"), ("kanal9", "se"))
        self.assertEqual(ci.guide_key("Pink.Hits.(RS).rs"), ("pinkhits", "rs"))
        self.assertIsNone(ci.guide_key("no-country"))

    def test_markets_come_from_prefix_or_category_never_name_words(self):
        self.assertEqual(ci.provider_markets("RO: HBO 2", "MOVIES"), ("ro",))
        self.assertEqual(ci.provider_markets("HBO 2", "EUROPE | ROMANIA"), ("ro",))
        self.assertEqual(ci.provider_markets("Poland Today", "NEWS"), ())
        self.assertEqual(ci.provider_markets("AR - MBC 1", "|AR| ARABIC FULL SD"), ("ae", "sa"))
        self.assertIn("rs", ci.provider_markets("Pink Hits", "EUROPE | EX-YU"))

    def test_unique_family_matches_with_plainest_variant(self):
        proposal = ci.propose("TR: TRT 1 HD", "EUROPE | TURKEY", CATALOG)
        self.assertEqual((proposal.status, proposal.market), ("match", "tr"))
        self.assertEqual(proposal.guide_ids, ("TRT.1.HD.tr", "TRT.1.tr"))
        self.assertEqual(proposal.preferred_id, "TRT.1.tr")
        self.assertEqual(ci.propose("PL | Canal+ | Polsat Doku FHD", "EUROPE | POLAND", CATALOG).preferred_id, "Polsat.Doku.pl")

    def test_wrong_country_is_never_matched(self):
        # ITV exists only as a Czech channel; a UK row must not reach it.
        self.assertEqual(ci.propose("UK: ITV", "UK | GENERAL", CATALOG).status, "no_name")
        self.assertEqual(ci.propose("ITV", "NEWS", CATALOG).status, "no_market")

    def test_same_name_in_two_markets_is_ambiguous(self):
        self.assertEqual(ci.propose("LAT - FOX CLASSICS", "|SA| LATINO", CATALOG).status, "ambiguous")
        self.assertEqual(ci.propose("LAT - CANAL 5", "|SA| LATINO", CATALOG).status, "match")

    def test_secondary_markets_only_when_primary_has_nothing(self):
        self.assertEqual(ci.propose("FR - NRJ 12 HEVC", "|EU| FRANCE", CATALOG).market, "be")
        self.assertEqual(ci.propose("UK - SKY SPORTS GOLF", "|UK| SPORTS", CATALOG).market, "ie")
        # A market without listed neighbours never borrows another feed.
        self.assertEqual(ci.propose("CH - DISCOVERY CHANNEL", "|EU| SWISS", CATALOG).status, "no_name")
        self.assertEqual(ci.propose("DE - DISCOVERY CHANNEL", "|EU| GERMANY", CATALOG).market, "de")


class CountryIdentityReportTests(unittest.TestCase):
    def test_report_counts_only_linear_placeholders(self):
        import csv, gzip, json, tempfile
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import country_identity_report as report
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "reports" / "server_1").mkdir(parents=True)
            (root / "EPG").mkdir()
            with (root / "reports" / "server_1" / "server_1_guide_link_health.csv").open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["stream_id", "channel_name", "outcome"])
                writer.writeheader()
                writer.writerows([{"stream_id": "1", "channel_name": "TR: TRT 1 HD", "outcome": "placeholder"},
                                  {"stream_id": "2", "channel_name": "TR: TRT 1 HD", "outcome": "real_current"},
                                  {"stream_id": "3", "channel_name": "ESPN+ 001", "outcome": "placeholder"}])
            with gzip.open(root / "EPG" / "server_1_metadata.json.gz", "wt") as handle:
                json.dump({"streamMetadata": {"1": {"channelRole": "linear", "providerCategory": "EUROPE | TURKEY"},
                                              "2": {"channelRole": "linear"},
                                              "3": {"channelRole": "event", "providerCategory": "SPORTS"}}}, handle)
            result = report.evaluate(root, CATALOG, samples=5)
        self.assertEqual(result["servers"]["server_1"], {"market:tr": 1, "match": 1})
        self.assertEqual(result["samples"], [["server_1", "TR: TRT 1 HD", "EUROPE | TURKEY", "TRT.1.tr"]])


if __name__ == "__main__":
    unittest.main()
