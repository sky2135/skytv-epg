#!/usr/bin/env python3
"""Publish what a service does not know of a show, in small files found by its TMDB ID.

An app asks the viewer's service for the episodes of a show: that is quick, and
the title lists are large. But a service knows each language and each upload as
a show of its own. These files add what the lists know about all of them:

* the one picture of each episode for every language (scripts/shared_pictures.py);
* the seasons that only another upload has (scripts/split_seasons.py);
* the names of episodes that it lists only by number (scripts/episode_names.py).

``skytvplayer/show-extras/`` holds 256 files. A show is in ``shows_NNN.json.gz``,
where NNN is its TMDB ID modulo 256 in three digits, so an app finds it without
an index. What happens in the episodes (scripts/episode_names.py, too) is ten
times as long as all the rest. So it stands beside them, in the 512 files of
``skytvplayer/show-stories/``. The format of both is in docs/SHOW_EXTRAS.md.

The feeds are optional. ``index.json`` is for checking a publish, not for apps.
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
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
from category_language import CategoryLanguageResolver, _fold, _language_word
import episode_names
from season_numbering import Season, read_seasons
from shared_pictures import EPISODE_PICTURE, SHOW_PICTURE_USES, Episode
from split_seasons import seasons_elsewhere

DIRECTORY = "show-extras"
STORY_DIRECTORY = "show-stories"
SCHEMA_VERSION = 1
FILE_COUNT = 256
STORY_FILE_COUNT = 512
# About 45 MB on the site, which has room for 950. All shows need about 30, so nothing is left out before the lists grow a lot.
MAX_STORY_TEXT = 128 * 1024 * 1024

Pictures = dict[Episode, str | None]


class ExtrasError(ValueError):
    pass


def file_name(number: int) -> str:
    return f"shows_{number:03}.json.gz"


def story_file_name(number: int) -> str:
    return f"stories_{number:03}.json.gz"


def entry_pictures(episodes: Sequence[Mapping[str, Any]]) -> Pictures:
    """TMDB's file name for each episode; None where the list has no picture of that episode itself."""
    found: Pictures = {}
    for episode in episodes:
        url = episode.get("stillUrl") or ""
        name = url[len(EPISODE_PICTURE):] if url.startswith(EPISODE_PICTURE) else None
        key = (episode["seasonNumber"], episode["episodeNumber"])
        found[key] = found.get(key) or name
    uses = Counter(name for name in found.values() if name)
    return {key: name if name and uses[name] < SHOW_PICTURE_USES else None for key, name in found.items()}


def settle_pictures(entries: Mapping[str, Pictures]) -> dict[str, dict]:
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
    return {**({"pictures": pictures} if pictures else {}), **({"otherwise": otherwise} if otherwise else {})}


def picture_name(show: Mapping[str, Any], content_id: str, season: int, number: int) -> str | None:
    """The name an app finds for an episode; None where it keeps the service's own picture."""
    own = show.get("otherwise", {}).get(content_id, {}).get(str(season), {}).get(str(number))
    name = own if own is not None else show.get("pictures", {}).get(str(season), {}).get(str(number))
    return name or None


def untold_seasons(episodes: Sequence[Mapping[str, Any]], about: str | None) -> set[int]:
    """The seasons in which the service has nothing to say of an episode, or only what the show is about."""
    general = episode_names.about_the_show((episode.get("overview") for episode in episodes), about)
    return {episode["seasonNumber"] for episode in episodes
            if not episode.get("overview") or episode["overview"] in general}


def _folder_language(resolver: CategoryLanguageResolver, name: str) -> tuple[str, ...]:
    """The language a folder names, other than English: "TURKISH", "Hotstar Series - Telugu", "SERIES [FR]"."""
    word = _language_word(_fold(name))
    read = None if word else resolver.resolve(name)
    codes = (word,) if word else read.codes if read else ()
    return () if codes == ("en",) else codes


