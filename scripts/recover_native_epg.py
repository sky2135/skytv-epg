#!/usr/bin/env python3
"""Request a live refresh when a missing native guide is back, or when the guide
source has written a newer file than the one the published guide was built from."""
from __future__ import annotations

import argparse
import hashlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

import requests

import diagnose_provider_transport as diagnostic

NATIVE_SERVERS = frozenset({"server_2", "server_3"})
GUIDE_SOURCE = "https://epgshare01.online/epgshare01/epg_ripper_ALL_SOURCES1.xml.gz"  # as in main.yml
# The source publishes its files one after the other; a build should find them all.
SOURCE_SETTLES_SECONDS = 900
RENEWAL_ATTEMPTS = 2


def targets(health: dict) -> list[str]:
    if not isinstance(health, dict):
        raise ValueError("Invalid public health report")
    value = health.get("unavailableNativePanelServers", [])
    if (not isinstance(value, list) or any(not isinstance(item, str) for item in value)
            or set(value) - NATIVE_SERVERS or len(value) != len(set(value))):
        raise ValueError("Invalid native guide availability report")
    if type(health.get("generatedAt")) is not int or health["generatedAt"] <= 0:
        raise ValueError("Missing public guide generation")
    return sorted(value)


def active_or_recent(runs: list[dict], now: int) -> bool:
    for run in runs:
        if run.get("status") != "completed":
            return True
        stamp = run.get("updated_at") or run["created_at"]
        finished = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
        if now - finished < 600:
            return True
    return False


def probe(health: dict, runs: list[dict], now: int) -> dict:
    selected = targets(health)
    report = {"schemaVersion": 1, "checkedAt": now,
              "generation": health["generatedAt"], "targets": selected,
              "providerChecks": [], "refreshNeeded": False}
    if not selected:
        report["outcome"] = "native_guides_available"
    elif active_or_recent(runs, now):
        report["outcome"] = "refresh_already_active_or_recent"
    else:
        report["providerChecks"] = [diagnostic.native_epg_probe(server) for server in selected]
        recovered = [item["serverId"] for item in report["providerChecks"] if item.get("usable") is True]
        report["refreshNeeded"] = bool(recovered)
        report["recoveredServers"] = recovered
        report["outcome"] = "source_recovered" if recovered else "provider_still_unavailable"
    return report


def dispatch_allowed(report: dict, health: dict, runs: list[dict], now: int) -> bool:
    """Recheck generation, actual probe result, age and pending refreshes."""
    if (report.get("schemaVersion") != 1 or report.get("refreshNeeded") is not True
            or type(report.get("checkedAt")) is not int
            or not 0 <= now - report["checkedAt"] <= 600
            or report.get("generation") != health.get("generatedAt")
            or report.get("targets") != targets(health) or active_or_recent(runs, now)):
        return False
    checks = report.get("providerChecks")
    if not isinstance(checks, list) or len(checks) != len(report["targets"]):
        return False
    if [item.get("serverId") for item in checks] != report["targets"]:
        return False
    return any(item.get("usable") is True and item.get("status") == "ok" for item in checks)


def source_modified_at() -> int | None:
    """When the guide source last wrote its file; None when it doesn't tell."""
    try:
        with requests.Session() as public:
            public.trust_env = False
            response = public.head(GUIDE_SOURCE, timeout=(10, 30), allow_redirects=False)
        if response.status_code != 200:
            return None
        return int(parsedate_to_datetime(response.headers["Last-Modified"]).timestamp())
    except (requests.RequestException, KeyError, TypeError, ValueError):
        return None


def renewal(health: dict, runs: list[dict], modified: int | None, now: int) -> dict:
    """Whether the guide source has a newer file than the published guide.

    The source holds only the next 24 hours of most Indian channels and is
    written about twice a day. A guide that waits for the daily build leaves
    those channels empty for hours.
    """
    targets(health)  # Validates the report.
    used = health.get("guideSourceModifiedAt")
    if type(used) is not int:  # Built before the report named its source file.
        used = health["generatedAt"] - SOURCE_SETTLES_SECONDS
    tried = 0 if modified is None else sum(
        datetime.fromisoformat(run["created_at"].replace("Z", "+00:00")).timestamp() > modified
        for run in runs if run.get("created_at"))
    if modified is None:
        outcome = "source_date_unknown"
    elif modified <= used:
        outcome = "guide_is_current"
    elif now - modified < SOURCE_SETTLES_SECONDS:
        outcome = "source_just_written"
    elif active_or_recent(runs, now):
        outcome = "refresh_already_active_or_recent"
    elif tried >= RENEWAL_ATTEMPTS:
        outcome = "refresh_already_tried"
    else:
        outcome = "source_has_newer_file"
    return {"checkedAt": now, "sourceModifiedAt": modified, "publishedSourceModifiedAt": used,
            "outcome": outcome, "refreshNeeded": outcome == "source_has_newer_file"}


