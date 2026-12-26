"""How popular each film and show is today.

The details of a title are asked for every few weeks only, so its ``popularity`` is that old, and two languages of one film
can have it from different days. On 26 December 2026 the new "Harry Potter" show stood at 72 in English and at 519, the
first place of all shows, in Hindi. TMDB writes the numbers of all films and of all shows into two files every day, at about
8 AM UTC (https://developer.themoviedb.org/docs/daily-id-exports). They need no key, and none is sent.

A title keeps its old number too. The app's small title files hold that one: they are fetched again when they change, and
today's numbers change every day (see library_files).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from datetime import date, timedelta
import gzip
import io
import json
import re
import time
from typing import Any

import requests

EXPORTS = "https://files.tmdb.org/p/exports/"
FILES = {"movie": "movie_ids", "series": "tv_series_ids"}
DAYS_BACK = 3  # The file of today comes in the morning, and one can be missing.
SECONDS = 90   # for one file; it takes two
MAX_PACKED_BYTES, MAX_BYTES = 128 * 1024 * 1024, 1024 * 1024 * 1024
# TMDB's file knows 99.9 in 100 of our titles. One that knows fewer is not what it should be.
LEAST_SHARE = 0.9

_ID = re.compile(rb'"id":(\d+)[,}]')


def of(item: Mapping[str, Any]) -> float:
    """The newest popularity that is known of a title."""
    number = item.get("popularNow")
    return (item.get("popularity") if number is None else number) or 0


class Today:
    """TMDB's two files, each fetched once and then kept for the other servers."""

    def __init__(self, day: str, session: Any = requests):
        self.day, self.session = date.fromisoformat(day), session
        self._files: dict[str, bytes | None] = {}

    def mark(self, kind: str, items: Sequence[dict[str, Any]]) -> int:
        """Write today's number of each title beside its old one, as ``popularNow``. Returns how many got one.

        A title without a popularity has none on purpose: a list would begin with a card that has no picture.
        """
        known = [item for item in items if item["tmdbId"] and item["popularity"] is not None]
        wanted = {item["tmdbId"] for item in known}
        if not wanted:
            return 0
        if kind not in self._files:
            self._files[kind] = self._newest(kind)
        try:
            numbers = _numbers(self._files[kind], wanted) if self._files[kind] else {}
        except (OSError, EOFError, ValueError) as error:  # damaged, or written in another way
            print(f"{kind}: TMDB's daily file of popularity could not be read ({type(error).__name__}).")
            numbers = {}
        if len(numbers) < LEAST_SHARE * len(wanted):
            print(f"{kind}: the lists go by the old popularity; TMDB's file knows {len(numbers):,} of {len(wanted):,} titles.")
            return 0
        marked = 0
        for item in known:
            if item["tmdbId"] in numbers:
                item["popularNow"] = round(numbers[item["tmdbId"]], 1)
                marked += 1
        return marked

    def _newest(self, kind: str) -> bytes | None:
        for back in range(DAYS_BACK + 1):
            name = f"{FILES[kind]}_{self.day - timedelta(back):%m_%d_%Y}.json.gz"
            try:
                packed = self._fetch(name)
            except (requests.RequestException, OSError, ValueError) as error:
                print(f"{name} could not be fetched ({type(error).__name__}).")
                continue
            if packed:
                print(f"{name}: {len(packed):,} bytes.")
                return packed
        return None

    def _fetch(self, name: str) -> bytes | None:
        """The packed file, or None when TMDB has none. Never follows a redirect."""
        deadline = time.monotonic() + SECONDS
        with self.session.get(EXPORTS + name, headers={"User-Agent": "guide-builder/1.0"}, timeout=(10, 30), stream=True,
                              allow_redirects=False) as answer:
            if answer.status_code != 200:
                return None
            content = bytearray()
            for part in answer.iter_content(1 << 20):
                content += part
                if len(content) > MAX_PACKED_BYTES or time.monotonic() > deadline:
                    raise ValueError("The file is too long.")
            return bytes(content)


def _numbers(packed: bytes, wanted: Set[str]) -> dict[str, float]:
    ids, found, size = {tmdb_id.encode() for tmdb_id in wanted}, {}, 0
    with gzip.open(io.BytesIO(packed)) as lines:
        for line in lines:
            size += len(line)
            if size > MAX_BYTES:
                raise ValueError("The file is too long.")
            name = _ID.search(line)
            if name and name[1] in ids:
                value = json.loads(line).get("popularity")
                if type(value) in (int, float) and 0 <= value < 1_000_000:
                    found[name[1].decode()] = float(value)
    return found
