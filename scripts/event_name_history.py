"""Remember since when an event channel has carried its present name.

"Brentford vs Newcastle United (Sat 12:30 UK)" means the Saturday after the
provider wrote it. The provider's list does not say when that was, so every
build publishes the moment it first met such a name and the last moment it was
not there yet, and the next build reads that file back:

    EPG/event_names.json
    {"schemaVersion": 1, "listReadAt": 1798183990,
     "names": {"server_2": {"118423": ["9f2c...", 1798183990, 1798140790]}}}

Only names whose day depends on their age are listed, and only as a hash. A
name without a known age keeps the provider's own words and gets no start time.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

try:
    from . import event_name_clock, provider_event_slots
except ImportError:  # Direct execution from scripts/.
    import event_name_clock
    import provider_event_slots

FILE_NAME = "event_names.json"
SCHEMA_VERSION = 1
MAX_FILE_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class NameHistory:
    """``names`` holds (hash, first seen, last known absent) per server and stream."""

    list_read_at: int
    names: Mapping[str, Mapping[str, tuple[str, int, int | None]]]


def needs_age(name: str) -> bool:
    """Whether the day in ``name`` can only be told from the name's age."""
    times = event_name_clock.read_name_times(name)
    return any(time.year is None and (time.relative or time.weekday is None) for time in times) and not any(
        time.day is not None and time.year is not None for time in times
    )


def name_hash(name: str) -> str:
    return hashlib.sha256(provider_event_slots.exact_text_key(name).encode("utf-8")).hexdigest()[:16]


def read_history(path: Path | None, *, now: int) -> NameHistory | None:
    """The last published history, or None when there is none to trust."""
    if path is None or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        return None
    try:
        payload = json.loads(path.read_bytes())
        if payload["schemaVersion"] != SCHEMA_VERSION:
            return None
        read_at = int(payload["listReadAt"])
        names = {
            str(server): {
                str(stream): (str(entry[0]), int(entry[1]), None if entry[2] is None else int(entry[2]))
                for stream, entry in streams.items()
            } for server, streams in payload["names"].items()
        }
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return None
    if not 0 < read_at <= now or any(
        seen > now or (absent is not None and absent > seen)
        for streams in names.values() for _, seen, absent in streams.values()
    ):
        return None
    return NameHistory(read_at, names)


def date_names(
    rows: Sequence[Any], previous: NameHistory | None, *, now: int,
) -> tuple[list[Any], dict[str, Any]]:
    """Put the age of each such name on its row; also return the file to publish.

    A name that the last build did not list was not there when that build read
    the provider's list. Without a last build nothing is known, so a name that
    may have stood there for months is not taken for this week's game.
    """
    output: list[Any] = []
    names: dict[str, dict[str, list[Any]]] = {}
    for row in rows:
        if not row.runtime_eligible or not needs_age(row.channel_name):
            output.append(row)
            continue
        key = name_hash(row.channel_name)
        entry = None if previous is None else previous.names.get(row.server_id, {}).get(row.stream_id)
        if entry is not None and entry[0] == key:
            seen, absent = entry[1], entry[2]
        else:
            seen = now
            absent = previous.list_read_at if previous is not None and row.server_id in previous.names else None
        output.append(replace(row, name_seen_epoch=seen, name_absent_epoch=absent))
        names.setdefault(row.server_id, {})[row.stream_id] = [key, seen, absent]
    for row in rows:
        # A server without such a name today still shows that it was read.
        names.setdefault(row.server_id, {})
    return output, {"schemaVersion": SCHEMA_VERSION, "listReadAt": now, "names": names}


def history_bytes(payload: Mapping[str, Any]) -> bytes:
    return (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode("ascii")


__all__ = ["FILE_NAME", "NameHistory", "date_names", "history_bytes", "name_hash", "needs_age", "read_history"]
