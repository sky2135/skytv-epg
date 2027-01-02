#!/usr/bin/env python3
"""Collects the movies and shows that people know, for the store that ``title_store.py`` makes.

    python3 scripts/known_works.py --out known.sqlite3 --tmdb-minutes 20
    python3 scripts/title_store.py --catalog public/skytvplayer --known known.sqlite3 --out titles.sqlite3

Our own lists have a part of all works, by the names that stand in them. Of the next list many works are missing there, and
"Der Pate" is missing if no German list was among ours. TMDB knows which works at least a few people voted for, and the own
page of each has all its names in all languages, its texts, its people, its length and the number of its episodes.

That is one question for each, so the best known come first, and the command goes on from there whenever it runs again. When
it has them all, it only renews them: TMDB wants nobody to keep its answers for more than half a year.
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
import contextlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from typing import Any
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))

import title_search
import vod_tmdb

VOTES = 5  # Works that fewer people voted for stand in few lists, and they are more than all others.
LISTED_FOR, FRESH_FOR = 30 * 86400, 120 * 86400  # so long a list of the works counts, and the page of one
AT_ONCE = 400  # pages between two times that they are saved
# TMDB tells no more than 500 pages of a list, 10,000 works. No year has as many, and the early ones have few.
PAGES = 500
_LONG_AGO = ((1870, 1939), (1940, 1949), (1950, 1959), *((year, year + 4) for year in range(1960, 1980, 5)),
             *((year, year + 1) for year in range(1980, 2000, 2)))
_API = {"movie": ("movie", "primary_release_date"), "series": ("tv", "first_air_date")}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS lists (kind TEXT, first INTEGER, last INTEGER, asked_at INTEGER, PRIMARY KEY (kind, first, last));
CREATE TABLE IF NOT EXISTS works (kind TEXT, tmdb_id TEXT, votes INTEGER, asked_at INTEGER DEFAULT 0, facts BLOB, names TEXT,
    PRIMARY KEY (kind, tmdb_id));
"""


def years(this_year: int) -> list[tuple[int, int]]:
    return [*_LONG_AGO, *((year, year) for year in range(2000, this_year + 2))]


def _list(client: Any, kind: str, first: int, last: int) -> list[tuple[str, str, int]] | None:
    """(kind, ID, votes) of the works of some years, or nothing if TMDB doesn't answer."""
    api, day = _API[kind]
    found, page, last_page = [], 0, 1
    while page < last_page:
        page += 1
        state, told = client._request(f"/discover/{api}", {
            f"{day}.gte": f"{first}-01-01", f"{day}.lte": f"{last}-12-31", "vote_count.gte": VOTES, "sort_by": "vote_count.desc",
            "include_adult": "false", "page": page})
        if state != "ok" or not isinstance(told.get("results"), list):
            return None
        found.extend((kind, number, vod_tmdb._integer(work.get("vote_count")) or 0) for work in told["results"]
                     if isinstance(work, dict) and (number := vod_tmdb._identifier(work.get("id"))))
        last_page = min(vod_tmdb._integer(told.get("total_pages")) or 0, PAGES)
    return found


def _page(client: Any, kind: str, number: str) -> tuple[bytes, str] | bool | None:
    """(facts, names) of a work. False if TMDB has it no more, and nothing if it doesn't answer."""
    state, told = client._request(f"/{_API[kind][0]}/{number}", {"append_to_response": "credits,videos,alternative_titles,translations"})
    if state == "not_found":
        return False
    if state != "ok" or vod_tmdb._identifier(told.get("id")) != number:
        return None
    facts = json.dumps(vod_tmdb._metadata(told, kind, "matched_search"), ensure_ascii=False, separators=(",", ":"))
    return zlib.compress(facts.encode(), 6), "\n".join(vod_tmdb._all_names(told, kind))


def collect(known: sqlite3.Connection, tmdb: title_search.Clients, now: int) -> Counter[str]:
    """Ask for what is missing or old, as long as the time of ``tmdb`` lasts."""
    told: Counter[str] = Counter()
    fresh = {tuple(row) for row in known.execute("SELECT kind, first, last FROM lists WHERE asked_at > ?", (now - LISTED_FOR,))}
    this_year = datetime.fromtimestamp(now, timezone.utc).year
    missing = [(kind, *span) for kind in _API for span in years(this_year) if (kind, *span) not in fresh]
    with ThreadPoolExecutor(title_search.TOGETHER) as pool:
        for about, works in zip(missing, pool.map(lambda about: _list(tmdb.mine(), *about), missing), strict=True):
            if works is None:
                continue
            with known:
                known.executemany("INSERT INTO works (kind, tmdb_id, votes) VALUES (?, ?, ?) "
                                  "ON CONFLICT (kind, tmdb_id) DO UPDATE SET votes = excluded.votes", works)
                known.execute("INSERT OR REPLACE INTO lists VALUES (?, ?, ?, ?)", (*about, now))
        wanted = known.execute("SELECT kind, tmdb_id FROM works WHERE asked_at < ? ORDER BY facts IS NOT NULL, asked_at / 86400, votes DESC",
                               (now - FRESH_FOR,)).fetchall()
        for start in range(0, len(wanted), AT_ONCE):
            part = wanted[start:start + AT_ONCE]
            pages = list(pool.map(lambda work: _page(tmdb.mine(), *work), part))
            with known:
                for work, page in zip(part, pages, strict=True):
                    if page is False:
                        known.execute("DELETE FROM works WHERE kind = ? AND tmdb_id = ?", work)
                    elif page:
                        known.execute("UPDATE works SET asked_at = ?, facts = ?, names = ? WHERE kind = ? AND tmdb_id = ?", (now, *page, *work))
                        told["read"] += 1
            if all(page is None for page in pages):
                break  # The time is over, or TMDB can't be reached.
    told["known"], told["waiting"] = known.execute(
        "SELECT count(facts), coalesce(sum(asked_at < ?), 0) FROM works", (now - FRESH_FOR,)).fetchone()
    return told


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True, help="the file of an earlier run, or a new one")
    parser.add_argument("--tmdb-rate", type=float, default=20, help="questions in a second; TMDB allows about 40 for one key")
    parser.add_argument("--tmdb-minutes", type=float, default=90, help="after this time the rest waits for the next run")
    args = parser.parse_args(argv)
    token, key = os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", "")
    if not (token or key):
        parser.error("The environment needs TMDB_READ_ACCESS_TOKEN or TMDB_API_KEY.")
    with tempfile.TemporaryDirectory() as unused, contextlib.closing(sqlite3.connect(args.out)) as known, contextlib.closing(
            title_search.Clients(Path(unused), token, key, per_second=args.tmdb_rate, minutes=args.tmdb_minutes)) as tmdb:
        known.executescript(_SCHEMA)
        told = collect(known, tmdb, int(time.time()))
        print(json.dumps({**told, "questions": tmdb.questions()}, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (sqlite3.DatabaseError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
