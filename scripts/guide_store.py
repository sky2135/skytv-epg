#!/usr/bin/env python3
"""Every guide that can be had today in one file, ready for any channel list.

    python3 scripts/guide_store.py --source epg_ripper_ALL_SOURCES1.xml.gz \\
        --catalog epg_ripper_ALL_SOURCES1.txt --out guides.sqlite3

A list that nobody has seen before may need any of EPGShare's 28,000 listings.
This reads all of them once, and does once what does not depend on a list:
listings at a wrong hour are moved, evenings that are printed twice are taken
out, and listings that show another channel's programmes are emptied. After that
``playlist_guide.py`` makes the guide of one list after the other from it.

The file has the layout of the build's own database, and one table more:
``guide_store`` says what it was made from, and when.
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping, Sequence
import contextlib
from dataclasses import dataclass, field
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import time
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import borrowed_listings
import build_epg_streaming as streaming
import provider_list_profile
import second_guide_source
import xmltv_programmes

SOURCE = "epgshare01"
SOURCE_BASE_URL = "https://epgshare01.online/epgshare01/"
SCHEMA_VERSION = 1
# A guide shows what was on in the last three days, for channels that one can rewind.
PAST_SECONDS = 3 * 86400
# The source has a few times as many channels in its better days. Less than this is a broken file.
LEAST_CHANNELS = 10_000
CACHE_KILOBYTES = 400_000


@dataclass
class Read:
    """What a file held, next to the programmes that went into the database."""

    counts: Counter[str] = field(default_factory=Counter)
    marks: dict[str, tuple[int, int]] = field(default_factory=dict)  # see ``xmltv_programmes.Piece``
    repeated: list[str] = field(default_factory=list)  # IDs whose programmes stand in two places: two websites use them


def read_file(
    connection: sqlite3.Connection, path: Path, source: str, *, window_start: int, base_url: str = "",
    processes: int | None = None, least_channels: int = 0,
) -> Read:
    """Put a whole XMLTV file into the database, as one of its sources."""
    streaming.reject_unsafe_xml_prefix(path, source_label=source)
    read, begun, last = Read(), Counter(), ""
    with streaming.open_limited_xml(path, streaming.MAX_SOURCE_EXPANDED_BYTES) as stream:
        file = xmltv_programmes.BigFile(stream)
        streaming.reject_parsed_doctype(file.root, source_label=source)
        channels: dict[str, tuple[str, str]] = {}
        for element in file.root:
            read.counts["channel_elements"] += 1
            if epg_id := xmltv_programmes.clean_identifier(element.get("id")):
                name, icon = channels.get(epg_id, ("", ""))
                channels[epg_id] = (
                    name or xmltv_programmes.preferred_child_text(element, "display-name"),
                    icon or streaming.first_channel_icon(element, base_url))
        if len(channels) < least_channels:
            raise streaming.BuildError(f"The guide source lists only {len(channels):,} channels.")
        connection.executemany("INSERT INTO source_channel_ids VALUES (?, ?)", ((source, epg_id) for epg_id in channels))
        connection.executemany("INSERT INTO channels VALUES (?, ?, ?, ?, ?)", (
            (source, epg_id, epg_id, *shown) for epg_id, shown in channels.items()))
        read.marks = dict.fromkeys(channels, (0, 0))  # in the source's order
        reading = xmltv_programmes.Reading(
            window_start, {epg_id: epg_id for epg_id in channels}, source_base_url=base_url, marks=True)
        for piece in file.read(reading, processes=processes):
            read.counts.update(piece.counts)
            connection.executemany(streaming.ADD_PROGRAMME, (
                (source, channel, *programme) for channel, programme in piece.programmes))
            for channel, (programmes, mark) in piece.marks.items():
                if channel in read.marks:
                    read.marks[channel] = read.marks[channel][0] + programmes, read.marks[channel][1] + mark
            begun.update(piece.runs[piece.runs[:1] == [last]:])  # a listing can go on in the next piece
            last = piece.runs[-1] if piece.runs else last
        read.counts["expanded_bytes"] = stream.count
    connection.commit()
    read.counts["unique_channel_ids"] = len(channels)
    read.repeated = sorted(channel for channel, times in begun.items() if times > 1)
    return read


def find_wrong_hours(connection: sqlite3.Connection, catalog_ids: Sequence[str], now: int) -> dict[str, dict[str, Any]]:
    """The listings that stand at a wrong hour, for ``correct_listing_clocks``."""
    catalog = provider_list_profile.GuideCatalog.from_ids(catalog_ids)
    programmes: dict[str, list[tuple[int, int, str]]] = {}
    for channel in sorted(second_guide_source.telling_ids(catalog_ids, catalog)):
        if rows := connection.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes WHERE source_key=? AND channel_key=? "
            "AND start_epoch BETWEEN ? AND ? ORDER BY start_epoch, stop_epoch, title",
            (SOURCE, channel, *second_guide_source.telling_days(now)),
        ).fetchall():
            programmes[channel] = rows
    pictures = dict(connection.execute("SELECT channel_key, icon_url FROM channels WHERE source_key=?", (SOURCE,)))
    return second_guide_source.at_right_hours(programmes, pictures, catalog_ids, catalog).errors


def build(
    source: Path, catalog: Path, out: Path, *, now: int, second_guide: Path | None = None, processes: int | None = None,
    least_channels: int = LEAST_CHANNELS,
) -> dict[str, Any]:
    """Write the store to ``out`` and return what it says about itself."""
    started = time.monotonic()
    partial = out.with_name(out.name + ".partial")
    connection = streaming.create_database(partial)
    about: dict[str, Any] = {"schemaVersion": SCHEMA_VERSION, "createdAt": now, "sourceSha256": streaming.sha256_file(source),
                             "sourceBytes": source.stat().st_size, "sourceModifiedAt": int(source.stat().st_mtime),
                             "windowStart": now - PAST_SECONDS}

    def told(what: str, result: Any) -> None:
        about[what] = result
        print(f"{time.monotonic() - started:6.1f} s  {what}: {streaming.json_compact(result)[:400]}", flush=True)
    try:
        connection.execute(f"PRAGMA cache_size=-{CACHE_KILOBYTES}")
        read = read_file(connection, source, SOURCE, window_start=about["windowStart"], base_url=SOURCE_BASE_URL,
                         processes=processes, least_channels=least_channels)
        told("read", dict(read.counts))
        catalog_ids = about["catalogIds"] = streaming.read_guide_catalog_ids(catalog)
        as_sent = streaming.listing_marks(connection)
        # The corrections of every build that hold for every list.
        wrong_hours = find_wrong_hours(connection, catalog_ids, now)
        told("listingClocks", streaming.correct_listing_clocks(connection, catalog_ids, wrong_hours))
        told("repeatedDays", streaming.close_repeated_days(connection, catalog_ids))
        told("lateListings", streaming.correct_late_parts(connection))
        told("sourceClocks", streaming.apply_source_clock_corrections((), connection, now_epoch=now))
        told("borrowedListings", streaming.drop_borrowed_listings(
            (), connection, repeated=borrowed_listings.repeating_feeds(read.marks), now_epoch=now))
        corrected = streaming.listing_marks(connection)
        about["repeatedIds"] = read.repeated
        about["changedListings"] = sorted(dict(as_sent.items() - corrected.items()))
        about["emptiedListings"] = sorted(as_sent.keys() - corrected.keys())
        second = second_guide_source.read_kept(second_guide) if second_guide else second_guide_source.Kept({})
        about["secondListings"] = second.listings
        if any(second.listings.values()):
            told("secondRead", dict(read_file(
                connection, second.programmes, second_guide_source.SOURCE, window_start=about["windowStart"],
                processes=processes).counts))
        connection.execute("CREATE TABLE guide_store (key TEXT NOT NULL PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID")
        connection.executemany("INSERT INTO guide_store VALUES (?, ?)", (
            (key, streaming.json_compact(value)) for key, value in about.items()))
        connection.commit()
    except BaseException:
        connection.close()
        partial.unlink(missing_ok=True)
        raise
    connection.close()
    partial.replace(out)
    print(f"{time.monotonic() - started:6.1f} s  {out.stat().st_size >> 20:,} MB", flush=True)
    return about


@dataclass(frozen=True)
class Store:
    """A store's copy that a build may change, and what the store says about itself."""

    connection: sqlite3.Connection
    about: Mapping[str, Any]


