#!/usr/bin/env python3
"""The whole guide for anybody's channel list, made from a guide store.

    python3 scripts/playlist_guide.py --list playlist.m3u --store guides.sqlite3 --out guide

The list can be an M3U playlist, an Xtream server's ``get_live_streams`` answer
(with ``--categories`` for its ``get_live_categories``) or a table. Nobody has
to have seen it before. ``--provider-guide`` takes the provider's own XMLTV
file: a channel keeps the guide that its provider gives it, as long as that
shows this channel. Where a list never names a country, ``unnamed_countries``
finds out where its channels are from.

``build_epg_streaming`` makes the guide, with the steps that also make those of
our own lists. So there is one engine to improve. The result has the same files:
XMLTV for TiviMate and JSON for the app. ``guide_store.py`` fills the store.
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Container, Sequence
import csv
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_epg_streaming as streaming
import guide_store
import list_habits
import playlist
import same_programmes
import second_guide_source
import unnamed_countries

SERVER = "server_4"  # our own servers are 1 to 3
PLACEHOLDER = {"action": "AUTO_DUMMY", "source": "dummy", "epg_feed": "DUMMY_CHANNELS", "epg_id": "Blank.Dummy.us"}
FOLDERS_SHOWN = 12


def names_to_read(channels: Sequence[playlist.Channel], store: Path) -> list[tuple[str, str]]:
    """The name and the folder to read each channel with, with its country where the list never names one."""
    with second_guide_source.with_its_countries():
        try:
            catalogs = guide_store.catalogs(store)
        except ValueError as exc:
            raise streaming.BuildError("The guide store could not be read.") from exc
        names = list_habits.to_read(
            [list_habits.Written(channel.name, channel.category, channel.country) for channel in channels], *catalogs)
        folders = unnamed_countries.folders(
            [unnamed_countries.Listed(name, folder, channel.guide_id)
             for channel, (name, folder) in zip(channels, names, strict=True)], *catalogs)
    return [(name, folder) for (name, _), folder in zip(names, folders, strict=True)]


def mapping(
    channels: Sequence[playlist.Channel], read_as: Sequence[tuple[str, str]], provided: Container[str] = (),
) -> bytes:
    """The list as the builder takes it, with the name and the folder to read each channel with.

    ``provided`` are the IDs that the provider's guide has programmes for.
    """
    text = io.StringIO(newline="")
    table = csv.DictWriter(text, (
        "server_id", "stream_id", "channel_name", "canonical_name", "listed_name", "category_id", "category_name",
        "listed_category", "channel_number", "enabled", *PLACEHOLDER))
    table.writeheader()
    for channel, (name, folder) in zip(channels, read_as, strict=True):
        guide = {"action": "KEEP_PANEL", "source": "panel", "epg_feed": "PANEL", "epg_id": channel.guide_id
                 } if channel.guide_id in provided else PLACEHOLDER
        table.writerow({
            "server_id": SERVER, "stream_id": channel.stream_id, "channel_name": name, "canonical_name": channel.name,
            "listed_name": channel.name, "category_id": channel.category_id, "category_name": folder,
            "listed_category": channel.category, "channel_number": channel.number, "enabled": "TRUE", **guide})
    return text.getvalue().encode("utf-8")


def provided_guides(path: Path, channels: Sequence[playlist.Channel], now: int) -> set[str]:
    """The guide IDs of these channels that the provider's XMLTV file has programmes for."""
    wanted = {channel.guide_id for channel in channels if channel.guide_id}
    with streaming.open_limited_xml(path, streaming.MAX_SOURCE_EXPANDED_BYTES) as stream:
        found = second_guide_source.read_hours(same_programmes.Source(stream), wanted, now)
    return {guide_id for guide_id, programmes in found.items() if max(stop for _, stop, _ in programmes) > now}


def report(out: Path, left_out: dict[str, int]) -> dict[str, Any]:
    """How much of the list has a guide, and the largest folders with channels that have none."""
    with (out / "reports" / SERVER / f"{SERVER}_guide_link_health.csv").open(encoding="utf-8", newline="") as table:
        real = {row["stream_id"] for row in csv.DictReader(table) if row["guide_kind"] == "real"}
    about = json.loads(gzip.decompress((out / "EPG" / f"{SERVER}_metadata.json.gz").read_bytes()))["streamMetadata"]
    channels = {stream_id: channel for stream_id, channel in about.items() if channel["channelRole"] == "linear"}
    without = Counter(channel["providerCategory"] for stream_id, channel in channels.items() if stream_id not in real)
    return {
        "streams": len(about), "channels": len(channels), "withGuide": len(channels.keys() & real),
        "withKnownCountry": sum(bool(channel["countries"]) for channel in channels.values()),
        "leftOut": left_out, "largestFoldersWithoutGuide": dict(without.most_common(FOLDERS_SHOWN))}


def make(
    content: bytes, store: Path, out: Path, *, categories: bytes | None = None, provider_guide: Path | None = None,
    registry: Path | None = None, now: int | None = None,
) -> dict[str, Any]:
    """Write the guide of a list to ``out`` and return the report."""
    now = now or int(time.time())
    listed = playlist.read(content, categories)
    provided = provided_guides(provider_guide, listed.channels, now) if provider_guide else ()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".guide-", dir=out.parent) as work:
        rows = Path(work) / "mapping.csv"
        rows.write_bytes(mapping(listed.channels, names_to_read(listed.channels, store), provided))
        streaming.main([
            "--servers", SERVER, "--mapping-file", str(rows), "--guide-store", str(store), "--now-epoch", str(now),
            "--public-dir", str(out), "--work-dir", str(Path(work) / "work"),
            *(("--channel-registry-dir", str(registry)) if registry else ()),
            *(("--panel-file", f"{SERVER}={provider_guide}") if provided else ()),
        ])
    return report(out, dict(listed.left_out))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", type=Path, required=True)
    parser.add_argument("--categories", type=Path, help="an Xtream server's get_live_categories answer")
    parser.add_argument("--provider-guide", type=Path, help="the provider's own XMLTV file")
    parser.add_argument("--store", type=Path, required=True, help="what guide_store.py wrote")
    parser.add_argument("--channel-registry-dir", type=Path, help="iptv-org's list of channels, as for the builder")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--now-epoch", type=int)
    args = parser.parse_args(argv)
    told = make(
        args.list.read_bytes(), args.store, args.out, categories=args.categories.read_bytes() if args.categories else None,
        provider_guide=args.provider_guide, registry=args.channel_registry_dir, now=args.now_epoch)
    print(json.dumps(told, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (playlist.PlaylistError, streaming.BuildError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
