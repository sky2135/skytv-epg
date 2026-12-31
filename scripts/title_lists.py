#!/usr/bin/env python3
"""Publish a short list of all movies and shows of a server, for the apps that run in a web browser.

To find a title by its name, and every other copy of it, an app has to know all titles. The Android and Apple apps
keep them on the device. A web page can't, and the ordinary lists are 50 to 95 MB for each server, most of it stories,
actors and episodes. ``skytvplayer/title-lists/`` holds the same titles in a tenth of that:

* files of at most 20,000 titles, each one row of values. ``fields`` names the values, ``categories`` the ID and name of
  each category. ``shard`` is the place of the title's ordinary file in the manifest, where the rest of it stands;
* ``index.json``, which names the files of each server and kind. ``catalogueSha256`` is the checksum of the ordinary
  manifest that they were made from.

The feed is optional: without it an app reads the ordinary files. The format is in docs/SKYTVPLAYER_CATALOG.md.
"""
from __future__ import annotations

import argparse
from collections.abc import Iterator
from datetime import datetime
from functools import partial
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_skytvplayer_catalog as catalog
import build_vod_catalogs as vod
import library_files as library
from side_by_side import side_by_side

DIRECTORY = "title-lists"
SCHEMA_VERSION = 1
KINDS = ("movies", "series")
MAX_TITLES = 20_000  # About 4 MB to unpack at a time, which an old television can do.
FIELDS = ("id", "title", "year", "category", "adult", "poster", "extension", "rating", "popularity", "shard",
          "languages", "tmdbId", "addedAt", "originalLanguage")


class TitleListError(ValueError):
    pass


def _seconds(moment: str | None) -> int:
    return max(0, int(datetime.fromisoformat(moment).timestamp())) if moment else 0


def row_of(item: dict, category: int, shard: int) -> list:
    """The values of ``FIELDS``. What is not known is empty or 0; ``adult`` is 1, 0, or 2 where nobody knows."""
    return [item["id"], item["title"], (item.get("releaseDate") or "")[:4], category,
            {True: 1, False: 0}.get(item.get("adult"), 2), (item.get("artwork") or {}).get("posterUrl") or "",
            item.get("containerExtension") or "", item.get("rating") or 0,
            float(f"{item.get('popularity') or 0:.3g}"),  # Only for the order of what was found.
            shard, ",".join(item.get("languages") or []), int(item.get("tmdbId") or 0), _seconds(item.get("addedAt")),
            item.get("originalLanguage") or ""]


def lists_of(app_dir: Path, server_id: str, kind: str, reference: dict) -> Iterator[dict]:
    """The files of one server and kind, from its ordinary list."""
    rows, categories = [], {}

    def file():
        # No time inside: a list without a change keeps its name.
        return {"schemaVersion": SCHEMA_VERSION, "serverId": server_id, "dataset": f"vod-{kind}",
                "fields": list(FIELDS), "categories": [list(category) for category in categories], "items": rows}

    for shard, ordinary in enumerate(catalog.read_artifact(app_dir, reference)["shards"]):
        for item in catalog.read_artifact(app_dir, ordinary)["items"]:
            if len(rows) == MAX_TITLES:
                yield file()
                rows, categories = [], {}
            category = (item["category"]["id"] or "", item["category"]["name"] or "")
            rows.append(row_of(item, categories.setdefault(category, len(categories)), shard))
    if rows:
        yield file()


def _index(app_dir: Path) -> dict:
    return vod._read_bounded_json(app_dir / "index.json", vod.MAX_INDEX_BYTES, "App index")


