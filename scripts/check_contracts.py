#!/usr/bin/env python3
"""Check published guide files against the data contract in ``contracts/``.

The contract is the set of JSON Schemas the Android app relies on, plus a few
cross-file rules that keep the app JSON and the TiviMate XMLTV in step:

* each server's manifest, compact guide (v1), rich guide (v2), channel metadata
  and live sports feed match their schemas;
* the manifest's checksums and sizes match the files it names;
* v1 and v2 carry the same streams, schedule keys and programme count, and the
  manifest's ``programmeRows`` equals that count;
* every guide stream has a metadata entry;
* the TiviMate XMLTV is well formed, every programme names a declared channel
  and ends after it starts;
* parity: the share of app programmes (start, stop, title) that also appear in
  the XMLTV. This is reported, not enforced, until real runs show its range.

Guides can hold over a million programmes, so the JSON Schema check covers the
document with its first ``--schema-sample`` schedules, and a fast loop checks
the basic programme rules on every row.

Usage::

    python scripts/check_contracts.py samples
    python scripts/check_contracts.py public --public-dir public \
        --report public/reports/contract_check.json [--enforce]

Without ``--enforce`` violations are printed as GitHub warnings and the exit
code is 0, so the check can run beside publication before it is allowed to
block it.
"""

from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache, partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any, Iterable

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
SCHEMAS = CONTRACTS / "schemas"
SAMPLES = CONTRACTS / "samples"
SERVERS = ("server_1", "server_2", "server_3")
SCHEMA_FILES = {
    "manifest": "epg-manifest-v1.schema.json",
    "guide_v1": "epg-guide-v1.schema.json",
    "guide_v2": "epg-guide-v2.schema.json",
    "metadata": "live-metadata-v1.schema.json",
    "live_sports": "live-sports-v1.schema.json",
}
MAX_ERRORS_PER_FILE = 20


def load_validators() -> dict[str, Draft202012Validator]:
    resources = []
    for path in sorted(SCHEMAS.glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resources.append((schema["$id"], Resource.from_contents(schema)))
        resources.append((path.name, Resource.from_contents(schema)))
    registry = Registry().with_resources(resources)
    validators = {}
    for kind, name in SCHEMA_FILES.items():
        schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        validators[kind] = Draft202012Validator(schema, registry=registry)
    return validators


class Findings:
    def __init__(self) -> None:
        self.violations: list[str] = []
        self.notes: list[str] = []

    def violation(self, message: str) -> None:
        self.violations.append(message)

    def note(self, message: str) -> None:
        self.notes.append(message)


def schema_errors(validator: Draft202012Validator, document: Any, label: str, findings: Findings) -> None:
    errors = sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path))
    for error in errors[:MAX_ERRORS_PER_FILE]:
        where = "/".join(str(part) for part in error.absolute_path) or "(root)"
        findings.violation(f"{label}: {where}: {error.message[:300]}")
    if len(errors) > MAX_ERRORS_PER_FILE:
        findings.violation(f"{label}: {len(errors) - MAX_ERRORS_PER_FILE} more schema errors")


def sampled_guide(document: dict[str, Any], sample: int) -> dict[str, Any]:
    """The guide with only its first ``sample`` schedules, for the schema check."""
    trimmed = {key: value for key, value in document.items() if key != "programmes"}
    programmes = document.get("programmes")
    if isinstance(programmes, dict):
        trimmed["programmes"] = {key: programmes[key] for key in list(programmes)[:sample]}
    else:
        trimmed["programmes"] = copy.deepcopy(programmes)
    return trimmed


def guide_rows(document: dict[str, Any], version: int) -> Iterable[tuple[str, Any, Any, Any]]:
    programmes = document.get("programmes")
    if not isinstance(programmes, dict):
        return
    for key, rows in programmes.items():
        if not isinstance(rows, list):
            yield key, None, None, None
            continue
        for row in rows:
            if version == 1:
                if isinstance(row, list) and len(row) >= 3:
                    yield key, row[0], row[1], row[2]
                else:
                    yield key, None, None, None
            elif isinstance(row, dict):
                yield key, row.get("start"), row.get("stop"), row.get("title")
            else:
                yield key, None, None, None


def check_rows(document: dict[str, Any], version: int, label: str, findings: Findings) -> tuple[int, set[tuple[int, int, str]]]:
    count = 0
    bad = 0
    triples: set[tuple[int, int, str]] = set()
    for key, start, stop, title in guide_rows(document, version):
        count += 1
        ok = (
            isinstance(start, int) and not isinstance(start, bool)
            and isinstance(stop, int) and not isinstance(stop, bool)
            and isinstance(title, str) and title.strip() != ""
            and stop > start
        )
        if not ok:
            bad += 1
            if bad <= 5:
                findings.violation(f"{label}: bad programme in {key!r}: {[start, stop, title]!r:.200}")
        elif version == 1:
            triples.add((start, stop, title))
    if bad > 5:
        findings.violation(f"{label}: {bad - 5} more bad programmes")
    return count, triples


