"""Keep what a listing said until the next one begins.

EPGShare renews its files about twice a day. After the renewal of 25 December
2026, 12:39 PM Eastern Time, half of beIN's channels began only with the next
day in Mecca, three to nine hours later, and the guide built then said nothing
about that evening on 270 channels. The guide of an hour before had it.

So every build publishes the listings of ``source_clock.WATCHED_SOURCES`` the
way it used them, and the next build reads that file back:

    EPG/kept_listings.json.gz
    {"schemaVersion": 1, "listings": {"Alkass_1_AR.bein": [
        [1798084800, 1798095600, "Horse racing", "", "", ["Sports"], 60, {}], ...]}}

A channel gets the older programmes up to the first one of its new listing. The
two must agree where both have programmes, or one of them stands on the wrong
day. A channel whose day the build can't prove keeps the older listing, which
was proven, to its end.
"""
from __future__ import annotations

import gzip
import json
import sqlite3
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

if __package__:
    from .epg_programme_details import details_json
else:
    from epg_programme_details import details_json

FILE_NAME = "kept_listings.json.gz"
SCHEMA_VERSION = 1
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024 * 1024
# A guide begins this long before its build.
PAST_SECONDS = 6 * 3600
# At least one in so many programmes of the time both listings cover must be in both.
AGREEING_SHARE = 3

# (start, stop, title, subtitle, description, categories, quality, details)
Programme = tuple[int, int, str, str, str, str, int, str]


def read(path: Path | None) -> dict[str, list[Programme]]:
    """The listings of the build before, or none where the file can't be trusted.

    A programme that this build couldn't use would stop it, and every later one
    too, because the file is only replaced by a finished build.
    """
    if path is None or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        return {}
    try:
        with gzip.open(path, "rb") as handle:
            raw = handle.read(MAX_JSON_BYTES + 1)
        payload = json.loads(raw) if len(raw) <= MAX_JSON_BYTES else {}
        if payload["schemaVersion"] != SCHEMA_VERSION:
            return {}
        listings: dict[str, list[Programme]] = {}
        for channel, programmes in payload["listings"].items():
            listings[str(channel)] = kept = []
            for start, stop, title, subtitle, description, categories, quality, details in programmes:
                texts = (title, subtitle, description)
                if not (0 < start < stop and title and isinstance(categories, list)
                        and all(isinstance(text, str) for text in (*texts, *categories))):
                    return {}
                kept.append((int(start), int(stop), *texts, _json(categories), int(quality), details_json(details)))
        return listings
    except (OSError, EOFError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return {}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def bridge(
    connection: sqlite3.Connection, kept: Mapping[str, Sequence[Programme]], channels: Collection[str], *, now: int,
) -> dict[str, int]:
    """Put the older programmes before the new listings; returns how many per channel.

    Runs when the new listings stand at the right time or were taken out.
    """
    added: dict[str, int] = {}
    for channel in sorted(set(channels) & set(kept)):
        new = connection.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes "
            "WHERE source_key='epgshare01' AND channel_key = ? ORDER BY start_epoch", (channel,),
        ).fetchall()
        older = kept[channel]
        if new:
            begins = new[0][0]
            in_new = {(start, title) for start, _, title in new}
            shared = [(start, title) for start, _, title, *_ in older if begins <= start <= new[-1][0]]
            if AGREEING_SHARE * len(in_new.intersection(shared)) < len(shared):
                continue
            older = [(start, min(stop, begins), *rest) for start, stop, *rest in older if start < begins]
        older = [programme for programme in older if programme[1] > now - PAST_SECONDS]
        if older:
            connection.executemany(
                "INSERT OR IGNORE INTO programmes (source_key, channel_key, start_epoch, stop_epoch, title, subtitle, "
                "description, categories_json, quality, details_json) VALUES ('epgshare01', ?,?,?,?,?,?,?,?,?)",
                [(channel, *programme) for programme in older],
            )
            added[channel] = len(older)
    connection.commit()
    return added


def listing_bytes(connection: sqlite3.Connection, channels: Collection[str], *, now: int) -> bytes:
    """The file to publish: what these channels show from now on."""
    listings: dict[str, list[list[Any]]] = defaultdict(list)
    for channel in sorted(channels):
        for start, stop, title, subtitle, description, categories, quality, details in connection.execute(
            "SELECT start_epoch, stop_epoch, title, subtitle, description, categories_json, quality, details_json "
            "FROM programmes WHERE source_key='epgshare01' AND channel_key = ? AND stop_epoch > ? "
            "ORDER BY start_epoch, stop_epoch, title", (channel, now),
        ):
            listings[channel].append([
                start, stop, title, subtitle, description, json.loads(categories), quality, json.loads(details)])
    payload = {"schemaVersion": SCHEMA_VERSION, "listings": listings}
    return gzip.compress((_json(payload) + "\n").encode("utf-8"), mtime=0)


__all__ = ["FILE_NAME", "Programme", "bridge", "listing_bytes", "read"]
