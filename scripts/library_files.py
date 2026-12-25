#!/usr/bin/env python3
"""Publish small movie and TV show list files that change only when their titles do.

The app keeps every title of a server on the device. The ordinary list files
(``server_N_movies_*``) carry the time of the publish and are cut by position,
so every publish renames all of them and the device saves every title again for
a few hundred changes. Installed app versions depend on that form, so it stays
exactly as it is, and these files are published beside it.

``skytvplayer/library/`` holds
* files of at most 200 titles with only the facts the app saves. They carry no
  time. A title's file follows from its category and its id, so a new title
  touches one file and all others keep their name;
* one manifest for each server and kind, naming the ordinary manifest
  (``catalogueSha256``) that it was made from;
* ``index.json``, naming the manifests of this publish and of the one before,
  whose files stay for a device that is still fetching them.

The feed is optional: an app that finds none reads the ordinary files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_skytvplayer_catalog as catalog
import build_vod_catalogs as vod

DIRECTORY = "library"
SCHEMA_VERSION = 1
MAX_TITLES = 200
MAX_MANIFEST_FILES = 4_000  # The app refuses longer manifests.
GENERATIONS = 2
# The whole site may hold 900 MiB (check_publication.sh) and the live guide needs over 300 of them.
MAX_COMPONENT_BYTES = 540 * 1024 * 1024
KINDS = (("movies", "providerStreamId"), ("series", "providerSeriesId"))

# What the app saves of a title (readSearchTitle in SearchCatalogueIndexModels.kt).
COMMON = ("id", "contentId", "title", "category", "adult", "languages", "language", "tmdbId", "releaseDate",
          "addedAt", "originalLanguage", "genres", "service", "overview", "popularity", "rating", "artwork")
FIELDS = {
    "movies": COMMON + ("providerStreamId", "containerExtension", "cast", "directors", "directorPeople",
                        "creditsCheckedAt", "castComplete", "directorsComplete", "castBillingOrderComplete"),
    "series": COMMON + ("providerSeriesId", "latestEpisodeAddedAt", "providerLastModified", "lastAirDate",
                        "originalPlatforms", "availableEpisodeCount"),
}
MAX_OVERVIEW = 2048  # The app keeps no more of a description.


class LibraryError(ValueError):
    pass


def saved_facts(item: dict, kind: str) -> dict:
    """The title as the app saves it. Null credit facts stay: the app reads "unknown" from them."""
    facts = {field: item[field] for field in FIELDS[kind] if field in item}
    if isinstance(facts.get("overview"), str):
        # The app counts UTF-16 units; a slightly longer text here only costs bytes.
        facts["overview"] = facts["overview"][:MAX_OVERVIEW]
    return facts


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def split(items: list[dict]) -> list[tuple[str, list[dict]]]:
    """Titles by category, then by their own id, so that neither place nor number of other titles matters."""
    groups: dict[str, list[dict]] = {}
    for item in items:
        groups.setdefault(item["category"]["id"] or "", []).append(item)
    files = []
    for category, titles in groups.items():
        def cut(part, bits):
            if len(part) <= MAX_TITLES:
                files.append((f"{_digest(category)[:10]}_{bits or 'all'}", part))
                return
            if len(bits) >= 64:
                raise LibraryError("Titles of one category cannot be told apart.")
            for bit in "01":
                chosen = [item for item in part
                          if f"{int(_digest(item['id'])[:16], 16):064b}"[len(bits)] == bit]
                if chosen:
                    cut(chosen, bits + bit)
        cut(titles, "")
    return files


def _titles(app_dir: Path, manifest: dict) -> list[dict]:
    return [item for reference in manifest["shards"] for item in catalog.read_artifact(app_dir, reference)["items"]]


def _write(directory: Path, server_id: str, kind: str, manifest: dict, catalogue_sha: str, items: list[dict]) -> dict:
    facts = [saved_facts(item, kind) for item in items]
    shards = []
    for key, titles in split(facts):
        reference = catalog.write_artifact(directory, f"{server_id}_{kind}_{key}", {
            "schemaVersion": SCHEMA_VERSION, "serverId": server_id, "dataset": f"vod-{kind}",
            "recordCount": len(titles), "items": titles}, count=len(titles))
        if reference["compressedBytes"] > catalog.MAX_SHARD_BYTES:
            raise LibraryError("A library file is larger than the app accepts.")
        reference["providerCategoryIds"] = sorted({item["category"]["id"] for item in titles if item["category"]["id"]})
        reference["languages"] = sorted({language for item in titles for language in item["languages"]})
        shards.append(reference)
    if len(shards) > MAX_MANIFEST_FILES:
        raise LibraryError("The library has more files than the app accepts.")
    reference = catalog.write_artifact(directory, f"{server_id}_{kind}_manifest", {
        "schemaVersion": SCHEMA_VERSION, "serverId": server_id, "dataset": f"vod-{kind}",
        "generatedAt": manifest["generatedAt"], "catalogueSha256": catalogue_sha,
        "totalRecords": len(facts), "categories": manifest["categories"], "shards": shards}, count=len(shards))
    return {"catalogueSha256": catalogue_sha, "manifest": reference}


def _read_index(directory: Path) -> dict | None:
    path = directory / "index.json"
    if not path.is_file() or path.is_symlink():
        return None
    if path.stat().st_size > vod.MAX_INDEX_BYTES:
        raise LibraryError("The library index is too large.")
    index = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(index, dict) or index.get("schemaVersion") != SCHEMA_VERSION
            or not isinstance(index.get("generations"), list) or not 1 <= len(index["generations"]) <= GENERATIONS):
        raise LibraryError("The library index is invalid.")
    return index


def _files_of(directory: Path, generation: dict) -> dict[str, dict]:
    """Every file of one publish, by name, with the reference that proves its bytes."""
    found = {}
    for server in generation["servers"]:
        for kind, _provider in KINDS:
            reference = server[kind]["manifest"]
            found[reference["file"]] = reference
            for shard in catalog.read_artifact(directory, reference)["shards"]:
                found[shard["file"]] = shard
    return found


def publish(app_dir: Path, previous_app_dir: Path | None = None) -> dict:
    directory = app_dir / DIRECTORY
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    app_index = json.loads((app_dir / "index.json").read_text(encoding="utf-8"))
    generation = {"generatedAt": app_index["generatedAt"], "servers": []}
    for server in app_index["servers"]:
        entry = {"serverId": server["serverId"]}
        for kind, _provider in KINDS:
            manifest = catalog.read_artifact(app_dir, server[kind])
            entry[kind] = _write(directory, server["serverId"], kind, manifest, server[kind]["sha256"],
                                 _titles(app_dir, manifest))
        generation["servers"].append(entry)
    generations = [generation]
    current = _files_of(directory, generation)
    kept = {}
    old = previous_app_dir / DIRECTORY if previous_app_dir else None
    before = _read_index(old) if old and old.is_dir() else None
    earlier = [value for value in (before or {}).get("generations", []) if value != generation][:GENERATIONS - 1]
    for value in earlier:
        kept.update(_files_of(old, value))
        generations.append(value)
    copied = 0
    for name, reference in kept.items():
        if name not in current:
            data = (old / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != reference["sha256"]:
                raise LibraryError("A file of the previous library does not match its checksum.")
            (directory / name).write_bytes(data)
            copied += 1
    catalog.atomic_json(directory / "index.json", {"schemaVersion": SCHEMA_VERSION, "generations": generations})
    return {"files": len(current), "bytes": sum(value["compressedBytes"] for value in current.values()),
            "newFiles": len(set(current) - set(kept)),
            "newBytes": sum(value["compressedBytes"] for name, value in current.items() if name not in kept),
            "filesKeptFromBefore": copied, "generations": len(generations)}


def validate(app_dir: Path) -> None:
    """Every title of the ordinary lists stands once in the library, with the same facts."""
    directory = app_dir / DIRECTORY
    if not directory.exists():
        return  # Optional feed; snapshots made before it stay valid.
    index = _read_index(directory)
    if index is None:
        raise LibraryError("The library has files but no index.")
    app_index = json.loads((app_dir / "index.json").read_text(encoding="utf-8"))
    newest = index["generations"][0]
    if (newest["generatedAt"] != app_index["generatedAt"]
            or [server["serverId"] for server in newest["servers"]] != [server["serverId"] for server in app_index["servers"]]):
        raise LibraryError("The library belongs to another publish.")
    expected = {"index.json"}
    for generation in index["generations"]:
        files = _files_of(directory, generation)
        expected.update(files)
        if generation is not newest:
            for reference in files.values():
                path = directory / reference["file"]
                if not path.is_file() or vod.sha256_file(path) != reference["sha256"]:
                    raise LibraryError("A file of the previous library is missing or damaged.")
    if {path.name for path in directory.iterdir()} != expected:
        raise LibraryError("The library directory holds files that no publish names.")
    for server, entry in zip(app_index["servers"], newest["servers"]):
        for kind, provider in KINDS:
            manifest = catalog.read_artifact(app_dir, server[kind])
            library = catalog.read_artifact(directory, entry[kind]["manifest"])
            if (entry[kind]["catalogueSha256"] != server[kind]["sha256"]
                    or library["catalogueSha256"] != server[kind]["sha256"]
                    or any(library[field] != manifest[field] for field in
                           ("serverId", "dataset", "generatedAt", "totalRecords", "categories"))
                    or len(library["shards"]) > MAX_MANIFEST_FILES
                    or entry[kind]["manifest"]["recordCount"] != len(library["shards"])):
                raise LibraryError("A library manifest does not match its catalogue.")
            wanted = {item["contentId"]: _digest(json.dumps(saved_facts(item, kind), sort_keys=True))
                      for item in _titles(app_dir, manifest)}
            for reference in library["shards"]:
                shard = catalog.read_artifact(directory, reference)
                items = shard["items"]
                if (set(shard) != {"schemaVersion", "serverId", "dataset", "recordCount", "items"}
                        or shard["serverId"] != library["serverId"] or shard["dataset"] != library["dataset"]
                        or not 1 <= len(items) == shard["recordCount"] == reference["recordCount"] <= MAX_TITLES
                        or reference["providerCategoryIds"] != sorted({i["category"]["id"] for i in items if i["category"]["id"]})
                        or reference["languages"] != sorted({language for i in items for language in i["languages"]})):
                    raise LibraryError("A library file is invalid.")
                for item in items:
                    if (item[provider] != item["id"]
                            or wanted.pop(item["contentId"], None) != _digest(json.dumps(item, sort_keys=True))):
                        raise LibraryError("A library title differs from the catalogue.")
            if wanted:
                raise LibraryError("The library lacks titles of the catalogue.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("publish")
    make.add_argument("--app-dir", type=Path, default=Path("public/skytvplayer"))
    make.add_argument("--previous-app-dir", type=Path)
    check = commands.add_parser("validate")
    check.add_argument("--app-dir", type=Path, default=Path("public/skytvplayer"))
    args = parser.parse_args(argv)
    try:
        if args.command == "publish":
            result = publish(args.app_dir, args.previous_app_dir)
            size = sum(path.stat().st_size for root in (args.app_dir, args.app_dir.parent / "VOD") if root.is_dir()
                       for path in root.rglob("*") if path.is_file())
            if size > MAX_COMPONENT_BYTES:
                raise LibraryError("The site has no room for the library files.")
            print("Library files: " + json.dumps({**result, "componentBytes": size}))
        validate(args.app_dir)
    except (LibraryError, OSError, ValueError, KeyError, TypeError, vod.CatalogBuildError) as error:
        print(f"Library files are not valid: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
