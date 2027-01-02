#!/usr/bin/env python3
"""Publish sharded movie/TV databases and small Home feeds for SkyTVPlayer."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import sys
import time
import threading
import traceback
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from typing import Any, Collection, Iterable, Iterator, Mapping, Sequence
from urllib.parse import urlsplit

import requests

import build_vod_catalogs as vod
import folder_networks
import vod_copies
import vod_file_languages
import vod_file_lengths
import vod_episode_details
import vod_first_days
import vod_harmless_folders
import vod_indian_films
import vod_indian_shows
import vod_last_publish
import vod_loose_episodes
import vod_own_ids
import vod_own_texts
import vod_popularity
import vod_series_sound
import vod_show_episodes
import vod_title_names
import vod_wrong_films
from vod_official_aliases import exact_display_key
from vod_tmdb import (TmdbClient, _date as tmdb_date, _effective_title_and_year, _enrichment_identity,
                      _loose_title_key, _provider_query_constraints, _provider_query_context, _title_and_year,
                      earlier_release, poster_identity, unmatched_passthrough_fingerprint)
from vod_series import enrich_series
from vod_series_language import classify_series_language
from vod_versions import copy_order, each_work_once
from category_language import CategoryLanguage, CategoryLanguageResolver, ProviderLanguageProfile, title_code
from series_original_language import EnglishOriginals
from shared_pictures import SharedPictures, share_artwork
from side_by_side import side_by_side
from vod_reviewed_corrections import apply_reviewed_correction, correction_for
from vod_resolution_queue import ResolutionQueue
from vod_provider_evidence import MovieEvidenceCollector
from vod_tmdb import MATCH_STRATEGY
from vod_services import SERVICES, catalog_services, of_works, service_of, validate_title_service

SCHEMA_VERSION = 1
SERIES_METADATA_VERSION = 2
SERIES_METADATA_FIELDS = {
    "isMultilingual", "languageListComplete", "languageSource", "originalPlatforms",
    "airedEpisodeCount", "serverEpisodeCount", "episodeInventoryComplete", "episodeInventoryCheckedAt",
}
MAX_SHARD_RECORDS = 500
MAX_SHARD_BYTES = 512 * 1024
MAX_JSON_BYTES = 64 * 1024 * 1024
# Apps refuse a Home row that holds more than this.
HOME_ROW_LIMIT = 20
HOME_FEATURED_ITEMS = 12
HOME_LANGUAGE_ITEMS = 12
HOME_SERVICE_ROWS = 10
HOME_SERVICE_ITEMS = 12
NEW_SERIES_WINDOW_DAYS = 30
# The app's New releases row for movies goes back this far.
NEW_RELEASE_DAYS = 365
# Time for asking TMDB when movies first came out, for all servers together.
RELEASE_DATE_SECONDS = 60
NEW_FILE_DAYS = 182  # The apps' rows of new episodes look no further back.
# Time for the lists of Indian films and for the details of those that were found. The
# first 4,200 requests took two to three minutes, a later day needs a small part of them.
INDIAN_FILM_SECONDS = 300
# Time for reading how long the files of the movies run, for each server: 13 to 22 a second.
# On 27 December 2026 some 190,000 movies were still to read. Then for the films of their
# names, for all servers together: once for movies without details and short films, and once
# for those that can show another film.
FILE_LENGTH_SECONDS = 600
FILE_FILM_SECONDS = 240
# Time for the shows of the names whose episodes on a server don't agree with their details.
SHOW_EPISODE_SECONDS = 300
# Time for the lists of Indian and Pakistani shows, 530 requests a week, and for the shows found in them.
INDIAN_SHOW_SECONDS = 150
# Time for the lists of all shows that began on the days which servers name, and for the shows found in them.
FIRST_DAY_SECONDS = 300
# Time for the names of the works whose IDs the servers send with titles that a lookup did not confirm.
OWN_ID_SECONDS = 300
# Time for the names in the titles that have no details, for all servers together.
TITLE_NAME_SECONDS = 300
TEXT_SECONDS = 120
# A title has a rating when this many people gave one.
LEAST_VOTES = 10
MAX_INLINE_EPISODE_BYTES = 256 * 1024
MANY_TITLES = 20_000  # Fewer are checked before another process has started.
SAFE_EXTENSION = re.compile(r"[A-Za-z0-9]{1,8}\Z")
ARTIFACT_NAME = re.compile(r"[a-z0-9_.-]+\.[0-9a-f]{16}\.json(?:\.gz)?\Z")
ATTRIBUTION = "This product uses the TMDB API but is not endorsed or certified by TMDB."


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = vod._temporary_path(path.parent, path.name)
    try:
        temporary.write_bytes(json_bytes(value))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def timestamp(value: Any) -> str | None:
    if value in (None, "", 0, "0") or isinstance(value, bool):
        return None
    try:
        text = str(value).strip()
        if re.fullmatch(r"\d{9,13}", text):
            number = int(text)
            if number > 10**11:
                number /= 1000
            parsed = datetime.fromtimestamp(number, timezone.utc)
        else:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                return None
        if parsed.year < 1970 or parsed.year > 2100:
            return None
        return parsed.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def load_state(path: Path) -> dict[str, Any]:
    if path.is_file() and path.stat().st_size <= MAX_JSON_BYTES:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if value.get("version") == 1 and isinstance(value.get("items"), dict):
                return value
        except (ValueError, AttributeError, OSError):
            pass
    return {"version": 1, "items": {}}


def _prepare_catalog(server_id, kind, source, config=None):
    """Normalize once for both bounded metadata prefetch and publication."""
    movie = kind == "movie"
    rows_key = "get_vod_streams" if movie else "get_series"
    categories_key = "get_vod_categories" if movie else "get_series_categories"
    details_key = "vod_details" if movie else "series_details"
    host = urlsplit(config.base_url).hostname if config else ""
    normalized, _stats = vod.normalize_catalog(
        source[rows_key], source.get(categories_key, []), source.get(details_key, {}),
        kind=kind, label=f"{server_id} {kind}", blocked_artwork_hostname=host or "")
    raw_rows = {}
    for row in vod.normalize_rows(source[rows_key], rows_key):
        provider_id = vod.normalize_item_id(row.get("stream_id" if movie else "series_id", row.get("id")))
        raw_rows[provider_id] = row
    details = vod.normalize_detail_map(source.get(details_key, {}), kind=kind, label=details_key)
    corrections = {}
    for position, base in enumerate(normalized):
        corrections[base["id"]] = correction_for(server_id, kind, base)
        normalized[position] = apply_reviewed_correction(server_id, kind, base)
        normalized[position]["contentId"] = f"{server_id}:{kind}:{base['id']}"
    return {"normalized": normalized, "raw_rows": raw_rows, "details": details,
            "corrections": corrections, "blockedPictureHost": host or ""}


def _title_mark(title: str) -> str:
    return hashlib.sha256(title.encode("utf-8")).hexdigest()[:12]


def _known_note(tmdb_id: str | None, title: str, picture: str | None) -> str:
    """The ID and picture a provider sent with a title, in one short note: these files hold every title of a server."""
    path = poster_identity({"artwork": {"posterUrl": picture}})
    return f"{tmdb_id or ''}:{_title_mark(title)}:{path or picture or ''}"


def _known(saved: Mapping[str, Any], title: str, blocked_host: str = "") -> tuple[str | None, str | None]:
    """The ID and picture noted for a record, as long as it still has the same title: a provider reuses record numbers."""
    tmdb_id, mark, picture = (str(saved.get("knownId") or "").split(":", 2) + ["", ""])[:3]
    if mark != _title_mark(title):
        return None, None
    return (tmdb_id if re.fullmatch(r"[1-9][0-9]{0,11}", tmdb_id) else None,
            vod.normalize_artwork_url(picture, tmdb_size="w500", blocked_hostname=blocked_host))


def _restore_dropped(prepared: Mapping[str, Any], items: Mapping[str, Any]) -> tuple[int, int]:
    """Give a title back the TMDB ID and the picture its provider used to send with it.

    A provider can drop every ID and picture from its list overnight. An ID
    that was accepted before is offered again as the provider's own. The
    picture goes with it, because the details of a title are stored under both:
    with the ID alone, 29,000 movies lost theirs on 24 December.
    An ID found by search is not kept here, so those titles can still improve.
    """
    ids = pictures = 0
    for item in prepared["normalized"]:
        if prepared["corrections"].get(item["id"]) is not None:
            continue
        tmdb_id, picture = _known(items.get(item["contentId"], {}), item["title"], prepared["blockedPictureHost"])
        if item["tmdbId"] is None and tmdb_id:
            item["tmdbId"] = tmdb_id
            ids += 1
        # The picture of one film must not vouch for another.
        if item["artwork"]["posterUrl"] is None and picture and (not tmdb_id or item["tmdbId"] == tmdb_id):
            item["artwork"]["posterUrl"] = picture
            pictures += 1
    return ids, pictures


def _matching_item(item, row, kind, evidence):
    match_item = dict(item, providerLastModified=timestamp(row.get("last_modified")))
    if kind == "movie" and evidence is not None:
        facts = evidence.load(match_item)
        if facts:
            match_item["_identityEvidence"] = facts
    return match_item


def _resolve_metadata(client, server_id, kind, match_item, resolution_queue):
    ignored = getattr(client, "ignored_without_artwork", None)
    if callable(ignored) and ignored(match_item, kind):
        return client.enrich(match_item, kind)
    queued_ignore = getattr(resolution_queue, "is_ignored", None)
    if callable(queued_ignore) and queued_ignore(server_id, kind, match_item):
        # A queue hint cannot replace missing or invalidated matcher proof.
        # Leave scheduling untouched while parallel result keys are in use.
        return client.enrich(match_item, kind)
    poster_lookup = getattr(client, "poster_retry_candidate", None)
    if not callable(poster_lookup):
        poster_lookup = getattr(client, "poster_candidate", None)
    poster_retry = bool(callable(poster_lookup) and poster_lookup(match_item, kind))
    if (not poster_retry and resolution_queue is not None
            and resolution_queue.defer_cached_miss(server_id, kind, match_item)):
        reader = getattr(client, "_identity_cache", None)
        if callable(reader):
            key, identifier, title, year = _enrichment_identity(match_item, kind)
            cached, _fresh, _rejected = reader(key, match_item, kind, identifier, title, year)
            if cached and cached.get("matchStatus") == "no_match":
                client.stats["cacheHits"] = client.stats.get("cacheHits", 0) + 1
                client.stats["queueDeferred"] = client.stats.get("queueDeferred", 0) + 1
                return dict(cached)
    return client.enrich(match_item, kind)


def _metadata_result_key(item, kind, resolution_queue):
    physical_key, _identifier, source_title, source_year = _enrichment_identity(item, kind)
    server_id = item["contentId"].split(":", 1)[0]
    # A physical cache key does not encode all reviewed rejected-ID constraints.
    constraints = {"correction": correction_for(server_id, kind, item),
                   # Persistent legacy cache names deliberately stay stable.
                   # Shared results additionally require the same exact input
                   # binding, discovery query and independent-evidence guards.
                   "providerQuery": _provider_query_constraints(item, kind, source_title, source_year),
                   "evidence": item.get("_identityEvidence"),
                   "poster": poster_identity(item),
                   "queueDeferred": bool(resolution_queue and
                       resolution_queue.defer_cached_miss(server_id, kind, item))}
    passthrough = unmatched_passthrough_fingerprint(item, kind)
    if passthrough:
        constraints["unmatchedSource"] = passthrough
    return physical_key, hashlib.sha256(json_bytes(constraints)).hexdigest()


def _poster_retry_priority(client, item, kind, priority):
    """Promote verified poster retries without moving cached matches forward."""
    if priority < 0 or poster_identity(item) is None:
        return priority
    retry = getattr(client, "poster_retry_candidate", None)
    if callable(retry):
        candidate = retry(item, kind)
    else:
        # Older/custom clients cannot distinguish a fresh match from a fresh
        # miss at priority 3. Leave that priority unchanged without extra I/O.
        lookup = getattr(client, "poster_candidate", None)
        candidate = lookup(item, kind) if priority in {0, 2} and callable(lookup) else None
    return -0.5 if candidate else priority


def _warm_serial_priorities(groups, client, evidence):
    """Move the existing serial priority reads ahead of all metadata requests."""
    priority = getattr(client, "enrichment_priority", lambda _item, _kind: 0)
    for group in groups:
        prepared, kind = group["prepared"], group["kind"]
        items, priorities = {}, {}
        for base in prepared["normalized"]:
            item = _matching_item(base, prepared["raw_rows"].get(base["id"], {}), kind, evidence)
            items[base["id"]] = item
            priorities[base["id"]] = priority(item, kind)
        prepared["matching_items"], prepared["priorities"] = items, priorities
    # All positive caches are now represented, including later servers/kinds.
    for group in groups:
        prepared, kind = group["prepared"], group["kind"]
        prepared["priorities"] = {
            identifier: _poster_retry_priority(client, item, kind, prepared["priorities"][identifier])
            for identifier, item in prepared["matching_items"].items()
        }


class _TmdbPacer:
    """One bounded request pace and 429 cooldown across isolated sessions."""
    def __init__(self, requests_per_second=20):
        self.interval = 1 / requests_per_second
        self.lock = threading.Lock()
        self.next_request = 0.0
        self.cooldown_until = 0.0

    def wait(self, deadline):
        while True:
            with self.lock:
                now = time.monotonic()
                due = max(self.next_request, self.cooldown_until)
                if now >= deadline:
                    raise requests.Timeout()
                if now >= due:
                    self.next_request = now + self.interval
                    return
                delay = due - now
                if now + delay >= deadline:
                    raise requests.Timeout()
            time.sleep(min(delay, 0.25))

    def observe(self, response):
        if response.status_code != 429:
            return
        try:
            delay = float(response.headers.get("Retry-After", 1))
        except (ValueError, TypeError):
            delay = 1
        delay = min(30, max(0, delay)) if math.isfinite(delay) else 1
        with self.lock:
            self.cooldown_until = max(self.cooldown_until, time.monotonic() + delay)


class _PacedTmdbSession(requests.Session):
    def __init__(self, pacer, deadline):
        super().__init__()
        self.trust_env = False
        self.pacer, self.deadline = pacer, deadline

    def get(self, url, **kwargs):
        self.pacer.wait(self.deadline)
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise requests.Timeout()
        kwargs["timeout"] = (min(5, remaining), min(15, remaining))
        response = super().get(url, **kwargs)
        self.pacer.observe(response)
        return response


class _PrefetchedMetadata:
    def __init__(self, results, resolution_queue, identified_shows=(), show_ids=None, settled=None, own_texts=None,
                 services=None, server_texts=None):
        self.results = results
        self.resolution_queue = resolution_queue
        self.identified_shows = identified_shows
        self.show_ids = show_ids or {}
        self.settled = settled or {}  # What the lists themselves prove, by content ID.
        self.own_texts = own_texts or {}  # Of works without an English description: theirs by language (see vod_own_texts).
        self.services = services or {}  # Where a work streams, by kind and TMDB ID (see vod_services.of_works).
        self.server_texts = server_texts or {}  # What a server wrote about its movies, by content ID (see vod_file_lengths).

    def enrichment_priority(self, _item, _kind):
        return 0

    def enrich(self, item, kind):
        settled = self.settled.get(item["contentId"])
        # Missing work is an implementation error, never an unbudgeted request.
        return dict(settled or self.results[_metadata_result_key(item, kind, self.resolution_queue)])


def _names(groups, kind, keys):
    """(content ID, folder, title, name and year to look up) of what no correction decides."""
    for group in groups:
        if group["kind"] != kind:
            continue
        corrections = group["prepared"].get("corrections") or {}
        for base in group["prepared"]["normalized"]:
            content_id = f"{group['serverId']}:{kind}:{base['id']}"
            if content_id not in keys or corrections.get(base["id"]):
                continue
            _key, _identifier, title, year = _enrichment_identity(base, kind)
            title, year = _effective_title_and_year(base, kind, title, year)
            folder = f"{group['serverId']}:{(base.get('category') or {}).get('id')}"
            yield content_id, folder, base, title, year


def _keep_last_publish(groups, results, keys, never_looked_up, app_dir) -> dict[str, dict[str, Any]]:
    """Titles that wait for a lookup keep what the last publish knew of them (see vod_last_publish)."""
    if app_dir is None or not (app_dir / "index.json").is_file():
        return {}
    waiting, pictures = {}, {}
    for group in groups:
        corrections = group["prepared"].get("corrections") or {}
        for base in group["prepared"]["normalized"]:
            content_id = f"{group['serverId']}:{group['kind']}:{base['id']}"
            if content_id not in keys or corrections.get(base["id"]):
                continue
            result, picture = results[keys[content_id]], poster_identity(base)
            status, refused = result.get("matchStatus", ""), result.get("rejectedIdentity")
            title = vod_last_publish.Waiting(base["title"], base.get("tmdbId"), picture, looked_up=status == "no_match")
            if status == "unavailable" and (keys[content_id] in never_looked_up or not refused):
                waiting[content_id] = title
            elif status == "no_match" and not refused and picture is None:
                waiting[content_id] = title
            elif status.startswith("matched_") and picture:
                pictures.setdefault(picture, set()).add(result["tmdbId"])
    kept = vod_last_publish.keep(
        waiting, published_titles(app_dir, {group["serverId"] for group in groups}), pictures)
    counts = Counter(content_id.rsplit(":", 1)[0] for content_id in kept)
    for group in groups:
        name = f"{group['serverId']}:{group['kind']}"
        print(f"{name.replace(':', ' ')}: {counts[name]:,} titles wait for a new lookup and keep what the last "
              "publish knew of them.")
    return kept


def _settle_by_folder(names, results, keys, settled) -> dict[str, dict[str, Any]]:
    """Shows whose folder names their network (see folder_networks)."""
    return folder_networks.settle([
        folder_networks.Show(content_id, folder, base["title"], exact_display_key(name), year,
                             settled.get(content_id) or results[keys[content_id]])
        for content_id, folder, base, name, year in names])


@contextmanager
def _own_allowance(client, max_requests, seconds):
    """Requests of a step of its own: matching keeps its allowance."""
    shared_limit, spent = client.max_requests, client.stats["requests"]
    client.max_requests = spent + max_requests
    client.reset_elapsed_budget(seconds)
    try:
        yield client
    finally:
        client.max_requests = shared_limit + client.stats["requests"] - spent


def _shows(names, episodes, results, keys, settled) -> list[vod_show_episodes.Title]:
    """The shows of all lists with what is known of them and of their episodes."""
    return [vod_show_episodes.Title(content_id, folder, base["title"], name, year,
                                    settled.get(content_id) or results[keys[content_id]], base.get("tmdbId"),
                                    episodes.get(content_id) or vod_show_episodes.read(()))
            for content_id, folder, base, name, year in names]


def _settle_by_episodes(names, episodes, results, keys, settled, client, max_requests) -> dict[str, dict[str, Any]]:
    """Shows which the episodes on the server identify (see vod_show_episodes)."""
    with _own_allowance(client, max_requests, SHOW_EPISODE_SECONDS):
        return vod_show_episodes.settle(_shows(names, episodes, results, keys, settled), client)


def _refuse_by_episodes(names, episodes, results, keys, settled, client, max_requests) -> dict[str, dict[str, Any]]:
    """Shows that can't be the ones on the server, whichever step found them (see vod_show_episodes)."""
    with _own_allowance(client, max_requests, SHOW_EPISODE_SECONDS):
        return vod_show_episodes.refuse(_shows(names, episodes, results, keys, settled), client)


