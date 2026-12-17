#!/usr/bin/env python3
"""Report what country-aware exact matching would recover (report only).

Reads the published guide link health CSV and channel metadata for each
server plus EPGShare's ALL_SOURCES1 channel list, and counts how many linear
channels that currently show placeholder schedules have exactly one
same-country catalog family. Nothing is changed or published.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import skytv_epg_country_identity as ci  # noqa: E402

SERVERS = ("server_1", "server_2", "server_3")


def guide_ids(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("--") and not line.strip().isdigit()]


def evaluate(public_dir: Path, catalog: ci.CountryCatalog, *, samples: int = 0) -> dict:
    report = {"servers": {}, "totals": Counter(), "samples": []}
    picked = []
    for server in SERVERS:
        csv_path = public_dir / "reports" / server / f"{server}_guide_link_health.csv"
        meta_path = public_dir / "EPG" / f"{server}_metadata.json.gz"
        if not csv_path.is_file() or not meta_path.is_file():
            continue
        with gzip.open(meta_path, "rt", encoding="utf-8") as handle:
            metadata = json.load(handle).get("streamMetadata", {})
        counts = Counter()
        with csv_path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                facts = metadata.get(row.get("stream_id", ""), {})
                if row.get("outcome") != "placeholder" or facts.get("channelRole") != "linear":
                    continue
                proposal = ci.propose(row.get("channel_name", ""), facts.get("providerCategory", ""), catalog)
                counts[proposal.status] += 1
                if proposal.status == "match":
                    counts["market:" + proposal.market] += 1
                    picked.append([server, row.get("channel_name", ""), facts.get("providerCategory", ""), proposal.preferred_id])
        report["servers"][server] = dict(sorted(counts.items()))
        report["totals"].update(counts)
    report["totals"] = dict(sorted(report["totals"].items()))
    if samples and picked:
        report["samples"] = random.Random(0).sample(picked, min(samples, len(picked)))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-dir", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True, help="ALL_SOURCES1 channel list (.txt)")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--samples", type=int, default=40)
    parser.add_argument("--github-summary", action="store_true")
    args = parser.parse_args(argv)
    catalog = ci.CountryCatalog(guide_ids(args.catalog))
    report = evaluate(args.public_dir, catalog, samples=args.samples)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    if args.github_summary:
        for server, counts in report["servers"].items():
            print(f"::notice title=Country matching ({server})::would match {counts.get('match', 0)} placeholder channels; "
                  f"ambiguous {counts.get('ambiguous', 0)}; no market {counts.get('no_market', 0)}; no name {counts.get('no_name', 0)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