def catalogs(path: Path) -> tuple[provider_list_profile.GuideCatalog, provider_list_profile.GuideCatalog]:
    """The names of both sources' channels with their countries, and those of EPGShare's alone."""
    try:
        with contextlib.closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)) as connection:
            shared, second = (json.loads(connection.execute(
                "SELECT value FROM guide_store WHERE key=?", (key,)).fetchone()[0]) for key in ("catalogIds", "secondListings"))
    except (sqlite3.DatabaseError, TypeError) as exc:
        raise ValueError("This is no guide store.") from exc
    return second_guide_source.read_catalog(second, shared), provider_list_profile.GuideCatalog.from_ids(shared)


def open_copy(path: Path, copy: Path) -> Store:
    """Open a copy, because a build adds to the listings that it uses, and moves some of them."""
    copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, copy)
    connection = sqlite3.connect(copy)
    try:
        connection.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=FILE;")
        connection.execute(f"PRAGMA cache_size=-{CACHE_KILOBYTES}")
        about = {key: json.loads(value) for key, value in connection.execute("SELECT key, value FROM guide_store")}
    except sqlite3.DatabaseError as exc:
        connection.close()
        raise ValueError("This is no guide store.") from exc
    if about.get("schemaVersion") != SCHEMA_VERSION:
        connection.close()
        raise ValueError("The guide store was written by another version.")
    return Store(connection, about)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, required=True, help="EPGShare's listings")
    parser.add_argument("--catalog", type=Path, required=True, help="EPGShare's list of channels")
    parser.add_argument("--second-guide-dir", type=Path, help="what the daily job of the second guide source saved")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--processes", type=int)
    parser.add_argument("--now-epoch", type=int)
    args = parser.parse_args(argv)
    build(args.source, args.catalog, args.out, now=args.now_epoch or int(time.time()),
          second_guide=args.second_guide_dir, processes=args.processes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