def _settle_indian_shows(names, episodes, results, keys, settled, client, max_requests) -> dict[str, dict[str, Any]]:
    """Indian and Pakistani shows that a lookup by name missed (see vod_indian_shows)."""
    with _own_allowance(client, max_requests, INDIAN_SHOW_SECONDS):
        return vod_indian_shows.settle(_shows(names, episodes, results, keys, settled), client, _folder_languages(names))


def _own_words(groups) -> dict[str, str | None]:
    """How the servers describe their shows, by content ID."""
    return {f"{group['serverId']}:series:{identifier}": vod._first_value((row,), ("plot", "description", "overview"))
            for group in groups if group["kind"] == "series" for identifier, row in group["prepared"]["raw_rows"].items()}


def _folder_languages(names) -> dict[str, str]:
    """The language that a folder names, by the folder's ID, when it is only one."""
    resolver = CategoryLanguageResolver()
    folders = {folder: (base.get("category") or {}).get("name") for _content_id, folder, base, _name, _year in names}
    named = {folder: resolver.resolve(name) or resolver.named(name) for folder, name in folders.items()}
    return {folder: language.codes[0] for folder, language in named.items() if language and len(language.codes) == 1}


def _wanted(names, words, episodes, results, keys, settled) -> list[vod_first_days.Wanted]:
    """The titles of all lists with what their servers and their folders say about them."""
    languages = _folder_languages(names)
    return [vod_first_days.Wanted(title, base.get("releaseDate"), words.get(title.content_id), languages.get(title.folder))
            for title, (_content_id, _folder, base, _name, _year) in zip(
                _shows(names, episodes, results, keys, settled), names)]


def _settle_by_first_day(names, words, episodes, results, keys, settled, client, max_requests) -> dict[str, dict[str, Any]]:
    """Shows that the first day tells which their server names (see vod_first_days)."""
    with _own_allowance(client, max_requests, FIRST_DAY_SECONDS):
        return vod_first_days.settle(_wanted(names, words, episodes, results, keys, settled), client)


def _under_its_title(kind, title, details):
    """An entry of _names under the title that the files gave it, if any."""
    content_id, folder, base, name, year = title
    if details.get("title"):
        name, _year = _title_and_year({"title": details["title"]}, cleanup=True, kind=kind, movie_query=kind == "movie")
        year = (details["releaseDate"] or "")[:4] or None
    return content_id, folder, base, name, year


def _added(groups) -> dict[str, str | None]:
    """When the servers got their movies, by content ID."""
    return {f"{group['serverId']}:movie:{identifier}": timestamp(row.get("added")) for group in groups
            if group["kind"] == "movie" for identifier, row in group["prepared"]["raw_rows"].items()}


def _movies(names, added, results, keys, settled) -> list[vod_indian_films.Title]:
    """The movies of all lists with what is known of them."""
    return [vod_indian_films.Title(content_id, folder, name, year, settled.get(content_id) or results[keys[content_id]],
                                   base.get("tmdbId"), added.get(content_id), title_code(base["title"]), base["title"])
            for content_id, folder, base, name, year in names]


def _settle_indian_films(names, added, results, keys, settled, client, max_requests) -> dict[str, dict[str, Any]]:
    """Indian films that a lookup missed, or took for a foreign one (see vod_indian_films)."""
    with _own_allowance(client, max_requests, INDIAN_FILM_SECONDS):
        return vod_indian_films.settle(_movies(names, added, results, keys, settled), client)


def _read_files(groups, configs, cache, last_publish, workers, now) -> dict[str, vod_file_lengths.File]:
    """What the files of the movies say, by content ID (see vod_file_lengths and vod_wrong_films)."""
    movies = [group for group in groups if group["kind"] == "movie"]
    is_online = last_publish is not None and (last_publish / "index.json").is_file()
    can_be_wrong = vod_wrong_films.worth_asking(published_titles(
        last_publish, {group["serverId"] for group in movies}, ("movies",))) if is_online else {}

    def of_server(group):
        server_id = group["serverId"]
        known = vod_file_lengths.KnownFiles(cache / "file-lengths" / f"{server_id}.json", {
            base["id"]: base["title"] for base in group["prepared"]["normalized"]}, now[:10])
        if configs.get(server_id) and is_online:
            unclear = vod_file_lengths.worth_asking(published_titles(last_publish, {server_id}, ("movies",)))
            wanted = list(dict.fromkeys([*known.waiting(unclear), *known.waiting(can_be_wrong.get(server_id, ()))]))
            read = vod_file_lengths.ask(configs[server_id], wanted, seconds=FILE_LENGTH_SECONDS, workers=workers)
            known.add(read)
            print(f"{server_id} movie: read the length of {len(read):,} files; {len(wanted) - len(read):,} still to read.")
        return {f"{server_id}:movie:{identifier}": file for identifier, file in known.files().items()}

    with ThreadPoolExecutor(max_workers=3) as executor:
        return {content_id: file for files in executor.map(of_server, movies) for content_id, file in files.items()}


def _settle_by_file(names, added, results, keys, settled, client, max_requests, files) -> dict[str, dict[str, Any]]:
    """Movies whose file is far longer than their film, or tells which film they are (see vod_file_lengths)."""
    with _own_allowance(client, max_requests, FILE_FILM_SECONDS):
        return vod_file_lengths.settle([
            vod_file_lengths.Title(content_id, folder, name, year, settled.get(content_id) or results[keys[content_id]],
                                   base.get("tmdbId"), added.get(content_id), files.get(content_id), poster_identity(base))
            for content_id, folder, base, name, year in names], client)


def _settle_wrong_films(names, added, results, keys, settled, client, max_requests, files) -> dict[str, dict[str, Any]]:
    """Movies whose file holds another film than the one that they show (see vod_wrong_films)."""
    with _own_allowance(client, max_requests, FILE_FILM_SECONDS):
        return vod_wrong_films.settle(_movies(names, added, results, keys, settled), files, client)


def _settle_by_own_id(names, words, episodes, results, keys, settled, client, max_requests, files) -> dict[str, dict[str, Any]]:
    """Titles whose server names the work itself (see vod_own_ids)."""
    films = [(content_id, folder, base, " ".join(vod_title_names.KIND.sub(" ", name).split()) or name, year)
             for content_id, folder, base, name, year in names["movie"]]
    shows, films = (_wanted(titles, words, episodes, results, keys, settled) for titles in (names["series"], films))
    with _own_allowance(client, max_requests, OWN_ID_SECONDS):
        return {**vod_own_ids.settle("series", shows, client), **vod_own_ids.settle("movie", films, client, files)}


def _several_names(names, kind, words, added, files, episodes, results, keys, settled) -> Iterable[vod_title_names.Title]:
    languages = _folder_languages(names)
    for content_id, folder, base, name, year in names:
        details = settled.get(content_id) or results[keys[content_id]]
        is_searched = vod_copies.identified(details) or not _provider_query_context(
            base, kind, *_enrichment_identity(base, kind)[2:])[3]
        yield vod_title_names.Title(
            content_id, folder, base["title"], name, year, details, base.get("tmdbId"), episodes.get(content_id),
            poster_identity(base), words.get(content_id) or "", languages.get(folder), added.get(content_id),
            files[content_id].minutes if content_id in files else None, is_searched, base.get("adult") is True)


def _settle_by_names(names, *known, client, max_requests) -> dict[str, dict[str, Any]]:
    """Titles that hold more than one name, or that no lookup ever searched for (see vod_title_names)."""
    settled = {}
    with _own_allowance(client, max_requests, TITLE_NAME_SECONDS):
        for kind in ("series", "movie"):
            settled.update(vod_title_names.settle(kind, _several_names(names[kind], kind, *known), client))
    return settled


def _find_texts(names, words, results, keys, settled, client, max_requests) -> dict[tuple[str, str], dict[str, str]]:
    """The descriptions in other languages of works that have none in English (see vod_own_texts)."""
    works = [(kind, details["tmdbId"]) for kind, titles in names.items() for content_id, *_title in titles
             if vod_copies.identified(details := settled.get(content_id) or results[keys[content_id]])
             and not details.get("overview") and not words.get(content_id)]
    with _own_allowance(client, max_requests, TEXT_SECONDS):
        texts = vod_own_texts.find(works, client)
    print(f"{len(texts):,} of {len(set(works)):,} works without an English description have one in another language.")
    return texts


def _settle_copies(names, results, keys, settled) -> None:
    """Give titles the details of a copy in the lists that is identified (see vod_copies)."""
    for kind, titles in names.items():
        known = {content_id: settled.get(content_id) or results[keys[content_id]] for content_id, *_title in titles}
        copies = vod_copies.settle([vod_copies.Title(
            content_id, folder, exact_display_key(name), year, poster_identity(base), known[content_id],
            vod_title_names.spelled(name) | vod_title_names.spelled(
                known[content_id].get("originalTitle") or "" if vod_copies.identified(known[content_id]) else ""))
            for content_id, folder, base, name, year in titles])
        settled.update(copies)
        print(f"{kind}: {len(copies):,} titles took the details of an identified copy.")


def _prefetch_metadata(groups, client, workers, evidence, resolution_queue, last_publish=None, indian_film_requests=0,
                       file_film_requests=0, files=None, show_episode_requests=0, episodes=None, indian_show_requests=0,
                       first_day_requests=0, own_id_requests=0, title_name_requests=0, text_requests=0, *,
                       client_factory=None, session_factory=None):
    """Resolve each physical cache key on one owner, with fixed fair quotas."""
    if type(workers) is not int or not 1 <= workers <= 3:
        raise vod.CatalogBuildError("Metadata worker count must be between 1 and 3.")
    factory = client_factory or TmdbClient
    session_factory = session_factory or _PacedTmdbSession
    owners, jobs = {}, [[] for _ in groups]
    seen, keys = {}, {}
    record_count = 0
    for position, group in enumerate(groups):
        prepared, kind = group["prepared"], group["kind"]
        for base in prepared["normalized"]:
            item = _matching_item(base, prepared["raw_rows"].get(base["id"], {}), kind, evidence)
            key = _metadata_result_key(item, kind, resolution_queue)
            record_count += 1
            owner = owners.setdefault(key[0], position)
            if key not in seen:
                seen[key] = key
                jobs[owner].append((key, item, kind))
            keys[item["contentId"]] = seen[key]
    available = max(0, client.max_requests - client.stats.get("requests", 0))
    quota, remainder = divmod(available, len(groups)) if groups else (0, 0)
    pacer = _TmdbPacer()
    contexts = []
    try:
        # The existing priority reads also validate cached positive identities
        # and seed the shared poster index. Complete every group before HTTP
        # work so a later provider can supply evidence for an earlier provider.
        for position in range(len(groups)):
            deadline = time.monotonic() + 45 * len(groups)
            session = session_factory(pacer, deadline)
            context = {"session": session, "client": None}
            contexts.append(context)
            context["client"] = factory(client.cache_dir.parent, token=client.token, api_key=client.api_key,
                max_requests=quota + (position < remainder), session=session,
                now=client._now, max_elapsed_seconds=45)

        def prioritize(position):
            child = contexts[position]["client"]
            priority = getattr(child, "enrichment_priority", lambda _item, _kind: 0)
            return [(key, item, kind, priority(item, kind))
                    for key, item, kind in jobs[position]]

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(prioritize, position) for position in range(len(groups))]
            ranked = [future.result() for future in futures]
        jobs.clear()

        global_deadline = time.monotonic() + 45 * len(groups)

        def resolve(position):
            child, session = contexts[position]["client"], contexts[position]["session"]
            deadline = min(global_deadline, time.monotonic() + 45)
            if hasattr(session, "deadline"):
                session.deadline = deadline
            reset = getattr(child, "reset_elapsed_budget", None)
            if callable(reset):
                reset(max(0, deadline - time.monotonic()))
            work = sorted(ranked[position], key=lambda entry:
                (_poster_retry_priority(child, entry[1], entry[2], entry[3]),
                 vod._sort_item_id(entry[1]), entry[0]))
            results, never_looked_up = {}, set()
            for key, item, kind, _priority in work:
                server_id = item["contentId"].split(":", 1)[0]
                results[key] = _resolve_metadata(child, server_id, kind, item, resolution_queue)
                if results[key].get("matchStatus") == "unavailable" and getattr(child, "never_looked_up", False):
                    never_looked_up.add(key)
            return results, dict(child.stats), never_looked_up

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(resolve, position) for position in range(len(groups))]
            completed = [future.result() for future in futures]
    finally:
        for context in contexts:
            if context["client"] is not None:
                context["client"].close()
            context["session"].close()
    results, never_looked_up = {}, set()
    for values, stats, unseen in completed:
        results.update(values)
        never_looked_up |= unseen
        for key, value in stats.items():
            if type(value) is int and value >= 0:
                client.stats[key] = client.stats.get(key, 0) + value
    if client.stats.get("requests", 0) > client.max_requests:
        raise vod.CatalogBuildError("Metadata requests exceeded their shared limit.")
    client.stats.update(parallelWorkers=workers, parallelGroups=len(groups),
        parallelUniqueIdentities=len(results), parallelResultReuse=record_count - len(results),
        parallelUnusedRequests=max(0, client.max_requests - client.stats.get("requests", 0)))
    settled = _keep_last_publish(groups, results, keys, never_looked_up, last_publish)
    names = {kind: list(_names(groups, kind, keys)) for kind in ("movie", "series")}
    held = {content_id: vod_show_episodes.read(rows) for content_id, rows in (episodes or {}).items()}
    words = _own_words(groups)
    by_folder = _settle_by_folder(names["series"], results, keys, settled)
    replaced = sum((settled.get(content_id) or results[keys[content_id]]).get("matchStatus", "").startswith("matched_")
                   for content_id in by_folder)
    settled.update(by_folder)
    print(f"series: the folder's network settled {len(by_folder):,} shows, {replaced:,} of them from a namesake.")
    if held and show_episode_requests:
        by_episodes = _settle_by_episodes(names["series"], held, results, keys, settled, client, show_episode_requests)
        settled.update(by_episodes)
        names["series"] = [_under_its_title("series", show, by_episodes.get(show[0], {})) for show in names["series"]]
    if indian_show_requests:
        settled.update(_settle_indian_shows(names["series"], held, results, keys, settled, client, indian_show_requests))
    if first_day_requests:
        settled.update(_settle_by_first_day(
            names["series"], words, held, results, keys, settled, client, first_day_requests))
    added = _added(groups)
    if indian_film_requests:
        settled.update(_settle_indian_films(names["movie"], added, results, keys, settled, client, indian_film_requests))
    if files:
        settled.update(_settle_by_file(
            names["movie"], added, results, keys, settled, client, file_film_requests, files))
    if own_id_requests:
        settled.update(_settle_by_own_id(names, words, held, results, keys, settled, client, own_id_requests, files))

    def settle_wrong_films() -> None:
        found = _settle_wrong_films(names["movie"], added, results, keys, settled, client, file_film_requests, files)
        settled.update(found)
        names["movie"] = [_under_its_title("movie", movie, found.get(movie[0], {})) for movie in names["movie"]]

    if files:
        settle_wrong_films()
    _settle_copies(names, results, keys, settled)
    if title_name_requests:
        settled.update(_settle_by_names(names, words, added, files or {}, held, results, keys, settled,
                                        client=client, max_requests=title_name_requests))
        _settle_copies(names, results, keys, settled)
    if held and show_episode_requests:
        settled.update(_refuse_by_episodes(names["series"], held, results, keys, settled, client, show_episode_requests))
    if files:
        settle_wrong_films()  # Many movies had no film until now, and take one from a copy or by their name.
        settled.update(vod_wrong_films.refuse(_movies(names["movie"], added, results, keys, settled), files))
        # The length may tell the film of those. And the picture of a server, or a copy without a length, can have
        # brought back a short film that a long file had refused.
        settled.update(_settle_by_file(
            names["movie"], added, results, keys, settled, client, file_film_requests, files))
    loose = vod_loose_episodes.settle(*([
        vod_loose_episodes.Title(content_id, name, settled.get(content_id) or results[keys[content_id]])
        for content_id, _folder, _base, name, _year in names[kind]] for kind in ("movie", "series")))
    settled.update(loose)
    print(f"movie: {len(loose):,} loose episodes took the description of their show.")
    texts = _find_texts(names, words, results, keys, settled, client, text_requests) if text_requests else {}
    shows = [(item["title"], settled.get(item["contentId"]) or results[key])
             for work in ranked for key, item, kind, _priority in work if kind == "series"]
    return _PrefetchedMetadata(results, resolution_queue, [
        (metadata.get("title") or title, metadata["originalLanguage"], metadata.get("releaseDate"))
        for title, metadata in shows
        if metadata.get("matchStatus", "").startswith("matched_") and metadata.get("originalLanguage")],
        {content_id: metadata.get("tmdbId") for content_id, key in keys.items() if ":series:" in content_id
         and (metadata := settled.get(content_id) or results[key]).get("matchStatus", "").startswith("matched_")},
        settled, texts, of_works((content_id.split(":", 2)[1], settled.get(content_id) or results[key])
                                 for content_id, key in keys.items()),
        {content_id: file.text for content_id, file in (files or {}).items() if file.text})


