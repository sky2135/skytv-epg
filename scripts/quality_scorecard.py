#!/usr/bin/env python3
"""Build one plain quality scorecard from the published audit reports.

The live guide audit (reports/live_enrichment.json) and the VOD identity
audit (skytvplayer/identity_coverage.json) already measure everything in
detail. This script reduces them to a few headline percentages per server,
keeps a short daily history so changes can be compared run to run, and
writes quality/scorecard.json plus a Markdown summary.

It reads only published, public reports and never fails a publication: a
missing or malformed report is recorded as unavailable.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

SCHEMA_VERSION = 1
HISTORY_LIMIT = 120
MAX_REPORT_BYTES = 16 * 1024 * 1024
LIVE_REPORT = Path("reports") / "live_enrichment.json"
VOD_REPORT = Path("skytvplayer") / "identity_coverage.json"
OUTPUT = Path("quality") / "scorecard.json"
SUMMARY = Path("quality") / "scorecard.md"
DEFAULT_PREVIOUS_URL = "https://sky2135.github.io/skytv-epg/quality/scorecard.json"
REAL_GUIDE_MODES = ("epgshare", "panel")
HEADLINES = (
    ("liveChannelsWithRealGuide", "Live channels with a real schedule"),
    ("realProgrammesWithDescription", "Real programmes with a description"),
    ("liveChannelsWithKnownGenre", "Live channels with a known genre"),
    ("liveChannelsWithLogo", "Live channels with a logo"),
    ("moviesMatched", "Movies matched to TMDB"),
    ("seriesMatched", "Series matched to TMDB"),
)


def _count(value: object) -> int:
    return value if type(value) is int and value >= 0 else 0


def _percent(part: int, whole: int) -> float | None:
    return round(100.0 * part / whole, 1) if whole > 0 else None


def _metric(part: int, whole: int) -> dict[str, Any]:
    return {"count": part, "total": whole, "percent": _percent(part, whole)}


def _read(path: Path) -> Mapping[str, Any] | None:
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_REPORT_BYTES:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def live_scores(report: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not report or not isinstance(report.get("servers"), list):
        return None
    servers = {}
    for server in report["servers"]:
        if not isinstance(server, dict) or not isinstance(server.get("serverId"), str):
            continue
        metadata = server.get("metadata") if isinstance(server.get("metadata"), dict) else {}
        modes = server.get("guideModes") if isinstance(server.get("guideModes"), dict) else {}
        fields = server.get("realProgrammeFieldCounts") if isinstance(server.get("realProgrammeFieldCounts"), dict) else {}
        channels = _count(metadata.get("channelRows"))
        real_rows = _count(server.get("realProgrammeRows"))
        servers[server["serverId"]] = {
            "channels": channels,
            "liveChannelsWithRealGuide": _metric(sum(_count(modes.get(mode)) for mode in REAL_GUIDE_MODES), channels),
            "liveChannelsWithKnownGenre": _metric(_count(metadata.get("knownGenre")), channels),
            "liveChannelsWithKnownLanguage": _metric(_count(metadata.get("knownLanguage")), channels),
            "liveChannelsWithLogo": _metric(_count(metadata.get("logoUrl")), channels),
            "realProgrammesWithDescription": _metric(_count(fields.get("description")), real_rows),
            "realProgrammes": real_rows,
            "placeholderProgrammes": _count(server.get("syntheticProgrammeRows")),
        }
    return servers or None


def vod_scores(report: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not report or not isinstance(report.get("allRecords"), dict):
        return None
    servers: dict[str, dict[str, Any]] = {}
    counts = report.get("metadataMatchCounts") if isinstance(report.get("metadataMatchCounts"), dict) else {}
    for group, bucket in report["allRecords"].items():
        if not isinstance(group, str) or group.count("/") != 1 or not isinstance(bucket, dict):
            continue
        server_id, kind = group.split("/")
        if kind not in {"movie", "series"}:
            continue
        key = "moviesMatched" if kind == "movie" else "seriesMatched"
        entry = servers.setdefault(server_id, {})
        entry[key] = _metric(_count(bucket.get("verifiedTmdb")), _count(bucket.get("total")))
        statuses = counts.get(group)
        if isinstance(statuses, dict):
            entry[kind + "MatchStatuses"] = {str(k): _count(v) for k, v in sorted(statuses.items())}
    return servers or None


def _totals(servers: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    totals: dict[str, Any] = {}
    for name, _label in HEADLINES:
        part = whole = 0
        seen = False
        for server in servers.values():
            metric = server.get(name)
            if isinstance(metric, dict):
                seen = True
                part += _count(metric.get("count"))
                whole += _count(metric.get("total"))
        if seen:
            totals[name] = _metric(part, whole)
    return totals


def _previous(path: Path | None, url: str | None) -> list[dict[str, Any]]:
    value = _read(path) if path else None
    if value is None and url:
        try:
            with urllib.request.urlopen(url, timeout=15) as response:  # noqa: S310 - fixed public HTTPS URL
                raw = response.read(MAX_REPORT_BYTES + 1)
            value = json.loads(raw) if len(raw) <= MAX_REPORT_BYTES else None
        except (OSError, ValueError):
            value = None
    history = value.get("history") if isinstance(value, dict) else None
    return [row for row in history if isinstance(row, dict) and isinstance(row.get("date"), str)] if isinstance(history, list) else []


def build(public_dir: Path, *, previous: list[dict[str, Any]] | None = None, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    live = live_scores(_read(public_dir / LIVE_REPORT))
    vod = vod_scores(_read(public_dir / VOD_REPORT))
    servers: dict[str, dict[str, Any]] = {}
    for source in (live or {}, vod or {}):
        for server_id, values in source.items():
            servers.setdefault(server_id, {}).update(values)
    servers = dict(sorted(servers.items()))
    totals = _totals(servers)
    today = now.date().isoformat()
    point = {"date": today, **{name: totals[name]["percent"] for name, _label in HEADLINES if name in totals}}
    history = [row for row in (previous or []) if row.get("date") != today]
    history = (history + [point])[-HISTORY_LIMIT:]
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": now.replace(microsecond=0).isoformat(),
        "sources": {"live": live is not None, "vod": vod is not None},
        "totals": totals,
        "servers": servers,
        "history": history,
    }


def _cell(metric: object) -> str:
    if not isinstance(metric, dict) or metric.get("percent") is None:
        return "n/a"
    return f"{metric['percent']:.1f}% ({metric['count']:,}/{metric['total']:,})"


def markdown(scorecard: Mapping[str, Any]) -> str:
    servers = scorecard["servers"]
    lines = ["## Data quality scorecard", "", "| Measure | All servers | " + " | ".join(servers) + " |",
             "|---|---|" + "---|" * len(servers)]
    for name, label in HEADLINES:
        row = [label, _cell(scorecard["totals"].get(name))] + [_cell(servers[s].get(name)) for s in servers]
        lines.append("| " + " | ".join(row) + " |")
    history = scorecard["history"]
    if len(history) >= 2:
        before, after = history[-2], history[-1]
        changes = []
        for name, label in HEADLINES:
            if isinstance(before.get(name), (int, float)) and isinstance(after.get(name), (int, float)):
                delta = after[name] - before[name]
                if abs(delta) >= 0.05:
                    changes.append(f"{label}: {delta:+.1f} points")
        lines += ["", f"Change since {before['date']}: " + ("; ".join(changes) if changes else "no change") + "."]
    missing = [name for name, present in scorecard["sources"].items() if not present]
    if missing:
        lines += ["", "Unavailable this run: " + ", ".join(missing) + " report."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-dir", type=Path, default=Path("public"))
    parser.add_argument("--previous", type=Path, help="Previous scorecard.json (default: fetch the published one)")
    parser.add_argument("--previous-url", default=DEFAULT_PREVIOUS_URL)
    parser.add_argument("--github-summary", action="store_true")
    args = parser.parse_args(argv)
    scorecard = build(args.public_dir, previous=_previous(args.previous, args.previous_url or None))
    output = args.public_dir / OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(scorecard, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    text = markdown(scorecard)
    (args.public_dir / SUMMARY).write_text(text, encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if args.github_summary and summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(text)
    print(text)
    if args.github_summary:
        # Short headline notes stay readable through the checks API.
        for name, label in HEADLINES:
            metric = scorecard["totals"].get(name)
            if isinstance(metric, dict) and metric.get("percent") is not None:
                per_server = ", ".join(f"{server_id} {_cell(values.get(name))}"
                                       for server_id, values in scorecard["servers"].items())
                print(f"::notice title=Quality: {label}::{_cell(metric)} | {per_server}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
