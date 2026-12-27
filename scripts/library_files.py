#!/usr/bin/env python3
"""Publish small movie and TV show list files that change only when their titles do.

The apps keep every title of a server on the device. The ordinary list files
(``server_N_movies_*``) carry the time of the publish and are cut by position,
so every publish renames all of them and a device saves every title again for a
few hundred changes. Released app versions depend on that form, so it stays
exactly as it is, and these files are published beside it.

``skytvplayer/library/`` holds
* files of at most 200 titles with only the facts an app saves. They carry no
  time. A title's file follows from its category and its own ID, so a changed
  title touches one file and all others keep their name;
* one manifest for each server and kind, in the form of the ordinary manifest.
  Its ``catalogueSha256`` names the ordinary manifest that it was made from.
  Its ``topRated`` says what the list "Top rated" begins with (see ``top_rated``),
  and its ``popular`` the same for "Popular" (see ``popular``).

``skytvplayer/index.json`` names them in ``library`` of each server. The files
of the publish before stay, named in ``library.previous``, for a device that is
still fetching them, as long as the site has room for them. Without them such a
device asks for the newest list a minute later.

The feed is optional: an app that finds no ``library`` reads the ordinary files.
"""
from __future__ import annotations

import argparse
from functools import partial
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_skytvplayer_catalog as catalog
import build_vod_catalogs as vod
from side_by_side import side_by_side

DIRECTORY = "library"
SCHEMA_VERSION = 1
MAX_TITLES = 200
MAX_MANIFEST_FILES = 4_000  # The Android app refuses longer manifests.
# The whole site may hold 950 MiB (check_publication.sh), where each file takes up whole blocks of 4 KiB: 20 MiB more for
# 10,000 files. The live guide needs 200 on 26 December 2026 and may grow by 90. A component may hold 20,000 files
# (publication_snapshots.py). Where there is less room, the lists of the publish before make way first
# (app_catalog_closure.py), then the small title files of it.
MAX_COMPONENT_BYTES = 640 * 1024 * 1024
MAX_COMPONENT_FILES = 18_000
MANY_FILES = 200  # Fewer are compared before another process has started.
KINDS = {"movies": "providerStreamId", "series": "providerSeriesId"}

# What the apps save of a title: Android (readSearchTitle in SearchCatalogueIndexModels.kt), Apple
# (Library.swift) and the Samsung, LG and Fire TV app (published.ts, searchCore.ts).
COMMON = ("id", "contentId", "title", "category", "adult", "languages", "language", "tmdbId", "releaseDate",
          "addedAt", "originalLanguage", "genres", "service", "overview", "popularity", "rating", "artwork",
          "runtimeMinutes")
FIELDS = {
    "movies": COMMON + ("providerStreamId", "containerExtension", "cast", "directors", "directorPeople",
                        "creditsCheckedAt", "castComplete", "directorsComplete", "castBillingOrderComplete"),
    "series": COMMON + ("providerSeriesId", "latestEpisodeAddedAt", "providerLastModified", "lastAirDate",
                        "originalPlatforms", "availableEpisodeCount", "seasonCount"),
}
MAX_OVERVIEW = 2048  # The Android app keeps no more of a description.
MIDDLE_RATING, MIDDLE_VOTES = 6.0, 100  # What "Top rated" thinks of a title before it hears how people rated it.
LEAST_POPULAR = 1.0  # Below it the order says little: two thirds of all films and a sixth of all shows.


class LibraryError(ValueError):
    pass


def saved_facts(item: dict, kind: str) -> dict:
    """The title as an app saves it. A fact that is null stays: the apps read "unknown" from it."""
    facts = {field: item[field] for field in FIELDS[kind] if field in item}
    if isinstance(facts.get("overview"), str):
        facts["overview"] = facts["overview"][:MAX_OVERVIEW]
    return facts