def collect(app_dir: Path, names: Mapping[str, episode_names.ListedShow]) -> dict[str, dict[str, dict]]:
    """The extras of each show in the published lists, by TMDB ID, and the pictures its entries have there."""
    pictures: dict[str, dict[str, Pictures]] = {}
    numbered: dict[str, dict[str, dict[int, Season]]] = {}
    unlisted: set[str] = set()
    untold: dict[str, dict[str, set[int]]] = {}
    for_adults: set[str] = set()
    popularity: dict[str, float] = {}
    seasons: dict[str, dict[str, dict[int, str]]] = {}
    folders = CategoryLanguageResolver()
    for server in _index(app_dir)["servers"]:
        uploads: dict[tuple, dict[str, list]] = {}
        for shard in catalog.read_artifact(app_dir, server["series"])["shards"]:
            for item in catalog.read_artifact(app_dir, shard)["items"]:
                if not item.get("tmdbId"):
                    continue
                show = str(item["tmdbId"])
                pictures.setdefault(show, {})
                popularity[show] = max(popularity.get(show, 0), item.get("popularity") or 0)
                if item.get("adult"):
                    for_adults.add(show)
                episodes = item["episodes"] or [episode for reference in item.get("episodeFiles") or []
                                                for episode in catalog.read_artifact(app_dir, reference)["items"]]
                if not episodes:
                    unlisted.add(show)
                    continue
                pictures[show][item["contentId"]] = entry_pictures(episodes)
                if show in names:
                    numbered.setdefault(show, {})[item["contentId"]] = read_seasons(episodes)
                    untold.setdefault(show, {})[item["contentId"]] = untold_seasons(episodes, item.get("overview"))
                # A folder can know more about the sound than the language that the title is listed under.
                language = (*sorted(item["languages"]), "in", *_folder_language(folders, item["category"]["name"] or ""))
                uploads.setdefault((show, language), {})[item["contentId"]] = episodes
        for (show, _language), entries in uploads.items():
            if len(entries) > 1:
                listed = {content_id: episode_names.listed_seasons(names[show], numbered[show][content_id])
                          for content_id in entries} if show in names else {}
                seasons.setdefault(show, {}).update(seasons_elsewhere(entries, listed))
    result, room = {}, MAX_STORY_TEXT
    for show, entries in sorted(pictures.items(), key=lambda known: (-popularity[known[0]], known[0])):
        extras = settle_pictures(entries)
        if seasons.get(show):
            extras["seasons"] = {content_id: {str(number): owner for number, owner in found.items()}
                                 for content_id, found in seasons[show].items()}
        stories = {}
        if show in names:
            extras.update(episode_names.name_parts(names[show], numbered.get(show, {}), show in unlisted))
            if show not in for_adults:
                stories = episode_names.story_parts(names[show], numbered.get(show, {}), show in unlisted, untold.get(show, {}))
                room -= sum(len(text) for season in stories.get("stories", {}).values() for text in season.values())
                if room < 0:  # The best known shows have theirs.
                    stories = {}
        result[show] = {"extras": extras, "stories": stories, "entries": entries}
    return result


def _index(app_dir: Path) -> dict:
    return vod._read_bounded_json(app_dir / "index.json", vod.MAX_INDEX_BYTES, "App index")


def publish(app_dir: Path, names: Mapping[str, episode_names.ListedShow] | None = None) -> dict[str, int]:
    _remove(app_dir)
    files: list[dict[str, dict]] = [{} for _ in range(FILE_COUNT)]
    stories: list[dict[str, dict]] = [{} for _ in range(STORY_FILE_COUNT)]
    counts = dict.fromkeys(("shows", "pictures", "entries", "entriesThatDiffer", "entriesWithMoreSeasons",
                            "names", "bytes", "showsWithStories", "stories", "storyBytes"), 0)
    for tmdb_id, show in collect(app_dir, names or {}).items():
        extras, entries = show["extras"], show["entries"]
        if show["stories"]:
            stories[int(tmdb_id) % STORY_FILE_COUNT][tmdb_id] = show["stories"]
            counts["showsWithStories"] += 1
            counts["stories"] += sum(map(len, show["stories"]["stories"].values()))
        if not extras:
            continue
        for content_id, entry in entries.items():
            if any(picture_name(extras, content_id, *key) != name for key, name in entry.items()):
                raise ExtrasError(f"An episode of {content_id} would get another picture than in its list.")
        files[int(tmdb_id) % FILE_COUNT][tmdb_id] = extras
        counts["shows"] += 1
        counts["pictures"] += sum(map(len, extras.get("pictures", {}).values()))
        counts["entries"] += len(entries)
        counts["entriesThatDiffer"] += len(extras.get("otherwise", {}))
        counts["entriesWithMoreSeasons"] += len(extras.get("seasons", {}))
        counts["names"] += sum(map(len, extras.get("names", {}).values()))
    try:
        counts["bytes"] = _write(app_dir, DIRECTORY, file_name, files, {
            "showCount": counts["shows"], "pictureCount": counts["pictures"], "nameCount": counts["names"]})
        if counts["stories"]:  # There are none before TMDB was asked for them.
            counts["storyBytes"] = _write(app_dir, STORY_DIRECTORY, story_file_name, stories, {
                "showCount": counts["showsWithStories"], "storyCount": counts["stories"]})
        validate(app_dir)
    except BaseException:
        _remove(app_dir)
        raise
    return counts


