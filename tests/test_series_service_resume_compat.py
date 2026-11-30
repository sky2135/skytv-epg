"""The optional service graph must remain sealed in resume-source publications."""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for directory in (ROOT / "scripts", ROOT / "tests"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import build_skytvplayer_catalog as catalog
import series_resume_lookup as resume
import series_resume_publication as publication
import series_service_directory as services
import stage_series_resume_lookup as staging
from test_skytvplayer_catalog import FakeTmdbClient, NOW, app_source


class PlatformClient(FakeTmdbClient):
    def enrich(self, item, kind):
        result = super().enrich(item, kind)
        if kind == "series" and result["matchStatus"].startswith("matched_"):
            result["originalPlatforms"] = [{"name": "Netflix", "tmdbNetworkId": "213", "type": "streaming_service"}]
        return result


class ServiceResumeCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="service-resume-test-", dir=ROOT.parent)
        self.root = Path(self.temporary.name)
        self.assertEqual(self.root.resolve().parent, ROOT.parent.resolve())
        self.addCleanup(self.temporary.cleanup)
        self.source = self.root / "app"
        with mock.patch("requests.sessions.Session.request", side_effect=AssertionError("Network forbidden")), \
                mock.patch.object(catalog, "MAX_SHARD_RECORDS", 1):
            self.index = catalog.build(self.source, self.root / "private", [("server_1", app_source(), None)], PlatformClient(), NOW)
        self.reference = self.index["servers"][0]["series"]
        self.manifest = catalog.read_artifact(self.source, self.reference)
        self.assertIn("originalPlatformIndex", self.manifest)

    def located(self):
        for ordinal, reference in enumerate(self.manifest["shards"]):
            for item in catalog.read_artifact(self.source, reference)["items"]:
                yield item, ordinal

    def write(self, name="resume", reference=None):
        return resume.write_series_resume_lookup(self.source, self.root / name, "server_1", reference or self.reference)

    def manifest_reference(self, payload):
        return catalog.write_artifact(self.source, "server_1_series_manifest", payload,
                                      compressed=False, count=len(payload["shards"]))

    def test_resume_binds_final_manifest_and_validates_every_directory_child(self):
        refs = services.validate_directory(self.source, self.manifest, self.located())
        self.assertGreaterEqual(len(refs), 2)
        reference = self.write()
        root = catalog.read_artifact(self.root / "resume", reference)
        self.assertEqual(root["seriesManifestSha256"], self.reference["sha256"])
        metrics = resume.validate_series_resume_lookup(self.root / "resume", reference, source_dir=self.source,
                                                      server_id="server_1", series_ref=self.reference)
        self.assertEqual(metrics["seriesRecords"], self.manifest["totalRecords"])

    def test_missing_or_corrupt_directory_child_blocks_before_resume_output(self):
        refs = services.validate_directory(self.source, self.manifest, self.located())
        self.assertGreaterEqual(len(refs), 2)
        path = self.source / refs[-1]["file"]
        saved = path.read_bytes()
        for number, corrupt in enumerate((None, b"corrupt public child")):
            with self.subTest(corrupt=corrupt is not None):
                if corrupt is None:
                    path.unlink()
                else:
                    path.write_bytes(corrupt)
                try:
                    with self.assertRaises(resume.ResumeLookupError):
                        self.write("rejected-" + str(number))
                    self.assertFalse((self.root / ("rejected-" + str(number))).exists())
                finally:
                    path.write_bytes(saved)

    def test_null_directory_is_absent_but_unknown_manifest_extension_is_rejected(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["originalPlatformIndex"] = None
        self.write("null-directory", self.manifest_reference(manifest))
        manifest["unknownManifestExtension"] = None
        with self.assertRaises(resume.ResumeLookupError):
            self.write("invalid-extension", self.manifest_reference(manifest))
        self.assertFalse((self.root / "invalid-extension").exists())

    def test_reordered_shards_cannot_reuse_old_directory_binding(self):
        self.assertGreater(len(self.manifest["shards"]), 1)
        manifest = copy.deepcopy(self.manifest)
        manifest["shards"].reverse()
        with self.assertRaises(resume.ResumeLookupError):
            self.write("wrong-shard-order", self.manifest_reference(manifest))
        self.assertFalse((self.root / "wrong-shard-order").exists())

    def test_raw_inline_numeric_tokens_fail_before_resume_output(self):
        raw = catalog.json_bytes(self.manifest)
        needle = b'"shardOrdinals":[0'
        self.assertIn(needle, raw)
        for number, token in enumerate((b"-0", b"0.0", b"0e0")):
            with self.subTest(token=token):
                changed = raw.replace(needle, b'"shardOrdinals":[' + token, 1)
                # The usual decoder discards this lexical distinction.
                self.assertEqual(json.loads(changed), self.manifest)
                digest = hashlib.sha256(changed).hexdigest()
                path = self.source / f"raw_series_manifest.{digest[:16]}.json"
                path.write_bytes(changed)
                reference = {"file": path.name, "sha256": digest, "compressedBytes": len(changed),
                             "uncompressedBytes": len(changed), "recordCount": len(self.manifest["shards"])}
                output = "bad-token-" + str(number)
                with self.assertRaises(resume.ResumeLookupError):
                    self.write(output, reference)
                self.assertFalse((self.root / output).exists())

    def test_manifest_token_guard_leaves_ordinary_float_facts_unchanged(self):
        manifest = copy.deepcopy(self.manifest)
        # A legacy ordinary field is outside this helper's optional domain.
        manifest["legacyRating"] = 7.5
        reference = self.manifest_reference(manifest)
        decoded = resume._read_artifact(self.source, reference, compressed_limit=64 * 1024 * 1024,
                                        expanded_limit=64 * 1024 * 1024)
        self.assertEqual(decoded, manifest)

    def stage(self, roots=None, name="stage"):
        import hashlib
        index = self.source / "index.json"
        return staging.stage(index, roots or [self.source], self.root / name,
                             expected_index_sha256=hashlib.sha256(index.read_bytes()).hexdigest(), server_ids=["server_1"])

    def test_stage_copies_every_directory_child_and_preserves_source_index(self):
        refs = services.validate_directory(self.source, self.manifest, self.located())
        before = (self.source / "index.json").read_bytes()
        report = self.stage()
        self.assertEqual(report["status"], "validated_local_stage_only")
        for reference in refs:
            self.assertEqual((self.root / "stage/inputs" / reference["file"]).read_bytes(),
                             (self.source / reference["file"]).read_bytes())
        self.assertEqual((self.source / "index.json").read_bytes(), before)

    def test_stage_recovers_witness_children_from_layered_artifact_roots(self):
        refs = services.validate_directory(self.source, self.manifest, self.located())
        recovery = self.root / "recovered"
        recovery.mkdir()
        for reference in refs:
            path = self.source / reference["file"]
            (recovery / path.name).write_bytes(path.read_bytes())
            path.unlink()
        report = self.stage([self.source, recovery])
        self.assertEqual(report["status"], "validated_local_stage_only")
        for reference in refs:
            self.assertTrue((self.root / "stage/inputs" / reference["file"]).is_file())

    def test_stage_reports_missing_child_as_dependency_without_output_graph(self):
        refs = services.validate_directory(self.source, self.manifest, self.located())
        missing = refs[-1]
        (self.source / missing["file"]).unlink()
        report = self.stage()
        self.assertEqual(report["status"], "blocked_missing_checksum_linked_inputs")
        self.assertIn(missing["file"], [ref["file"] for ref in report["missingArtifacts"]])
        self.assertFalse((self.root / "stage/artifacts").exists())

    def test_attachment_rechecks_directory_child_pins_before_index_commit(self):
        import hashlib
        refs = services.validate_directory(self.source, self.manifest, self.located())
        self.assertGreaterEqual(len(refs), 2)
        child = self.source / refs[-1]["file"]
        index_bytes = (self.source / "index.json").read_bytes()
        original = publication._preflight_artifacts
        def change_after_validation(*args):
            original(*args)
            child.write_bytes(b"late directory child change")
        with mock.patch.object(publication, "_preflight_artifacts", side_effect=change_after_validation):
            with self.assertRaises(publication.SeriesResumePublicationError):
                publication.attach(self.source, enabled=True, expected_servers=["server_1"],
                                   expected_index_sha256=hashlib.sha256(index_bytes).hexdigest())
        self.assertEqual((self.source / "index.json").read_bytes(), index_bytes)
        self.assertFalse(list(self.source.glob("*_resume_*.json.gz")))


if __name__ == "__main__":
    unittest.main()