def publish(app_dir: Path) -> dict:
    """Write the lists and, last, the index that names them."""
    directory = app_dir / DIRECTORY
    shutil.rmtree(directory, ignore_errors=True)
    index = _index(app_dir)
    servers, counts = [], {"titles": 0, "files": 0, "bytes": 0}
    try:
        directory.mkdir()
        for server in index["servers"]:
            entry = {"serverId": server["serverId"]}
            for kind in KINDS:
                files = [catalog.write_artifact(directory, f"{server['serverId']}_{kind}_{number}", file,
                                                count=len(file["items"]))
                         for number, file in enumerate(lists_of(app_dir, server["serverId"], kind, server[kind]))]
                total = sum(file["recordCount"] for file in files)
                entry[kind] = {"catalogueSha256": server[kind]["sha256"], "recordCount": total, "files": files}
                counts["titles"] += total
                counts["files"] += len(files)
                counts["bytes"] += sum(file["compressedBytes"] for file in files)
            servers.append(entry)
        catalog.atomic_json(directory / "index.json", {
            "schemaVersion": SCHEMA_VERSION, "generatedAt": index["generatedAt"], "servers": servers})
        files, size = library._room(app_dir)
        if files > library.MAX_COMPONENT_FILES or size > library.MAX_COMPONENT_BYTES:
            raise TitleListError("The site has no room for the short lists of titles.")
        validate(app_dir)
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return counts


def validate(app_dir: Path, *, published: bool = False) -> None:
    """The lists hold every title of the ordinary ones, with the same facts.

    Files that an earlier build ``published`` were compared by that build. They only have to be whole and to belong to
    the lists beside them: the live guide goes online with them until the next build.
    """
    directory = app_dir / DIRECTORY
    if not directory.exists():
        return  # Optional feed; snapshots made before it stay valid.
    index, app = json.loads((directory / "index.json").read_text(encoding="utf-8")), _index(app_dir)
    if (index["schemaVersion"] != SCHEMA_VERSION or index["generatedAt"] != app["generatedAt"]
            or [server["serverId"] for server in index["servers"]] != [server["serverId"] for server in app["servers"]]):
        raise TitleListError("The short lists belong to another publish.")
    parts = [(server, entry[kind], kind) for server, entry in zip(app["servers"], index["servers"]) for kind in KINDS]
    names = {"index.json"}
    for server, entry, kind in parts:
        names.update(file["file"] for file in entry["files"])
        if entry["catalogueSha256"] != server[kind]["sha256"]:
            raise TitleListError("A short list was made from another list.")
    if {path.name for path in directory.iterdir()} != names:
        raise TitleListError("The folder holds other files than its index names.")
    side_by_side(partial(_check, app_dir, directory, published), parts,
                 worth_it=sum(entry["recordCount"] for _server, entry, _kind in parts) > MAX_TITLES)


def _check(app_dir: Path, directory: Path, published: bool, part: tuple[dict, dict, str]) -> None:
    server, entry, kind = part
    files = [catalog.read_artifact(directory, file) for file in entry["files"]]  # Checks their bytes.
    if ([len(file["items"]) for file in files] != [file["recordCount"] for file in entry["files"]]
            or sum(len(file["items"]) for file in files) != entry["recordCount"]
            or entry["recordCount"] != catalog.read_artifact(app_dir, server[kind])["totalRecords"]
            or any(len(row) != len(file["fields"]) or not 0 <= row[file["fields"].index("category")] < len(file["categories"])
                   for file in files for row in file["items"])):
        raise TitleListError("A short list is not whole.")
    if not published and files != list(lists_of(app_dir, server["serverId"], kind, server[kind])):
        raise TitleListError("A short list differs from the ordinary one.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("publish", "validate"))
    parser.add_argument("--app-dir", type=Path, default=Path("public/skytvplayer"))
    parser.add_argument("--published", action="store_true", help="an earlier build may have made the files")
    args = parser.parse_args(argv)
    try:
        if args.command == "publish":
            print("Short lists of titles: " + json.dumps(publish(args.app_dir)))
        else:
            validate(args.app_dir, published=args.published)
    except (OSError, ValueError, KeyError, TypeError, IndexError, vod.CatalogBuildError) as error:
        print(f"The short lists of titles are not valid: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
