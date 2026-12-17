#!/usr/bin/env python3
"""List REVIEW rows that an approved mapping on another server could teach.

Report only: nothing is changed, approved or written back to the Sheet.

Input is one or more exports of the private ``Mappings`` rows (the Sheet
columns in ``build_epg_streaming.SHEET_COLUMNS``) as CSV, or JSON holding a
list of rows or ``{"rows": [...]}``.  For every ``REVIEW`` row the provider's
market(s) and channel identity key are derived with the same pure helpers the
country lane uses (``skytv_epg_country_identity``).  When an approved
(``AUTO_EPGSHARE``, enabled, non-synthetic) row on a *different server* has the
same ``channel_key`` and a target in the same market, the REVIEW row is a
candidate to learn from:

* ``unanimous`` - every such approved row points at one EPG ID (suggested);
* ``conflict``  - approved rows disagree; no suggestion is made.

``support_servers`` says how many distinct servers carry the approval.  The
pipeline applies the unanimous cases automatically through the bounded
``cross_server_approved`` lane (``cross_server_lane``), which adds stricter
checks than this report: human or row-bound provenance on a current row of
another server, exclusion of special rows, an exact catalog ID and the
programme gate.  This report changes nothing and remains a review aid.
Rows written by that lane are not counted as approvals here.

The detailed report names channels and stream IDs, which are private: write it
with ``--output`` to a private location.  Standard output and
``--github-summary`` carry aggregate counts only.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
for import_path in (SCRIPT_DIR, SCRIPT_DIR.parent / "src"):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

import match_confidence as confidence  # noqa: E402
import skytv_epg_country_identity as ci  # noqa: E402

REPORT_VERSION = 1


def _text(value: object) -> str:
    return str(value if value is not None else "").strip()


def load_rows(path: Path) -> list[dict[str, str]]:
    """Read mapping rows from a CSV or JSON export."""

    if path.suffix.casefold() == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, Mapping):
            payload = payload.get("rows", [])
        if not isinstance(payload, list):
            raise ValueError(f"{path}: expected a list of rows or {{\"rows\": [...]}}")
        return [
            {str(k): _text(v) for k, v in item.items()}
            for item in payload
            if isinstance(item, Mapping)
        ]
    with path.open(encoding="utf-8", newline="") as handle:
        return [{str(k): _text(v) for k, v in item.items()} for item in csv.DictReader(handle)]


def review_markets(row: Mapping[str, Any]) -> tuple[str, ...]:
    """Provider markets from the label, else the provisional target's market."""

    markets = ci.provider_markets(row.get("channel_name", ""), row.get("category_name", ""))
    if markets:
        return tuple(markets)
    fallback = confidence.guide_market(row.get("epg_id", ""))
    return (fallback,) if fallback else ()


def build_report(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    rows = list(rows)
    index = confidence.ApprovedMappingIndex.from_rows(rows)
    totals: Counter[str] = Counter()
    by_server: dict[str, Counter[str]] = {}
    candidates: list[dict[str, Any]] = []
    for row in rows:
        if _text(row.get("action")).upper() != "REVIEW":
            continue
        server_id = _text(row.get("server_id"))
        stream_id = _text(row.get("stream_id"))
        counts = by_server.setdefault(server_id, Counter())
        totals["review_rows"] += 1
        counts["review_rows"] += 1
        key = ci.channel_key(row.get("channel_name", ""))
        if len(key) < 2:
            totals["no_key_rows"] += 1
            counts["no_key_rows"] += 1
            continue
        markets = review_markets(row)
        if not markets:
            totals["no_market_rows"] += 1
            counts["no_market_rows"] += 1
            continue
        support: list[confidence.ApprovedMapping] = []
        for market in markets:
            support.extend(
                index.lookup(key, market, exclude=(server_id, stream_id), other_server_only=True)
            )
        if not support:
            continue
        target_ids = sorted({item.epg_id for item in support})
        agreement = "unanimous" if len(target_ids) == 1 else "conflict"
        suggested = target_ids[0] if agreement == "unanimous" else ""
        current = _text(row.get("epg_id"))
        totals["candidate_rows"] += 1
        counts["candidate_rows"] += 1
        totals[f"{agreement}_rows"] += 1
        counts[f"{agreement}_rows"] += 1
        if suggested and current == suggested:
            totals["already_proposed_rows"] += 1
            counts["already_proposed_rows"] += 1
        candidates.append(
            {
                "server_id": server_id,
                "stream_id": stream_id,
                "channel_name": _text(row.get("channel_name")),
                "category_name": _text(row.get("category_name")),
                "channel_key": key,
                "markets": sorted({item.market for item in support}),
                "agreement": agreement,
                "suggested_epg_id": suggested,
                "approved_epg_ids": target_ids,
                "current_epg_id": current,
                "support_servers": len({item.server_id for item in support}),
                "support": sorted(f"{item.server_id}:{item.stream_id}" for item in support),
            }
        )
    candidates.sort(
        key=lambda item: (
            item["agreement"] != "unanimous",
            -item["support_servers"],
            item["server_id"],
            item["channel_key"],
            item["stream_id"],
        )
    )
    return {
        "version": REPORT_VERSION,
        "approved_rows_indexed": len(index),
        "totals": dict(sorted(totals.items())),
        "servers": {server: dict(sorted(c.items())) for server, c in sorted(by_server.items())},
        "candidates": candidates,
    }


def aggregate_view(report: Mapping[str, Any]) -> dict[str, Any]:
    """The report without any channel identity (safe for public logs)."""

    return {key: value for key, value in report.items() if key != "candidates"}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mappings", type=Path, nargs="+", required=True,
                        help="Mapping rows exported as CSV or JSON (one or more files)")
    parser.add_argument("--output", type=Path, help="Write the detailed (private) JSON report here")
    parser.add_argument("--github-summary", action="store_true",
                        help="Print aggregate-only ::notice lines")
    args = parser.parse_args(argv)
    rows: list[dict[str, str]] = []
    for path in args.mappings:
        rows.extend(load_rows(path))
    report = build_report(rows)
    if args.output:
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(aggregate_view(report), indent=2, ensure_ascii=False))
    if args.github_summary:
        totals = report["totals"]
        print(
            "::notice title=Learn from approved mappings::"
            f"{totals.get('candidate_rows', 0)} REVIEW rows match an approved mapping on another server "
            f"({totals.get('unanimous_rows', 0)} unanimous, {totals.get('conflict_rows', 0)} conflicting)"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
