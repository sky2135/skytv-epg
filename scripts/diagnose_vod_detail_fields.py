#!/usr/bin/env python3
"""Count which identity facts each provider's detail pages carry (read-only).

For every configured server this samples a fixed, hash-ordered set of movies
and series, fetches their provider detail pages once, and prints only counts:
how many carry an IMDb ID, a TMDB ID, a plot, a director, cast, a year and a
runtime. No title, ID, plot text, URL or credential is printed or stored, so
the output is safe for a public workflow log.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Mapping

import build_vod_catalogs as vod
from vod_provider_evidence import DeadlineSession, _error_category

SERVERS = ("server_1", "server_2", "server_3")
PER_SERVER_SECONDS = 240
IMDB_RE = re.compile(r"tt[0-9]{7,10}\Z")
YEAR_RE = re.compile(r"(?:19|20)[0-9]{2}")


def _present(value: Any, minimum: int = 1) -> bool:
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, (list, tuple, dict)):
        return len(value) > 0
    return len(str(value).strip()) >= minimum and str(value).strip() not in {"0", "N/A", "n/a", "null"}


def detail_fields(payload: Any) -> set[str]:
    """Field names (from a fixed set) that a detail payload fills."""
    if not isinstance(payload, Mapping):
        return set()
    sources = vod._nested_sources({}, payload)
    first = lambda *keys: vod._first_value(sources, keys)  # noqa: E731
    found = set()
    imdb = first("imdb_id", "imdbId", "imdb")
    if isinstance(imdb, str) and IMDB_RE.fullmatch(imdb.strip()):
        found.add("imdbId")
    tmdb = vod.normalize_tmdb_id(sources)
    if tmdb:
        found.add("tmdbId")
    for name, keys, minimum in (
        ("plot", ("plot", "description", "overview"), 40),
        ("director", ("director", "directors"), 2),
        ("cast", ("cast", "actors"), 2),
        ("genre", ("genre", "genres"), 2),
        ("country", ("country", "countries"), 2),
        ("originalName", ("o_name", "original_title", "originalTitle", "original_name"), 1),
        ("trailer", ("youtube_trailer", "trailer"), 5),
    ):
        if _present(first(*keys), minimum):
            found.add(name)
    if YEAR_RE.search(str(first("releasedate", "release_date", "releaseDate", "year", "releaseDate") or "")):
        found.add("year")
    if _present(first("duration_secs", "duration", "runtime", "episode_run_time")):
        found.add("runtime")
    return found


def _sample(rows: list[Mapping[str, Any]], id_keys: tuple[str, ...], count: int, salt: str):
    ids = []
    for row in rows:
        for key in id_keys:
            value = vod.normalize_item_id(row.get(key))
            if value:
                ids.append((value, bool(vod.normalize_tmdb_id([row]))))
                break
    ids.sort(key=lambda entry: hashlib.sha256(f"{salt}:{entry[0]}".encode()).hexdigest())
    without = [entry for entry in ids if not entry[1]][:count]
    rest = [entry for entry in ids if entry[1]][:count]
    return without, rest, Counter(has for _id, has in ids)


def survey(server_id: str, config, per_kind: int) -> dict[str, Any]:
    started = time.monotonic()
    deadline = started + PER_SERVER_SECONDS
    stats = {"requests": 0}
    session = DeadlineSession(deadline - 5, stats, 10 + 4 * per_kind)
    budget = vod.DownloadBudget(limit=200 * 1024 * 1024)
    report: dict[str, Any] = {"status": "available"}
    try:
        for kind, list_action, info_action, id_keys in (
            ("movie", "get_vod_streams", "get_vod_info", ("stream_id", "vod_id", "id")),
            ("series", "get_series", "get_series_info", ("series_id", "id")),
        ):
            rows = vod.normalize_rows(vod._request_panel_json_once(
                session, config, list_action, maximum_bytes=96 * 1024 * 1024, budget=budget), list_action)
            without, with_tmdb, listed = _sample(rows, id_keys, per_kind, f"{server_id}:{kind}")
            section = {"listTotal": len(rows), "listWithTmdbId": listed.get(True, 0)}
            for label, picked in (("withoutListTmdbId", without), ("withListTmdbId", with_tmdb)):
                counts: Counter[str] = Counter()
                errors: Counter[str] = Counter()
                fetched = 0
                for item_id, _has in picked:
                    if time.monotonic() >= deadline - 10:
                        errors["deadline"] += 1
                        continue
                    try:
                        payload = vod._request_panel_json_once(
                            session, config, info_action, item_id=item_id,
                            maximum_bytes=512 * 1024, budget=budget)
                    except Exception as error:  # Only fixed category codes are reported.
                        errors[_error_category(error, server_id)] += 1
                        continue
                    fetched += 1
                    counts.update(detail_fields(payload))
                section[label] = {"sampled": len(picked), "fetched": fetched,
                                  "fields": dict(sorted(counts.items())), "errors": dict(errors)}
            report[kind] = section
    except Exception as error:
        report["status"] = "deadline" if time.monotonic() >= deadline else _error_category(error, server_id)
    finally:
        report["requests"] = stats["requests"]
        session.close()
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-kind", type=int, default=40)
    parser.add_argument("--allow-insecure-http", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.per_kind <= 60:
        parser.error("--per-kind must be between 1 and 60")
    configs, output = {}, {}
    for server_id in SERVERS:
        try:
            configs[server_id] = vod.load_server_config(server_id, allow_insecure_http=args.allow_insecure_http)
        except Exception:
            output[server_id] = {"status": "configuration"}
    with ThreadPoolExecutor(max_workers=len(configs) or 1) as executor:
        futures = {server_id: executor.submit(survey, server_id, config, args.per_kind)
                   for server_id, config in configs.items()}
        for server_id, future in futures.items():
            output[server_id] = future.result()
    print(json.dumps({"schemaVersion": 1, "servers": dict(sorted(output.items()))}, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
