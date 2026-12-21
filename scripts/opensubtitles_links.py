#!/usr/bin/env python3
"""Pre-link the best English OpenSubtitles file for each published movie and episode.

Two commands:

``collect`` reads the public SKYTVPlayer catalogue, searches OpenSubtitles by TMDB id
(movies) or by series TMDB id and season (episodes), and keeps the best English
file id per title in a small JSON cache. It never downloads a subtitle file: the
OpenSubtitles terms for integrators allow unlimited searching and forbid filling
a cache with downloaded subtitles. One API key is used, as those terms require.

``publish`` turns the cache into sharded files under ``skytvplayer/subtitles/en``
so the app can offer English captions without searching. It needs no secret.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urlencode

import requests

API = "https://api.opensubtitles.com/api/v1/subtitles"
USER_AGENT = "SKYtvGuide v1.0"
LANGUAGE = "en"
CACHE_VERSION = 1
SHARD_COUNT = 32
SCHEMA_VERSION = 1
MAX_SEASON_PAGES = 8
FOUND_RECHECK_DAYS = 60
MISSING_RECHECK_DAYS = 14
# The free plan allows 5 requests per second per IP; stay below it.
REQUESTS_PER_SECOND = 4.0
FLAG_HEARING_IMPAIRED = 1
FLAG_AI_TRANSLATED = 2
ATTRIBUTION = "Subtitles provided by OpenSubtitles.com"
ATTRIBUTION_URL = "https://www.opensubtitles.com"
MAX_JSON_BYTES = 64 * 1024 * 1024


class RateLimited(Exception):
    """The service asked us to slow down."""


class AuthenticationFailed(Exception):
    """The API key was refused; stop the run."""


def today() -> int:
    return int(time.time() // 86400)


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def load_cache(path: Path) -> dict[str, Any]:
    try:
        if path.is_file() and 0 < path.stat().st_size <= MAX_JSON_BYTES:
            value = json.loads(path.read_text(encoding="utf-8"))
            if (isinstance(value, dict) and value.get("version") == CACHE_VERSION
                    and isinstance(value.get("movies"), dict) and isinstance(value.get("seasons"), dict)):
                value.setdefault("targets", {"movies": [], "seasons": []})
                return value
    except (OSError, ValueError):
        pass
    return {"version": CACHE_VERSION, "movies": {}, "seasons": {}, "targets": {"movies": [], "seasons": []}}


def save_cache(path: Path, cache: Mapping[str, Any]) -> None:
    atomic_write(path, json_bytes(cache))


# ---------------------------------------------------------------- choosing a file

def subtitle_candidates(payload: Mapping[str, Any]) -> Iterable[dict[str, Any]]:
    """Yield single-file English rows with their identity, ready for ranking."""
    rows = payload.get("data") if isinstance(payload, Mapping) else None
    for row in rows if isinstance(rows, list) else []:
        attributes = row.get("attributes") if isinstance(row, Mapping) else None
        if not isinstance(attributes, Mapping):
            continue
        if str(attributes.get("language") or "").lower() != LANGUAGE:
            continue
        if attributes.get("machine_translated") is True or attributes.get("foreign_parts_only") is True:
            continue
        files = attributes.get("files")
        # Multi-part (CD1/CD2) releases cannot play as one caption track.
        if not isinstance(files, list) or len(files) != 1 or not isinstance(files[0], Mapping):
            continue
        file_id = files[0].get("file_id")
        if type(file_id) is not int or not 0 < file_id < 2**31:
            continue
        feature = attributes.get("feature_details")
        if not isinstance(feature, Mapping):
            continue
        downloads = attributes.get("download_count")
        yield {
            "fileId": file_id,
            "feature": feature,
            "hearingImpaired": attributes.get("hearing_impaired") is True,
            "aiTranslated": attributes.get("ai_translated") is True,
            "trusted": attributes.get("from_trusted") is True,
            "downloads": downloads if type(downloads) is int and downloads >= 0 else 0,
        }


def rank(candidate: Mapping[str, Any]) -> tuple:
    """Higher is better: human-made, not hearing-impaired, most downloaded, trusted."""
    return (not candidate["aiTranslated"], not candidate["hearingImpaired"],
            candidate["downloads"], candidate["trusted"], -candidate["fileId"])


def best(candidates: Iterable[Mapping[str, Any]]) -> list[int] | None:
    chosen = max(candidates, key=rank, default=None)
    if chosen is None:
        return None
    flags = (FLAG_HEARING_IMPAIRED if chosen["hearingImpaired"] else 0) | \
            (FLAG_AI_TRANSLATED if chosen["aiTranslated"] else 0)
    return [chosen["fileId"], flags]


def _int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if not isinstance(value, bool) else None


def best_movie(payload: Mapping[str, Any], tmdb_id: int) -> list[int] | None:
    return best(c for c in subtitle_candidates(payload)
                if str(c["feature"].get("feature_type") or "").lower() == "movie"
                and _int(c["feature"].get("tmdb_id")) == tmdb_id)


def season_candidates(payload: Mapping[str, Any], series_id: int, season: int) -> dict[int, list[dict]]:
    by_episode: dict[int, list[dict]] = {}
    for candidate in subtitle_candidates(payload):
        feature = candidate["feature"]
        if (str(feature.get("feature_type") or "").lower() != "episode"
                or _int(feature.get("parent_tmdb_id")) != series_id
                or _int(feature.get("season_number")) != season):
            continue
        episode = _int(feature.get("episode_number"))
        if episode is not None and 0 < episode < 10_000:
            by_episode.setdefault(episode, []).append(candidate)
    return by_episode


# ---------------------------------------------------------------- API client

class Client:
    def __init__(self, api_key: str, session: requests.Session | None = None,
                 requests_per_second: float = REQUESTS_PER_SECOND,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self.session = session or requests.Session()
        self.session.headers.update({"Api-Key": api_key, "User-Agent": USER_AGENT, "Accept": "application/json"})
        self.interval = 1.0 / requests_per_second
        self.sleep, self.clock = sleep, clock
        self.next_at = 0.0
        self.requests = 0

    def get(self, params: Mapping[str, Any]) -> dict[str, Any]:
        # Sorted, lowercase parameters avoid the service's redirects.
        url = API + "?" + urlencode(sorted((key, str(value).lower()) for key, value in params.items()))
        for attempt in range(4):
            wait = self.next_at - self.clock()
            if wait > 0:
                self.sleep(wait)
            self.next_at = self.clock() + self.interval
            self.requests += 1
            try:
                response = self.session.get(url, timeout=30)
            except requests.RequestException:
                self.sleep(2 * (attempt + 1))
                continue
            if response.status_code in (401, 403):
                raise AuthenticationFailed()
            if response.status_code == 429:
                retry = _int(response.headers.get("Retry-After")) or _int(response.headers.get("ratelimit-reset")) or 1
                self.sleep(min(max(retry, 1), 30))
                continue
            if response.status_code >= 500:
                self.sleep(2 * (attempt + 1))
                continue
            if response.status_code != 200:
                return {}
            try:
                value = response.json()
            except ValueError:
                return {}
            return value if isinstance(value, dict) else {}
        raise RateLimited()

    def movie(self, tmdb_id: int) -> list[int] | None:
        payload = self.get({"foreign_parts_only": "exclude", "languages": LANGUAGE,
                            "tmdb_id": tmdb_id, "type": "movie"})
        return best_movie(payload, tmdb_id)

    def season(self, series_id: int, season: int) -> dict[str, list[int]]:
        collected: dict[int, list[dict]] = {}
        page, pages = 1, 1
        while page <= min(pages, MAX_SEASON_PAGES):
            params = {"foreign_parts_only": "exclude", "languages": LANGUAGE,
                      "parent_tmdb_id": series_id, "season_number": season, "type": "episode"}
            if page > 1:
                params["page"] = page
            payload = self.get(params)
            for episode, rows in season_candidates(payload, series_id, season).items():
                collected.setdefault(episode, []).extend(rows)
            pages = _int(payload.get("total_pages")) or 1
            page += 1
        return {str(episode): best(rows) for episode, rows in sorted(collected.items())}


# ---------------------------------------------------------------- catalogue targets

class Catalogue:
    """Read the published app catalogue over HTTP (or from a local directory)."""

    def __init__(self, base: str, session: requests.Session | None = None, sleep=time.sleep):
        self.base = base if base.endswith("/") else base + "/"
        self.session = session or requests.Session()
        self.sleep = sleep

    def read(self, name: str) -> Any:
        if "/" in name or "\\" in name or name.startswith("."):
            raise ValueError("Unsafe catalogue file name")
        if not self.base.startswith(("http://", "https://")):
            raw = Path(self.base, name).read_bytes()
        else:
            for attempt in range(6):
                try:
                    response = self.session.get(self.base + name, timeout=60)
                    if response.status_code == 200:
                        raw = response.content
                        break
                except requests.RequestException:
                    pass
                self.sleep(3 * (attempt + 1))
            else:
                raise OSError(f"Could not read {name}")
        if name.endswith(".gz"):
            raw = gzip.decompress(raw)
        return json.loads(raw)


def collect_targets(catalogue: Catalogue) -> dict[str, list]:
    """Unique movie TMDB ids and (series TMDB id, season) pairs, most important first."""
    index = catalogue.read("index.json")
    movie_score: dict[int, float] = {}
    season_score: dict[tuple[int, int], float] = {}
    for server in index.get("servers", []):
        home = catalogue.read(server["home"]["file"]).get("items", {})
        home_ids = set(home) if isinstance(home, dict) else set()
        for plural in ("movies", "series"):
            manifest = catalogue.read(server[plural]["file"])
            for reference in manifest.get("shards", []):
                for item in catalogue.read(reference["file"]).get("items", []):
                    tmdb_id = _int(item.get("tmdbId"))
                    if not tmdb_id or tmdb_id <= 0 or item.get("adult") is True:
                        continue
                    score = float(item.get("popularity") or 0) + (1e6 if item.get("contentId") in home_ids else 0)
                    if plural == "movies":
                        movie_score[tmdb_id] = max(movie_score.get(tmdb_id, 0.0), score)
                        continue
                    episodes = list(item.get("episodes") or [])
                    for episode_file in item.get("episodeFiles") or []:
                        episodes.extend(catalogue.read(episode_file["file"]).get("items", []))
                    for episode in episodes:
                        season = _int(episode.get("seasonNumber"))
                        if season is not None and 0 <= season < 1000:
                            key = (tmdb_id, season)
                            season_score[key] = max(season_score.get(key, 0.0), score)
    movies = sorted(movie_score, key=lambda key: (-movie_score[key], key))
    seasons = sorted(season_score, key=lambda key: (-season_score[key], key))
    return {"movies": movies, "seasons": [list(key) for key in seasons]}


def due(entry: Mapping[str, Any] | None, day: int) -> bool:
    if not isinstance(entry, Mapping) or type(entry.get("c")) is not int:
        return True
    found = bool(entry.get("f") or entry.get("e"))
    return day - entry["c"] >= (FOUND_RECHECK_DAYS if found else MISSING_RECHECK_DAYS)


def work_queue(cache: Mapping[str, Any], day: int) -> list[tuple[str, Any]]:
    """Never-checked titles first (in catalogue priority order), then the oldest stale ones."""
    fresh, stale = [], []
    targets = cache.get("targets", {})
    for tmdb_id in targets.get("movies", []):
        entry = cache["movies"].get(str(tmdb_id))
        if due(entry, day):
            (stale if entry else fresh).append(("movie", tmdb_id, entry))
    for series_id, season in targets.get("seasons", []):
        entry = cache["seasons"].get(f"{series_id}:{season}")
        if due(entry, day):
            (stale if entry else fresh).append(("season", (series_id, season), entry))
    # Interleave movies and seasons so both make progress every run.
    def interleave(rows):
        movies = [row for row in rows if row[0] == "movie"]
        seasons = [row for row in rows if row[0] == "season"]
        merged = []
        for position in range(max(len(movies), len(seasons))):
            merged.extend(group[position] for group in (movies, seasons) if position < len(group))
        return merged
    stale.sort(key=lambda row: row[2].get("c", 0))
    return [(kind, key) for kind, key, _entry in interleave(fresh) + interleave(stale)]


def run_collect(cache: dict[str, Any], client: Client, seconds: float,
                clock: Callable[[], float] = time.monotonic, day: int | None = None,
                checkpoint: Callable[[], None] = lambda: None) -> dict[str, int]:
    day = today() if day is None else day
    deadline = clock() + seconds
    stats = {"movies": 0, "moviesFound": 0, "seasons": 0, "episodesFound": 0, "stoppedBy": 0}
    for position, (kind, key) in enumerate(work_queue(cache, day)):
        if clock() >= deadline:
            break
        try:
            if kind == "movie":
                found = client.movie(key)
                cache["movies"][str(key)] = {"c": day, **({"f": found} if found else {})}
                stats["movies"] += 1
                stats["moviesFound"] += bool(found)
            else:
                episodes = client.season(*key)
                cache["seasons"][f"{key[0]}:{key[1]}"] = {"c": day, **({"e": episodes} if episodes else {})}
                stats["seasons"] += 1
                stats["episodesFound"] += len(episodes)
        except RateLimited:
            stats["stoppedBy"] = 1
            break
        if position % 500 == 499:
            checkpoint()
    return stats


# ---------------------------------------------------------------- publishing

def shard_of(tmdb_id: int) -> int:
    return tmdb_id % SHARD_COUNT


def publish(cache: Mapping[str, Any], output: Path, now: str) -> dict[str, Any]:
    """Write subtitles/en/index.json plus movies_NN / episodes_NN shards (NN = tmdbId % 32)."""
    directory = output / "subtitles" / LANGUAGE
    movies = [dict() for _ in range(SHARD_COUNT)]
    episodes = [dict() for _ in range(SHARD_COUNT)]
    movie_count = episode_count = 0
    for key, entry in cache.get("movies", {}).items():
        tmdb_id = _int(key)
        if tmdb_id and isinstance(entry, Mapping) and entry.get("f"):
            movies[shard_of(tmdb_id)][str(tmdb_id)] = entry["f"]
            movie_count += 1
    for key, entry in cache.get("seasons", {}).items():
        series_id, _, season = str(key).partition(":")
        series = _int(series_id)
        if series and isinstance(entry, Mapping) and entry.get("e"):
            episodes[shard_of(series)].setdefault(str(series), {})[season] = entry["e"]
            episode_count += len(entry["e"])
    files = {}
    for kind, shards in (("movies", movies), ("episodes", episodes)):
        files[kind] = []
        for number, items in enumerate(shards):
            name = f"{kind}_{number:02d}.json.gz"
            raw = json_bytes({"schemaVersion": SCHEMA_VERSION, "language": LANGUAGE, "kind": kind,
                              "shard": number, "items": items})
            data = gzip.compress(raw, mtime=0)
            atomic_write(directory / name, data)
            files[kind].append({"file": name, "sha256": hashlib.sha256(data).hexdigest(),
                                "compressedBytes": len(data), "recordCount": len(items)})
    index = {
        "schemaVersion": SCHEMA_VERSION, "language": LANGUAGE, "generatedAt": now,
        "provider": "OpenSubtitles.com", "attribution": ATTRIBUTION, "attributionUrl": ATTRIBUTION_URL,
        "shardCount": SHARD_COUNT, "shardKey": "tmdbId % shardCount",
        "flags": {"hearingImpaired": FLAG_HEARING_IMPAIRED, "aiTranslated": FLAG_AI_TRANSLATED},
        "movieCount": movie_count, "episodeCount": episode_count, "files": files,
    }
    atomic_write(directory / "index.json", json_bytes(index))
    return index


def validate(output: Path) -> None:
    directory = output / "subtitles" / LANGUAGE
    if not (directory / "index.json").exists():
        return  # Optional feed.
    index = json.loads((directory / "index.json").read_text(encoding="utf-8"))
    if index.get("schemaVersion") != SCHEMA_VERSION or index.get("shardCount") != SHARD_COUNT:
        raise SystemExit("Subtitle index schema is invalid.")
    for kind in ("movies", "episodes"):
        references = index["files"][kind]
        if len(references) != SHARD_COUNT:
            raise SystemExit("Subtitle shard list is incomplete.")
        for number, reference in enumerate(references):
            data = (directory / reference["file"]).read_bytes()
            if reference["file"] != f"{kind}_{number:02d}.json.gz" or hashlib.sha256(data).hexdigest() != reference["sha256"]:
                raise SystemExit("Subtitle shard does not match its index.")
            shard = json.loads(gzip.decompress(data))
            if shard.get("kind") != kind or shard.get("shard") != number or len(shard["items"]) != reference["recordCount"]:
                raise SystemExit("Subtitle shard identity is invalid.")
            for key in shard["items"]:
                if shard_of(int(key)) != number:
                    raise SystemExit("Subtitle title is in the wrong shard.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect")
    collect.add_argument("--catalog", default="https://sky2135.github.io/skytv-epg/skytvplayer/")
    collect.add_argument("--cache", type=Path, required=True)
    collect.add_argument("--seconds", type=float, default=1200)
    publish_parser = commands.add_parser("publish")
    publish_parser.add_argument("--cache", type=Path, required=True)
    publish_parser.add_argument("--output-dir", type=Path, default=Path("public/skytvplayer"))
    check = commands.add_parser("validate")
    check.add_argument("--output-dir", type=Path, default=Path("public/skytvplayer"))
    args = parser.parse_args(argv)

    if args.command == "validate":
        validate(args.output_dir)
        return 0
    cache = load_cache(args.cache)
    if args.command == "publish":
        if not cache["movies"] and not cache["seasons"]:
            print("No subtitle links cached yet; the optional subtitle feed is not published.")
            return 0
        now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        index = publish(cache, args.output_dir, now)
        validate(args.output_dir)
        print(f"Published English subtitle links: {index['movieCount']} movies, {index['episodeCount']} episodes.")
        return 0

    key = os.environ.get("OPENSUBTITLES_API_KEY", "").strip()
    if not key:
        print("::notice::OPENSUBTITLES_API_KEY is not set; skipping subtitle linking.")
        return 0
    try:
        cache["targets"] = collect_targets(Catalogue(args.catalog))
    except (OSError, ValueError, KeyError) as error:
        print(f"::warning::Could not read the published catalogue ({type(error).__name__}); using the last target list.")
    client = Client(key)
    try:
        stats = run_collect(cache, client, args.seconds, checkpoint=lambda: save_cache(args.cache, cache))
    except AuthenticationFailed:
        print("::error::OpenSubtitles refused the API key.")
        save_cache(args.cache, cache)
        return 1
    save_cache(args.cache, cache)
    day = today()
    pending = len(work_queue(cache, day))
    linked_movies = sum(1 for entry in cache["movies"].values() if entry.get("f"))
    linked_episodes = sum(len(entry.get("e") or {}) for entry in cache["seasons"].values())
    print(json.dumps({**stats, "requests": client.requests, "pending": pending,
                      "targetMovies": len(cache["targets"]["movies"]),
                      "targetSeasons": len(cache["targets"]["seasons"]),
                      "linkedMovies": linked_movies, "linkedEpisodes": linked_episodes}, sort_keys=True))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(f"### English subtitle links\n\n- Searched this run: {stats['movies']} movies, "
                         f"{stats['seasons']} seasons ({client.requests} requests)\n"
                         f"- Linked so far: {linked_movies} movies, {linked_episodes} episodes\n"
                         f"- Still to check: {pending}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