def top_rated(items: list[dict]) -> str:
    """The TMDB numbers of the titles that lead the list "Top rated", best first: ``873:278;872:9,3;...``.

    A rating says little while few people gave one, and by the rating alone a film that twelve people gave a 10 stands
    before all others. So every title starts with 100 votes for 6.0 and its own votes move it from there. 873 is 8.73 on
    that scale. The numbers behind it are in their order, each as the step from the one before it (9 and 12 above).

    Titles rated below 6.0 are left out. They follow by their own rating, and those without one come last. The numbers
    travel in the manifest, not in the title files: they change every day, and a changed file is fetched again.
    """
    votes: dict[int, tuple[int, float]] = {}
    for item in items:
        count, rating = item.get("voteCount"), item.get("rating")
        if item.get("tmdbId") and count and rating and rating >= MIDDLE_RATING:
            number = int(item["tmdbId"])
            votes[number] = max(votes.get(number, (0, 0.0)), (count, rating))
    return _order({number: round(100 * (count * rating + MIDDLE_VOTES * MIDDLE_RATING) / (count + MIDDLE_VOTES))
                   for number, (count, rating) in votes.items()})


def popular(items: list[dict]) -> str:
    """The TMDB numbers of the titles that lead the list "Popular" today, written like ``top_rated``.

    The place is 80 times the logarithm of 1 + TMDB's popularity to the base 2: 80 for 1, 277 for 10, 533 for 100 and 797
    for 1,000. An app keeps ten bits of it. The titles that are left out follow by the popularity in the title files, which
    is weeks old. Empty when today's numbers (see vod_popularity) are not known: all titles go by that one then.
    """
    return _order({int(item["tmdbId"]): min(1023, round(80 * math.log2(1 + item["popularNow"])))
                   for item in items if item.get("tmdbId") and (item.get("popularNow") or 0) >= LEAST_POPULAR})


def _order(titles: dict[int, int]) -> str:
    """Numbers by their place, the highest first. The numbers of a place are in their order, each as a step."""
    places: dict[int, list[int]] = {}
    for number, place in sorted(titles.items()):
        places.setdefault(place, []).append(number)
    return ";".join(f"{place}:" + ",".join(str(number - before) for before, number in zip([0, *numbers], numbers))
                    for place, numbers in sorted(places.items(), reverse=True))


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def split(items: list[dict]) -> list[tuple[str, list[dict]]]:
    """Titles by category, then by their own ID, so that neither place nor number of other titles matters."""
    groups: dict[str, list[dict]] = {}
    for item in items:
        groups.setdefault(item["category"]["id"] or "", []).append(item)
    files = []

    def cut(category, part, bits):
        if len(part) <= MAX_TITLES:
            files.append((f"{_digest(category)[:10]}_{bits or 'all'}", [item for _bits, item in part]))
            return
        if len(bits) >= 64:
            raise LibraryError("Titles of one category cannot be told apart.")
        for bit in "01":
            chosen = [row for row in part if row[0][len(bits)] == bit]
            if chosen:
                cut(category, chosen, bits + bit)

    for category, titles in groups.items():
        cut(category, [(f"{int(_digest(item['id'])[:16], 16):064b}", item) for item in titles], "")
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
            raise LibraryError("A library file is larger than the apps accept.")
        reference["providerCategoryIds"] = sorted({item["category"]["id"] for item in titles if item["category"]["id"]})
        reference["languages"] = sorted({language for item in titles for language in item["languages"]})
        shards.append(reference)
    if len(shards) > MAX_MANIFEST_FILES:
        raise LibraryError("The library has more files than the apps accept.")
    return catalog.write_artifact(directory, f"{server_id}_{kind}_manifest", {
        "schemaVersion": SCHEMA_VERSION, "serverId": server_id, "dataset": f"vod-{kind}",
        "generatedAt": manifest["generatedAt"], "catalogueSha256": catalogue_sha,
        "totalRecords": len(facts), "categories": manifest["categories"], "topRated": top_rated(items),
        "popular": popular(items), "shards": shards}, count=len(shards))


def _files(directory: Path, library: dict) -> dict[str, dict]:
    """Every file of one publish of one server by name, with the reference that proves its bytes."""
    found = {}
    for kind in KINDS:
        found[library[kind]["file"]] = library[kind]
        for shard in catalog.read_artifact(directory, library[kind])["shards"]:
            found[shard["file"]] = shard
    return found


