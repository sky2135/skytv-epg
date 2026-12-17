from __future__ import annotations

import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
for import_path in (REPO_ROOT / "tests", REPO_ROOT / "scripts", REPO_ROOT / "src"):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

import learn_from_approved_report as learn  # noqa: E402
import match_confidence as mc  # noqa: E402
import test_country_identity_lane as lane_fixtures  # noqa: E402
from test_country_identity_lane import STRONG, row  # noqa: E402


def approved(stream_id: str, name: str, epg_id: str, *, server_id: str, **extra: str) -> dict[str, str]:
    fields = {"action": "AUTO_EPGSHARE", "enabled": "TRUE", "epg_id": epg_id,
              "notes": "auto-map-v2 method=strict", **extra}
    return row(stream_id, name, server_id=server_id, **fields)


class ScoreTests(unittest.TestCase):
    def test_weights_add_up_to_one_hundred(self):
        best = mc.score(mc.ConfidenceInputs("strict", 40, True, "explicit", 0, "agree"))
        self.assertEqual(best.score, 100)
        self.assertEqual(dict(best.components),
                         {"method": 40, "programme": 25, "market": 15, "competitors": 10, "prior": 10})
        self.assertEqual(best.band, "high")
        self.assertTrue(best.note().startswith("confidence=100 (method=40,"))

    def test_method_tiers(self):
        self.assertEqual(mc.method_points("strict"), 40)
        self.assertEqual(mc.method_points("canonical_identity"), 40)
        self.assertEqual(mc.method_points("approved_knowledge"), 36)
        self.assertEqual(mc.method_points("token_multiset"), 28)
        self.assertEqual(mc.method_points("country_exact_identity"), 26)
        self.assertEqual(mc.method_points("contextual_fuzzy"), 0)
        self.assertEqual(mc.method_points(""), 0)

    def test_programme_gate_strength(self):
        self.assertEqual(mc.programme_points(100, gate_passed=False), 0)
        self.assertEqual(mc.programme_points(1, gate_passed=True), 0)
        self.assertEqual(mc.programme_points(2, gate_passed=True), 10)
        self.assertEqual(mc.programme_points(6, gate_passed=True), 15)
        self.assertEqual(mc.programme_points(12, gate_passed=True), 20)
        self.assertEqual(mc.programme_points(24, gate_passed=True), 25)

    def test_market_agreement(self):
        self.assertEqual(mc.market_agreement({"RO"}, explicit_market="RO", route_explicit=True), "explicit")
        self.assertEqual(mc.market_agreement({"GB"}, explicit_market="UK", route_explicit=True), "explicit")
        self.assertEqual(mc.market_agreement({"US"}, route_plan=("CA", "US")), "routed")
        self.assertEqual(mc.market_agreement({"RO"}, explicit_market="HU", route_explicit=True), "conflict")
        self.assertEqual(mc.market_agreement({"RO"}, explicit_market="LATAM", route_explicit=True), "unrouted")
        self.assertEqual(mc.market_agreement({"RO"}), "unrouted")
        self.assertEqual(mc.market_agreement(()), "unknown")
        self.assertEqual(mc.market_agreement({"RO", "HU"}), "unknown")
        self.assertEqual(mc.market_agreement({"ALL"}), "unknown")

    def test_competitors(self):
        self.assertEqual([mc.competitor_points(n) for n in (0, 1, 2, 3, 4, 9)], [10, 6, 3, 3, 0, 0])

    def test_minimal_passing_country_match_is_medium(self):
        result = mc.score(mc.ConfidenceInputs("country_exact_identity", 2, True, "explicit", 1))
        self.assertEqual(result.score, 26 + 10 + 15 + 6)
        self.assertEqual(result.band, "medium")

    def test_failed_gate_and_conflict_is_low(self):
        result = mc.score(mc.ConfidenceInputs("token_multiset", 50, False, "conflict", 5, "differs"))
        self.assertEqual(result.score, 28)
        self.assertEqual(result.band, "low")

    def test_aggregate_counts_only(self):
        high = mc.score(mc.ConfidenceInputs("strict", 40, True, "explicit", 0, "agree"))
        low = mc.score(mc.ConfidenceInputs("country_exact_identity", 2, False, "unknown", 4, "differs"))
        stats = mc.aggregate([(high, True), (low, True), (low, False)])
        self.assertEqual(stats["scored_rows"], 3)
        self.assertEqual(stats["approved_rows"], 2)
        self.assertEqual(stats["approved_min"], low.score)
        self.assertEqual(stats["approved_low_rows"], 1)
        self.assertEqual((stats["high_rows"], stats["low_rows"]), (1, 2))
        self.assertEqual((stats["prior_agree_rows"], stats["prior_differs_rows"]), (1, 2))
        self.assertEqual(stats["approved_mean"], round((100 + low.score) / 2))
        self.assertEqual(set(stats), set(mc.STAT_FIELDS))
        self.assertEqual(mc.aggregate([]), mc.empty_stats())


