#!/usr/bin/env python3
"""See which providers turn this machine away, before the refresh does any work.

A provider turns some of GitHub's machines away for a whole run and lets others
in at the same minute. 7 of 36 live refreshes in December 2026 lost a provider
that way: its event channels were gone from the guide, because their names are
only trusted when they were read in that run, and came back four to five hours
later. Waiting on the same machine never helped, another machine did. So
``main.yml`` asks here first, and moves on while nothing is lost yet::

    python scripts/provider_access.py

The answer goes to the step's output ``refused``. A provider that is down turns
every machine away; the refresh then goes on without it after two moves. The
rules are in ``docs/PROVIDER_RECOVERY.md``.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import requests

import sync_channel_inventory as inventory

QUESTION = "get_live_categories"  # The refresh's own first question; a few kB.


def came(payload: Any) -> bool:
    """Whether the list came. A refused login can be HTTP 200 with the account's details."""
    try:
        return bool(inventory.normalize_panel_action_rows(payload, QUESTION))
    except inventory.SyncError:
        return True  # A list with a fault in it is no refusal.


def refusal(session: Any, config: inventory.ServerConfig, *, allow_insecure_http: bool) -> str:
    """How the provider turned this machine away; empty when it let it in."""
    answer = "no answer"
    for base in inventory.panel_base_candidates(config.base_url, allow_insecure_http=allow_insecure_http):
        probe = inventory.request_panel_json(
            session, f"{base}/player_api.php", config.username, config.password, QUESTION,
            allow_insecure_http=allow_insecure_http)
        if came(probe.payload):
            return ""
        if probe.status_code:  # The issue's own text stays out of the public log.
            answer = f"HTTP {probe.status_code}" + (" without the list" if probe.status_code == 200 else "")
    return answer


def main() -> int:
    allow_insecure_http = os.environ.get("ALLOW_INSECURE_PANEL_HTTP", "").strip().casefold() == "true"
    refused = []
    with requests.Session() as session:
        session.headers.update({
            "User-Agent": f"SKYTV-Channel-Inventory/{inventory.SYNC_VERSION}",
            "Accept": "application/json,text/plain,*/*",
        })
        for server_id in inventory.DEFAULT_SERVERS:
            try:
                config, = inventory.load_server_configs([server_id])
                answer = refusal(session, config, allow_insecure_http=allow_insecure_http)
            except inventory.SyncError:
                # A missing or malformed address is the same on every machine.
                print(f"{server_id}: not set up, no other machine can help.")
                continue
            print(f"{server_id}: " + (f"turns this machine away ({answer})." if answer else "lets this machine in."))
            if answer:
                refused.append(server_id)
    if os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"refused={','.join(refused)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
