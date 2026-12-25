#!/usr/bin/env python3
"""Stop a publish in which many movies or shows lose their picture at once.

A provider can leave the IDs and pictures out of its list for one night. The details of a title are stored
under both, so its story and rating go too: on 24 December 2026 that happened to 29,000 of server 2's movies.
When this check fails, the site keeps its last good lists and the next run reads the provider's list again.

Only titles that both publishes have, under the same name, are counted. A new provider list, new titles or
titles that left say nothing about a loss.
"""
from __future__ import annotations

import argparse
from collections.abc import Iterator
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_skytvplayer_catalog as catalog
import build_vod_catalogs as vod

KINDS = ("movies", "series")
# Between two good publishes at most a few titles lose their picture.
LARGEST_LOSS = 0.05
FEWEST_TITLES = 200


def _servers(app_dir: Path) -> dict[str, dict]:
    index = vod._read_bounded_json(app_dir / "index.json", vod.MAX_INDEX_BYTES, "App index")
    return {server["serverId"]: server for server in index["servers"]}


def _titles(app_dir: Path, reference: dict) -> Iterator[dict]:
    for shard in catalog.read_artifact(app_dir, reference)["shards"]:
        yield from catalog.read_artifact(app_dir, shard)["items"]


def _has_picture(item: dict) -> bool:
    return bool((item.get("artwork") or {}).get("posterUrl"))


def losses(app_dir: Path, previous_app_dir: Path) -> list[tuple[str, str, int, int]]:
    """For each server and kind: how many titles had a picture and still have the same name, and how many of them lost it."""
    before, counts = _servers(previous_app_dir), []
    for server_id, server in _servers(app_dir).items():
        for kind in KINDS if server_id in before else ():
            pictured = {item["contentId"]: item["title"] for item in _titles(previous_app_dir, before[server_id][kind])
                        if _has_picture(item)}
            same = [item for item in _titles(app_dir, server[kind]) if pictured.get(item["contentId"]) == item["title"]]
            counts.append((server_id, kind, len(same), sum(not _has_picture(item) for item in same)))
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--app-dir", type=Path, default=Path("public/skytvplayer"))
    parser.add_argument("--previous-app-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if not (args.previous_app_dir / "index.json").is_file():
        print("There is no publish before this one to compare with.")
        return 0
    failed = False
    for server_id, kind, titles, lost in losses(args.app_dir, args.previous_app_dir):
        print(f"{server_id} {kind}: {lost:,} of {titles:,} titles lost their picture.")
        if lost >= FEWEST_TITLES and lost > titles * LARGEST_LOSS:
            print(f"::error::{server_id} would lose the pictures of {lost:,} {kind}. The site keeps its last good lists.")
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