def make_items(server_id: str, kind: str, source: Mapping[str, Any],
               state: dict[str, Any], client: TmdbClient, now: str,
               config: vod.ServerConfig | None = None,
               episodes: Mapping[str, list] | None = None,
               statuses: Mapping[str, str] | None = None,
               evidence: MovieEvidenceCollector | None = None,
               resolution_queue: ResolutionQueue | None = None,
               prepared: Mapping[str, Any] | None = None,
               *, inventory_facts: Mapping[str, Mapping[str, Any]] | None = None,
               sounds: Mapping[str, Mapping[str, Any]] | None = None,
               tv_channels: vod_harmless_folders.Channels | None = None) -> list[dict[str, Any]]:
    movie = kind == "movie"
    if prepared is None:
        prepared = _prepare_catalog(server_id, kind, source, config)
        _restore_dropped(prepared, state["items"])
    normalized, raw_rows, details = (prepared[key] for key in ("normalized", "raw_rows", "details"))
    baseline = not bool(state.get("initialized"))
    result = []
    corrections = prepared["corrections"]
    priority = getattr(client, "enrichment_priority", lambda _item, _kind: 0)
    priorities = prepared.get("priorities")
    normalized.sort(key=lambda item: (
        priorities[item["id"]] if priorities is not None else priority(item, kind),
        vod._sort_item_id(item)))
    category_names = []
    for key in ("get_vod_categories", "get_series_categories"):
        try:
            category_names.extend(vod.categories_by_id(source.get(key, []), key).values())
        except vod.CatalogBuildError:
            pass
    pending_languages = []
    for base in normalized:
        provider_id = base["id"]
        content_id = f"{server_id}:{kind}:{provider_id}"
        old = state["items"].get(content_id, {})
        row = raw_rows.get(provider_id, {})
        sources = vod._nested_sources(row, details.get(provider_id, {}))
        item = dict(base)
        provider_picture = base["artwork"]["posterUrl"]  # The details below take its place.
        item["contentId"] = content_id
        item["providerStreamId" if movie else "providerSeriesId"] = provider_id
        item["firstSeenAt"] = old.get("firstSeenAt") or now
        provider_added = timestamp(vod._first_value(sources, ("added", "added_at", "created_at")))
        item["addedAt"] = provider_added or (
            old.get("addedAt") if content_id in state["items"] else (None if baseline else now))
        item["providerLastModified"] = timestamp(row.get("last_modified"))
        extension = vod.clean_text(vod._first_value(sources, ("container_extension",)), 8)
        if movie:
            item["containerExtension"] = extension.lower() if SAFE_EXTENSION.fullmatch(extension) else None
        matching_items = prepared.get("matching_items")
        match_item = (matching_items.pop(provider_id) if matching_items is not None
                      else _matching_item(item, row, kind, evidence))
        metadata = _resolve_metadata(client, server_id, kind, match_item, resolution_queue)
        correction = corrections.get(provider_id)
        if metadata.get("title"):  # The files hold another work (see vod_show_episodes and vod_wrong_films).
            item["title"] = vod.clean_text(metadata["title"], 300)
            correction = correction or correction_for(server_id, kind, item)
        in_file = vod_file_languages.file_languages(server_id, kind, provider_id, base["title"], item["title"])
        if in_file:
            sources = [*sources, {"audio_languages": in_file}]
        rejected_identity = bool(metadata.get("rejectedIdentity")) or bool(correction and correction.get("rejectIdentity"))
        if rejected_identity:
            # No unrelated provider synopsis, artwork or date may reappear
            # when a disproven TMDB/cache identity cannot be replaced yet.
            item["tmdbId"] = None
            item["releaseDate"] = None
            item["genre"], item["genres"] = "unknown", []
            item["artwork"] = {"posterUrl": None, "backdropUrl": None}
            if item["adult"] is not True:
                item["adult"] = None
        metadata = dict(metadata)
        evidence_tmdb_id = metadata.get("tmdbId")
        if correction:
            metadata.update(correction["metadata"])
            item["metadataEvidence"] = {
                "method": "reviewed_correction", "sourceURLs": correction["evidenceURLs"],
            }
        item["metadataMatch"] = metadata.get("matchStatus", "unavailable")
        if correction and not item["metadataMatch"].startswith("matched_"):
            item["metadataMatch"] = "reviewed_correction"
        verified_external = metadata.get("matchStatus", "").startswith("matched_")
        # Unvalidated provider IDs must not join a title to another work's
        # trending/recommendation metadata. Playback continues to use id.
        item["tmdbId"] = metadata.get("tmdbId") if verified_external else (
            correction["metadata"].get("tmdbId") if correction else None)
        for key in ("overview", "originalTitle", "originalLanguage", "rating", "voteCount",
                    "popularity", "runtimeMinutes", "cast", "directors", "trailerUrl",
                    "seasonCount", "episodeCount", "status", "lastAirDate", "nextEpisode"):
            item[key] = metadata.get(key)
        of_show = metadata.get("ofShow") or {}  # What one episode or season takes from its show, as far as it has none.
        if (item["voteCount"] or 0) < LEAST_VOTES:
            item["rating"] = None  # "Top rated" would begin with the film that one person gave a 10
        if not rejected_identity:
            own = vod.clean_text(vod._first_value(sources, ("plot", "description", "overview")), 4000)
            if not own and not verified_external:
                own = getattr(client, "server_texts", {}).get(content_id)
            # Of a show that the server knows itself, its text is right and in the language of the title.
            item["overview"] = own or item["overview"] if metadata.get("keepsText") else item["overview"] or own
        item["overview"] = item["overview"] or of_show.get("overview")
        item["cast"] = item["cast"] or of_show.get("cast") or []
        item["releaseDate"] = metadata.get("releaseDate") or item["releaseDate"]
        named_genres = metadata.get("genres") or item["genre"] == "unknown" and of_show.get("genres")
        if named_genres:
            genre, genres = vod.normalize_genres([{"genre": named_genres}], "")
            if "adult" in item["genres"] and "adult" not in genres:
                genres.append("adult")
            item["genre"], item["genres"] = genre, genres
        said = {item["adult"], metadata.get("adult"), of_show.get("adult")}
        item["adult"] = True if True in said else False if False in said else None
        if item["adult"] is False and not (verified_external or correction or of_show.get("adult") is False
                                           or item["category"]["name"]):
            item["adult"] = None  # In no category and never identified: a provider's "not adult" on everything proves nothing.
        for name in ("posterUrl", "backdropUrl"):
            item["artwork"][name] = metadata.get(name) or item["artwork"][name] or of_show.get(name)
        if not item["artwork"]["posterUrl"] and (item["voteCount"] or 0) < LEAST_VOTES:
            item["popularity"] = None  # A row would begin with a card that has no picture
        next_state = {"firstSeenAt": item["firstSeenAt"], "addedAt": item["addedAt"]}
        if not correction and not rejected_identity:
            # An ID that was not looked up this time was not refused either: an earlier yes still counts.
            accepted = item["metadataMatch"] == "matched_id" or (
                item["metadataMatch"] == "unavailable" and base["tmdbId"] == _known(old, base["title"])[0])
            # Of a title with details the picture is worth keeping when it helps to find them, or when it is the only one.
            picture = provider_picture if not verified_external or not metadata.get("posterUrl") or poster_identity(
                {"artwork": {"posterUrl": provider_picture}}) else None
            if picture or accepted and base["tmdbId"]:
                next_state["knownId"] = _known_note(base["tmdbId"] if accepted else None, base["title"], picture)
        # Languages are settled after the loop, once the provider's own
        # title-code and category conventions have been learned in one pass.
        language_verified = verified_external or bool(
            not movie and correction and correction["metadata"].get("originalLanguage"))
        pending_languages.append((item, sources, language_verified,
                                  movie and item.get("language") != "und"))
        if not movie:
            item["originalPlatforms"] = list(metadata.get("originalPlatforms") or []) if verified_external else []
            item["airedEpisodeCount"] = metadata.get("airedEpisodeCount") if verified_external else None
            # Air dates describe the work, not provider inventory. An expired
            # cached next-episode date must not become an app Up Next promise.
            if item.get("nextEpisode") and item["nextEpisode"].get("airDate", "") < now[:10]:
                item["nextEpisode"] = None
            item["episodes"] = list((episodes or {}).get(provider_id, []))
            item["episodesStatus"] = (statuses or {}).get(provider_id, "pending")
            facts = (inventory_facts or {}).get(provider_id, {})
            item["serverEpisodeCount"] = facts.get("serverEpisodeCount")
            item["episodeInventoryComplete"] = facts.get("episodeInventoryComplete", False)
            item["episodeInventoryCheckedAt"] = facts.get("episodeInventoryCheckedAt")
            known = old.get("episodeIds", [])
            detected = old.get("episodeDetectedAt")
            current = [episode["id"] for episode in item["episodes"]]
            # An initial inventory establishes a baseline. Only later provider
            # additions prove a change; TMDB air dates never prove availability.
            if item["episodesStatus"] == "available" and old.get("episodesInitialized") and set(current) - set(known):
                detected = now
            dated = [episode.get("addedAt") for episode in item["episodes"] if episode.get("addedAt")]
            item["latestEpisodeAddedAt"] = max([detected] + dated) if detected else max(dated, default=None)
            next_state.update(episodeIds=current if item["episodesStatus"] == "available" else known,
                              episodesInitialized=old.get("episodesInitialized", False) or item["episodesStatus"] == "available",
                              episodeDetectedAt=detected)
        if verified_external and item["tmdbId"] == evidence_tmdb_id:
            service = getattr(client, "services", {}).get((kind, item["tmdbId"])) or service_of(kind, metadata)
            if service:
                item["service"] = service
        state["items"][content_id] = next_state
        vod.ensure_no_secret_reflection(item, config)
        result.append(item)
    profile = apply_provider_languages(pending_languages, category_names, movie,
                                       getattr(client, "identified_shows", ()), sounds or {})
    for item in result:  # Their languages are known now.
        texts = None if item["overview"] else getattr(client, "own_texts", {}).get((kind, item["tmdbId"]))
        if texts:
            item["overview"] = vod_own_texts.choose(texts, item["languages"], item["originalLanguage"])
    unresolved = profile.unresolved()
    if unresolved["titleCodes"] or unresolved["categories"]:
        # The queue for the assisted second stage; nothing is guessed here.
        print(f"{server_id} {kind}: language not found for title codes "
              f"{unresolved['titleCodes'][:20]} and categories {unresolved['categories'][:20]}",
              file=sys.stderr)
    settled = vod_harmless_folders.settle(result, tv_channels)
    if settled:
        print(f"{server_id} {kind}: {settled} titles nobody could look up count as not adult by their folder")
    result.sort(key=vod._sort_item_id)
    return result


def settle_release_dates(movies: Sequence[dict[str, Any]], client: TmdbClient, now: str, *,
                         max_requests: int, max_seconds: float) -> dict[str, int]:
    """Date each movie by the first day viewers of any country could watch it.

    TMDB's own date is the first cinema release, so a TV or streaming movie can
    look a year newer than it is and lead the app's New releases. Movies which
    that row can show are checked, and older ones whose provider disagrees with
    TMDB: the name holds an earlier year, or the movie was already on the
    server. Every copy of a movie gets the same date. What the budget leaves
    keeps TMDB's date until a later build.
    """
    copies_by_id: dict[str, list[dict[str, Any]]] = {}
    for item in movies:
        # A reviewed correction has already settled its own date.
        if item["tmdbId"] and tmdb_date(item["releaseDate"]) and not item.get("metadataEvidence"):
            copies_by_id.setdefault(item["tmdbId"], []).append(item)
    recent = (datetime.fromisoformat(now.replace("Z", "+00:00")) - timedelta(days=NEW_RELEASE_DAYS)).date().isoformat()
    queue = []
    for identifier, copies in copies_by_id.items():
        main_date = max(item["releaseDate"] for item in copies)
        doubtful = any((item["addedAt"] or main_date) < main_date
                       or any(year < main_date[:4] for year in re.findall(r"(?:19|20)\d{2}", item["title"]))
                       for item in copies)
        if doubtful or main_date >= recent:
            queue.append((main_date >= recent, doubtful, main_date, identifier))
    queue.sort(reverse=True)
    counts = {"checked": 0, "corrected": 0, "waiting": 0}
    shared_limit = client.max_requests
    client.max_requests = client.stats["requests"] + max_requests
    client.reset_elapsed_budget(max_seconds)
    try:
        for _recent, _doubtful, main_date, identifier in queue:
            days = client.first_public_days(identifier)
            if days is None:
                counts["waiting"] += 1
                continue
            counts["checked"] += 1
            copies = copies_by_id[identifier]
            named = [_title_and_year({"title": item["title"]}, cleanup=True, kind="movie", movie_query=True)[1]
                     for item in copies]
            first = earlier_release(days, main_date, min(filter(None, named), default=""))
            if first:
                counts["corrected"] += 1
                for item in copies:
                    item["releaseDate"] = min(item["releaseDate"], first)
    finally:
        client.max_requests = shared_limit
    return counts