def read_json(path: Path) -> Any:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle)
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=None)  # A guide has twice as many times as programmes, and a few thousand different ones.
def parse_xmltv_time(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(datetime.strptime(value.strip(), "%Y%m%d%H%M%S %z").timestamp())
    except ValueError:
        return None


def check_xmltv(path: Path, label: str, app_triples: set[tuple[int, int, str]], findings: Findings) -> dict[str, Any]:
    opener = gzip.open if path.suffix == ".gz" else open
    channels: set[str] = set()
    programmes = 0
    undeclared = 0
    bad_times = 0
    matched: set[tuple[int, int, str]] = set()
    with opener(path, "rb") as handle:
        try:
            for _, element in ET.iterparse(handle, events=("end",)):
                if element.tag == "channel":
                    channel_id = element.get("id")
                    if channel_id:
                        channels.add(channel_id)
                    element.clear()
                elif element.tag == "programme":
                    programmes += 1
                    if element.get("channel") not in channels:
                        undeclared += 1
                    start = parse_xmltv_time(element.get("start"))
                    stop = parse_xmltv_time(element.get("stop"))
                    if start is None or stop is None or stop <= start:
                        bad_times += 1
                    else:
                        title = (element.findtext("title") or "").strip()
                        triple = (start, stop, title)
                        if triple in app_triples:
                            matched.add(triple)
                    element.clear()
        except ET.ParseError as error:
            findings.violation(f"{label}: XMLTV is not well formed: {error}")
    if undeclared:
        findings.violation(f"{label}: {undeclared} XMLTV programmes name an undeclared channel")
    if bad_times:
        findings.violation(f"{label}: {bad_times} XMLTV programmes have a bad start or stop")
    parity = round(100.0 * len(matched) / len(app_triples), 2) if app_triples else None
    if parity is not None and parity < 100:
        findings.note(f"{label}: {parity}% of app programmes also appear in the XMLTV")
    return {
        "channels": len(channels),
        "programmes": programmes,
        "appProgrammesInXmltvPercent": parity,
    }


def check_server(paths: dict[str, Path], validators: dict[str, Draft202012Validator], findings: Findings,
                 *, sample: int, verify_files: bool) -> dict[str, Any]:
    server = paths["server"]
    summary: dict[str, Any] = {"serverId": server}

    manifest = read_json(paths["manifest"])
    schema_errors(validators["manifest"], manifest, f"{server} manifest", findings)

    if verify_files:
        for name_key, sha_key, size_key in (
            ("dataFile", "dataSha256", "compressedBytes"),
            ("richDataFile", "richDataSha256", "richCompressedBytes"),
            ("metadataFile", "metadataSha256", None),
            ("liveSportsFile", "liveSportsSha256", None),
        ):
            name = manifest.get(name_key)
            if not name:
                continue
            target = paths["manifest"].parent / name
            if not target.is_file():
                findings.violation(f"{server} manifest: {name_key} {name} is missing")
                continue
            if manifest.get(sha_key) and sha256_file(target) != manifest[sha_key]:
                findings.violation(f"{server} manifest: {sha_key} does not match {name}")
            if size_key and manifest.get(size_key) != target.stat().st_size:
                findings.violation(f"{server} manifest: {size_key} does not match {name}")

    guide = read_json(paths["guide_v1"])
    schema_errors(validators["guide_v1"], sampled_guide(guide, sample), f"{server} guide v1", findings)
    count_v1, triples = check_rows(guide, 1, f"{server} guide v1", findings)
    summary["programmes"] = count_v1
    summary["streams"] = len(guide.get("streamToEpg") or {})

    if manifest.get("programmeRows") != count_v1:
        findings.violation(f"{server}: manifest programmeRows {manifest.get('programmeRows')} != guide rows {count_v1}")
    if manifest.get("serverId") != guide.get("serverId"):
        findings.violation(f"{server}: manifest and guide disagree on serverId")

    if paths.get("guide_v2") and paths["guide_v2"].is_file():
        rich = read_json(paths["guide_v2"])
        schema_errors(validators["guide_v2"], sampled_guide(rich, sample), f"{server} guide v2", findings)
        count_v2, _ = check_rows(rich, 2, f"{server} guide v2", findings)
        if count_v2 != count_v1:
            findings.violation(f"{server}: guide v2 has {count_v2} programmes, v1 has {count_v1}")
        if rich.get("streamToEpg") != guide.get("streamToEpg"):
            findings.violation(f"{server}: guide v1 and v2 map streams differently")
        if set(rich.get("programmes") or {}) != set(guide.get("programmes") or {}):
            findings.violation(f"{server}: guide v1 and v2 have different schedule keys")
        del rich

    metadata = read_json(paths["metadata"])
    schema_errors(validators["metadata"], metadata, f"{server} metadata", findings)
    missing = set(guide.get("streamToEpg") or {}) - set(metadata.get("streamMetadata") or {})
    if missing:
        findings.violation(f"{server}: {len(missing)} guide streams have no metadata, e.g. {sorted(missing)[:5]}")
    del metadata

    if paths.get("live_sports") and paths["live_sports"].is_file():
        sports = read_json(paths["live_sports"])
        schema_errors(validators["live_sports"], sports, f"{server} live sports", findings)
        summary["liveSportsEvents"] = len(sports.get("events") or [])

    del guide
    if paths.get("xmltv") and paths["xmltv"].is_file():
        summary["xmltv"] = check_xmltv(paths["xmltv"], f"{server} XMLTV", triples, findings)
    else:
        findings.violation(f"{server}: TiviMate XMLTV is missing")
    return summary


def public_paths(public_dir: Path, server: str) -> dict[str, Path] | None:
    epg = public_dir / "EPG"
    manifest = epg / f"{server}_epg_manifest.json"
    if not manifest.is_file():
        return None
    return {
        "server": server,
        "manifest": manifest,
        "guide_v1": epg / f"{server}_epg.json.gz",
        "guide_v2": epg / f"{server}_epg_v2.json.gz",
        "metadata": epg / f"{server}_metadata.json.gz",
        "live_sports": epg / f"{server}_live_sports.json",
        "xmltv": public_dir / "epg" / f"{server}_tivimate.xml.gz",
    }


def sample_paths(server_dir: Path) -> dict[str, Path]:
    return {
        "server": server_dir.name,
        "manifest": server_dir / "epg_manifest.json",
        "guide_v1": server_dir / "epg.json",
        "guide_v2": server_dir / "epg_v2.json",
        "metadata": server_dir / "metadata.json",
        "live_sports": server_dir / "live_sports.json",
        "xmltv": server_dir / "tivimate.xml",
    }


def check_published(sample: int, paths: dict[str, Path]) -> tuple[Findings, dict[str, Any]]:
    findings = Findings()
    return findings, check_server(paths, load_validators(), findings, sample=sample, verify_files=True)


def run(mode: str, public_dir: Path, sample: int) -> tuple[Findings, list[dict[str, Any]]]:
    findings = Findings()
    summaries = []
    if mode == "samples":
        validators = load_validators()
        for server_dir in sorted(p for p in SAMPLES.iterdir() if p.is_dir()):
            summaries.append(check_server(sample_paths(server_dir), validators, findings,
                                          sample=sample, verify_files=False))
    else:
        published = []
        for server in SERVERS:
            paths = public_paths(public_dir, server)
            if paths is None:
                findings.note(f"{server}: no guide published")
            else:
                published.append(paths)
        # A minute and more for each guide, so they are read side by side.
        with ProcessPoolExecutor(len(SERVERS), mp_context=get_context("fork")) as pool:
            for found, summary in pool.map(partial(check_published, sample), published):
                findings.violations += found.violations
                findings.notes += found.notes
                summaries.append(summary)
        if not summaries:
            findings.violation("no server guides found")
    return findings, summaries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("mode", choices=("samples", "public"))
    parser.add_argument("--public-dir", type=Path, default=Path("public"))
    parser.add_argument("--report", type=Path)
    parser.add_argument("--schema-sample", type=int, default=300)
    parser.add_argument("--enforce", action="store_true",
                        help="Exit 1 on any violation (always on for samples).")
    args = parser.parse_args(argv)

    findings, summaries = run(args.mode, args.public_dir, args.schema_sample)
    report = {
        "schemaVersion": 1,
        "checkedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": args.mode,
        "enforced": args.enforce or args.mode == "samples",
        "violations": findings.violations,
        "notes": findings.notes,
        "servers": summaries,
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    for note in findings.notes:
        print(f"::notice::Contract: {note}")
    level = "error" if report["enforced"] else "warning"
    for message in findings.violations:
        print(f"::{level}::Contract: {message}")
    print(f"Contract check ({args.mode}): {len(summaries)} server(s), {len(findings.violations)} violation(s).")
    return 1 if findings.violations and report["enforced"] else 0


if __name__ == "__main__":
    sys.exit(main())
