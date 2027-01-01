from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_vod_catalogs as vod  # noqa: E402
import private_vod_fallback as fallback  # noqa: E402

KEY_ENV = {"SKYTV_MATCH_CACHE_KEY": "unit-test-key-material-0123456789"}


def config(server_id, username="user"):
    return vod.ServerConfig(server_id=server_id, base_url="http://panel.example:8080",
                            username=username, password="secret")


SOURCE = {"get_vod_streams": [{"stream_id": 1, "name": "Film"}], "get_series": [],
          "get_vod_categories": [], "get_series_categories": [], "vod_details": {}, "series_details": {}}


class FallbackStoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.account = fallback.account_binding("server_2", "http://panel.example:8080", "user")

    def test_save_and_load_within_age_for_the_same_account_only(self):
        fallback.save_bundle(self.directory, "server_2", b'{"a":1}', self.account, now=1000)
        self.assertEqual(fallback.load_bundle(self.directory, "server_2", self.account, now=1000 + 3600),
                         (b'{"a":1}', 3600))
        other = fallback.account_binding("server_2", "http://other.example", "user")
        self.assertIsNone(fallback.load_bundle(self.directory, "server_2", other, now=1001))
        self.assertIsNone(fallback.load_bundle(self.directory, "server_2", self.account,
                                               now=1000 + fallback.DEFAULT_MAX_AGE_SECONDS + 1))

    def test_password_changes_keep_the_binding(self):
        self.assertEqual(self.account, fallback.account_binding("server_2", "http://panel.example:8080/", " user "))

    def test_tampered_bundle_is_refused(self):
        fallback.save_bundle(self.directory, "server_2", b'{"a":1}', self.account, now=1000)
        (self.directory / "server_2_vod_bundle.json").write_bytes(b'{"a":2}')
        self.assertIsNone(fallback.load_bundle(self.directory, "server_2", self.account, now=1001))

    def test_seal_and_restore_round_trip_needs_the_key(self):
        fallback.save_bundle(self.directory, "server_1", b'{"one":1}', self.account, now=10)
        fallback.save_bundle(self.directory, "server_2", b'{"two":2}' * 1000, self.account, now=20)
        sealed = self.directory / "sealed.enc"
        with mock.patch.dict(os.environ, KEY_ENV):
            self.assertTrue(fallback.seal(self.directory, sealed))
            self.assertNotIn(b'"two"', sealed.read_bytes())
            target = Path(tempfile.mkdtemp())
            self.assertTrue(fallback.restore(sealed, target))
        self.assertEqual(fallback.load_bundle(target, "server_2", self.account, now=30)[0], b'{"two":2}' * 1000)
        with mock.patch.dict(os.environ, {"SKYTV_MATCH_CACHE_KEY": "a-different-key-material-987654"}):
            self.assertFalse(fallback.restore(sealed, Path(tempfile.mkdtemp())))
        with mock.patch.dict(os.environ, {"SKYTV_MATCH_CACHE_KEY": "", "GOOGLE_SERVICE_ACCOUNT_JSON": ""}):
            self.assertFalse(fallback.seal(self.directory, self.directory / "other.enc"))


class FetchWithFallbackTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())

    def run_fetch(self, failing, hours=72):
        def fetch(_session, cfg, fetch_details):
            if cfg.server_id in failing:
                raise vod.CatalogBuildError(f"{cfg.server_id}: provider credentials were rejected.")
            return dict(SOURCE, marker=cfg.server_id)
        with mock.patch.object(vod, "fetch_live_inputs", side_effect=fetch):
            return vod._fetch_with_fallback(None, [config("server_1"), config("server_2")], self.directory,
                                            fetch_details=False, max_age_hours=hours)

    def test_a_failed_server_reuses_its_last_good_inventory(self):
        self.run_fetch(set())
        sources, reused = self.run_fetch({"server_2"})
        self.assertEqual([server for server, _source, _cfg in sources], ["server_1", "server_2"])
        self.assertEqual(sources[1][1]["marker"], "server_2")
        self.assertEqual([server for server, _age in reused], ["server_2"])

    def test_without_a_saved_inventory_the_failure_still_stops_the_build(self):
        with self.assertRaises(vod.CatalogBuildError):
            self.run_fetch({"server_2"})

    def test_every_server_failing_refuses_to_publish_old_data_only(self):
        self.run_fetch(set())
        with self.assertRaisesRegex(vod.CatalogBuildError, "No provider answered live"):
            self.run_fetch({"server_1", "server_2"})

    def test_reused_inventory_keeps_its_original_capture_time(self):
        self.run_fetch(set())
        before = json.loads((self.directory / "server_2.fallback.json").read_text())["capturedAt"]
        self.run_fetch({"server_2"})
        after = json.loads((self.directory / "server_2.fallback.json").read_text())["capturedAt"]
        self.assertEqual(before, after)

    def age_saved_list(self, server_id, days):
        path = self.directory / f"{server_id}.fallback.json"
        meta = json.loads(path.read_text())
        path.write_text(json.dumps(dict(meta, capturedAt=meta["capturedAt"] - days * 86400)))

    def test_a_server_that_stays_away_for_days_does_not_stop_the_others(self):
        workflow = (ROOT / ".github/workflows/vod.yml").read_text(encoding="utf-8")
        hours = float(re.search(r"--fallback-max-age-hours (\d+)", workflow)[1])
        self.run_fetch(set())
        self.age_saved_list("server_2", 13)
        sources, reused = self.run_fetch({"server_2"}, hours)
        self.assertEqual([server for server, _source, _cfg in sources], ["server_1", "server_2"])
        self.assertEqual([server for server, _age in reused], ["server_2"])
        # Not for ever: two weeks old is too old.
        self.age_saved_list("server_2", 2)
        with self.assertRaisesRegex(vod.CatalogBuildError, "rejected"):
            self.run_fetch({"server_2"}, hours)

    def test_workflow_wires_the_encrypted_fallback(self):
        text = (ROOT / ".github/workflows/vod.yml").read_text(encoding="utf-8")
        self.assertIn('--fallback-dir "${RUNNER_TEMP}/skytv-vod-fallback"', text)
        self.assertIn("path: .build/vod-provider-fallback.enc", text)
        self.assertNotIn("skytv-vod-fallback\n          path:", text)


if __name__ == "__main__":
    unittest.main()
