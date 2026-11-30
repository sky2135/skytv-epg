"""Offline outcome/privacy regressions for existing logical episode attempts."""
from __future__ import annotations

import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "scripts", ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import requests
import build_skytvplayer_catalog as catalog
import build_vod_catalogs as vod
import vod_series as series
from test_vod_series import CONFIG, NOW, detail, source
from test_skytvplayer_catalog import FakeTmdbClient, app_source


class DetailAttemptReasonTests(unittest.TestCase):
    def setUp(self):
        # Keep private fixture ancestors inside this owned project workspace;
        # Windows may deny inspecting the AppData ancestor of its default temp.
        self.temporary = tempfile.TemporaryDirectory(prefix="episode-reason-test-", dir=ROOT.parent)
        self.root = Path(self.temporary.name)
        self.assertEqual(self.root.resolve().parent, ROOT.parent.resolve())
        self.addCleanup(self.temporary.cleanup)
        network = mock.patch("requests.sessions.Session.request", side_effect=AssertionError("Network forbidden"))
        network.start()
        self.addCleanup(network.stop)

    def enrich(self, outcome, *, cache=None, now=NOW, value=None, **kwargs):
        response = {"side_effect": outcome} if isinstance(outcome, BaseException) else {"return_value": outcome}
        with mock.patch.object(vod, "request_panel_json", **response) as request:
            result = series.enrich_series(value or source("1"), "server_1", cache or self.root / "cache",
                                          CONFIG, object(), now=now, **kwargs)
        self.assertEqual(request.call_count, result[1]["requests"])
        self.assertEqual(sum(result[1]["detailAttemptReasonCounts"].values()), result[1]["requests"])
        self.assertEqual(set(result[1]["detailAttemptReasonCounts"]), set(series.DETAIL_ATTEMPT_REASONS))
        return result

    def assert_reason(self, stats, expected):
        self.assertEqual({key: value for key, value in stats["detailAttemptReasonCounts"].items() if value}, {expected: 1})
        self.assertEqual(stats["requests"], 1)

    def test_complete_nonempty_complete_empty_partial_and_invalid_are_distinct(self):
        partial = detail()
        partial["episodes"]["0"].append({"not_an_episode": "private-invalid-row"})
        cases = [(detail(), "complete_nonempty", "available", True),
                 ({"episodes": {}}, "complete_empty", "unavailable", True),
                 (partial, "partial_usable", "available", False),
                 ({}, "invalid_inventory", "unavailable", False),
                 ({"episodes": [], "message": "private-provider-failure"}, "invalid_inventory", "unavailable", False)]
        for number, (payload, reason, status, complete) in enumerate(cases):
            with self.subTest(reason=reason, number=number):
                _episodes, stats = self.enrich(payload, cache=self.root / str(number))
                self.assert_reason(stats, reason)
                self.assertEqual(stats["statusBySeries"]["1"], status)
                self.assertIs(stats["inventoryBySeries"]["1"]["episodeInventoryComplete"], complete)
                self.assertNotIn("private-provider", json.dumps(stats))

    def test_normalization_exception_is_invalid_inventory_without_reflecting_secret(self):
        payload = detail()
        payload["episodes"]["0"][0]["title"] = CONFIG.password
        episodes, stats = self.enrich(payload)
        self.assert_reason(stats, "invalid_inventory")
        self.assertEqual(episodes["1"], [])
        self.assertNotIn(CONFIG.password, json.dumps(stats))

    def test_safe_templates_and_typed_failures_export_only_fixed_enums(self):
        invalid_json = vod.CatalogBuildError(CONFIG.password)
        invalid_json.__cause__ = json.JSONDecodeError("private JSON failure", CONFIG.password, 0)
        cases = [(requests.Timeout(CONFIG.base_url + "?password=" + CONFIG.password), "transport_timeout"),
                 (requests.ConnectionError(CONFIG.password), "transport_error"),
                 (vod.TransientPanelRequestError(CONFIG.password, http_status=503), "http_status"),
                 (vod.CatalogBuildError("server_1: get_series_info provider returned HTTP 404."), "http_status"),
                 (vod.CatalogBuildError("server_1: provider credentials were rejected."), "auth"),
                 (vod.CatalogBuildError("server_1: unsafe provider redirect refused."), "redirect_rejected"),
                 (vod.CatalogBuildError("server_1 provider response is not valid UTF-8 JSON."), "invalid_json"),
                 (invalid_json, "invalid_json"),
                 (vod.CatalogBuildError(CONFIG.base_url + CONFIG.password), "unknown_error")]
        for number, (error, reason) in enumerate(cases):
            with self.subTest(reason=reason):
                _episodes, stats = self.enrich(error, cache=self.root / str(number))
                self.assert_reason(stats, reason)
                encoded = json.dumps(stats)
                for private in (CONFIG.password, CONFIG.base_url, "private JSON failure", "HTTP 404"):
                    self.assertNotIn(private, encoded)

    def test_context_is_typed_bounded_and_does_not_render_exception_text(self):
        class UnprintableTimeout(requests.Timeout):
            def __str__(self):
                raise AssertionError("Do not render private exception text")
        outer = vod.TransientPanelRequestError("server_1: provider request failed.")
        outer.__context__ = UnprintableTimeout(CONFIG.password)
        outer.__suppress_context__ = True
        self.assertEqual(series._detail_failure_reason(outer, "server_1"), "transport_timeout")
        cyclic = vod.CatalogBuildError(CONFIG.password)
        cyclic.__context__ = cyclic
        self.assertEqual(series._detail_failure_reason(cyclic, "server_1"), "unknown_error")
        http = requests.HTTPError(CONFIG.password)
        http.response = mock.Mock(status_code=401)
        outer.__context__ = http
        self.assertEqual(series._detail_failure_reason(outer, "server_1"), "auth")

    def test_actual_panel_retry_loop_counts_one_logical_timeout_outcome(self):
        session = mock.Mock()
        session.get.side_effect = requests.Timeout(CONFIG.base_url + CONFIG.password)
        with mock.patch.object(vod.time, "sleep"), redirect_stderr(io.StringIO()):
            _episodes, stats = series.enrich_series(source("1"), "server_1", self.root / "cache", CONFIG, session, now=NOW)
        self.assertEqual(session.get.call_count, vod.PROVIDER_REQUEST_ATTEMPTS)
        self.assert_reason(stats, "transport_timeout")
        self.assertNotIn("wireRequests", stats)

    def test_failure_and_partial_response_preserve_historical_inventory_facts(self):
        cache = self.root / "cache"
        first, initial = self.enrich(detail(), cache=cache)
        before_checked = initial["inventoryBySeries"]["1"]["episodeInventoryCheckedAt"]
        stale, failed = self.enrich(requests.Timeout(CONFIG.password), cache=cache, now="2026-10-18T12:00:00Z")
        self.assert_reason(failed, "transport_timeout")
        self.assertEqual(stale, first)
        self.assertEqual(failed["statusBySeries"]["1"], "stale")
        self.assertEqual(failed["inventoryBySeries"]["1"]["episodeInventoryCheckedAt"], before_checked)
        self.assertFalse(failed["inventoryBySeries"]["1"]["episodeInventoryComplete"])
        partial = detail("901")
        partial["episodes"]["0"].append(None)
        merged, stats = self.enrich(partial, cache=cache, now="2026-10-20T12:00:00Z")
        self.assert_reason(stats, "partial_usable")
        self.assertEqual({row["id"] for row in merged["1"]}, {"900", "901"})
        self.assertEqual(stats["statusBySeries"]["1"], "stale")
        self.assertEqual(stats["inventoryBySeries"]["1"]["episodeInventoryCheckedAt"], before_checked)
        self.assertFalse(stats["inventoryBySeries"]["1"]["episodeInventoryComplete"])

    def test_offline_fresh_cache_zero_budget_and_deadline_have_no_extra_outcomes(self):
        value = source("1", "2")
        value["series_details"]["1"] = detail()
        _, offline = self.enrich(detail(), value=value, max_requests=0)
        self.assertEqual(sum(offline["detailAttemptReasonCounts"].values()), 0)
        self.enrich(detail(), cache=self.root / "fresh")
        _, cached = self.enrich(requests.Timeout("must not run"), cache=self.root / "fresh", now="2026-10-16T13:00:00Z")
        self.assertEqual(cached["cacheHits"], 1)
        self.assertEqual(sum(cached["detailAttemptReasonCounts"].values()), 0)
        _, limited = self.enrich(detail(), cache=self.root / "limited", value=source("1", "2"), max_requests=1)
        self.assertEqual(limited["budgetDeferred"], 1)
        with mock.patch.object(series.time, "monotonic", side_effect=[0, 91]):
            _, expired = self.enrich(detail(), cache=self.root / "expired")
        self.assertTrue(expired["deadlineReached"])
        self.assertEqual(sum(expired["detailAttemptReasonCounts"].values()), 0)

    def test_supplemental_pass_reports_only_its_new_attempts(self):
        value = source("1", "2")
        first = self.enrich(vod.CatalogBuildError(CONFIG.password), value=value, max_requests=1)
        second = self.enrich({"episodes": []}, value=value, max_requests=1, previous=first)
        self.assert_reason(first[1], "unknown_error")
        self.assert_reason(second[1], "complete_empty")
        self.assertEqual(second[1]["attemptedSeriesIds"], ["2"])

    def test_builder_explicitly_merges_two_pass_reasons_into_public_index(self):
        sources = []
        for number in range(1, 4):
            value = app_source()
            if number != 1:
                value["get_series"] = []
                value["series_details"] = {}
            config = vod.ServerConfig(f"server_{number}", CONFIG.base_url, CONFIG.username, CONFIG.password)
            sources.append((config.server_id, value, config))
        calls = []
        def outcome(_session, _config, _action, *, item_id, **_kwargs):
            calls.append(item_id)
            if len(calls) == 1:
                raise vod.CatalogBuildError(CONFIG.password)
            return detail("901") if len(calls) == 2 else {"episodes": []}
        with mock.patch.object(vod, "request_panel_json", side_effect=outcome), \
                mock.patch.object(catalog, "enrich_series", wraps=series.enrich_series) as enrich:
            index = catalog.build(self.root / "public", self.root / "private", sources, FakeTmdbClient(), NOW,
                                  fetch_episodes=True, max_episode_requests=3)
        self.assertEqual(enrich.call_count, 4)  # Three first passes and one existing supplemental pass.
        self.assertEqual(len(calls), 3)
        stats = index["servers"][0]["episodeRefresh"]
        self.assertEqual(stats["requests"], 3)
        self.assertEqual(sum(stats["detailAttemptReasonCounts"].values()), 3)
        self.assertEqual({k:v for k,v in stats["detailAttemptReasonCounts"].items() if v},
                         {"unknown_error": 1, "complete_nonempty": 1, "complete_empty": 1})
        self.assertNotIn(CONFIG.password, json.dumps(index))
        vod.ensure_no_secret_reflection(index, CONFIG)
        self.assertEqual(catalog.validate(self.root / "public"), {"serverCount": 3})

    def test_fixed_reason_keys_with_positive_auth_count_pass_existing_secret_scanner(self):
        public = self.root / "public"
        public.mkdir()
        payload = {"episodeRefresh": {"requests": len(series.DETAIL_ATTEMPT_REASONS),
                   "detailAttemptReasonCounts": dict.fromkeys(series.DETAIL_ATTEMPT_REASONS, 1)}}
        vod.ensure_no_secret_reflection(payload, CONFIG)
        (public / "index.json").write_text(json.dumps(payload), encoding="utf-8")
        environment = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "PYTHONIOENCODING": "utf-8",
                       "GOOGLE_SERVICE_ACCOUNT_JSON": json.dumps({"private_key": "example-private-key-for-scanner-test"}),
                       "SERVER_1_BASE_URL": CONFIG.base_url, "SERVER_1_USERNAME": CONFIG.username,
                       "SERVER_1_PASSWORD": CONFIG.password}
        scanned = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/scan_public_secrets.py")],
                                 cwd=self.root, env=environment, capture_output=True, text=True)
        self.assertEqual(scanned.returncode, 0, scanned.stdout + scanned.stderr)


if __name__ == "__main__":
    unittest.main()
