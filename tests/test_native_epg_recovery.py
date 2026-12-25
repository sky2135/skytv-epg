import sys
import json
import os
import tempfile
from pathlib import Path
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import recover_native_epg as recovery

NOW = 1800000000
HEALTH = {"generatedAt": NOW-3600, "unavailableNativePanelServers": ["server_3"]}
RUNS = [{"status":"completed", "created_at":"2026-11-01T00:00:00Z"}]
GOOD = {"serverId":"server_3", "status":"ok", "usable":True}


class NativeRecoveryTests(unittest.TestCase):
    def test_plan_skips_large_cache_and_provider_work_when_healthy(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(recovery, 'Controller') as controller:
            controller.return_value.state.return_value=({**HEALTH,'unavailableNativePanelServers':[]},RUNS)
            with mock.patch.object(recovery.diagnostic,'native_epg_probe') as probe, mock.patch.dict(
                os.environ, {'GITHUB_OUTPUT':'','GITHUB_STEP_SUMMARY':''}
            ):
                report=Path(tmp)/'report.json'
                self.assertEqual(recovery.main(['plan','--report',str(report)]),0)
            self.assertFalse(json.loads(report.read_text())['probeNeeded'])
            probe.assert_not_called()

    def test_slow_probe_receipt_is_stamped_after_validation_finishes(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(recovery,'Controller') as controller:
            controller.return_value.state.return_value=(HEALTH,RUNS)
            result={'schemaVersion':1,'generation':HEALTH['generatedAt'],'targets':['server_3'],
                    'providerChecks':[GOOD],'refreshNeeded':True}
            with mock.patch.object(recovery,'probe',return_value=result), mock.patch.object(
                recovery.time,'time',side_effect=[NOW,NOW+900]
            ), mock.patch.dict(os.environ,{'SKYTV_PANEL_CACHE_DIR':'','GITHUB_OUTPUT':'','GITHUB_STEP_SUMMARY':''}):
                report=Path(tmp)/'report.json'
                recovery.main(['probe','--report',str(report)])
            receipt=json.loads(report.read_text())
            self.assertEqual(receipt['checkedAt'],NOW+900)
            self.assertTrue(recovery.dispatch_allowed(receipt,HEALTH,RUNS,NOW+901))

    def test_recently_completed_refresh_is_not_repeated_during_cdn_update(self):
        stamp=recovery.datetime.fromtimestamp(NOW-60,recovery.timezone.utc).isoformat()
        self.assertTrue(recovery.active_or_recent([{**RUNS[0],'updated_at':stamp}],NOW))

    def test_healthy_publication_does_not_contact_any_provider(self):
        with mock.patch.object(recovery.diagnostic, "native_epg_probe") as probe:
            report = recovery.probe({**HEALTH,"unavailableNativePanelServers":[]}, RUNS, NOW)
        probe.assert_not_called()
        self.assertFalse(report["refreshNeeded"])

    def test_running_refresh_prevents_duplicate_probe_and_dispatch(self):
        active=[{"status":"in_progress"}]
        with mock.patch.object(recovery.diagnostic, "native_epg_probe") as probe:
            report = recovery.probe(HEALTH, active, NOW)
        probe.assert_not_called()
        self.assertFalse(report["refreshNeeded"])

    def test_source_recovery_requests_only_one_fresh_generation_refresh(self):
        with mock.patch.object(recovery.diagnostic, "native_epg_probe", return_value=GOOD) as probe:
            report = recovery.probe(HEALTH, RUNS, NOW)
        probe.assert_called_once_with("server_3")
        self.assertTrue(recovery.dispatch_allowed(report, HEALTH, RUNS, NOW+10))
        self.assertFalse(recovery.dispatch_allowed(report, {**HEALTH,"generatedAt":NOW}, RUNS, NOW+10))
        self.assertFalse(recovery.dispatch_allowed(report, HEALTH, [{"status":"queued"}], NOW+10))
        self.assertFalse(recovery.dispatch_allowed(report, HEALTH, RUNS, NOW+601))

    def test_outage_is_reported_without_triggering_full_build(self):
        with mock.patch.object(recovery.diagnostic, "native_epg_probe", return_value={**GOOD,"usable":False,"status":"unavailable"}):
            report = recovery.probe(HEALTH, RUNS, NOW)
        self.assertFalse(report["refreshNeeded"])
        self.assertFalse(recovery.dispatch_allowed(report, HEALTH, RUNS, NOW))

    def test_source_health_cannot_select_server_one_or_arbitrary_servers(self):
        for value in (["server_1"], ["server_3","server_3"], ["arbitrary"], "server_3", [{}]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                recovery.targets({**HEALTH,"unavailableNativePanelServers":value})

    def test_mismatched_probe_cannot_authorize_refresh(self):
        with mock.patch.object(recovery.diagnostic, "native_epg_probe", return_value={**GOOD,"serverId":"server_2"}):
            report = recovery.probe(HEALTH, RUNS, NOW)
        self.assertFalse(recovery.dispatch_allowed(report, HEALTH, RUNS, NOW))


def run(started: int, status: str = "completed") -> dict:
    stamp = recovery.datetime.fromtimestamp(started, recovery.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"status": status, "created_at": stamp, "updated_at": stamp}


class SourceRenewalTests(unittest.TestCase):
    """A live refresh starts by itself when the guide source has a newer file."""
    CURRENT = {"generatedAt": NOW - 12 * 3600, "guideSourceModifiedAt": NOW - 20 * 3600,
               "unavailableNativePanelServers": []}

    def outcome(self, modified, health=CURRENT, runs=RUNS):
        report = recovery.renewal(health, runs, modified, NOW)
        self.assertEqual(report["refreshNeeded"], report["outcome"] == "source_has_newer_file")
        return report["outcome"]

    def test_only_a_newer_file_asks_for_a_refresh(self):
        self.assertEqual(self.outcome(NOW - 5 * 3600), "source_has_newer_file")
        self.assertEqual(self.outcome(NOW - 20 * 3600), "guide_is_current")
        # Written while the last build ran, after it had taken the older file.
        self.assertEqual(self.outcome(NOW - 12 * 3600 - 60), "source_has_newer_file")
        self.assertEqual(self.outcome(None), "source_date_unknown")
        self.assertEqual(self.outcome(NOW - 300), "source_just_written")

    def test_a_guide_from_before_the_source_date_was_kept_goes_by_its_own_time(self):
        older = {key: value for key, value in self.CURRENT.items() if key != "guideSourceModifiedAt"}
        self.assertEqual(self.outcome(NOW - 5 * 3600, older), "source_has_newer_file")
        self.assertEqual(self.outcome(NOW - 13 * 3600, older), "guide_is_current")

    def test_a_running_waiting_or_twice_failed_refresh_is_not_repeated(self):
        modified = NOW - 5 * 3600
        self.assertEqual(self.outcome(modified, runs=[{"status": "queued"}]), "refresh_already_active_or_recent")
        self.assertEqual(self.outcome(modified, runs=[run(NOW - 60)]), "refresh_already_active_or_recent")
        self.assertEqual(self.outcome(modified, runs=[run(NOW - 3600)]), "source_has_newer_file")
        self.assertEqual(self.outcome(modified, runs=[run(NOW - 3600), run(NOW - 7200), run(NOW - 9 * 3600)]),
                         "refresh_already_tried")

    def test_one_refresh_with_the_present_channels_is_requested(self):
        for earlier, expected in (({}, True), ({"refreshDispatched": False}, True), ({"refreshDispatched": True}, False)):
            with self.subTest(earlier=earlier), tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                    recovery, "Controller") as controller, mock.patch.object(
                    recovery, "source_modified_at", return_value=NOW - 5 * 3600), mock.patch.object(
                    recovery.time, "time", return_value=NOW), mock.patch.dict(
                    os.environ, {"GITHUB_OUTPUT": "", "GITHUB_STEP_SUMMARY": ""}):
                controller.return_value.state.return_value = (self.CURRENT, RUNS)
                report = Path(tmp) / "report.json"
                if earlier:
                    report.write_text(json.dumps(earlier))
                recovery.main(["renew", "--report", str(report)])
                written = json.loads(report.read_text())
                self.assertEqual(written["sourceRenewal"]["refreshDispatched"], expected)
                self.assertEqual(controller.return_value.dispatch.call_args_list,
                                 [mock.call(inventory_mode="existing-mappings")] if expected else [])

    def test_the_date_comes_from_the_source_and_its_absence_is_no_failure(self):
        dated = mock.Mock(status_code=200, headers={"Last-Modified": "Fri, 25 Dec 2026 05:38:58 GMT"})
        for answer, expected in ((dated, 1798177138), (mock.Mock(status_code=503, headers={}), None),
                                 (mock.Mock(status_code=200, headers={}), None),
                                 (recovery.requests.ConnectionError(), None)):
            with mock.patch.object(recovery.requests.Session, "head", side_effect=[answer]) as head:
                self.assertEqual(recovery.source_modified_at(), expected)
                self.assertEqual(head.call_args.args, (recovery.GUIDE_SOURCE,))

    def test_the_source_is_the_one_the_live_build_reads(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/main.yml").read_text(encoding="utf-8")
        self.assertIn(recovery.GUIDE_SOURCE, workflow)
