#!/usr/bin/env python3
"""Publish the pictures of episodes in small files, found by a show's TMDB ID.

An app asks the viewer's service for the episodes of a show: that is quick, and
the title lists are large. But a service knows each language and each upload as
a show of its own, with pictures of its own, or with none. These files give all
of them the one picture that the title lists show (scripts/shared_pictures.py).

``skytvplayer/episode-pictures/`` holds 256 files. A show is in
``shows_NNN.json.gz``, where NNN is its TMDB ID modulo 256 in three digits, so
an app finds it without an index:

    {"schemaVersion": 1, "file": 222, "shows": {
        "84958": {
            "pictures": {"2": {"1": "d4S2xNIEb0DNUxi3L6p1SDxNiLR.jpg"}},
            "otherwise": {"server_1:series:427": {"2": {"1": ""}}}}}}

* ``pictures``: season, episode, and the name of TMDB's file. It is right for
  every entry of the show, on any server.
* ``otherwise`` comes first for the entry it names, because that one numbers the
  season in another way. An empty name means: keep the service's own picture.

The feed is optional. Without a file, a show or an episode in it, the service's
own picture stays. ``index.json`` is for checking a publish, not for the apps.
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping, Sequence
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_skytvplayer_catalog as catalog
import build_vod_catalogs as vod
from shared_pictures import EPISODE_PICTURE, SHOW_PICTURE_USES, Episode

DIRECTORY = "episode-pictures"
SCHEMA_VERSION = 1
FILE_COUNT = 256

Entry = dict[Episode, str | None]


class PicturesError(ValueError):
    pass


def file_name(number: int) -> str:
    return f"shows_{number:03}.json.gz"


def entry_pictures(episodes: Sequence[Mapping[str, Any]]) -> Entry:
    """TMDB's file name for each episode; None where the list has no picture of that episode itself."""
    found: Entry = {}
    for episode in episodes:
        url = episode.get("stillUrl") or ""
        name = url[len(EPISODE_PICTURE):] if url.startswith(EPISODE_PICTURE) else None
        key = (episode["seasonNumber"], episode["episodeNumber"])
        found[key] = found.get(key) or name
    uses = Counter(name for name in found.values() if name)
    return {key: name if name and uses[name] < SHOW_PICTURE_USES else None for key, name in found.items()}


def settle(entries: Mapping[str, Entry]) -> dict[str, dict]:
    """What the entries of a show share, and what holds instead for one that numbers a season in another way."""
    counts: dict[Episode, Counter] = {}
    for entry in entries.values():
        for key, name in entry.items():
            if name:
                counts.setdefault(key, Counter())[name] += 1
    usual = {key: max(names, key=lambda name: (names[name], name)) for key, names in counts.items()}
    pictures: dict[str, dict[str, str]] = {}
    for (season, number), name in usual.items():
        pictures.setdefault(str(season), {})[str(number)] = name
    otherwise: dict[str, dict[str, dict[str, str]]] = {}
    for content_id, entry in entries.items():
        seasons = {key[0] for key, name in entry.items() if usual.get(key) != name}
        for season, number in usual:
            # An episode of such a season that the entry does not have yet would be numbered in its own way too.
            if season in seasons and entry.get((season, number)) != usual[season, number]:
                otherwise.setdefault(content_id, {}).setdefault(str(season), {})[str(number)] = \
                    entry.get((season, number)) or ""
    return {"pictures": pictures, **({"otherwise": otherwise} if otherwise else {})}


def lay_over(show: Mapping[str, Any], content_id: str, season: int, number: int) -> str | None:
    """The name an app finds for an episode; None where it keeps the service's own picture."""
    own = show.get("otherwise", {}).get(content_id, {}).get(str(season), {}).get(str(number))
    name = own if own is not None else show["pictures"].get(str(season), {}).get(str(number))
    return name or None


def collect(app_dir: Path) -> dict[str, dict[str, Entry]]:
    """The entries of each show in the published lists, by TMDB ID."""
    shows: dict[str, dict[str, Entry]] = {}
    for server in _index(app_dir)["servers"]:
        for shard in catalog.read_artifact(app_dir, server["series"])["shards"]:
            for item in catalog.read_artifact(app_dir, shard)["items"]:
                if not item.get("tmdbId"):
                    continue
                episodes = item["episodes"] or [episode for reference in item.get("episodeFiles") or []
                                                for episode in catalog.read_artifact(app_dir, reference)["items"]]
                if episodes:
                    shows.setdefault(str(item["tmdbId"]), {})[item["contentId"]] = entry_pictures(episodes)
    return shows