def _index(app_dir: Path) -> dict:
    return vod._read_bounded_json(app_dir / "index.json", vod.MAX_INDEX_BYTES, "App index")


def _before(previous_app_dir: Path | None, server_id: str, catalogues: dict[str, str]) -> dict | None:
    """The library of this server in the publish before, unless that is this very publish."""
    if previous_app_dir is None or not (previous_app_dir / DIRECTORY).is_dir():
        return None
    library = next((server.get("library") for server in _index(previous_app_dir)["servers"]
                    if server["serverId"] == server_id), None)
    for value in (library, (library or {}).get("previous")):
        if value and any(catalog.read_artifact(previous_app_dir / DIRECTORY, value[kind])["catalogueSha256"]
                         != catalogues[kind] for kind in KINDS):
            return {kind: value[kind] for kind in KINDS}
    return None


def _keep_before(previous_app_dir: Path | None, directory: Path, server: dict, library: dict,
                 current: dict[str, dict]) -> dict[str, dict]:
    """Copy what the publish before has and this one does not. A damaged one is left out: this publish counts more."""
    try:
        before = _before(previous_app_dir, server["serverId"], {kind: server[kind]["sha256"] for kind in KINDS})
        if not before:
            return {}
        source = previous_app_dir / DIRECTORY
        kept = _files(source, before)
        for name, reference in kept.items():
            if name not in current:
                catalog.read_artifact(source, reference)  # Checks its bytes.
        for name in set(kept) - set(current):
            shutil.copyfile(source / name, directory / name)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, vod.CatalogBuildError) as error:
        print(f"::warning::{server['serverId']}: the title files of the publish before were not kept: {error}")
        return {}
    library["previous"] = before
    return kept


def _room(app_dir: Path) -> tuple[int, int]:
    """How many files the movie and show component has, and their bytes."""
    sizes = [path.stat().st_size for root in (app_dir, app_dir.parent / "VOD") if root.is_dir()
             for path in root.rglob("*") if path.is_file()]
    return len(sizes), sum(sizes)


def publish(app_dir: Path, previous_app_dir: Path | None = None) -> dict:
    """Write the library and name it in the index. The index is the last thing to change."""
    directory = app_dir / DIRECTORY
    index = _index(app_dir)
    if any([server.pop("library", None) for server in index["servers"]]):
        catalog.atomic_json(app_dir / "index.json", index)
    if directory.exists():
        shutil.rmtree(directory)
    counts = {"files": 0, "bytes": 0, "newFiles": 0, "newBytes": 0, "filesKeptFromBefore": 0}
    now, old = set(), set()
    try:
        directory.mkdir()
        for server in index["servers"]:
            library = {}
            for kind in KINDS:
                manifest = catalog.read_artifact(app_dir, server[kind])
                library[kind] = _write(directory, server["serverId"], kind, manifest, server[kind]["sha256"],
                                       _titles(app_dir, manifest))
            current = _files(directory, library)
            kept = _keep_before(previous_app_dir, directory, server, library, current)
            now.update(current)
            old.update(set(kept) - set(current))
            server["library"] = library
            counts["files"] += len(current)
            counts["bytes"] += sum(reference["compressedBytes"] for reference in current.values())
            new = [reference for name, reference in current.items() if name not in kept]
            counts["newFiles"] += len(new)
            counts["newBytes"] += sum(reference["compressedBytes"] for reference in new)
        files, size = _room(app_dir)
        if old and (files > MAX_COMPONENT_FILES or size > MAX_COMPONENT_BYTES):
            print(f"::warning::The title files of the publish before were not kept: no room for {len(old - now):,} files.")
            for server in index["servers"]:
                server["library"].pop("previous", None)
            for name in old - now:
                (directory / name).unlink()
            old.clear()
            files, size = _room(app_dir)
        if files > MAX_COMPONENT_FILES or size > MAX_COMPONENT_BYTES:
            raise LibraryError("The site has no room for the library files.")
        counts.update(filesKeptFromBefore=len(old - now), componentFiles=files, componentBytes=size)
        validate(app_dir, index)
        catalog.atomic_json(app_dir / "index.json", index)
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return counts


