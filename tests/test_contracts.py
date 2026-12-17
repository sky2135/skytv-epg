"""The published-data contract: schemas, samples and the cross-file checks."""

from __future__ import annotations

import copy
import gzip
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_contracts as contracts  # noqa: E402

SAMPLE = ROOT / "contracts" / "samples" / "server_1"


class SampleTests(unittest.TestCase):
    def test_every_schema_is_valid(self) -> None:
        validators = contracts.load_validators()
        self.assertEqual(set(validators), set(contracts.SCHEMA_FILES))

    def test_samples_meet_the_contract(self) -> None:
        findings, summaries = contracts.run("samples", ROOT / "public", 300)
        self.assertEqual(findings.violations, [])
        self.assertGreaterEqual(len(summaries), 2)
        for summary in summaries:
            self.assertEqual(summary["xmltv"]["appProgrammesInXmltvPercent"], 100.0)


class PublicCheckTests(unittest.TestCase):
    """Breaking changes in a published directory are caught."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.public = Path(self.temp.name) / "public"
        epg = self.public / "EPG"
        xml = self.public / "epg"
        epg.mkdir(parents=True)
        xml.mkdir(parents=True)
        for kind in ("epg", "epg_v2", "metadata"):
            self._write_gz(epg / f"server_1_{kind}.json.gz", json.loads((SAMPLE / f"{kind}.json").read_text()))
        shutil.copy(SAMPLE / "live_sports.json", epg / "server_1_live_sports.json")
        with gzip.open(xml / "server_1_tivimate.xml.gz", "wb") as handle:
            handle.write((SAMPLE / "tivimate.xml").read_bytes())
        self._write_manifest()

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def _write_gz(path: Path, document: object) -> None:
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            json.dump(document, handle)

    def _write_manifest(self, **changes: object) -> None:
        epg = self.public / "EPG"
        manifest = json.loads((SAMPLE / "epg_manifest.json").read_text())
        for name_key, sha_key, size_key in (
            ("dataFile", "dataSha256", "compressedBytes"),
            ("richDataFile", "richDataSha256", "richCompressedBytes"),
            ("metadataFile", "metadataSha256", None),
            ("liveSportsFile", "liveSportsSha256", None),
        ):
            target = epg / manifest[name_key]
            manifest[sha_key] = contracts.sha256_file(target)
            if size_key:
                manifest[size_key] = target.stat().st_size
        manifest.update(changes)
        (epg / "server_1_epg_manifest.json").write_text(json.dumps(manifest))

    def _violations(self) -> list[str]:
        findings, _ = contracts.run("public", self.public, 300)
        return findings.violations

    def _edit_guide(self, kind: str, edit) -> None:
        path = self.public / "EPG" / f"server_1_{kind}.json.gz"
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            document = json.load(handle)
        edit(document)
        self._write_gz(path, document)
        self._write_manifest()

    def test_clean_copy_passes(self) -> None:
        self.assertEqual(self._violations(), [])

    def test_renamed_field_fails(self) -> None:
        self._edit_guide("epg", lambda d: d.__setitem__("streamMap", d.pop("streamToEpg")))
        self.assertTrue(any("streamToEpg" in v for v in self._violations()))

    def test_programme_without_title_fails(self) -> None:
        def edit(document):
            key = next(iter(document["programmes"]))
            document["programmes"][key][0][2] = ""
        self._edit_guide("epg", edit)
        self.assertTrue(any("bad programme" in v for v in self._violations()))

    def test_v1_and_v2_must_agree(self) -> None:
        def edit(document):
            key = next(iter(document["programmes"]))
            document["programmes"][key] = document["programmes"][key][:-1] or []
        self._edit_guide("epg_v2", edit)
        self.assertTrue(any("guide v2 has" in v for v in self._violations()))

    def test_checksum_mismatch_fails(self) -> None:
        self._write_manifest(dataSha256="0" * 64)
        self.assertTrue(any("dataSha256 does not match" in v for v in self._violations()))

    def test_guide_stream_without_metadata_fails(self) -> None:
        self._edit_guide("metadata", lambda d: d["streamMetadata"].clear())
        self.assertTrue(any("have no metadata" in v for v in self._violations()))

    def test_xmltv_programme_on_undeclared_channel_fails(self) -> None:
        text = (SAMPLE / "tivimate.xml").read_text()
        first_programme = text.index("<programme ")
        broken = text[:first_programme] + text[first_programme:].replace('channel="', 'channel="unknown-', 1)
        with gzip.open(self.public / "epg" / "server_1_tivimate.xml.gz", "wb") as handle:
            handle.write(broken.encode())
        self.assertTrue(any("undeclared channel" in v for v in self._violations()))

    def test_parity_is_reported_not_enforced(self) -> None:
        self._edit_guide("epg", lambda d: None)
        text = (SAMPLE / "tivimate.xml").read_text().replace("EPGShare Sikh Programme", "Renamed")
        with gzip.open(self.public / "epg" / "server_1_tivimate.xml.gz", "wb") as handle:
            handle.write(text.encode())
        findings, summaries = contracts.run("public", self.public, 300)
        self.assertEqual(findings.violations, [])
        self.assertLess(summaries[0]["xmltv"]["appProgrammesInXmltvPercent"], 100.0)

    def test_report_mode_exits_zero_and_enforce_exits_one(self) -> None:
        self._write_manifest(dataSha256="0" * 64)
        report = Path(self.temp.name) / "report.json"
        self.assertEqual(contracts.main(["public", "--public-dir", str(self.public), "--report", str(report)]), 0)
        self.assertFalse(json.loads(report.read_text())["enforced"])
        self.assertEqual(contracts.main(["public", "--public-dir", str(self.public), "--enforce"]), 1)


if __name__ == "__main__":
    unittest.main()