class ApprovedIndexTests(unittest.TestCase):
    def test_only_enabled_real_auto_rows_are_indexed(self):
        rows = [
            approved("1", "RO: HBO 2", "HBO.2.ro", server_id="server_2"),
            approved("2", "RO: HBO 2", "HBO.2.ro", server_id="server_2", enabled="FALSE"),
            approved("3", "RO: HBO 2", "Synthetic.Movie.local", server_id="server_2"),
            approved("4", "RO: HBO 2", "24.7.dummy.us", server_id="server_2"),
            approved("5", "RO: HBO 2", "HBO.2.ro", server_id="server_2", action="REVIEW"),
            approved("6", "RO: HBO 2", "HBO.2.ro", server_id="server_2", source="dummy"),
            approved("7", "RO: HBO 2", "HBO.2.ro", server_id="server_2",
                     notes="coverage-fallback-v1 source=local-synthetic"),
        ]
        index = mc.ApprovedMappingIndex.from_rows(rows)
        self.assertEqual(len(index), 1)

    def test_prior_agree_differs_none(self):
        index = mc.ApprovedMappingIndex.from_rows([
            approved("1", "RO: HBO 2 HD", "HBO.2.ro", server_id="server_2"),
        ])
        self.assertEqual(index.prior(channel_name="RO| HBO 2", epg_id="HBO.2.ro"), "agree")
        self.assertEqual(index.prior(channel_name="RO| HBO 2", epg_id="HBO.2.HD.ro"), "differs")
        self.assertEqual(index.prior(channel_name="RO| HBO 3", epg_id="HBO.3.ro"), "none")
        # The row itself is never its own evidence.
        self.assertEqual(
            index.prior(channel_name="RO: HBO 2 HD", epg_id="HBO.2.ro", exclude=("server_2", "1")),
            "none",
        )


class IntegrationTests(unittest.TestCase):
    """The score is reported, and never changes what gets written."""

    def run_lane(self, **kwargs):
        return lane_fixtures.CountryLaneIntegrationTests.run_lane(None, **kwargs)

    def test_country_approval_is_scored_without_changing_rows(self):
        outcome = self.run_lane(new=[row("1")])
        result = outcome.rows[0]
        self.assertEqual((result["action"], result["enabled"], result["epg_id"]),
                         ("AUTO_EPGSHARE", "TRUE", "HBO.2.ro"))
        self.assertNotIn("confidence", result["notes"])
        self.assertNotIn("confidence", result["reason"])
        stats = outcome.match_confidence_stats
        self.assertEqual((stats["scored_rows"], stats["approved_rows"], stats["errors"]), (1, 1, 0))
        # country method 26 + two strong programmes 10 + explicit RO 15 + one HD variant 6.
        self.assertEqual(outcome.match_confidence_by_key[("server_1", "1")], 57)
        summary = outcome.summary_fields()
        self.assertEqual(summary["match_confidence_approved_mean"], 57)
        self.assertEqual(summary["match_confidence_version"], mc.CONFIDENCE_VERSION)
        self.assertFalse(any(isinstance(key, tuple) for key in summary))

    def test_identical_approved_mapping_elsewhere_raises_score_only(self):
        baseline = self.run_lane(new=[row("1")])
        supported = self.run_lane(
            new=[row("1")],
            mapping=[approved("9", "RO: HBO 2", "HBO.2.ro", server_id="server_2")],
        )
        self.assertEqual(supported.rows, baseline.rows)
        self.assertEqual(supported.match_confidence_by_key[("server_1", "1")], 67)
        self.assertEqual(supported.match_confidence_stats["prior_agree_rows"], 1)

    def test_rejected_gate_is_scored_low_and_stays_review(self):
        outcome = self.run_lane(
            new=[row("1")],
            schedules={"HBO.2.ro": lane_fixtures.WEAK, "Good.Channel.us2": STRONG},
            sections={"RO1": ("HBO.2.ro",), "US2": ("Good.Channel.us2",)},
        )
        self.assertEqual(outcome.rows[0]["enabled"], "FALSE")
        stats = outcome.match_confidence_stats
        self.assertEqual((stats["scored_rows"], stats["approved_rows"], stats["low_rows"]), (1, 0, 0))
        self.assertEqual(outcome.match_confidence_by_key[("server_1", "1")], 26 + 15 + 10)

    def test_no_proposal_means_nothing_scored(self):
        outcome = self.run_lane(new=[row("1")], limit=0)
        self.assertEqual(outcome.match_confidence_stats["scored_rows"], 0)
        self.assertEqual(outcome.summary_fields()["match_confidence_scored_rows"], 0)


