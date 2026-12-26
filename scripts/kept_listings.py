"""Keep what a listing said for the hours about which the next one says nothing.

A guide source can come without hours that it had before. On 25 and 26 December 2026

* half of beIN's channels began only with the next day in Mecca after EPGShare had
  renewed its files, three to nine hours later,
* 33 of 126 South African and 60 of 147 Kenyan listings lacked a whole day. Discovery
  Channel had nothing until the next evening,
* 58 listings of a provider's own guide were empty that had their programmes three and a
  half hours before.

The app showed nothing on those channels, although the last guide had it. So every build
publishes what the listings that it uses say from now on, and the next one reads that
file back:

    EPG/kept_listings.json.gz
    {"schemaVersion": 2, "listings": {"epgshare01": {"Discovery.Channel.HD.za": [
        [1798261200, 1798264800, "Gold Rush", "Ice Cold", "", ["Reality"]], ...]}, "panel:server_3": {...}}}

It holds EPGShare's listings as they came, without what a build added to a short one. A
provider's own listing goes in with it: which other listing goes on for it is told by the
hours that both have, and one that is over has none. On 26 December 2026 22 channels lost
their programmes that way, Sony Max and BBC First among them, though the guide of three
hours before had them until the next evening.

The hours without a programme get the older ones. The two must agree where both have
programmes, or one of them stands on the wrong day. From the file of 25 December, 1 AM, to
that of the next night 98.4% of the programmes kept their hour and their title.
"""
from __future__ import annotations

import gzip
import json
import sqlite3
from bisect import bisect_right
from collections.abc import Callable, Collection, Mapping, Sequence
from math import inf
from pathlib import Path
from typing import Any

if __package__:
    from .epg_programme_details import details_json
else:
    from epg_programme_details import details_json

FILE_NAME = "kept_listings.json.gz"
SCHEMA_VERSION = 2
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_JSON_BYTES = 128 * 1024 * 1024
EPGSHARE = "epgshare01"
# So far ahead a listing is kept. A source mends its file within a day.
KEPT_SECONDS = 36 * 3600
# A guide begins this long before its build.
PAST_SECONDS = 6 * 3600
# Listings leave a few minutes open between two programmes.
LEAST_HOLE_SECONDS = 30 * 60
# At least one in so many programmes of the time both listings cover must be in both.
AGREEING_SHARE = 3
# What tells an old game from a live one, and the number of an episode. Pictures and credits would double the file.
KEPT_DETAILS = ("episode", "previouslyShown", "broadcastType")

# (start, stop, title, subtitle, description, categories, quality, details)
Programme = tuple[int, int, str, str, str, str, int, str]
_NOTHING_MORE = ["", "", [], 0, {}]