def cache_signature() -> str | None:
    directory = os.environ.get("SKYTV_PANEL_CACHE_DIR", "").strip()
    if not directory:
        return None
    digest = hashlib.sha256()
    for server in sorted(NATIVE_SERVERS):
        for suffix in (".json", ".xmltv", ".cooldown.json"):
            path = Path(directory) / (server + suffix)
            if path.is_symlink():
                raise ValueError("Unsafe private cache path")
            if path.is_file():
                digest.update(path.name.encode())
                with path.open('rb') as handle:
                    while chunk := handle.read(1024 * 1024):
                        digest.update(chunk)
    return digest.hexdigest()


class Controller:
    def __init__(self):
        repository = os.environ.get("GITHUB_REPOSITORY", "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError("Invalid repository")
        self.base = "https://api.github.com/repos/" + repository
        self.public_base = os.environ.get("EPG_PUBLIC_BASE_URL", "").strip().rstrip("/")
        if not self.public_base:
            owner, name = repository.split("/")
            self.public_base = f"https://{owner}.github.io/{name}"
        url = urlsplit(self.public_base)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.query or url.fragment or url.port not in (None, 443)):
            raise ValueError("Invalid public guide URL")
        self.github = requests.Session()
        self.github.trust_env = False
        token = os.environ.get("GH_TOKEN", "")
        if not token:
            raise ValueError("Missing workflow authorization")
        self.github.headers.update({"Authorization": "Bearer " + token,
                                    "Accept": "application/vnd.github+json",
                                    "X-GitHub-Api-Version": "2022-11-28"})

    def state(self):
        # Never send a GitHub token to the public site or a redirect target.
        with requests.Session() as public:
            public.trust_env = False
            response = public.get(self.public_base + "/health.json", params={"_": time.time_ns()},
                                  timeout=(10, 30), allow_redirects=False)
            if response.status_code != 200 or len(response.content) > 64 * 1024:
                raise ValueError("Cannot read bounded public guide health")
            health = response.json()
        response = self.github.get(self.base + "/actions/workflows/main.yml/runs",
                                   params={"branch": "main", "per_page": 5, "_": time.time_ns()},
                                   timeout=(10, 30), allow_redirects=False)
        if response.status_code != 200:
            raise ValueError("Cannot check active live refreshes")
        runs = response.json()["workflow_runs"]
        if not isinstance(runs, list):
            raise ValueError("Invalid live workflow state")
        return health, runs

    def dispatch(self, **inputs):
        response = self.github.post(self.base + "/actions/workflows/main.yml/dispatches",
                                    json={"ref": "main", "inputs": inputs}, timeout=(10, 30), allow_redirects=False)
        if response.status_code != 204:
            raise ValueError("Live recovery refresh was not accepted")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "probe", "dispatch", "renew"))
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    controller = Controller()
    try:
        health, runs = controller.state()
        now = int(time.time())
        output = {}
        if args.mode == "plan":
            selected = targets(health)
            needed = bool(selected) and not active_or_recent(runs, now)
            report = {"schemaVersion": 1, "checkedAt": now, "generation": health["generatedAt"],
                      "targets": selected, "probeNeeded": needed, "refreshNeeded": False,
                      "outcome": "probe_required" if needed else "no_recovery_work_needed"}
            output['needed'] = needed
        elif args.mode == "probe":
            before = cache_signature()
            report = probe(health, runs, now)
            report["probeStartedAt"] = now
            report["checkedAt"] = int(time.time())
            report['cacheChanged'] = before is not None and before != cache_signature()
            output['cache_changed'] = report['cacheChanged']
        elif args.mode == "renew":
            report = json.loads(args.report.read_text(encoding="utf-8")) if args.report.is_file() else {}
            report["sourceRenewal"] = renewal(health, runs, source_modified_at(), now)
            allowed = report["sourceRenewal"]["refreshNeeded"] and report.get("refreshDispatched") is not True
            if allowed:
                # The channels were checked by the daily build; only the programmes are due.
                controller.dispatch(inventory_mode="existing-mappings")
            report["sourceRenewal"]["refreshDispatched"] = allowed
        else:
            if args.report.stat().st_size > 64 * 1024:
                raise ValueError("Oversized recovery report")
            report = json.loads(args.report.read_text(encoding="utf-8"))
            allowed = dispatch_allowed(report, health, runs, now)
            if allowed:
                controller.dispatch()
            report["refreshDispatched"] = allowed
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, sort_keys=True))
        if os.environ.get('GITHUB_OUTPUT'):
            with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as handle:
                for key, value in output.items():
                    handle.write(key + '=' + str(value).lower() + '\n')
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with Path(summary).open("a", encoding="utf-8") as handle:
                handle.write("### Native guide recovery\n\n```json\n" + json.dumps(report, indent=2) + "\n```\n")
    finally:
        controller.github.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("Native guide recovery could not complete safely; no private response was logged.") from None