def apply_provider_languages(pending, category_names, movie: bool, identified_shows=(),
                             sounds: Mapping[str, Mapping[str, Any]] = {}) -> ProviderLanguageProfile:
    """Set each item's language from one learned provider profile.

    ``identified_shows`` adds the title, original language and release date of
    shows other lists carry, as evidence for the unidentified ones of this list.
    ``sounds`` is what the episode files say, by show (see vod_series_sound).
    """
    doubtful = [] if movie else _doubtful_english(pending)
    profile = ProviderLanguageProfile(category_names, (
        (item.get("title"), (item.get("category") or {}).get("name"),
         item.get("originalLanguage") if verified else None)
        for item, _sources, verified, _known in pending), Counter(folder for folder, _id in doubtful))
    doubtful = set(doubtful)
    subtitled = {}
    for item, sources, verified, known in pending:
        folder = (item.get("category") or {}).get("name")
        evidence = profile.resolve(item.get("title"), folder)
        title = profile.read_title(item.get("title"))
        if not movie:
            home = profile.show_folder(folder) if evidence is None else None
            verified = verified and not (home and (folder or "", item.get("id")) in doubtful)
            item.update(_series_language(item, sources, evidence or home, verified, title))
            if evidence is not None and evidence.mode == "shared":
                subtitled[item.get("id")] = list(evidence.codes)
            continue
        if known and (evidence is None or evidence.source != "title_tag"):
            evidence = profile.categories.words(folder)
            if evidence is None or list(evidence.codes) != item["languages"]:  # A field of the provider said more.
                evidence = CategoryLanguage(tuple(item["languages"]), "dub", "field")
            verified = verified and not _doubtful_namesake(item)
        item.update(_movie_language(item, sources, verified, evidence, title))
    if not movie:
        _settle_english_originals(pending, identified_shows, subtitled)
        _add_spoken_languages(pending, profile, sounds)
    return profile


def _doubtful_namesake(item: Mapping[str, Any]) -> bool:
    """Whether the match is too weak to say that a film in "ENGLISH | 4K" was made elsewhere.

    A film with hardly any votes and exactly the provider's name is too often
    another one: the Portuguese "Home Alone" of 2023.
    """
    if (item.get("voteCount") or 0) >= 10:
        return False
    name, _year = _title_and_year({"title": item.get("title")}, cleanup=True, kind="movie", movie_query=True)
    return _loose_title_key(name) == _loose_title_key(item.get("originalTitle") or "")


def _doubtful_english(pending) -> list[tuple[str, Any]]:
    """Folder and ID of the shows that are English only because TMDB says so and hardly anybody voted.

    Whoever adds a Pakistani drama there often leaves its language at English.
    A show that another network made than the folder's own really is another
    show, or a foreign one: "Swiping America" (Max) in "Jio cinema".
    """
    networks: dict[str, Counter[str]] = {}
    for item, *_rest in pending:
        networks.setdefault((item.get("category") or {}).get("name") or "", Counter()).update(
            platform["name"] for platform in item.get("originalPlatforms") or ())
    doubtful = []
    for item, _sources, verified, _known in pending:
        folder = (item.get("category") or {}).get("name") or ""
        made_by = {platform["name"] for platform in item.get("originalPlatforms") or ()}
        if (verified and item.get("originalLanguage") == "en" and (item.get("voteCount") or 0) < 10
                and (not made_by or networks[folder].most_common(1)[0][0] in made_by)):
            doubtful.append((folder, item.get("id")))
    return doubtful


def _settle_english_originals(pending, identified_shows, subtitled: Mapping[Any, list[str]] = {}) -> None:
    """Treat a show as English when nobody names its language or could identify
    it, but the lists prove that it was made in English.

    ``subtitled``: the shows in a folder of several languages, which are those of the
    subtitles ("STRANE SERIJE [EXYU]"). English comes in front of them.
    """
    shows = [(item, (item.get("category") or {}).get("name") or "", item.get("originalLanguage") if verified else None)
             for item, _sources, verified, _known in pending]
    unlabelled = [show for show in shows if show[0]["languageSource"] in {"verified_original", "unknown"}
                  or show[0].get("id") in subtitled]
    originals = EnglishOriginals(
        [(item["title"], folder, original) for item, folder, original in unlabelled],
        [(item["title"], original, item.get("releaseDate")) for item, _folder, original in shows if original]
        + list(identified_shows))
    for item, folder, original in unlabelled:
        if original is None and originals.proof(item["title"], folder, item.get("releaseDate")):
            if item.get("id") in subtitled:
                if item["languages"] == subtitled[item["id"]]:
                    item.update(_edition(["en", *item["languages"]]))
                continue
            item.update(language="en", languages=["en"], isMultilingual=False,
                        languageListComplete=True, languageSource="verified_original")


def _add_spoken_languages(pending, profile: ProviderLanguageProfile, sounds) -> None:
    """Add what else a show speaks when its name and folder leave only the language it was made in.

    Its files can say it: *Squid Game* in "ENGLISH | NETFLIX" is the English dub.
    And a match hardly anybody voted on is often a namesake, so the one language
    of its folder counts as well: a Greek "The Reunion" in "HOICHOI".
    """
    def folder(item):
        return (item.get("category") or {}).get("name") or ""

    unnamed = {"verified_original", "unknown"}
    folders = vod_series_sound.Folders(
        (folder(item), item.get("originalLanguage") if verified else None,
         () if item["languageSource"] in unnamed else item["languages"])
        for item, _sources, verified, _known in pending)
    for item, _sources, verified, _known in pending:
        if item["languageSource"] not in unnamed:
            continue
        spoken = folders.heard(folder(item), sounds.get(item.get("id")))
        if (verified and (item.get("voteCount") or 0) < 10
                and profile.resolve(item.get("title"), folder(item)) is None):
            home = profile.show_folder(folder(item))
            spoken += home.codes if home else ()
        made = [code for code in item["languages"] if code != "und"]
        codes = list(dict.fromkeys([*made, *spoken]))
        if len(codes) > len(made):
            item.update(_edition(codes))


def backfill_release_dates(sources: Sequence[tuple[str, Mapping[str, Any]]],
                          client: TmdbClient, now: str, *,
                          max_elapsed_seconds: float = 600,
                          queue: ResolutionQueue | None = None,
                          evidence: MovieEvidenceCollector | None = None,
                          report_dir: Path | None = None,
                          max_due: int = 300) -> dict[str, Any]:
    """Warm only verified metadata caches from selected offline movie inputs.

    Publication and normal per-group budgets are deliberately separate. A year
    in a provider title selects work to check; it never supplies a release day.
    """
    seconds = float(max_elapsed_seconds)
    if not math.isfinite(seconds) or not 1 <= seconds <= 900:
        raise vod.CatalogBuildError("Release-date backfill time budget is invalid.")
    year = datetime.fromisoformat(now.replace("Z", "+00:00")).year
    started = time.monotonic()
    getattr(client, "reset_elapsed_budget", lambda _seconds: None)(seconds)
    priority = getattr(client, "enrichment_priority", lambda _item, _kind: 0)
    cache_reader = getattr(client, "_identity_cache", None)
    summaries, candidates = [], []
    active_scope = {}
    selected = [vod.normalize_server_id(server_id) for server_id, _source in sources]
    if not selected or len(selected) != len(set(selected)):
        raise vod.CatalogBuildError("Each backfill server must be selected once.")
    for server_id, source in sources:
        server_id = vod.normalize_server_id(server_id)
        active_scope[server_id] = set()
        normalized, _stats = vod.normalize_catalog(
            source["get_vod_streams"], source.get("get_vod_categories", []), source.get("vod_details", {}),
            kind="movie", label=f"{server_id} release-date backfill", blocked_artwork_hostname="")
        raw_rows = {vod.normalize_item_id(row.get("stream_id", row.get("id"))): row
                    for row in vod.normalize_rows(source["get_vod_streams"], "get_vod_streams")}
        details = vod.normalize_detail_map(source.get("vod_details", {}), kind="movie", label="vod_details")
        summary = dict(serverId=server_id, movieCount=len(normalized), candidateCount=0, processedCount=0,
                       knownCachedDatesBefore=0, matchedDates=0, newlyMatchedDates=0, noMatch=0, unavailable=0)
        summaries.append(summary)
        for base in normalized:
            item = apply_reviewed_correction(server_id, "movie", base)
            item["contentId"] = f"{server_id}:movie:{item['id']}"
            raw = raw_rows.get(item["id"], {})
            item["providerLastModified"] = timestamp(raw.get("last_modified"))
            if evidence is not None:
                facts = evidence.load(item)
                if facts:
                    item["_identityEvidence"] = facts
            if item.get("languages") != ["en"] or tmdb_date(item.get("releaseDate")):
                continue
            key, identifier, title, identity_year = _enrichment_identity(item, "movie")
            if identity_year != str(year):
                continue
            active_scope[server_id].add(item["contentId"])
            known_before = None
            if callable(cache_reader):
                cached, fresh, _rejected = cache_reader(key, item, "movie", identifier, title, identity_year)
                known_before = bool(cached and str(cached.get("matchStatus", "")).startswith("matched_")
                                    and tmdb_date(cached.get("releaseDate")))
                ignored = getattr(client, "ignored_without_artwork", None)
                if (cached and cached.get("matchStatus") == "no_match"
                        and callable(ignored) and ignored(item, "movie")):
                    summary["ignoredNoArtwork"] = summary.get("ignoredNoArtwork", 0) + 1
                    if queue is not None:
                        queue.record_result(server_id, "movie", item, cached,
                            diagnostic={"ignoredWithoutArtwork": True}, attempted=False)
                    continue
                # The normal publisher consumes this fresh proof directly.
                # Do not put thousands of already-resolved titles in the queue.
                if queue is not None and known_before and fresh:
                    summary["knownCachedDatesBefore"] += 1
                    summary["candidateCount"] += 1
                    summary["cachedDatesReused"] = summary.get("cachedDatesReused", 0) + 1
                    # Another publication phase may have resolved an existing
                    # queue row. Reconcile only the identical source/evidence
                    # key; resolved catalogue rows must not create new entries.
                    try:
                        queue_key, _prepared = queue._identity(server_id, "movie", item)
                    except (ValueError, TypeError, KeyError, OverflowError):
                        queue_key = None
                    if queue_key in queue.entries:
                        queue.record_result(server_id, "movie", item, cached,
                            diagnostic={"reason": cached["matchStatus"], "candidateIds": [cached["tmdbId"]]},
                            attempted=False)
                    continue
            reopen = getattr(queue, "reopen_ignored", None)
            if callable(reopen):
                reopen(server_id, "movie", item)
            provider_sources = vod._nested_sources(raw_rows.get(item["id"], {}), details.get(item["id"], {}))
            added = timestamp(vod._first_value(provider_sources, ("added", "added_at", "created_at")))
            added_epoch = datetime.fromisoformat(added.replace("Z", "+00:00")).timestamp() if added else 0
            candidates.append((priority(item, "movie"), -added_epoch, vod._sort_item_id(item), item, summary, known_before))
            summary["candidateCount"] += 1
            summary["knownCachedDatesBefore"] += known_before is True
    candidates.sort(key=lambda candidate: candidate[:3])
    due_ids = None
    if queue is not None:
        for server_id, content_ids in active_scope.items():
            queue.retain_scope(server_id, "movie", content_ids)
        due = queue.select_due([(entry[4]["serverId"], "movie", entry[3]) for entry in candidates], limit=max_due)
        due_order = {item["contentId"]: position for position, (_server, _kind, item) in enumerate(due)}
        due_ids = set(due_order)
        candidates.sort(key=lambda entry: due_order.get(entry[3]["contentId"], len(due_order)))
    stopped = "complete"
    for _priority, _added, _id, item, summary, known_before in candidates:
        if due_ids is not None and item["contentId"] not in due_ids:
            summary["queueDeferred"] = summary.get("queueDeferred", 0) + 1
            continue
        if time.monotonic() - started >= seconds:
            stopped = "time_budget"
            break
        before = client.stats.get("requests", 0)
        provider_before = evidence.stats["requests"] if evidence is not None else 0
        if before >= client.max_requests:
            stopped = "request_budget"
            break
        metadata = client.enrich(item, "movie")
        diagnostic = dict(getattr(client, "last_match_diagnostic", {}))
        if (evidence is not None and not str(metadata.get("matchStatus", "")).startswith("matched_")
                and not (diagnostic.get("ignoredWithoutArtwork") and diagnostic.get("cacheHit"))
                and diagnostic.get("reason") in {"ambiguous_title_year", "title_mismatch", "year_mismatch", "no_search_results"}
                and time.monotonic() - started < seconds and client.stats.get("requests", 0) < client.max_requests):
            evidence_failures = {field: evidence.stats.get(field, 0) for field in ("errors", "budgetDeferred")}
            facts = evidence.collect(summary["serverId"], item)
            if facts and facts != item.get("_identityEvidence"):
                item = dict(item, _identityEvidence=facts)
                metadata = client.enrich(item, "movie")
                diagnostic = dict(getattr(client, "last_match_diagnostic", {}))
            if (diagnostic.get("ignoredWithoutArtwork") is True
                    and not str(metadata.get("matchStatus", "")).startswith("matched_")
                    and any(evidence.stats.get(field, 0) > count for field, count in evidence_failures.items())):
                reopen = getattr(client, "reopen_unmatched_without_artwork", None)
                if callable(reopen):
                    reopen(item, "movie")
                diagnostic.update(reason="unavailable", ignoredWithoutArtwork=False)
        elif (evidence is not None and diagnostic.get("ignoredWithoutArtwork")
                and not diagnostic.get("cacheHit")
                and diagnostic.get("reason") in {"ambiguous_title_year", "title_mismatch", "year_mismatch", "no_search_results"}
                and (not hasattr(evidence, "configs") or summary["serverId"] in evidence.configs)):
            # A first optional probe deferred by this phase's budget has not
            # exhausted the available evidence methods.
            reopen = getattr(client, "reopen_unmatched_without_artwork", None)
            if callable(reopen):
                reopen(item, "movie")
            diagnostic.update(reason="unavailable", ignoredWithoutArtwork=False)
        if queue is not None:
            queue.record_result(summary["serverId"], "movie", item, metadata,
                diagnostic=diagnostic, attempted=(client.stats.get("requests", 0) > before
                    or evidence is not None and evidence.stats["requests"] > provider_before))
        summary["processedCount"] += 1
        status = str(metadata.get("matchStatus", ""))
        date = tmdb_date(metadata.get("releaseDate"))
        matched = status.startswith("matched_") and date is not None and date[:4] == str(year)
        summary["matchedDates"] += matched
        summary["newlyMatchedDates"] += matched and known_before is False and client.stats.get("requests", 0) > before
        summary["noMatch"] += status == "no_match"
        summary["unavailable"] += status == "unavailable"
    fields = ("candidateCount", "processedCount", "knownCachedDatesBefore", "matchedDates", "newlyMatchedDates")
    stats_fields = ("requests", "cacheHits", "cacheMisses", "staleFallbacks", "matches", "noMatches", "errors",
                    "budgetExhausted", "elapsedBudgetExhausted", "retries", "cacheWriteErrors", "ignoredWithoutArtwork")
    extra = {}
    if queue is not None:
        queue.save()
        if report_dir is not None:
            extra["resolution"] = queue.write_reports(report_dir)
    if evidence is not None:
        extra["providerEvidence"] = dict(evidence.stats)
    return {"schemaVersion": 1, "mode": "release_date_backfill", "generatedAt": now, "year": year,
            "targetServers": selected, "servers": summaries, **{field: sum(row[field] for row in summaries) for field in fields},
            "maxRequests": client.max_requests, "maxElapsedSeconds": seconds,
            "elapsedSeconds": round(max(0, time.monotonic() - started), 3), "stoppedReason": stopped,
            "stats": {field: client.stats.get(field, 0) for field in stats_fields}, **extra}


def has_series_inventory(item: Mapping[str, Any]) -> bool:
    """Observed provider inventory is evidence of availability, not playback QA."""
    count = item.get("availableEpisodeCount")
    return (item.get("episodesStatus") in {"available", "stale"}
            and type(count) is int and count > 0)


def is_pending_matched_series(item: Mapping[str, Any]) -> bool:
    """A TMDB-matched show whose episode list has not been fetched yet.

    The episode crawl covers only a few hundred shows per run, so waiting for
    proof would leave whole servers without any TV shows on Home. The app
    loads episodes when the show is opened, so a matched, not-yet-checked
    show may appear in browse rows. Shows the provider reported as empty
    ("unavailable") never do.
    """
    return item.get("episodesStatus") == "pending" and bool(item.get("tmdbId"))


def is_home_series(item: Mapping[str, Any]) -> bool:
    return has_series_inventory(item) or is_pending_matched_series(item)