def validate(app_dir: Path, index: dict | None = None, *, published: bool = False) -> None:
    """Every title of the ordinary lists stands once in the library, with the same facts.

    Which facts those are, today's code says. Files that an earlier build ``published`` hold the ones of its day, so they
    only have to be whole and to have every title: the live guide is put online beside them until the next build.
    """
    directory = app_dir / DIRECTORY
    index = index or _index(app_dir)
    named = ["library" in server for server in index["servers"]]
    if not any(named):
        if directory.exists():
            raise LibraryError("The library is there but the index does not name it.")
        return  # Optional feed; snapshots made before it stay valid.
    if not all(named):
        raise LibraryError("Only some servers have a library.")
    expected = set()
    for server in index["servers"]:
        library = server["library"]
        if not set(KINDS) <= set(library) <= {*KINDS, "previous"}:
            raise LibraryError("A library entry of the index is invalid.")
        expected.update(_files(directory, library))
        if "previous" in library:
            kept = _files(directory, library["previous"])
            expected.update(kept)
            for reference in kept.values():
                catalog.read_artifact(directory, reference)
    side_by_side(partial(_compare, app_dir, directory, published), [(server, kind) for server in index["servers"] for kind in KINDS],
                 worth_it=len(expected) > MANY_FILES)
    if {path.name for path in directory.iterdir()} != expected:
        raise LibraryError("The library directory holds other files than the index names.")


def _compare(app_dir: Path, directory: Path, published: bool, which: tuple[dict, str]) -> None:
    server, kind = which
    manifest = catalog.read_artifact(app_dir, server[kind])
    library = catalog.read_artifact(directory, server["library"][kind])
    if (library["catalogueSha256"] != server[kind]["sha256"] or library["schemaVersion"] != SCHEMA_VERSION
            or any(library[field] != manifest[field] for field in
                   ("serverId", "dataset", "generatedAt", "totalRecords", "categories"))
            or not len(library["shards"]) == server["library"][kind]["recordCount"] <= MAX_MANIFEST_FILES):
        raise LibraryError("A library manifest does not match its catalogue.")
    titles = _titles(app_dir, manifest)
    if not published and (library.get("topRated") != top_rated(titles) or library.get("popular") != popular(titles)):
        raise LibraryError("The order of the best rated or most popular titles does not match the catalogue.")

    def print_of(item):
        return item["contentId"] if published else _digest(json.dumps(item, sort_keys=True))
    wanted = {item["contentId"]: print_of(saved_facts(item, kind)) for item in titles}
    for reference in library["shards"]:
        shard = catalog.read_artifact(directory, reference)
        items = shard["items"]
        if (set(shard) != {"schemaVersion", "serverId", "dataset", "recordCount", "items"}
                or shard["schemaVersion"] != SCHEMA_VERSION
                or shard["serverId"] != library["serverId"] or shard["dataset"] != library["dataset"]
                or not 1 <= len(items) == shard["recordCount"] == reference["recordCount"] <= MAX_TITLES
                or reference["providerCategoryIds"] != sorted({i["category"]["id"] for i in items if i["category"]["id"]})
                or reference["languages"] != sorted({language for i in items for language in i["languages"]})):
            raise LibraryError("A library file is invalid.")
        for item in items:
            if item[KINDS[kind]] != item["id"] or wanted.pop(item["contentId"], None) != print_of(item):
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
    check.add_argument("--published", action="store_true", help="an earlier build may have made the files")
    args = parser.parse_args(argv)
    try:
        if args.command == "publish":
            print("Library files: " + json.dumps(publish(args.app_dir, args.previous_app_dir)))
        else:
            validate(args.app_dir, published=args.published)
    except (LibraryError, OSError, ValueError, KeyError, TypeError, vod.CatalogBuildError) as error:
        print(f"Library files are not valid: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