def _remove(app_dir: Path) -> None:
    for name in (DIRECTORY, STORY_DIRECTORY):
        shutil.rmtree(app_dir / name, ignore_errors=True)


def _write(app_dir: Path, directory: str, name_of: Callable[[int], str], files: Sequence[Mapping[str, dict]],
           totals: Mapping[str, int]) -> int:
    """Write the files of a feed with their index, and return their size."""
    (app_dir / directory).mkdir()
    references = []
    for number, shows in enumerate(files):
        # No time inside: a file changes only when a fact in it does.
        data = gzip.compress(catalog.json_bytes(
            {"schemaVersion": SCHEMA_VERSION, "file": number, "shows": shows}), mtime=0)
        (app_dir / directory / name_of(number)).write_bytes(data)
        references.append({"file": name_of(number), "sha256": hashlib.sha256(data).hexdigest(),
                           "compressedBytes": len(data), "recordCount": len(shows)})
    catalog.atomic_json(app_dir / directory / "index.json", {
        "schemaVersion": SCHEMA_VERSION, "generatedAt": _index(app_dir)["generatedAt"], "fileCount": len(files),
        **totals, "files": references})
    return sum(reference["compressedBytes"] for reference in references)


def _read(app_dir: Path, directory: str, name_of: Callable[[int], str], file_count: int,
          parts: Collection[str]) -> tuple[dict, list[dict]] | None:
    """The index of a feed and its shows, when they fit together. None without the feed: it is optional."""
    folder = app_dir / directory
    if not folder.exists():
        return None  # Snapshots made before it stay valid.
    index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    names = [name_of(number) for number in range(file_count)]
    if (index["schemaVersion"] != SCHEMA_VERSION or index["fileCount"] != file_count
            or [reference["file"] for reference in index["files"]] != names
            or {path.name for path in folder.iterdir()} != {"index.json", *names}):
        raise ExtrasError("The list of files is not complete.")
    shows = []
    for number, reference in enumerate(index["files"]):
        data = (folder / reference["file"]).read_bytes()
        if len(data) != reference["compressedBytes"] or hashlib.sha256(data).hexdigest() != reference["sha256"]:
            raise ExtrasError("A file does not match its index.")
        content = json.loads(gzip.decompress(data))
        if (content["schemaVersion"] != SCHEMA_VERSION or content["file"] != number
                or len(content["shows"]) != reference["recordCount"]
                or any(int(tmdb_id) % file_count != number for tmdb_id in content["shows"])):
            raise ExtrasError("A file holds other shows than its name says.")
        shows += content["shows"].values()
    if any(not show or not show.keys() <= set(parts) for show in shows):
        raise ExtrasError("A show holds something the format does not know.")
    return index, shows


def validate(app_dir: Path) -> None:
    feed = _read(app_dir, DIRECTORY, file_name, FILE_COUNT,
                 ("pictures", "otherwise", "seasons", "names", "last", "running", "numbered"))
    if feed:
        index, shows = feed
        pictures = names = 0
        for show in shows:
            found = [name for season in show.get("pictures", {}).values() for name in season.values()]
            replaced = [name for entry in show.get("otherwise", {}).values()
                        for season in entry.values() for name in season.values()]
            if not all(found) or any("/" in name or ":" in name for name in found + replaced):
                raise ExtrasError("A picture is not named by its file at TMDB.")
            if any(owner == content_id or owner.split(":")[:2] != content_id.split(":")[:2]
                   for content_id, seasons in show.get("seasons", {}).items() for owner in seasons.values()):
                raise ExtrasError("A season is named from another server, or from the entry itself.")
            pictures += len(found)
            names += episode_names.check_parts(show)
        # A list of files made before the names counts none.
        if (len(shows), pictures, names) != (index["showCount"], index["pictureCount"], index.get("nameCount", 0)):
            raise ExtrasError("The files hold other numbers than their index says.")
    feed = _read(app_dir, STORY_DIRECTORY, story_file_name, STORY_FILE_COUNT, ("stories", "last", "running", "numbered"))
    if feed:
        index, shows = feed
        if (len(shows), sum(episode_names.check_parts(show, "stories") for show in shows)) != (
                index["showCount"], index["storyCount"]):
            raise ExtrasError("The files hold other numbers than their index says.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("publish", "validate"))
    parser.add_argument("--app-dir", type=Path, default=Path("public/skytvplayer"))
    parser.add_argument("--episode-names", type=Path, default=episode_names.DEFAULT_CACHE)
    args = parser.parse_args(argv)
    try:
        if args.command == "publish":
            print("Show extras: " + json.dumps(publish(args.app_dir, episode_names.load(args.episode_names))))
        else:
            validate(args.app_dir)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, vod.CatalogBuildError) as error:
        print(f"The show extras are not valid: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