def _index(app_dir: Path) -> dict:
    return vod._read_bounded_json(app_dir / "index.json", vod.MAX_INDEX_BYTES, "App index")


def publish(app_dir: Path) -> dict[str, int]:
    directory = app_dir / DIRECTORY
    shutil.rmtree(directory, ignore_errors=True)
    files: list[dict[str, dict]] = [{} for _ in range(FILE_COUNT)]
    counts = {"shows": 0, "episodes": 0, "entries": 0, "entriesThatDiffer": 0, "bytes": 0}
    for tmdb_id, entries in collect(app_dir).items():
        show = settle(entries)
        if not show["pictures"]:
            continue
        for content_id, entry in entries.items():
            if any(lay_over(show, content_id, *key) != name for key, name in entry.items()):
                raise PicturesError(f"An episode of {content_id} would get another picture than in its list.")
        files[int(tmdb_id) % FILE_COUNT][tmdb_id] = show
        counts["shows"] += 1
        counts["episodes"] += sum(map(len, show["pictures"].values()))
        counts["entries"] += len(entries)
        counts["entriesThatDiffer"] += len(show.get("otherwise", {}))
    try:
        directory.mkdir()
        references = []
        for number, shows in enumerate(files):
            # No time inside: a file changes only when a picture in it does.
            data = gzip.compress(catalog.json_bytes(
                {"schemaVersion": SCHEMA_VERSION, "file": number, "shows": shows}), mtime=0)
            (directory / file_name(number)).write_bytes(data)
            references.append({"file": file_name(number), "sha256": hashlib.sha256(data).hexdigest(),
                               "compressedBytes": len(data), "recordCount": len(shows)})
            counts["bytes"] += len(data)
        catalog.atomic_json(directory / "index.json", {
            "schemaVersion": SCHEMA_VERSION, "generatedAt": _index(app_dir)["generatedAt"], "fileCount": FILE_COUNT,
            "showCount": counts["shows"], "episodeCount": counts["episodes"], "files": references})
        validate(app_dir)
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return counts


def validate(app_dir: Path) -> None:
    directory = app_dir / DIRECTORY
    if not directory.exists():
        return  # Optional feed; snapshots made before it stay valid.
    index = json.loads((directory / "index.json").read_text(encoding="utf-8"))
    names = [file_name(number) for number in range(FILE_COUNT)]
    if (index["schemaVersion"] != SCHEMA_VERSION or index["fileCount"] != FILE_COUNT
            or [reference["file"] for reference in index["files"]] != names
            or {path.name for path in directory.iterdir()} != {"index.json", *names}):
        raise PicturesError("The list of picture files is not complete.")
    shows = episodes = 0
    for number, reference in enumerate(index["files"]):
        data = (directory / reference["file"]).read_bytes()
        if len(data) != reference["compressedBytes"] or hashlib.sha256(data).hexdigest() != reference["sha256"]:
            raise PicturesError("A picture file does not match its index.")
        content = json.loads(gzip.decompress(data))
        if (content["schemaVersion"] != SCHEMA_VERSION or content["file"] != number
                or len(content["shows"]) != reference["recordCount"]
                or any(int(tmdb_id) % FILE_COUNT != number for tmdb_id in content["shows"])):
            raise PicturesError("A picture file holds other shows than its name says.")
        shows += len(content["shows"])
        for show in content["shows"].values():
            found = [name for season in show["pictures"].values() for name in season.values()]
            replaced = [name for entry in show.get("otherwise", {}).values()
                        for season in entry.values() for name in season.values()]
            if not all(found) or any("/" in name or ":" in name for name in found + replaced):
                raise PicturesError("A picture is not named by its file at TMDB.")
            episodes += len(found)
    if (shows, episodes) != (index["showCount"], index["episodeCount"]):
        raise PicturesError("The picture files hold other numbers than their index says.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("publish", "validate"))
    parser.add_argument("--app-dir", type=Path, default=Path("public/skytvplayer"))
    args = parser.parse_args(argv)
    try:
        if args.command == "publish":
            print("Episode pictures: " + json.dumps(publish(args.app_dir)))
        else:
            validate(args.app_dir)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, vod.CatalogBuildError) as error:
        print(f"The episode pictures are not valid: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