def recent_series_release(item: Mapping[str, Any], now: str) -> bool:
    """A catalog upload/observation never establishes a show's premiere date."""
    value = item.get("releaseDate")
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        released = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return False
    today = datetime.fromisoformat(now.replace("Z", "+00:00")).date()
    return today - timedelta(days=NEW_SERIES_WINDOW_DAYS) <= released <= today


def make_home(server_id: str, movies: list[dict], series: list[dict],
              trends: Mapping[str, Mapping[str, int]], now: str) -> dict[str, Any]:
    recent_cutoff = (datetime.fromisoformat(now.replace("Z", "+00:00")) - timedelta(days=30)).isoformat().replace("+00:00", "Z")
    def proven(items):
        return [item for item in items if item["adult"] is False
                and ("providerSeriesId" not in item or has_series_inventory(item))]
    def safe(items):
        return [item for item in items if item["adult"] is False
                and ("providerSeriesId" not in item or is_home_series(item))]
    def lately(items, key):
        return [item for item in items if item.get(key) and recent_cutoff <= item[key] <= now]
    def recent(items, key):
        """Newest first. The copy that is new stands for its work."""
        return each_work_once(sorted(lately(items, key), key=lambda item: (item[key], item["contentId"]), reverse=True))
    def popular(items):
        return sorted(items, key=lambda item: (-vod_popularity.of(item), item["contentId"]))
    def by_day(items, key):
        """The newest day first, and of one day what people know best."""
        return sorted(popular(lately(items, key)), key=lambda item: item[key][:10], reverse=True)
    def trending(items, kind):
        ranks = trends.get(kind, {})
        return sorted([item for item in safe(items) if item.get("tmdbId") in ranks],
                      key=lambda item: (ranks[item["tmdbId"]], item["contentId"]))
    selected: dict[str, dict] = {}
    def row(row_id, title, items=(), source="catalog", limit=HOME_ROW_LIMIT, **extra):
        items = each_work_once(items, lambda item: copy_order(item, extra.get("language")))[:limit]
        for item in items:
            selected[item["contentId"]] = home_preview(item)
        return {"id": row_id, "title": title, "source": source,
                "itemIds": [item["contentId"] for item in items], **extra}
    def by_language(items, prefix, dubbed_last=False, new_by=None):
        members: dict[str, list] = {}
        for item in items:
            for code in item["languages"]:
                if code not in {"und", "mul"}:
                    members.setdefault(code, []).append(item)
        if dubbed_last:  # The order of the apps' own language rows.
            for code, titles in members.items():
                titles.sort(key=lambda item: item.get("originalLanguage") not in (None, code))
        if new_by:  # The newest first. A copy that got nothing for a week more can't stand for its work.
            def day(item):
                return datetime.fromisoformat(item[new_by][:10])
            for code, titles in members.items():
                newest: dict[str, datetime] = {}
                members[code] = [item for item in titles if timedelta(days=7)
                                 > newest.setdefault(item.get("tmdbId") or item["contentId"], day(item)) - day(item)]
        return {code: row(f"{prefix}_{code}", code, members[code], limit=HOME_LANGUAGE_ITEMS, language=code)
                for code in sorted(members)}
    def by_service(items, prefix):
        """Most-stocked services first; each shelf is ordered by TMDB popularity."""
        members: dict[str, list] = {}
        for item in safe(items):
            for service in (item.get("service") or {}).get("ids", []):
                members.setdefault(service, []).append(item)
        ranked = sorted(members, key=lambda service: (-len(members[service]), service))[:HOME_SERVICE_ROWS]
        return [row(f"{prefix}_{service}", SERVICES[service][0],
                    popular(members[service]), limit=HOME_SERVICE_ITEMS,
                    service=service, serviceKind=SERVICES[service][1], titleCount=len(members[service]))
                for service in ranked]
    movie_trending = trending(movies, "movie")
    tv_trending = trending(series, "series")
    featured = sorted([item for item in safe(movies) if item["artwork"].get("backdropUrl")],
                      key=lambda item: (-vod_popularity.of(item), -(item.get("rating") or 0), item["contentId"]))
    movie_rows = [row("featured", "Featured", featured, limit=HOME_FEATURED_ITEMS),
                  row("continueWatching", "Continue Watching", source="local"),
                  row("trendingInYourLanguages", "Trending in Your Languages", movie_trending,
                      byLanguage=by_language(movie_trending, "trending")),
                  row("newlyAdded", "Newly Added", recent(proven(movies), "addedAt")),
                  row("languages", "Languages", rows=list(by_language(popular(safe(movies)), "language", dubbed_last=True).values())),
                  # Inserted after the existing rows so earlier positions are unchanged.
                  row("services", "Streaming Services", rows=by_service(movies, "service")),
                  row("browseAll", "Browse All", dataset="vod-movies")]
    series_rows = [row("upNext", "Up Next", source="local"),
                   # Twenty for all languages together leave next to nothing of one language.
                   row("newEpisodes", "New Episodes", recent(proven(series), "latestEpisodeAddedAt"),
                       byLanguage=by_language(by_day(proven(series), "latestEpisodeAddedAt"), "newEpisodes",
                                              new_by="latestEpisodeAddedAt")),
                   row("newSeries", "New Series",
                       sorted([item for item in proven(series) if recent_series_release(item, now)],
                              key=lambda item: (item["releaseDate"], item["contentId"]), reverse=True),
                       dateField="releaseDate", windowDays=NEW_SERIES_WINDOW_DAYS,
                       availabilityEvidence="provider_episode_inventory"),
                   row("trendingTv", "Trending TV", tv_trending),
                   row("languages", "Languages", rows=list(by_language(popular(safe(series)), "language", dubbed_last=True).values())),
                   row("services", "Streaming Services", rows=by_service(series, "service")),
                   # Inserted after the existing rows so earlier positions are unchanged.
                   # Shows whose provider entry changed lately: new episodes were added.
                   row("recentlyUpdated", "Recently Added", recent(safe(series), "providerLastModified"), dateField="providerLastModified"),
                   row("browseAll", "Browse All", dataset="vod-series")]
    return {"schemaVersion": 1, "serverId": server_id, "generatedAt": now,
            "movieRows": movie_rows, "seriesRows": series_rows, "items": selected,
            "serviceCatalog": {"movies": catalog_services(movies), "series": catalog_services(series)},
            "personalization": {"continueWatching": "local_watch_progress", "upNext": "local_watch_progress_and_available_episodes",
                                "languages": "filter_by_local_selected_languages", "hideEmptyRows": True}}


# Preview fields added after catalogs were already published.  A previously
# validated catalog built before they existed (for example the VOD snapshot a
# live-only publication reuses) still validates when they are absent.
LATER_HOME_PREVIEW_FIELDS = frozenset({"popularity", "providerLastModified"})


def home_preview_matches(preview: Any, item: Mapping[str, Any]) -> bool:
    expected = home_preview(item)
    if preview == expected:
        return True
    if not isinstance(preview, dict) or not preview.keys() <= expected.keys():
        return False
    missing = expected.keys() - preview.keys()
    return missing <= LATER_HOME_PREVIEW_FIELDS and all(preview[key] == expected[key] for key in preview)


# South Indian films are commonly carried as Hindi dubs in generic Indian
# categories, so only these originals are trusted there without a suffix.
_SOUTH_ASIAN_LANGUAGES = frozenset({"hi", "ur", "pa", "bn", "mr", "gu"})
_SOUTH_ASIAN_CATEGORY = re.compile(
    r"\b(?:indian?|bollywood|south indian|pakistan|desi|hindi|punjabi|tamil|telugu|"
    r"malayalam|kannada|bangla|bengali|marathi|urdu)\b", re.I)


_EXPLICIT_LANGUAGE_SOURCES = frozenset({"provider_audio", "title_suffix", "provider_multilingual"})


def _copy_language(item: Mapping[str, Any], sources: Any, verified: bool,
                   title: tuple[str | None, str | None]) -> tuple[dict[str, Any], str | None]:
    """What a title says about its own copy, and the language the work was made in.

    ``title`` is what ``ProviderLanguageProfile.read_title`` makes of it: the
    name with its labels, and the language of the country it was made in.
    """
    title, country_language = title
    result = classify_series_language(title, item.get("originalLanguage"), sources, metadata_verified=verified)
    if result["languageSource"] == "verified_original":
        return result, result["language"]
    if result["languageSource"] == "unknown" and country_language:
        made = classify_series_language("", country_language, metadata_verified=True)
        return dict(made, languageSource="title_suffix"), country_language
    return result, None


def _category_languages(result: Mapping[str, Any], original: str | None, category_language) -> list[str] | None:
    """What the category says, below explicit audio and title labels."""
    if category_language is None:
        return None
    if result["languageSource"] == "provider_multilingual":  # "(Multi)": the category's language is one of them.
        return list(dict.fromkeys([*(code for code in result["languages"] if code != "und"), *category_language.codes]))
    if original is None and result["languageSource"] in _EXPLICIT_LANGUAGE_SOURCES and result["language"] != "und":
        return None
    if category_language.gives_way_to(original):
        return None  # A Turkish show in "Pakistani Dramas" stays Turkish.
    return category_language.combine(original)


def _series_language(item: Mapping[str, Any], sources: Any, category_language, verified: bool,
                     title: tuple[str | None, str | None]) -> dict[str, Any]:
    result, original = _copy_language(item, sources, verified, title)
    codes = _category_languages(result, original, category_language and category_language.of_copy(item.get("title")))
    return result if codes is None else _edition(codes)


def _edition(codes: list[str]) -> dict[str, Any]:
    """The language fields of a show that a category or its files name languages for.

    The app accepts only its known evidence labels. Either is the provider's own
    statement about the edition, never a complete track list.
    """
    return {"language": "mul" if len(codes) > 1 else codes[0], "languages": codes,
            "isMultilingual": len(codes) > 1, "languageListComplete": False,
            "languageSource": "provider_multilingual" if len(codes) > 1 else "provider_audio"}


def _movie_language(item: Mapping[str, Any], sources: Any, verified: bool, category_language,
                    title: tuple[str | None, str | None]) -> dict[str, Any]:
    """Language for a movie, by the same evidence order as series editions.

    Provider audio, then an explicit title suffix such as "(Hindi)", then the
    category's words, tag, market or script ("ENGLISH", "[DE]", "GERMANY",
    Arabic script), then the verified TMDB original language for a bare title.
    In a South Asian category a foreign or South Indian original may be a Hindi
    dub, so it stays unknown there.
    """
    result, original = _copy_language(item, sources, verified, title)
    codes = _category_languages(result, original, category_language and category_language.of_copy(item.get("title")))
    if codes is not None:
        return {"language": "mul" if len(codes) > 1 else codes[0], "languages": codes}
    if result["languageSource"] == "unknown":
        return {}
    category = (item.get("category") or {}).get("name") or ""
    if (result["languageSource"] == "verified_original" and _SOUTH_ASIAN_CATEGORY.search(category)
            and result["language"] not in _SOUTH_ASIAN_LANGUAGES):
        return {}
    return {"language": result["language"], "languages": list(result["languages"])}


def home_preview(item: Mapping[str, Any]) -> dict:
    keys = ("id", "contentId", "providerStreamId", "providerSeriesId", "title", "category",
            "language", "languages", "genres", "adult", "tmdbId", "artwork", "releaseDate",
            "rating", "containerExtension", "addedAt", "firstSeenAt", "lastAirDate", "status",
            "latestEpisodeAddedAt", "episodesStatus", "popularity", "providerLastModified")
    if "providerSeriesId" in item and SERIES_METADATA_FIELDS <= item.keys():
        keys += ("originalLanguage", "seasonCount", "episodeCount", "isMultilingual", "languageListComplete",
                 "languageSource", "originalPlatforms", "airedEpisodeCount", "serverEpisodeCount",
                 "episodeInventoryComplete", "episodeInventoryCheckedAt")
    keys += ("service",)
    preview = {**{key: item[key] for key in keys if key in item},
               "overview": (item.get("overview") or "")[:500] or None}
    if "providerSeriesId" in item and has_series_inventory(item):
        # Legacy Android readers require the full inventory when the top-level
        # availableEpisodeCount is positive. Home intentionally omits it.
        preview["discoveryAvailability"] = {"evidence": "provider_episode_inventory",
                                             "episodeCount": item["availableEpisodeCount"]}
    return preview


def write_artifact(output: Path, prefix: str, payload: Any, *, compressed=True, count=0) -> dict[str, Any]:
    raw = json_bytes(payload)
    if len(raw) > MAX_JSON_BYTES:
        raise vod.CatalogBuildError("An app artifact exceeds its size limit.")
    data = gzip.compress(raw, mtime=0) if compressed else raw
    return _install_artifact(output, prefix, raw, data, compressed=compressed, count=count)


def _install_artifact(output: Path, prefix: str, raw: bytes, data: bytes, *, compressed=True, count=0) -> dict[str, Any]:
    """Install bytes already encoded and size-checked by the shard writer."""
    if len(raw) > MAX_JSON_BYTES:
        raise vod.CatalogBuildError("An app artifact exceeds its size limit.")
    digest = hashlib.sha256(data).hexdigest()
    name = f"{prefix}.{digest[:16]}.json" + (".gz" if compressed else "")
    path = output / name
    if not path.exists() or path.read_bytes() != data:
        temporary = vod._temporary_path(output, prefix)
        try:
            temporary.write_bytes(data)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return {"file": name, "sha256": digest, "compressedBytes": len(data),
            "uncompressedBytes": len(raw), "recordCount": count}


def write_dataset(output: Path, server_id: str, kind: str, items: list[dict], now: str) -> dict:
    plural = "movies" if kind == "movie" else "series"
    dataset = f"vod-{plural}"
    items = sorted(items, key=lambda item: (item["category"]["id"] or "", vod._sort_item_id(item)))
    shards = []
    def write_batch(batch, start):
        payload = {"schemaVersion": 1, "serverId": server_id, "dataset": dataset,
                   "generatedAt": now, "recordCount": len(batch), "items": batch}
        raw = json_bytes(payload)
        data = gzip.compress(raw, mtime=0)
        if len(data) > MAX_SHARD_BYTES:
            if len(batch) < 2:
                raise vod.CatalogBuildError("A single title exceeds the app shard size limit.")
            middle = len(batch) // 2
            write_batch(batch[:middle], start)
            write_batch(batch[middle:], start + middle)
        else:
            reference = _install_artifact(output, f"{server_id}_{plural}_{start:06d}", raw, data, count=len(batch))
            reference["providerCategoryIds"] = sorted({item["category"]["id"] for item in batch if item["category"]["id"]})
            reference["languages"] = sorted({language for item in batch for language in item["languages"]})
            shards.append(reference)
    for start in range(0, len(items), MAX_SHARD_RECORDS):
        write_batch(items[start:start + MAX_SHARD_RECORDS], start)
    categories = {item["category"]["id"]: item["category"] for item in items if item["category"]["id"]}
    manifest = {"schemaVersion": 1, "serverId": server_id, "dataset": dataset,
                "generatedAt": now, "totalRecords": len(items),
                "categories": [categories[key] for key in sorted(categories)], "shards": shards}
    if kind == "series" and all(SERIES_METADATA_FIELDS <= item.keys() for item in items):
        manifest["seriesMetadataVersion"] = SERIES_METADATA_VERSION
    return write_artifact(output, f"{server_id}_{plural}_manifest", manifest,
                          compressed=False, count=len(shards))


def fits_inline(item: Mapping[str, Any]) -> bool:
    """Whether a show with its episodes is small enough to stand in the list itself.

    Packing makes a text at most a few bytes longer, so most shows need none to know it.
    """
    text = json_bytes(item)
    return len(text) <= MAX_INLINE_EPISODE_BYTES - 1024 or len(gzip.compress(text, mtime=0)) <= MAX_INLINE_EPISODE_BYTES


def write_episode_files(output: Path, server_id: str, series: list[dict], now: str) -> None:
    """Move large episode inventories into separately fetchable bounded shards."""
    for item in series:
        episodes = item["episodes"]
        item["availableEpisodeCount"] = len(episodes)
        item["episodeFiles"] = []
        if not episodes or (len(episodes) <= MAX_SHARD_RECORDS and fits_inline(item)):
            continue
        series_key = hashlib.sha256(item["id"].encode("utf-8")).hexdigest()[:16]
        def write_batch(batch, start):
            payload = {"schemaVersion": 1, "serverId": server_id, "dataset": "vod-episodes",
                       "providerSeriesId": item["id"], "generatedAt": now,
                       "recordCount": len(batch), "items": batch}
            raw = json_bytes(payload)
            data = gzip.compress(raw, mtime=0)
            if len(data) > MAX_SHARD_BYTES:
                if len(batch) < 2:
                    raise vod.CatalogBuildError("A single episode exceeds the app shard size limit.")
                middle = len(batch) // 2
                write_batch(batch[:middle], start)
                write_batch(batch[middle:], start + middle)
            else:
                reference = _install_artifact(output, f"{server_id}_series_{series_key}_episodes_{start:06d}", raw, data, count=len(batch))
                item["episodeFiles"].append(reference)
        for start in range(0, len(episodes), MAX_SHARD_RECORDS):
            write_batch(episodes[start:start + MAX_SHARD_RECORDS], start)
        # Inventory tracking already ran on the complete list in make_items.
        item["episodes"] = []


