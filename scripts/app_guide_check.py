#!/usr/bin/env python3
"""Refuse a guide that the SKYTV app would throw away.

The app takes a server's guide as a whole or not at all. It skips a programme
that has no title or doesn't end after it starts, and then compares what is
left with the counts in the manifest. One difference, and it keeps its old
guide; a new device has none. These are the rules of the app's own reader
(``EpgRepository.kt``), the same in every released version.

``check_publication.sh`` runs this when the live guide is built and once more
before every publish, for all three servers::

    python scripts/app_guide_check.py --public-dir public
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path
from typing import Sequence

SERVERS = ("server_1", "server_2", "server_3")
SCHEMA_VERSION = 1
MAX_MANIFEST_BYTES = 128 * 1024
MAX_COMPRESSED_BYTES = 20 * 1024 * 1024
MAX_EXPANDED_BYTES = 96 * 1024 * 1024
MAX_CHANNELS = 100_000
MAX_PROGRAMMES = 500_000


def app_keeps(programme: Sequence) -> bool:
    """Whether the app keeps this row: [start, stop, title]."""
    start, stop, title = programme[:3]
    return stop > start and bool(str(title or "").strip())


def guide_faults(epg_dir: Path, server: str) -> list[str]:
    """Why the app would refuse this server's guide; empty when it opens."""
    manifest_path = epg_dir / f"{server}_epg_manifest.json"
    if not manifest_path.is_file():
        return ["the manifest is missing"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    data_path = epg_dir / str(manifest.get("dataFile") or "")
    if not data_path.is_file():
        return ["the guide file is missing"]
    data = data_path.read_bytes()
    expanded = gzip.decompress(data)
    faults = [f"{what} is {size:,} bytes, more than {limit:,}" for what, size, limit in (
        ("the manifest", manifest_path.stat().st_size, MAX_MANIFEST_BYTES),
        ("the packed guide", len(data), MAX_COMPRESSED_BYTES),
        ("the unpacked guide", len(expanded), MAX_EXPANDED_BYTES)) if size > limit]
    if manifest.get("compressedBytes") != len(data) or manifest.get("dataSha256") != hashlib.sha256(data).hexdigest():
        faults.append("size or checksum in the manifest are of another file")

    guide = json.loads(expanded)
    if guide.get("schemaVersion") != SCHEMA_VERSION or guide.get("serverId") != server:
        faults.append(f"it is schema {guide.get('schemaVersion')} of {guide.get('serverId')}")
    faults += [f"{key} differs from the manifest" for key in ("generatedAt", "windowStart", "windowEnd")
               if guide.get(key) != manifest.get(key)]

    channels, kept, skipped = guide["streamToEpg"], {}, []
    for key, programmes in guide["programmes"].items():
        kept[key] = sum(map(app_keeps, programmes))
        if kept[key] != len(programmes):
            skipped.append(key)
    counts = {"programmeRows": sum(kept.values()), "mappedStreams": len(channels),
              "streamsWithProgrammes": sum(bool(kept.get(key)) for key in channels.values())}
    for name, found in counts.items():
        if manifest.get(name) != found:
            examples = f"; it skips rows of {', '.join(sorted(skipped)[:3])}" if skipped else ""
            faults.append(f"{name} is {manifest.get(name)} in the manifest, but the app counts {found}{examples}")
    if counts["programmeRows"] > MAX_PROGRAMMES or max(len(channels), len(guide.get("streamLogos") or {})) > MAX_CHANNELS:
        faults.append(f"{counts['programmeRows']:,} programmes for {len(channels):,} channels are too many")
    return faults


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--public-dir", type=Path, default=Path("public"))
    epg_dir = parser.parse_args(argv).public_dir / "EPG"
    failed = False
    for server in SERVERS:
        faults = guide_faults(epg_dir, server)
        for fault in faults:
            print(f"::error::The app would refuse the guide of {server}: {fault}")
        failed = failed or bool(faults)
    if not failed:
        print("The app opens the guides of all three servers.")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