class LearnReportTests(unittest.TestCase):
    ROWS = [
        approved("10", "RO: HBO 2", "HBO.2.ro", server_id="server_2"),
        approved("11", "RO: HBO 2 FHD", "HBO.2.ro", server_id="server_3"),
        approved("12", "|RO| Pro TV", "Pro.TV.ro", server_id="server_2"),
        approved("13", "RO: Pro TV HD", "Pro.TV.HD.ro", server_id="server_3"),
        approved("14", "RO: Digi 24", "Digi.24.ro", server_id="server_1"),
        row("1", "RO: HBO 2"),  # unanimous, two servers
        row("2", "RO: Pro TV"),  # conflicting approvals
        row("3", "RO: Digi 24"),  # approved only on its own server
        row("4", "HU: HBO 2", category="EUROPE | HUNGARY"),  # other market
        row("5", "HBO 2", category="MOVIES"),  # no market
        row("6", "RO: HBO 2", server_id="server_2", epg_id="HBO.2.ro"),
    ]

    def test_report_lists_cross_server_candidates(self):
        report = learn.build_report(self.ROWS)
        self.assertEqual(report["approved_rows_indexed"], 5)
        totals = report["totals"]
        self.assertEqual(totals["review_rows"], 6)
        self.assertEqual(totals["candidate_rows"], 3)
        self.assertEqual((totals["unanimous_rows"], totals["conflict_rows"]), (2, 1))
        self.assertEqual(totals["no_market_rows"], 1)
        self.assertEqual(totals["already_proposed_rows"], 1)
        by_stream = {(c["server_id"], c["stream_id"]): c for c in report["candidates"]}
        self.assertEqual(set(by_stream), {("server_1", "1"), ("server_1", "2"), ("server_2", "6")})
        first = by_stream[("server_1", "1")]
        self.assertEqual((first["agreement"], first["suggested_epg_id"], first["support_servers"]),
                         ("unanimous", "HBO.2.ro", 2))
        self.assertEqual(first["support"], ["server_2:10", "server_3:11"])
        conflict = by_stream[("server_1", "2")]
        self.assertEqual((conflict["suggested_epg_id"], conflict["approved_epg_ids"]),
                         ("", ["Pro.TV.HD.ro", "Pro.TV.ro"]))
        # Same-server approval is not evidence for a row on that server.
        self.assertEqual(by_stream[("server_2", "6")]["support"], ["server_3:11"])
        self.assertEqual(report["candidates"][0]["stream_id"], "1")

    def test_cli_reads_csv_and_json_and_keeps_stdout_aggregate(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            columns = list(self.ROWS[0])
            csv_path = base / "server_2.csv"
            with csv_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=columns)
                writer.writeheader()
                writer.writerows(self.ROWS[:5])
            json_path = base / "server_1.json"
            json_path.write_text(json.dumps({"rows": self.ROWS[5:]}), encoding="utf-8")
            output = base / "report.json"
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = learn.main(["--mappings", str(csv_path), str(json_path),
                                   "--output", str(output), "--github-summary"])
            self.assertEqual(code, 0)
            printed = buffer.getvalue()
            self.assertNotIn("HBO", printed)
            self.assertIn("3 REVIEW rows match an approved mapping", printed)
            detailed = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len(detailed["candidates"]), 3)


if __name__ == "__main__":
    unittest.main()