def read(path: Path | None) -> dict[str, dict[str, list[Programme]]]:
    """The listings of the build before by source, or none where the file can't be trusted.

    A programme that this build couldn't use would stop it, and every later one
    too, because the file is only replaced by a finished build.
    """
    if path is None or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        return {}
    try:
        with gzip.open(path, "rb") as handle:
            raw = handle.read(MAX_JSON_BYTES + 1)
        payload = json.loads(raw) if len(raw) <= MAX_JSON_BYTES else {}
        sources = {1: {EPGSHARE: payload["listings"]}, SCHEMA_VERSION: payload["listings"]}[payload["schemaVersion"]]
        return {str(source): {str(channel): [_programme(*row) for row in rows] for channel, rows in listings.items()}
                for source, listings in sources.items()}
    except (OSError, EOFError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return {}


def _programme(start: Any, stop: Any, title: Any, *more: Any) -> Programme:
    subtitle, description, categories, quality, details = [*more, *_NOTHING_MORE[len(more):]]
    if not (0 < start < stop and title and isinstance(categories, list)
            and all(isinstance(text, str) for text in (title, subtitle, description, *categories))):
        raise ValueError("A programme is incomplete.")
    return (int(start), int(stop), title, subtitle, description, _json(categories), int(quality), details_json(details))


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _holes(listing: Sequence[Sequence[Any]]) -> list[tuple[float, float]]:
    """The hours without a programme, from before a listing until after it."""
    holes, end = [], -inf
    for start, stop, *_ in listing:
        if start - end >= LEAST_HOLE_SECONDS:
            holes.append((end, start))
        end = max(end, stop)
    return [*holes, (end, inf)]


def bridge(
    connection: sqlite3.Connection, kept: Mapping[str, Sequence[Programme]], channels: Collection[str], *,
    now: int, source_key: str = EPGSHARE,
) -> dict[str, int]:
    """Put the older programmes where a listing has none; returns how many per channel.

    Runs when the new listings stand at the right time or were taken out.
    """
    added: dict[str, int] = {}
    for channel in sorted(set(channels) & set(kept)):
        new = connection.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes "
            "WHERE source_key = ? AND channel_key = ? ORDER BY start_epoch", (source_key, channel),
        ).fetchall()
        holes = _holes(new)
        filling, shared = [], []
        for start, stop, *rest in kept[channel]:
            since, until = holes[bisect_right(holes, (start, inf)) - 1]
            if since <= start < until:
                filling.append((start, min(stop, until), *rest))
            else:
                shared.append((start, rest[0]))
        if AGREEING_SHARE * len({(start, title) for start, _, title in new}.intersection(shared)) < len(shared):
            continue
        filling = [programme for programme in filling if programme[1] > now - PAST_SECONDS]
        if filling:
            connection.executemany(
                "INSERT OR IGNORE INTO programmes (source_key, channel_key, start_epoch, stop_epoch, title, subtitle, "
                "description, categories_json, quality, details_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(source_key, channel, *programme) for programme in filling],
            )
            added[channel] = len(filling)
    connection.commit()
    return added


def remember(
    connection: sqlite3.Connection, *, now: int, whole: Collection[tuple[str, str]],
    needs_summary: Callable[[str, str, str], bool], sources: Collection[str] | None = None,
) -> dict[tuple[str, str], str]:
    """What each listing says from now on, as it goes into the file, by source and channel.

    Those of ``whole`` are kept to their end and with everything that belongs to
    their programmes. The others lose their summaries, except where
    ``needs_summary`` says of (title, subtitle, summary) that more depends on it.
    ``sources`` asks for the listings of these alone.
    """
    told: dict[tuple[str, str], list[str]] = {}
    chosen = "" if sources is None else f"AND source_key IN ({','.join('?' for _ in sources)}) "
    for source_key, channel, start, stop, title, subtitle, description, categories, quality, details in connection.execute(
        "SELECT source_key, channel_key, start_epoch, stop_epoch, title, subtitle, description, categories_json, "
        f"quality, details_json FROM programmes WHERE stop_epoch > ? {chosen}"
        "ORDER BY source_key, channel_key, start_epoch, stop_epoch, title", (now, *(sources or ())),
    ):
        shortened = (source_key, channel) not in whole
        if shortened and start >= now + KEPT_SECONDS:
            continue
        row = [start, stop, title, subtitle, description, json.loads(categories), quality, json.loads(details)]
        if shortened:
            if description and not needs_summary(title, subtitle, description):
                row[4] = ""
            row[6:] = 0, {key: value for key, value in row[7].items() if key in KEPT_DETAILS}
        while len(row) > 3 and row[-1] == _NOTHING_MORE[len(row) - 4]:
            row.pop()
        told.setdefault((source_key, channel), []).append(_json(row))
    return {listing: "[" + ",".join(rows) + "]" for listing, rows in told.items()}


def file_bytes(told: Mapping[tuple[str, str], str], used: Collection[tuple[str, str]]) -> bytes:
    """The file to publish, with the listings that this guide uses."""
    sources: dict[str, list[str]] = {}
    for source_key, channel in sorted(set(told) & set(used)):
        sources.setdefault(source_key, []).append(_json(channel) + ":" + told[source_key, channel])
    listings = ",".join(_json(source_key) + ":{" + ",".join(rows) + "}" for source_key, rows in sources.items())
    return gzip.compress(
        ('{"schemaVersion":' + str(SCHEMA_VERSION) + ',"listings":{' + listings + "}}\n").encode("utf-8"), mtime=0)


__all__ = ["EPGSHARE", "FILE_NAME", "Programme", "bridge", "file_bytes", "read", "remember"]
