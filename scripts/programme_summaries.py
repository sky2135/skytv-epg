#!/usr/bin/env python3
"""Publish short programme summaries in small files the TV app can fetch one at a time.

The app guide (``EPG/server_N_epg.json.gz``) carries only times and titles, and the
rich guide with descriptions is far too large for a TV box. This cuts the rich
guide's descriptions into ``SHARD_COUNT`` files per server. The app works out which
file holds a channel from its schedule key and fetches it when a viewer stops on
that channel. No existing guide file is read by the app differently or changed.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import sys
import zlib
from functools import partial
from pathlib import Path

from side_by_side import side_by_side

SCHEMA_VERSION = 1
SHARD_COUNT = 64
WINDOW_SECONDS = 36 * 3600
MAX_CHARACTERS = 240
MIN_CHARACTERS = 12
MAX_SHARD_BYTES = 1024 * 1024
SERVER_FILE = re.compile(r"(server_[1-9][0-9]*)_epg_v2\.json\.gz\Z")
# Sources put an episode code or a stray full stop in front of the text, and some
# say in words that they have no text.
LEADING_NOISE = re.compile(r"^(?:'?S\d+\s*/?\s*E\d+'?|[.,;:\s-])+", re.I)
NO_TEXT = re.compile(r"^(?:no (?:des\w*|information|synopsis|details?)\b.{0,24}|n/?a|tba|to be announced)\W*$", re.I)


class SummaryError(ValueError):
    """The summaries are incomplete or do not match their manifest."""


def shard_of(schedule_key):
    """The app computes the same number, so this must never change on its own."""
    return zlib.crc32(schedule_key.encode("utf-8")) % SHARD_COUNT


def shard_name(shard):
    return f"{shard:02d}.json.gz"


def summary_text(programme):
    """One short paragraph, or None when the source says nothing useful."""
    if programme.get("sourceType") == "synthetic":
        return None
    description = programme.get("description")
    if not isinstance(description, str):
        return None
    text = LEADING_NOISE.sub("", " ".join(description.split()))
    title = str(programme.get("title") or "").strip()
    if len(text) < MIN_CHARACTERS or NO_TEXT.match(text) or text.rstrip(".").casefold() == title.casefold():
        return None
    if len(text) <= MAX_CHARACTERS:
        return text
    cut = text[:MAX_CHARACTERS]
    space = cut.rfind(" ")
    if space >= MAX_CHARACTERS // 2:
        cut = cut[:space]
    return cut.rstrip(" .,;:-") + "…"


def build_shards(guide):
    start = guide["generatedAt"]
    end = start + WINDOW_SECONDS
    shards = [{} for _ in range(SHARD_COUNT)]
    for key, programmes in guide["programmes"].items():
        rows = []
        for programme in programmes:
            if programme["stop"] <= start or programme["start"] >= end:
                continue
            text = summary_text(programme)
            if text:
                rows.append([programme["start"], text])
        if rows:
            shards[shard_of(key)][key] = rows
    return shards


def _gzip_json(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return gzip.compress(payload, compresslevel=9, mtime=0)


def write_server(epg_dir, server_id):
    with gzip.open(epg_dir / f"{server_id}_epg_v2.json.gz", "rt", encoding="utf-8") as stream:
        guide = json.load(stream)
    if guide.get("schemaVersion") != 2 or guide.get("serverId") != server_id:
        raise SummaryError("The rich guide does not have the expected identity.")
    common = {"schemaVersion": SCHEMA_VERSION, "serverId": server_id, "generatedAt": guide["generatedAt"]}
    directory = epg_dir / f"{server_id}_summaries"
    staging = epg_dir / f".{server_id}_summaries"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    files, count = [], 0
    try:
        for number, summaries in enumerate(build_shards(guide)):
            payload = _gzip_json({**common, "summaries": summaries})
            if len(payload) > MAX_SHARD_BYTES:
                raise SummaryError("A summary file is too large for the app.")
            (staging / shard_name(number)).write_bytes(payload)
            files.append({"file": f"{directory.name}/{shard_name(number)}", "bytes": len(payload),
                          "sha256": hashlib.sha256(payload).hexdigest()})
            count += sum(map(len, summaries.values()))
        shutil.rmtree(directory, ignore_errors=True)
        staging.rename(directory)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    manifest = {**common, "shardCount": SHARD_COUNT, "summaryCount": count, "files": files}
    (epg_dir / f"{server_id}_summaries_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def validate(epg_dir):
    """Check every published summary set; a site built before they existed has none."""
    checked = 0
    manifests = {path.name.removesuffix("_manifest.json"): path for path in epg_dir.glob("server_*_summaries_manifest.json")}
    directories = {path.name for path in epg_dir.glob("server_*_summaries") if path.is_dir()}
    if directories != set(manifests):
        raise SummaryError("A summary set and its manifest do not belong together.")
    for name, path in sorted(manifests.items()):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        server_id = name.removesuffix("_summaries")
        expected = [f"{name}/{shard_name(number)}" for number in range(SHARD_COUNT)]
        if (manifest.get("schemaVersion") != SCHEMA_VERSION or manifest.get("serverId") != server_id
                or manifest.get("shardCount") != SHARD_COUNT
                or [entry.get("file") for entry in manifest.get("files", [])] != expected
                or {f"{name}/{item.name}" for item in (epg_dir / name).iterdir()} != set(expected)):
            raise SummaryError("A summary manifest does not list its files.")
        count = 0
        for number, entry in enumerate(manifest["files"]):
            payload = (epg_dir / entry["file"]).read_bytes()
            if len(payload) != entry["bytes"] or hashlib.sha256(payload).hexdigest() != entry["sha256"]:
                raise SummaryError("A summary file does not match its manifest.")
            shard = json.loads(gzip.decompress(payload))
            if (shard.get("schemaVersion") != SCHEMA_VERSION or shard.get("serverId") != server_id
                    or shard.get("generatedAt") != manifest["generatedAt"]
                    or any(shard_of(key) != number for key in shard["summaries"])):
                raise SummaryError("A summary file has the wrong content.")
            count += sum(map(len, shard["summaries"].values()))
        if count != manifest["summaryCount"]:
            raise SummaryError("A summary manifest has the wrong count.")
        checked += 1
    return checked


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "validate"))
    parser.add_argument("--epg-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            servers = sorted(match[1] for path in args.epg_dir.iterdir() if (match := SERVER_FILE.fullmatch(path.name)))
            if not servers:
                raise SummaryError("There is no rich guide to read.")
            for server_id, manifest in zip(servers, side_by_side(partial(write_server, args.epg_dir), servers)):
                sizes = [entry["bytes"] for entry in manifest["files"]]
                print(f"{server_id}: {manifest['summaryCount']} summaries, {sum(sizes)} bytes, largest file {max(sizes)}")
        print(f"Summary sets checked: {validate(args.epg_dir)}")
    except (OSError, EOFError, KeyError, TypeError, ValueError, zlib.error) as error:
        # Guide text is public, but keep logs to the kind of problem.
        print(f"::error::Programme summaries failed: {error if isinstance(error, SummaryError) else type(error).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