def epg_references(epg_dir: Path | None, server_id: str) -> dict:
    result = {}
    if epg_dir:
        for name, suffix in (("programme", "epg"), ("metadata", "metadata"), ("programmeRich", "epg_v2")):
            path = epg_dir / f"{server_id}_{suffix}.json.gz"
            if name == "programmeRich" and not path.is_file():
                continue
            if not path.is_file():
                raise vod.CatalogBuildError(f"{server_id}: app EPG input is missing.")
            result[name] = {"file": f"../EPG/{path.name}", "sha256": vod.sha256_file(path),
                            "compressedBytes": path.stat().st_size}
    return result


def _priority_series_ids(source: Mapping[str, Any]) -> list[str]:
    """Check the reported examples first; inventory still remains server-scoped."""
    from vod_series_facts import priority_series_title
    result = []
    for row in vod.normalize_rows(source.get("get_series", []), "priority series"):
        if priority_series_title(row.get("name", row.get("title", ""))) is not None:
            identifier = vod.normalize_item_id(row.get("series_id", row.get("id")))
            if identifier:
                result.append(identifier)
    return sorted(set(result), key=lambda value: (len(value), value))[:1000]


def _published_shows(last_publish: Path, server_id: str) -> tuple[set[str], dict[str, float]]:
    """Which published shows of a server are worth asking for their sound, and how popular each one is."""
    popularity: dict[str, float] = {}

    def shows() -> Iterator[dict[str, Any]]:
        for item in published_titles(last_publish, {server_id}, ("series",)):
            popularity[item["id"]] = vod_popularity.of(item)
            yield item

    return vod_series_sound.worth_asking(shows()), popularity


def _drop_strange_details(sources: Sequence[tuple], episode_results: Sequence[tuple[dict[str, list], Mapping]],
                          show_ids: Mapping[str, str | None], listed: Mapping[str, Any]) -> None:
    """Take the details of other shows off the episodes (see vod_episode_details)."""
    files = shows = 0
    for (server_id, _source, _config), (episodes, _stats) in zip(sources, episode_results):
        for provider_id, rows in episodes.items():
            own = vod_episode_details.own(rows, listed.get(show_ids.get(f"{server_id}:series:{provider_id}")))
            if own is not rows:
                episodes[provider_id] = own  # its key exists, so the iteration goes on
                shows += 1
                files += sum(before is not after for before, after in zip(rows, own))
    print(f"series: {files:,} episodes of {shows:,} shows had the details of another show and stay without any.")


def _renew_last_days(series: Sequence[dict[str, Any]], listed: Mapping[str, str | None], today: str) -> int:
    """Give each show the day of its newest episode, as far as TMDB knows it. Returns how many got another one.

    TMDB is asked for the facts of a show every few weeks only, and before its first day a show has no last one. The app
    then takes a show with an episode of this week for one that rests. TMDB's lists of episodes are asked for every week.
    A show that got no file for half a year keeps its day: nothing in it is new, and the apps need not fetch it again.
    """
    renewed, oldest = 0, (datetime.fromisoformat(today) - timedelta(days=NEW_FILE_DAYS)).date().isoformat()
    for item in series:
        changed = item.get("latestEpisodeAddedAt") or item.get("providerLastModified") or ""
        if not item["tmdbId"] or changed[:10] < oldest:
            continue
        known, first = item["lastAirDate"] or "", item["releaseDate"] or ""
        newest = max(known, listed.get(item["tmdbId"]) or "")
        if not newest and len(first) == len(today) and first <= today:
            newest = first  # it began after TMDB was asked
        if newest != known:
            item["lastAirDate"] = newest
            renewed += 1
    return renewed


