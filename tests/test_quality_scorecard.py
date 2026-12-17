from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import quality_scorecard as scorecard  # noqa: E402

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)


def live_report():
    return {"servers": [
        {"serverId": "server_1", "metadata": {"channelRows": 100, "knownGenre": 80, "knownLanguage": 70, "logoUrl": 90},
         "guideModes": {"epgshare": 20, "panel": 10, "synthetic": 70}, "realProgrammeRows": 1000,
         "syntheticProgrammeRows": 5000, "realProgrammeFieldCounts": {"description": 900}},
        {"serverId": "server_2", "metadata": {"channelRows": 100, "knownGenre": 100},
         "guideModes": {"epgshare": 50, "synthetic": 50}, "realProgrammeRows": 0},
    ]}


def vod_report():
    return {"allRecords": {"server_1/movie": {"total": 200, "verifiedTmdb": 150},
                           "server_1/series": {"total": 10, "verifiedTmdb": 9},
                           "server_2/movie": {"total": 0, "verifiedTmdb": 0}},
            "metadataMatchCounts": {"server_1/movie": {"matched_search": 150, "no_match": 50}}}


class QualityScorecardTests(unittest.TestCase):
    def write(self, root, live=None, vod=None):
        if live is not None:
            (root / "reports").mkdir()
            (root / "reports" / "live_enrichment.json").write_text(json.dumps(live))
        if vod is not None:
            (root / "skytvplayer").mkdir()
            (root / "skytvplayer" / "identity_coverage.json").write_text(json.dumps(vod))

    def test_headline_percentages_per_server_and_total(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, live_report(), vod_report())
            result = scorecard.build(root, now=NOW)
        totals, one = result["totals"], result["servers"]["server_1"]
        self.assertEqual(one["liveChannelsWithRealGuide"], {"count": 30, "total": 100, "percent": 30.0})
        self.assertEqual(totals["liveChannelsWithRealGuide"]["percent"], 40.0)
        self.assertEqual(one["realProgrammesWithDescription"]["percent"], 90.0)
        self.assertEqual(totals["moviesMatched"], {"count": 150, "total": 200, "percent": 75.0})
        self.assertEqual(totals["seriesMatched"]["percent"], 90.0)
        self.assertIsNone(result["servers"]["server_2"]["moviesMatched"]["percent"])
        self.assertEqual(one["movieMatchStatuses"], {"matched_search": 150, "no_match": 50})
        self.assertEqual(result["history"], [{"date": "2026-12-17", **{k: v["percent"] for k, v in totals.items()}}])
        self.assertIn("| Live channels with a real schedule | 40.0% (80/200) |", scorecard.markdown(result))

    def test_history_replaces_same_day_and_reports_change(self):
        previous = [{"date": "2026-12-15", "moviesMatched": 70.0}, {"date": "2026-12-16", "moviesMatched": 72.5},
                    {"date": "2026-12-17", "moviesMatched": 1.0}, "bad"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, vod=vod_report())
            result = scorecard.build(root, previous=[row for row in previous if isinstance(row, dict)], now=NOW)
        self.assertEqual([row["date"] for row in result["history"]], ["2026-12-15", "2026-12-16", "2026-12-17"])
        text = scorecard.markdown(result)
        self.assertIn("Change since 2026-12-16: Movies matched to TMDB: +2.5 points", text)
        self.assertIn("Unavailable this run: live report.", text)

    def test_missing_or_malformed_reports_never_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "reports").mkdir()
            (root / "reports" / "live_enrichment.json").write_text("{not json")
            self.assertEqual(scorecard.main(["--public-dir", directory, "--previous-url", ""]), 0)
            written = json.loads((root / "quality" / "scorecard.json").read_text())
        self.assertEqual(written["sources"], {"live": False, "vod": False})
        self.assertEqual(written["totals"], {})

    def test_history_is_bounded(self):
        previous = [{"date": f"2020-01-{i:03d}"} for i in range(500)]
        with tempfile.TemporaryDirectory() as directory:
            result = scorecard.build(Path(directory), previous=previous, now=NOW)
        self.assertEqual(len(result["history"]), scorecard.HISTORY_LIMIT)
        self.assertEqual(result["history"][-1]["date"], "2026-12-17")


if __name__ == "__main__":
    unittest.main()