def build(output: Path, cache: Path, sources: Sequence[tuple], client: TmdbClient,
          now: str, epg_dir: Path | None = None, fetch_episodes=False,
          max_episode_requests=600, timings: dict | None = None,
          tmdb_workers: int = 1, series_facts_limit: int = 0,
          episode_workers: int = 1, episode_time_budget: float = 90, waiting_time_budget: float | None = None,
          release_date_limit: int = 0, last_publish: Path | None = None,
          indian_film_requests: int = 0, file_film_requests: int = 0, show_episode_requests: int = 0,
          indian_show_requests: int = 0, first_day_requests: int = 0, own_id_requests: int = 0,
          title_name_requests: int = 0, text_requests: int = 0,
          episode_lists: Path | None = None, live_lists: Path | None = None, popular_today: bool = False) -> dict:
    build_started = time.monotonic()
    if type(tmdb_workers) is not int or not 1 <= tmdb_workers <= 3:
        raise vod.CatalogBuildError("Metadata worker count must be between 1 and 3.")
    if type(series_facts_limit) is not int or not 0 <= series_facts_limit <= 1000:
        raise vod.CatalogBuildError("Series facts refresh limit is invalid.")
    if type(release_date_limit) is not int or not 0 <= release_date_limit <= 5000:
        raise vod.CatalogBuildError("Release date check limit is invalid.")
    if type(indian_film_requests) is not int or not 0 <= indian_film_requests <= 10_000:
        raise vod.CatalogBuildError("Indian film request limit is invalid.")
    if type(file_film_requests) is not int or not 0 <= file_film_requests <= 10_000:
        raise vod.CatalogBuildError("File length request limit is invalid.")
    if type(show_episode_requests) is not int or not 0 <= show_episode_requests <= 10_000:
        raise vod.CatalogBuildError("Show episode request limit is invalid.")
    if type(indian_show_requests) is not int or not 0 <= indian_show_requests <= 10_000:
        raise vod.CatalogBuildError("Indian show request limit is invalid.")
    if type(first_day_requests) is not int or not 0 <= first_day_requests <= 10_000:
        raise vod.CatalogBuildError("First day request limit is invalid.")
    if type(own_id_requests) is not int or not 0 <= own_id_requests <= 10_000:
        raise vod.CatalogBuildError("Own ID request limit is invalid.")
    if type(title_name_requests) is not int or not 0 <= title_name_requests <= 10_000:
        raise vod.CatalogBuildError("Title name request limit is invalid.")
    if type(text_requests) is not int or not 0 <= text_requests <= 10_000:
        raise vod.CatalogBuildError("Description request limit is invalid.")
    output.mkdir(parents=True, exist_ok=True)
    if len({server_id for server_id, _source, _config in sources}) != len(sources):
        raise vod.CatalogBuildError("Each app server must be selected once.")
    if cache.resolve() == output.resolve() or output.resolve() in cache.resolve().parents:
        raise vod.CatalogBuildError("Private app caches must stay outside the publication directory.")
    reset_time = getattr(client, "reset_elapsed_budget", lambda _seconds: None)
    configured_limit = client.max_requests
    if series_facts_limit:
        # This allowance belongs to verified series facts, never a new movie
        # search or a trending refresh that could starve the reported shows.
        client.max_requests = client.stats.get("requests", 0)
    reset_time(30)
    trends = {kind: client.trending(kind) for kind in ("movie", "series")}
    client.max_requests = configured_limit
    trend_seconds = time.monotonic() - build_started
    metadata_seconds = 0
    episode_seconds = 0
    servers = []
    states = []
    # Each provider gets an independent session, cache directory and fair quota.
    # Refreshing three independent episode inventories can overlap their I/O;
    # Catalogue publication remains sequential after bounded enrichment.
    episode_elapsed = {}
    unheard, popularity = {}, {}
    if fetch_episodes and last_publish is not None and (last_publish / "index.json").is_file():
        for server_id, _source, _config in sources:
            unheard[server_id], popularity[server_id] = _published_shows(last_publish, server_id)
    waiting_time_budget = max(episode_time_budget, waiting_time_budget or 0)
    def refresh_episodes(entry, quota, spent=0.0, previous=None):
        server_id, source, config = entry
        episode_started = time.monotonic()
        session = requests.Session() if fetch_episodes and config else None
        if session:
            session.trust_env = False
        try:
            return enrich_series(source, server_id, cache / "episodes", config,
                                 session, max_requests=quota, now=now, previous=previous,
                                 deadline_seconds=max(0, episode_time_budget - spent),
                                 waiting_seconds=max(0, waiting_time_budget - spent),
                                 priority_series_ids=_priority_series_ids(source),
                                 workers=episode_workers, unheard_series_ids=unheard.get(server_id, ()),
                                 popularity=popularity.get(server_id))
        finally:
            episode_elapsed[server_id] = episode_elapsed.get(server_id, 0) + time.monotonic() - episode_started
            if session:
                session.close()

    episode_results = None
    if fetch_episodes and len(sources) > 1:
        episode_wall_started = time.monotonic()
        quota, remainder = divmod(max_episode_requests, len(sources))
        with ThreadPoolExecutor(max_workers=min(3, len(sources))) as executor:
            futures = [executor.submit(refresh_episodes, entry, quota + (position < remainder))
                       for position, entry in enumerate(sources)]
            episode_results = [future.result() for future in futures]
        # Keep unused quota useful. A second pass skips this run's freshly
        # checked rows and uses only the provider's remaining active-I/O time.
        unused = max_episode_requests - sum(stats["requests"] for _episodes, stats in episode_results)
        eligible = [position for position, (server_id, _source, config) in enumerate(sources)
                    if config and episode_results[position][1].get("budgetDeferred", 0)
                    and not episode_results[position][1].get("deadlineReached")
                    and not episode_results[position][1].get("providerRefused")
                    and episode_elapsed.get(server_id, waiting_time_budget) < (
                        waiting_time_budget if episode_results[position][1].get("waiting") else episode_time_budget)]
        for index, position in enumerate(eligible):
            if unused <= 0:
                break
            previous = episode_results[position][1]
            quota = unused // (len(eligible) - index)
            if quota <= 0:
                continue
            server_id = sources[position][0]
            episodes, stats = refresh_episodes(sources[position], quota, episode_elapsed[server_id],
                                               previous=episode_results[position])
            unused -= stats["requests"]
            stats["requests"] += previous["requests"]
            stats["cacheHits"] += previous["cacheHits"]
            stats["withoutEpisodes"] = dict(sorted((Counter(previous.get("withoutEpisodes", {}))
                                                    + Counter(stats.get("withoutEpisodes", {}))).items()))
            episode_results[position] = (episodes, stats)
        episode_seconds = time.monotonic() - episode_wall_started
    remaining = max_episode_requests
    evidence = MovieEvidenceCollector(cache / "provider-evidence",
        configs={server_id: config for server_id, _source, config in sources if config}, max_requests=0, max_seconds=0)
    resolution_queue = ResolutionQueue(cache / "resolution-queue.json", policy_version=MATCH_STRATEGY, now=now)
    prefetched = None
    prepared_groups = {}
    series_facts_summary = None
    warm_serial = tmdb_workers == 1 and callable(getattr(client, "poster_candidate", None))
    if tmdb_workers > 1 or warm_serial or series_facts_limit:
        metadata_started = time.monotonic()
        for server_id, source, config in sources:
            known = load_state(cache / f"{server_id}_inventory.json")["items"]
            for kind in ("movie", "series"):
                prepared = _prepare_catalog(server_id, kind, source, config)
                ids, pictures = _restore_dropped(prepared, known)
                if ids or pictures:
                    print(f"{server_id} {kind}: the provider dropped {ids:,} TMDB IDs and {pictures:,} pictures; "
                          "using the known ones.")
                prepared_groups[(server_id, kind)] = prepared
            del known
        groups = [{"serverId": server_id, "kind": kind, "prepared": prepared_groups[(server_id, kind)]}
                  for server_id, _source, _config in sources for kind in ("movie", "series")]
        if series_facts_limit:
            from vod_series_facts import backfill_series_facts
            candidates = [
                _matching_item(base, group["prepared"]["raw_rows"].get(base["id"], {}), "series", None)
                for group in groups if group["kind"] == "series"
                for base in group["prepared"]["normalized"]
            ]
            series_facts_summary = backfill_series_facts(candidates, client, cache, now, limit=series_facts_limit)
            # The ordinary metadata pass now consumes only verified caches.
            client.max_requests = client.stats.get("requests", 0)
        if tmdb_workers > 1:
            files = _read_files(groups, {server_id: config for server_id, _source, config in sources}, cache, last_publish,
                                episode_workers, now) if file_film_requests else None
            held = {f"{server_id}:series:{provider_id}": rows
                    for (server_id, _source, _config), (episodes, _stats) in zip(sources, episode_results or ())
                    for provider_id, rows in episodes.items()} if (
                        show_episode_requests or indian_show_requests or first_day_requests or own_id_requests
                        or title_name_requests) else None
            prefetched = _prefetch_metadata(groups, client, tmdb_workers, evidence, resolution_queue, last_publish,
                                            indian_film_requests, file_film_requests, files, show_episode_requests, held,
                                            indian_show_requests, first_day_requests, own_id_requests, title_name_requests,
                                            text_requests)
        else:
            _warm_serial_priorities(groups, client, evidence)
        del groups
        metadata_seconds += time.monotonic() - metadata_started
    tmdb_limit = client.max_requests
    groups_remaining = len(sources) * 2
    dates_left, date_seconds = release_date_limit, 0
    pictures = SharedPictures()
    tv_channels = vod_harmless_folders.read_channels(live_lists)
    today = vod_popularity.Today(now[:10]) if popular_today else None
    last_days: dict[str, str | None] = {}
    if episode_lists is not None:
        import episode_names  # which reads the published lists with this module
        listed = episode_names.load(episode_lists)
        if not listed:
            print("series: TMDB's lists of episodes were not available, so nothing was compared with them.")
        last_days = {tmdb_id: show.last_shown(now[:10]) for tmdb_id, show in listed.items()}
        if prefetched is not None and episode_results is not None:
            _drop_strange_details(sources, episode_results, prefetched.show_ids, listed)
        del listed
    if prefetched is not None and episode_results is not None:
        # A show can take pictures from a server that is built later, so every server's come first.
        for (server_id, _source, _config), (episodes, _stats) in zip(sources, episode_results):
            for provider_id, rows in episodes.items():
                content_id = f"{server_id}:series:{provider_id}"
                pictures.add(content_id, prefetched.show_ids.get(content_id), rows)
    for position, (server_id, source, config) in enumerate(sources):
        state_path = cache / f"{server_id}_inventory.json"
        state = load_state(state_path)
        episode_started = time.monotonic()
        episodes, episode_stats = (episode_results[position] if episode_results is not None else
                                  refresh_episodes((server_id, source, config), remaining // (len(sources) - position)))
        if episode_results is None:
            episode_seconds += time.monotonic() - episode_started
        remaining -= episode_stats["requests"]
        catalogs = []
        for kind in ("movie", "series"):
            # Give every server and content type a share of incremental metadata
            # work. Cached titles consume no HTTP budget. Never let server 1's
            # large library prevent later servers from being enriched.
            if prefetched is None:
                used = client.stats.get("requests", 0)
                client.max_requests = used + max(0, tmdb_limit - used) // groups_remaining
                reset_time(45)
            metadata_started = time.monotonic()
            catalogs.append(make_items(server_id, kind, source, state, prefetched or client, now, config,
                                       episodes, episode_stats["statusBySeries"], evidence,
                                       None if prefetched else resolution_queue,
                                       prepared_groups.pop((server_id, kind), None),
                                       inventory_facts=episode_stats.get("inventoryBySeries", {}),
                                       sounds=episode_stats.get("soundBySeries", {}), tv_channels=tv_channels))
            metadata_seconds += time.monotonic() - metadata_started
            groups_remaining -= 1
        client.max_requests = tmdb_limit
        movies, series = catalogs
        renewed = _renew_last_days(series, last_days, now[:10])
        print(f"{server_id} series: {renewed:,} of {len(series):,} shows had a newer episode than their facts said.")
        if release_date_limit:
            dates_started, used = time.monotonic(), client.stats["requests"]
            servers_left = len(sources) - position
            settled = settle_release_dates(movies, client, now, max_requests=dates_left // servers_left,
                                           max_seconds=max(0, RELEASE_DATE_SECONDS - date_seconds) / servers_left)
            used = client.stats["requests"] - used
            dates_left -= used
            tmdb_limit += used  # Matching keeps its own allowance.
            date_seconds += time.monotonic() - dates_started
            print(f"{server_id} movie: {settled['corrected']:,} of {settled['checked']:,} checked films came out "
                  f"well before TMDB's date; {settled['waiting']:,} still to check.")
        if today is not None:
            marked = [today.mark(kind, items) for kind, items in (("movie", movies), ("series", series))]
            print(f"{server_id}: {marked[0]:,} movies and {marked[1]:,} shows have today's popularity.")
        artwork = share_artwork(movies) + share_artwork(series)
        shared = pictures.share(series)
        print(f"{server_id} pictures: {artwork:,} posters and backgrounds now the same for every entry of a title; "
              f"{shared['filled']:,} missing episode pictures found in another entry, {shared['shared']:,} taken from one "
              f"and {shared['original']:,} moved to TMDB's own address, of {shared['episodes']:,} episodes.")
        write_episode_files(output, server_id, series, now)
        live_ids = {item["contentId"] for item in movies + series}
        state["items"] = {key: value for key, value in state["items"].items() if key in live_ids}
        state["initialized"] = True
        home = make_home(server_id, movies, series, trends, now)
        if len(gzip.compress(json_bytes(home), mtime=0)) > MAX_SHARD_BYTES:
            raise vod.CatalogBuildError("App Home feed exceeds its download size limit.")
        entry = {"serverId": server_id, "movieCount": len(movies), "seriesCount": len(series),
                 "movies": write_dataset(output, server_id, "movie", movies, now),
                 "series": write_dataset(output, server_id, "series", series, now),
                 "home": write_artifact(output, f"{server_id}_home", home, count=len(home["items"])),
                 "epg": epg_references(epg_dir, server_id),
                 "episodeRefresh": {
                     **{key: value for key, value in episode_stats.items() if key not in {"statusBySeries", "attemptedSeriesIds", "inventoryBySeries", "soundBySeries"}},
                     "statusCounts": {status: sum(value == status for value in episode_stats["statusBySeries"].values())
                                      for status in ("available", "stale", "pending", "unavailable")}}}
        vod.ensure_no_secret_reflection({"movies": movies, "series": series, "home": home}, config)
        servers.append(entry)
        states.append((state_path, state))
    index = {"schemaVersion": 1, "appName": "SkyTVPlayer", "generatedAt": now,
             "seriesMetadataVersion": SERIES_METADATA_VERSION,
             "serverCount": len(servers), "servers": servers,
             "metadata": {"provider": "TMDB", "notice": ATTRIBUTION,
                          "url": "https://www.themoviedb.org", "stats": client.stats}}
    if series_facts_summary is not None:
        index["seriesFactRefresh"] = series_facts_summary
    # Reject accidental token reflection in any public artifact, including cache
    # contents replayed from a previous run. Do not log the matched value.
    for secret in (os.environ.get("TMDB_READ_ACCESS_TOKEN"), os.environ.get("TMDB_API_KEY")):
        if secret:
            for path in output.glob("*.json*"):
                raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
                if any(token in raw for token in vod._secret_variants(secret)):
                    raise vod.CatalogBuildError("App output reflected a metadata secret.")
    # Validate the candidate index and every shard before switching the release.
    validate(output, epg_dir=epg_dir, expected_servers=[entry["serverId"] for entry in servers], index=index)
    atomic_json(output / "index.json", index)
    for path, state in states:
        atomic_json(path, state)
    if timings is not None:
        total = time.monotonic() - build_started
        timings.update(totalSeconds=round(total, 3), trendingSeconds=round(trend_seconds, 3),
                       episodeSeconds=round(episode_seconds, 3), metadataSeconds=round(metadata_seconds, 3),
                       releaseDateSeconds=round(date_seconds, 3),
                       writeAndValidationSeconds=round(max(0, total - trend_seconds - episode_seconds - metadata_seconds
                                                           - date_seconds), 3))
    return index


def _github_summary(title, values):
    destination = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if not destination:
        return
    try:
        lines = [f"### {title}", "", "| Measure | Value |", "| --- | ---: |"]
        lines.extend(f"| {key} | {value} |" for key, value in values.items()
                     if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_ ]{1,80}", key)
                     and type(value) in (int, float) and math.isfinite(value))
        with Path(destination).open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n\n")
    except OSError:
        print("WARNING: GitHub build summary could not be updated.", file=sys.stderr)


def read_artifact(output: Path, ref: Mapping[str, Any]) -> dict:
    name = ref.get("file", "")
    if not isinstance(name, str) or not ARTIFACT_NAME.fullmatch(name):
        raise vod.CatalogBuildError("App artifact file name is invalid.")
    path = output / name
    if path.is_symlink() or not path.is_file() or path.resolve().parent != output.resolve():
        raise vod.CatalogBuildError("App artifact is missing or outside its directory.")
    if path.stat().st_size != ref.get("compressedBytes") or path.stat().st_size > MAX_JSON_BYTES:
        raise vod.CatalogBuildError("App artifact size does not match.")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != ref.get("sha256") or name.split(".")[-3 if name.endswith(".gz") else -2] != ref["sha256"][:16]:
        raise vod.CatalogBuildError("App artifact SHA-256 does not match.")
    if name.endswith(".gz"):
        # Use bounded decompression even for corrupt or malicious releases.
        with gzip.open(path, "rb") as handle:
            raw = handle.read(MAX_JSON_BYTES + 1)
    else:
        raw = data
    if len(raw) > MAX_JSON_BYTES or len(raw) != ref.get("uncompressedBytes"):
        raise vod.CatalogBuildError("App artifact expanded size does not match.")
    payload = vod._strict_json_from_bytes(raw, "App artifact")
    if not isinstance(payload, dict):
        raise vod.CatalogBuildError("App artifact must be an object.")
    return payload


def published_titles(app_dir: Path, server_ids: Collection[str],
                     kinds: Sequence[str] = ("movies", "series")) -> Iterator[dict[str, Any]]:
    """Every movie and show that an app folder lists for these servers."""
    index = vod._read_bounded_json(app_dir / "index.json", vod.MAX_INDEX_BYTES, "App index")
    for server in index["servers"]:
        for kind in kinds if server["serverId"] in server_ids else ():
            for shard in read_artifact(app_dir, server[kind])["shards"]:
                yield from read_artifact(app_dir, shard)["items"]


def validate_series_metadata(item: Mapping[str, Any], generated_at: str | None = None) -> None:
    """Validate additive edition and count facts without rejecting old releases."""
    present = SERIES_METADATA_FIELDS.intersection(item)
    if not present:
        return
    if present != SERIES_METADATA_FIELDS:
        raise vod.CatalogBuildError("App series metadata fields are incomplete.")
    multilingual, complete = item["isMultilingual"], item["languageListComplete"]
    if (type(multilingual) is not bool or type(complete) is not bool
            or item["languageSource"] not in {"provider_audio", "title_suffix", "provider_multilingual", "verified_original", "unknown"}
            or (item.get("language") == "mul" and not multilingual)
            or (complete and item.get("language") == "und")
            or (multilingual and complete and len(item.get("languages", [])) < 2)):
        raise vod.CatalogBuildError("App series language evidence is invalid.")
    platforms = item["originalPlatforms"]
    if not isinstance(platforms, list) or len(platforms) > 40:
        raise vod.CatalogBuildError("App original platform list is invalid.")
    seen = set()
    for platform in platforms:
        if (not isinstance(platform, dict) or set(platform) - {"name", "type", "tmdbNetworkId"}
                or not isinstance(platform.get("name"), str) or not platform["name"].strip()
                or platform["name"] != vod.clean_text(platform["name"], 160)
                or "://" in platform["name"] or platform.get("type") not in {"streaming_service", "tv_channel", "network"}
                or ("tmdbNetworkId" in platform and (not isinstance(platform["tmdbNetworkId"], str)
                    or not re.fullmatch(r"[1-9][0-9]{0,9}", platform["tmdbNetworkId"])))):
            raise vod.CatalogBuildError("App original platform is invalid.")
        identity = (platform["name"].casefold(), platform["type"], platform.get("tmdbNetworkId"))
        if identity in seen:
            raise vod.CatalogBuildError("App original platform is duplicated.")
        seen.add(identity)
    for field, maximum in (("airedEpisodeCount", 1_000_000), ("serverEpisodeCount", 50_000)):
        value = item[field]
        if value is not None and (type(value) is not int or not 0 <= value <= maximum):
            raise vod.CatalogBuildError("App series episode count is invalid.")
    checked = item["episodeInventoryCheckedAt"]
    if (type(item["episodeInventoryComplete"]) is not bool
            or (checked is not None and (timestamp(checked) != checked or generated_at is not None and checked > generated_at))
            or (item["serverEpisodeCount"] is not None and checked is None)
            or (item["episodeInventoryComplete"] and (item["serverEpisodeCount"] is None or checked is None))):
        raise vod.CatalogBuildError("App series episode inventory evidence is invalid.")


def validate_episode_inventory(output: Path, server_id: str, item: Mapping[str, Any], generated_at: str) -> None:
    from vod_series import MAX_EPISODES_PER_SERIES, normalize_episodes
    episodes = item.get("episodes")
    files = item.get("episodeFiles")
    count = item.get("availableEpisodeCount")
    if (
        not isinstance(episodes, list) or normalize_episodes({"episodes": episodes}) != episodes
        or not isinstance(files, list) or (episodes and files)
        or isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= MAX_EPISODES_PER_SERIES
        or len(episodes) > MAX_SHARD_RECORDS
    ):
        raise vod.CatalogBuildError("App episode inventory is invalid.")
    if episodes and not fits_inline(item):
        raise vod.CatalogBuildError("App inline episode inventory exceeds its size limit.")
    total = len(episodes)
    logical_episodes = {(episode["seasonNumber"], episode["episodeNumber"]) for episode in episodes}
    seen_ids: set[str] = set()
    previous_key = None
    for reference in files:
        if not isinstance(reference, dict):
            raise vod.CatalogBuildError("App episode artifact reference is invalid.")
        shard = read_artifact(output, reference)
        rows = shard.get("items")
        if (
            reference["compressedBytes"] > MAX_SHARD_BYTES
            or shard.get("schemaVersion") != 1 or shard.get("serverId") != server_id
            or shard.get("dataset") != "vod-episodes" or shard.get("providerSeriesId") != item["id"]
            or shard.get("generatedAt") != generated_at
            or not isinstance(rows, list) or not 1 <= len(rows) <= MAX_SHARD_RECORDS
            or type(reference.get("recordCount")) is not int or type(shard.get("recordCount")) is not int
            or reference.get("recordCount") != len(rows) or shard.get("recordCount") != len(rows)
            or normalize_episodes({"episodes": rows}) != rows
        ):
            raise vod.CatalogBuildError("App episode shard identity, size, or count is invalid.")
        for episode in rows:
            if episode["id"] in seen_ids:
                raise vod.CatalogBuildError("App episode shards contain duplicate provider IDs.")
            seen_ids.add(episode["id"])
            logical_episodes.add((episode["seasonNumber"], episode["episodeNumber"]))
            key = (episode["seasonNumber"], episode["episodeNumber"], episode["id"])
            if previous_key is not None and key <= previous_key:
                raise vod.CatalogBuildError("App episode shards are out of order.")
            previous_key = key
        total += len(rows)
        if total > MAX_EPISODES_PER_SERIES:
            raise vod.CatalogBuildError("App episode inventory exceeds its item limit.")
    if total != count:
        raise vod.CatalogBuildError("App available episode count does not match its inventory.")
    validate_series_metadata(item, generated_at)
    if item.get("episodeInventoryComplete") and item["serverEpisodeCount"] != len(logical_episodes):
        raise vod.CatalogBuildError("App server episode count does not match its complete inventory.")


def validate_metadata_identity(server_id: str, kind: str, item: Mapping[str, Any]) -> None:
    """Reject known audit regressions before any release pointer is replaced."""
    correction = correction_for(server_id, kind, item)
    reviewed_id = (correction or {}).get("metadata", {}).get("tmdbId")
    matched = str(item.get("metadataMatch", "")).startswith("matched_")
    if item.get("tmdbId") and not matched and item["tmdbId"] != reviewed_id:
        raise vod.CatalogBuildError("App title contains an unverified TMDB identity.")
    if correction is None:
        return
    if item.get("tmdbId") in correction.get("rejectedTmdbIds", []):
        raise vod.CatalogBuildError("App title reintroduced a reviewed wrong-work TMDB identity.")
    if correction.get("title") and item["title"] != correction["title"]:
        raise vod.CatalogBuildError("App title lost its reviewed display-title correction.")
    for field, expected in correction["metadata"].items():
        if field == "genres":
            genre, genres = vod.normalize_genres([{"genre": expected}], "")
            if item["genre"] != genre or set(item["genres"]) - {"adult"} != set(genres) - {"adult"}:
                raise vod.CatalogBuildError("App title lost its reviewed genre correction.")
        elif item.get(field) != expected:
            raise vod.CatalogBuildError("App title lost a reviewed metadata correction.")
    if correction.get("year") and item.get("releaseDate") and item["releaseDate"][:4] != correction["year"]:
        raise vod.CatalogBuildError("App title contradicts its reviewed release year.")
    evidence = item.get("metadataEvidence", {})
    if evidence.get("method") != "reviewed_correction" or evidence.get("sourceURLs") != correction["evidenceURLs"]:
        raise vod.CatalogBuildError("App title lost its reviewed source evidence.")


def _validate_server(output: Path, metadata_version: int | None, epg_dir: Path | None, published: bool,
                     server: Mapping[str, Any]) -> None:
    """``validate`` for the lists of one server."""
    all_items = {}
    for plural in ("movies", "series"):
        manifest = read_artifact(output, server[plural])
        version = manifest.get("seriesMetadataVersion") if plural == "series" else None
        if (version is not None and (type(version) is not int or version != SERIES_METADATA_VERSION)
                or plural == "series" and metadata_version == SERIES_METADATA_VERSION and version != SERIES_METADATA_VERSION):
            raise vod.CatalogBuildError("App series metadata version is invalid.")
        if manifest.get("serverId") != server["serverId"] or manifest.get("dataset") != f"vod-{plural}" or len(manifest["shards"]) != server[plural]["recordCount"]:
            raise vod.CatalogBuildError("App dataset identity does not match.")
        count = 0
        for ref in manifest["shards"]:
            shard = read_artifact(output, ref)
            if ref["compressedBytes"] > MAX_SHARD_BYTES or shard.get("serverId") != server["serverId"] or shard.get("dataset") != f"vod-{plural}":
                raise vod.CatalogBuildError("App shard identity or size is invalid.")
            items = shard.get("items", [])
            if len(items) > MAX_SHARD_RECORDS or len(items) != ref["recordCount"] or len(items) != shard.get("recordCount"):
                raise vod.CatalogBuildError("App shard count does not match.")
            if ref.get("providerCategoryIds") != sorted({item["category"]["id"] for item in items if item["category"]["id"]}) or ref.get("languages") != sorted({language for item in items for language in item["languages"]}):
                raise vod.CatalogBuildError("App shard browse hints do not match its records.")
            for item in items:
                content_id = item["contentId"]
                kind = "movie" if plural == "movies" else "series"
                if content_id in all_items or content_id != f"{server['serverId']}:{kind}:{item['id']}":
                    raise vod.CatalogBuildError("App title identity is invalid or duplicated.")
                base = {key: item[key] for key in ("id", "title", "category", "language", "languages", "genre", "genres", "releaseDate", "adult", "tmdbId", "artwork")}
                vod._validate_catalog_item(base, label="App title")
                if not published:
                    validate_metadata_identity(server["serverId"], kind, item)
                if "service" in item and (not validate_title_service(item["service"]) or not item.get("tmdbId")):
                    raise vod.CatalogBuildError("App title service facet is invalid.")
                provider_key = "providerStreamId" if kind == "movie" else "providerSeriesId"
                if item.get(provider_key) != item["id"]:
                    raise vod.CatalogBuildError("App playback identifier does not match its catalog ID.")
                if kind == "movie":
                    extension = item.get("containerExtension")
                    if extension is not None and (not isinstance(extension, str) or not SAFE_EXTENSION.fullmatch(extension)):
                        raise vod.CatalogBuildError("App movie extension is invalid.")
                else:
                    if version == SERIES_METADATA_VERSION and not SERIES_METADATA_FIELDS <= item.keys():
                        raise vod.CatalogBuildError("App series lost its advertised metadata fields.")
                    if item.get("episodesStatus") not in {"available", "stale", "pending", "unavailable"}:
                        raise vod.CatalogBuildError("App episode status is invalid.")
                    validate_episode_inventory(output, server["serverId"], item, manifest["generatedAt"])
                all_items[content_id] = item
            count += len(items)
        expected_count = server["movieCount" if plural == "movies" else "seriesCount"]
        if count != manifest["totalRecords"] or count != expected_count:
            raise vod.CatalogBuildError("App dataset total does not match.")
    home = read_artifact(output, server["home"])
    if server["home"]["compressedBytes"] > MAX_SHARD_BYTES or home.get("serverId") != server["serverId"] or len(home["items"]) != server["home"]["recordCount"]:
        raise vod.CatalogBuildError("App Home identity does not match.")
    for content_id, preview in home["items"].items():
        if content_id not in all_items or not home_preview_matches(preview, all_items[content_id]):
            raise vod.CatalogBuildError("App Home preview does not match its catalog.")
    if "serviceCatalog" in home and home["serviceCatalog"] != {
            plural: catalog_services(item for content_id, item in all_items.items()
                                     if content_id.split(":")[1] == kind)
            for plural, kind in (("movies", "movie"), ("series", "series"))}:
        raise vod.CatalogBuildError("App service catalog does not match its records.")
    def check_rows(rows):
        for row in rows:
            for content_id in row["itemIds"]:
                if content_id not in home["items"] or home["items"][content_id]["adult"] is not False:
                    raise vod.CatalogBuildError("App Home contains an invalid discovery title.")
                item = all_items[content_id]
                if "providerSeriesId" in item and not (
                        has_series_inventory(item) if row["id"].startswith(("newEpisodes", "newSeries"))
                        else is_home_series(item)):
                    raise vod.CatalogBuildError("App Home series lacks provider episode inventory.")
                if row["id"] == "newSeries" and not recent_series_release(item, home["generatedAt"]):
                    raise vod.CatalogBuildError("App New Series lacks a recent premiere date.")
            check_rows(row.get("rows", []))
            check_rows(row.get("byLanguage", {}).values())
    check_rows(home["movieRows"] + home["seriesRows"])
    if epg_dir is not None and server["epg"] != epg_references(epg_dir, server["serverId"]):
        raise vod.CatalogBuildError("App EPG references do not match this publication.")


def validate(output: Path, *, epg_dir=None, expected_servers=vod.DEFAULT_SERVERS, index=None, published=False) -> dict:
    """Refuse lists that do not fit together or lost a reviewed correction.

    Those that an earlier build ``published`` hold the corrections of their day: one that was added since comes with the
    next title build, and must stop neither that nor the live guide.
    """
    if index is None:
        index = vod._read_bounded_json(output / "index.json", 2 * 1024 * 1024, "App index")
    if index.get("schemaVersion") != 1 or index.get("appName") != "SkyTVPlayer":
        raise vod.CatalogBuildError("App index schema is invalid.")
    if (index.get("seriesMetadataVersion") is not None
            and (type(index["seriesMetadataVersion"]) is not int or index["seriesMetadataVersion"] != SERIES_METADATA_VERSION)):
        raise vod.CatalogBuildError("App series metadata version is invalid.")
    servers = index.get("servers", [])
    if len(servers) != index.get("serverCount") or sorted(row["serverId"] for row in servers) != sorted(expected_servers):
        raise vod.CatalogBuildError("App index server set is incomplete or duplicated.")
    titles = sum(count for server in servers for count in (server.get("movieCount"), server.get("seriesCount"))
                 if type(count) is int)
    side_by_side(partial(_validate_server, output, index.get("seriesMetadataVersion"), epg_dir, published), servers,
                 worth_it=titles > MANY_TITLES)
    return {"serverCount": len(servers)}


def failure_place(error: BaseException) -> str:
    """Name the check that stopped the build: script, line and function only.

    The exception text may quote provider data or a private address, so it is
    never part of the answer. A title is named only by its published ID.
    """
    folder = Path(__file__).resolve().parent
    calls = [f"{Path(frame.filename).name}:{frame.lineno} {frame.name}"
             for frame in traceback.extract_tb(error.__traceback__)
             if Path(frame.filename).resolve().parent == folder]
    titles = [value for frame, _line in traceback.walk_tb(error.__traceback__)
              if re.fullmatch(r"server_\d+:(?:movie|series):\d+", str(value := frame.f_locals.get("content_id")))]
    return (f"{type(error).__name__} at " + " > ".join(calls[-4:] or ["unknown place"])
            + (f" for {titles[-1]}" if titles else ""))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("public/skytvplayer"))
    parser.add_argument("--cache-dir", type=Path, default=Path(".build/vod-cache"))
    parser.add_argument("--epg-dir", type=Path)
    parser.add_argument("--last-publish-dir", type=Path,
                        help="App folder of the last publish: titles that wait for a new lookup keep its details.")
    parser.add_argument("--server", action="append")
    parser.add_argument("--now-utc", default="")
    parser.add_argument("--fetch-series-details", action="store_true")
    parser.add_argument("--max-series-requests", type=int, default=600)
    parser.add_argument("--series-workers", type=int, default=1,
                        help="Provider episode-list requests in flight at once, per server.")
    parser.add_argument("--series-seconds", type=float, default=90,
                        help="Time budget for refreshing episode lists, per server.")
    parser.add_argument("--waiting-series-seconds", type=float, default=0,
                        help="Longer time budget for a server with shows that changed or that nobody could read yet.")
    parser.add_argument("--max-tmdb-requests", type=int, default=1500)
    parser.add_argument("--tmdb-workers", type=int, default=1,
                        help="Parallel metadata groups (1-3); each keeps a fixed fair request quota.")
    parser.add_argument("--series-facts-limit", type=int, default=0,
                        help="Resume bounded verified series platform/air-date facts; ordinary matching stays cache-only.")
    parser.add_argument("--release-date-limit", type=int, default=0,
                        help="Look up this many movies' releases by country and use the first public one as the date.")
    parser.add_argument("--indian-film-requests", type=int, default=0,
                        help="Find Indian films by their name in TMDB's lists, with at most this many requests.")
    parser.add_argument("--file-film-requests", type=int, default=0,
                        help="Tell movies by the length of their file: ask the providers for it, and TMDB for the films "
                             "of that name with at most this many requests.")
    parser.add_argument("--show-episode-requests", type=int, default=0,
                        help="Tell shows by the episodes that a server holds of them, with at most this many requests to "
                             "TMDB for the shows of a name.")
    parser.add_argument("--indian-show-requests", type=int, default=0,
                        help="Find Indian and Pakistani shows by their name in TMDB's lists, with at most this many requests.")
    parser.add_argument("--first-day-requests", type=int, default=0,
                        help="Find shows among all that began on the day which their server names, with at most this many "
                             "requests.")
    parser.add_argument("--own-id-requests", type=int, default=0,
                        help="Believe the ID that a server sends with a title when TMDB knows the work by that name in any "
                             "language, with at most this many requests.")
    parser.add_argument("--title-name-requests", type=int, default=0,
                        help="Ask TMDB for each name that a title without details holds, with at most this many requests.")
    parser.add_argument("--text-requests", type=int, default=0,
                        help="Look for descriptions in the language of the title where TMDB has none in English, for at most "
                             "this many works.")
    parser.add_argument("--episode-lists", type=Path, metavar="FILE",
                        help="TMDB's lists of the episodes of each show, as episode_names.py keeps them. They tell which "
                             "episodes have the details of another show.")
    parser.add_argument("--live-lists", type=Path, metavar="DIR",
                        help="The published server_N_metadata.json.gz of the live lists: a folder with the name of one of "
                             "their TV channels vouches for its titles.")
    parser.add_argument("--popular-today", action="store_true",
                        help="Read TMDB's daily files of the popularity of all films and shows, for the order of the lists.")
    parser.add_argument("--backfill-release-dates", action="append", metavar="SERVER",
                        help="Warm current-year English movie metadata caches for selected offline servers; do not publish.")
    parser.add_argument("--backfill-max-seconds", type=float, default=600)
    parser.add_argument("--resolution-report-dir", type=Path)
    parser.add_argument("--resolution-limit", type=int, default=300)
    parser.add_argument("--resolve-provider-details", action="store_true",
                        help="Collect bounded private facts for unresolved selected-server movies only.")
    parser.add_argument("--max-provider-detail-requests", type=int, default=40)
    parser.add_argument("--allow-insecure-http", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--published", action="store_true",
                        help="With --validate-only: an earlier build may have made the lists.")
    args = parser.parse_args(argv)
    # Enrichment is optional. Keep an unresponsive provider from consuming the
    # entire app publication timeout; catalog list ingestion runs separately.
    vod.REQUEST_TIMEOUT = (10, 25)
    selected = [vod.normalize_server_id(value) for value in (args.server or vod.DEFAULT_SERVERS)]
    if len(selected) != len(set(selected)):
        raise vod.CatalogBuildError("Each app server must be selected once.")
    if not 1 <= args.tmdb_workers <= 3:
        raise vod.CatalogBuildError("Metadata worker count must be between 1 and 3.")
    if not 0 <= args.series_facts_limit <= 1000:
        raise vod.CatalogBuildError("Series facts refresh limit is invalid.")
    if not 0 <= args.release_date_limit <= 5000:
        raise vod.CatalogBuildError("Release date check limit is invalid.")
    if not 0 <= args.indian_film_requests <= 10_000:
        raise vod.CatalogBuildError("Indian film request limit is invalid.")
    if not 0 <= args.file_film_requests <= 10_000:
        raise vod.CatalogBuildError("File length request limit is invalid.")
    if not 0 <= args.show_episode_requests <= 10_000:
        raise vod.CatalogBuildError("Show episode request limit is invalid.")
    if not 0 <= args.indian_show_requests <= 10_000:
        raise vod.CatalogBuildError("Indian show request limit is invalid.")
    if not 0 <= args.first_day_requests <= 10_000:
        raise vod.CatalogBuildError("First day request limit is invalid.")
    if not 0 <= args.own_id_requests <= 10_000:
        raise vod.CatalogBuildError("Own ID request limit is invalid.")
    if not 0 <= args.title_name_requests <= 10_000:
        raise vod.CatalogBuildError("Title name request limit is invalid.")
    if not 0 <= args.text_requests <= 10_000:
        raise vod.CatalogBuildError("Description request limit is invalid.")
    if not math.isfinite(args.backfill_max_seconds) or not 1 <= args.backfill_max_seconds <= 900:
        raise vod.CatalogBuildError("Release-date backfill time budget is invalid.")
    if (not 1 <= args.resolution_limit <= 1000 or not 0 <= args.max_provider_detail_requests <= 200
            or args.resolve_provider_details and not args.backfill_release_dates):
        raise vod.CatalogBuildError("Movie resolution limits or mode are invalid.")
    backfill_servers = [vod.normalize_server_id(value) for value in (args.backfill_release_dates or [])]
    if backfill_servers and (not args.input_dir or args.server or args.fetch_series_details or args.validate_only
                             or args.tmdb_workers != 1
                             or len(backfill_servers) != len(set(backfill_servers))):
        raise vod.CatalogBuildError("Release-date backfill requires only offline selected-server inputs.")
    if args.validate_only:
        validate(args.output_dir, epg_dir=args.epg_dir, expected_servers=selected, published=args.published)
        print("SkyTVPlayer publication verified.")
        return 0
    if (not 0 <= args.max_series_requests <= 10000 or not 0 <= args.max_tmdb_requests <= 20000
            or not 1 <= args.series_workers <= 16
            or not math.isfinite(args.series_seconds) or not 0 <= args.series_seconds <= 600
            or not math.isfinite(args.waiting_series_seconds) or not 0 <= args.waiting_series_seconds <= 3600):
        raise vod.CatalogBuildError("App enrichment request budgets are invalid.")
    if backfill_servers:
        if args.cache_dir.resolve() == args.output_dir.resolve() or args.output_dir.resolve() in args.cache_dir.resolve().parents:
            raise vod.CatalogBuildError("Private app caches must stay outside the publication directory.")
        offline = [(server_id, vod.load_offline_inputs(args.input_dir, server_id)) for server_id in backfill_servers]
        now = vod.generated_timestamp(args.now_utc)
        report_dir = args.resolution_report_dir or args.cache_dir.parent / "vod-resolution"
        public_root = Path(__file__).resolve().parents[1] / "public"
        if (report_dir.resolve() == args.output_dir.resolve() or args.output_dir.resolve() in report_dir.resolve().parents
                or report_dir.resolve() == public_root.resolve() or public_root.resolve() in report_dir.resolve().parents):
            raise vod.CatalogBuildError("Resolution reports must remain outside the publication directory.")
        configs = {server_id: vod.load_server_config(server_id, allow_insecure_http=args.allow_insecure_http)
                   for server_id in backfill_servers} if args.resolve_provider_details else {}
        secrets = [os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", "")]
        for config in configs.values():
            secrets.extend((config.username, config.password, config.base_url))
        queue = ResolutionQueue(args.cache_dir / "resolution-queue.json", policy_version=MATCH_STRATEGY,
                                now=now, secret_values=secrets)
        evidence = MovieEvidenceCollector(args.cache_dir / "provider-evidence", configs=configs,
            max_requests=args.max_provider_detail_requests if configs else 0,
            max_seconds=min(60, args.backfill_max_seconds), secret_values=secrets)
        client = TmdbClient(args.cache_dir / "tmdb", token=os.environ.get("TMDB_READ_ACCESS_TOKEN", ""),
                            api_key=os.environ.get("TMDB_API_KEY", ""), max_requests=args.max_tmdb_requests,
                            max_elapsed_seconds=args.backfill_max_seconds)
        client.refinement_lanes = True
        try:
            report = backfill_release_dates(offline, client, now,
                max_elapsed_seconds=args.backfill_max_seconds, queue=queue, evidence=evidence,
                report_dir=report_dir, max_due=args.resolution_limit)
        finally:
            client.close()
            evidence.close()
        print(json.dumps(report, sort_keys=True))
        _github_summary("Automatic movie metadata resolution", {
            "processed": report["processedCount"], "newlyMatchedDates": report["newlyMatchedDates"],
            "tmdbHttpAttempts": report["stats"]["requests"],
            "providerHttpAttempts": report.get("providerEvidence", {}).get("requests", 0),
            "elapsedSeconds": report["elapsedSeconds"],
            **report.get("resolution", {}).get("reasonCounts", {})})
        return 0
    sources = []
    session = requests.Session()
    session.trust_env = False
    try:
        for server_id in selected:
            config = None
            if args.input_dir:
                source = vod.load_offline_inputs(args.input_dir, server_id)
                # Workflow snapshots still use credentials solely for bounded
                # provider episode inventory refreshes, never for metadata APIs.
                if args.fetch_series_details:
                    config = vod.load_server_config(server_id, allow_insecure_http=args.allow_insecure_http)
            else:
                config = vod.load_server_config(server_id, allow_insecure_http=args.allow_insecure_http)
                source = vod.fetch_live_inputs(session, config, fetch_details=False)
            sources.append((server_id, source, config))
    finally:
        session.close()
    client = TmdbClient(args.cache_dir / "tmdb", token=os.environ.get("TMDB_READ_ACCESS_TOKEN", ""),
                        api_key=os.environ.get("TMDB_API_KEY", ""), max_requests=args.max_tmdb_requests)
    client.refinement_lanes = True
    try:
        timings = {}
        index = build(args.output_dir, args.cache_dir, sources, client,
                      vod.generated_timestamp(args.now_utc), args.epg_dir,
                      args.fetch_series_details, args.max_series_requests, timings=timings,
                      tmdb_workers=args.tmdb_workers, series_facts_limit=args.series_facts_limit,
                      episode_workers=args.series_workers, episode_time_budget=args.series_seconds,
                      waiting_time_budget=args.waiting_series_seconds,
                      release_date_limit=args.release_date_limit, last_publish=args.last_publish_dir,
                      indian_film_requests=args.indian_film_requests, file_film_requests=args.file_film_requests,
                      show_episode_requests=args.show_episode_requests, indian_show_requests=args.indian_show_requests,
                      first_day_requests=args.first_day_requests, own_id_requests=args.own_id_requests,
                      title_name_requests=args.title_name_requests, text_requests=args.text_requests,
                      episode_lists=args.episode_lists, live_lists=args.live_lists, popular_today=args.popular_today)
    finally:
        client.close()
    print(f"SkyTVPlayer: published catalogs and Home feeds for {index['serverCount']} servers.")
    print("SkyTVPlayer stage timings: " + json.dumps(timings, sort_keys=True))
    _github_summary("SkyTVPlayer catalogue stage timings", timings)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (vod.CatalogBuildError, OSError, ValueError, KeyError, TypeError) as error:
        # No raw provider or HTTP exception text can reach public build logs.
        print(f"Stopped by {failure_place(error)}", file=sys.stderr)
        print("SkyTVPlayer catalog failed validation; the release was not switched.", file=sys.stderr)
        raise SystemExit(2) from None
