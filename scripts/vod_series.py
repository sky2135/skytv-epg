"""Bounded, incremental provider episode metadata for the SKYTVPlayer catalog.

Only allowlisted metadata reaches the cache. Provider credentials and playback
URLs are deliberately absent; the app resolves an episode ID on its own account.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Collection, Mapping, Sequence
from urllib.parse import urlsplit

import requests

try:
    from . import build_vod_catalogs as vod
    from . import vod_series_sound as sound
except ImportError:
    import build_vod_catalogs as vod
    import vod_series_sound as sound


CACHE_SCHEMA = 6
SOUND_SCHEMA = 4  # The first that holds the sound.
SEASON_LIST_SCHEMA = 6  # The first of builds that read a list of seasons, see vod_series_sound.seasons.
CACHE_TTL = timedelta(days=1)
# After this many requests in a row without a usable answer, a few shows that
# were read before tell whether the provider still answers anybody.
UNANSWERED_LIMIT = 12
KNOWN_SHOWS_ASKED = 3
# A failure can be a hiccup, so each run tries this many failed shows again early.
RETRIED_SHOWS = 20
# A bare list, which tells nothing about any episode but its name, is mostly a passing fault of the server: all 90
# such shows that server 1 was asked for once more two hours later told everything. So a show is asked again in the
# next runs, until it gave so many bare lists in a row. Some servers never say more of a show.
BARE_LISTS = 3
PRIORITY, UNHEARD, CHANGED, BARE, UNREAD, KNOWN = range(6)  # the order of requests
# Among the shows nobody could read yet, those the provider added or changed in this time come before the best known.
NEW_SHOW = timedelta(days=30)
MAX_CACHE_BYTES = 8 * 1024 * 1024
MAX_EPISODES_PER_SERIES = 50_000
EPISODE_KEYS = {
    "id", "seasonNumber", "episodeNumber", "title", "containerExtension",
    "addedAt", "airDate", "overview", "durationSeconds", "stillUrl",
}
# What a server tells about an episode besides its place and its file.
EPISODE_FACTS = ("airDate", "overview", "durationSeconds", "stillUrl")
LEGACY_CACHE_KEYS = {
    "schemaVersion", "serverId", "seriesId", "sourceFingerprint", "checkedAt",
    "fetchedAt", "status", "episodes",
}
INVENTORY_KEYS = {"serverEpisodeCount", "episodeInventoryComplete", "episodeInventoryCheckedAt"}
CACHE_KEYS = LEGACY_CACHE_KEYS | INVENTORY_KEYS | {"sound", "bareLists"}


def _integer(value: Any, *, minimum: int = 0, maximum: int = 100_000) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if type(value) is int:  # Every build reads each saved episode again.
        return value if minimum <= value <= maximum else None
    text = str(value).strip()
    if not re.fullmatch(r"\d{1,12}", text):
        return None
    number = int(text)
    return number if minimum <= number <= maximum else None


def _timestamp(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    try:
        if re.fullmatch(r"\d{9,13}(?:\.\d{1,6})?", text):
            epoch = float(text)
            if epoch > 100_000_000_000:
                epoch /= 1000
            parsed = datetime.fromtimestamp(epoch, timezone.utc)
        else:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                return None
            parsed = parsed.astimezone(timezone.utc)
        if not 1970 <= parsed.year <= 2200:
            return None
        return parsed.isoformat(timespec="seconds").replace("+00:00", "Z")
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def _duration(row: Mapping[str, Any], info: Mapping[str, Any]) -> int | None:
    for source in filter(None, (info, row)):
        for key in ("durationSeconds", "duration_secs", "duration_seconds", "runtime_seconds"):
            result = _integer(source.get(key), maximum=7 * 24 * 3600)
            if result is not None:
                return result
        if not source.get("duration"):
            continue
        text = str(source["duration"]).strip()
        parts = text.split(":")
        if len(parts) in {2, 3} and all(re.fullmatch(r"\d{1,4}", part) for part in parts):
            values = [int(part) for part in parts]
            if all(number < 60 for number in values[1:]):
                seconds = sum(number * 60**position for position, number in enumerate(reversed(values)))
                if seconds <= 7 * 24 * 3600:
                    return seconds
    return None


def _episode(row: Mapping[str, Any], season_hint: Any, config: vod.ServerConfig | None) -> dict[str, Any] | None:
    """Normalize one provider row to the form that a second reading keeps.

    Publication reads every saved episode again and refuses the whole release
    when one changes. A web address removed from a description leaves a double
    space, and an image address can end in one, so a raw row is read until it
    settles. An episode that never settles is left out.
    """
    result = _episode_facts(row, season_hint, config)
    if result is None or set(row) == EPISODE_KEYS:
        return result
    for _ in range(5):
        again = _episode_facts(result, None, config)
        if again == result:
            return result
        if again is None:
            return None
        result = again
    return None


def _without_addresses(text: str) -> str:
    """Descriptive text is not a place for provider URLs or playback instructions."""
    return re.sub(r"https?://\S+", "", text, flags=re.I).strip() if "://" in text else text.strip()


def _episode_facts(row: Mapping[str, Any], season_hint: Any, config: vod.ServerConfig | None) -> dict[str, Any] | None:
    episode_id = vod.normalize_item_id(row.get("id", row.get("stream_id", row.get("episode_id"))))
    season = _integer(row.get("seasonNumber", row.get("season", row.get("season_number", season_hint))))
    number = _integer(row.get("episodeNumber", row.get("episode_num", row.get("episode_number", row.get("episode")))))
    if not episode_id or season is None or number is None:
        return None
    info = row.get("info")
    info = info if isinstance(info, Mapping) else {}
    extension = vod.clean_text(row.get("containerExtension", row.get("container_extension")), 20).casefold()
    if not re.fullmatch(r"[a-z0-9]{1,8}", extension):
        extension = None
    title = _without_addresses(vod.clean_text(row.get("title", row.get("name")), 300))
    overview = info.get("plot", info.get("overview", row.get("overview", row.get("plot"))))
    overview = _without_addresses(vod.clean_text(overview, 2000)) if overview else ""
    hostname = urlsplit(config.base_url).hostname or "" if config is not None else ""
    artwork = info.get("movie_image", info.get("still_path", info.get("cover_big", row.get("stillUrl", row.get("stream_icon")))))
    result = {
        "id": episode_id,
        "seasonNumber": season,
        "episodeNumber": number,
        "title": title or f"Episode {number}",
        "containerExtension": extension,
        "addedAt": _timestamp(row.get("addedAt", row.get("added", row.get("added_at")))),
        "airDate": vod.normalize_release_date([{"air_date": row.get("airDate")}, row, info]),
        "overview": overview or None,
        "durationSeconds": _duration(row, info),
        "stillUrl": vod.normalize_artwork_url(artwork, tmdb_size="w500", blocked_hostname=hostname),
    }
    vod.ensure_no_secret_reflection(result, config)
    if hostname and hostname.casefold() in json.dumps(result, ensure_ascii=False).casefold():
        raise vod.CatalogBuildError("Episode metadata contains a private provider hostname.")
    return result


def _normalize_inventory(detail: Any, config: vod.ServerConfig | None = None) -> tuple[list[dict[str, Any]], bool]:
    """Retain usable rows, but certify only an explicit, wholly valid inventory."""
    if not isinstance(detail, Mapping):
        return [], False
    payload = detail.get("episodes")
    complete = isinstance(payload, (Mapping, list))
    # Some panels return an HTTP 200 authentication/error envelope. An episodes
    # key in that envelope does not make an empty or partial inventory reliable.
    for key in ("error", "errors"):
        if detail.get(key):
            complete = False
    if detail.get("message") or ("info" in detail and not isinstance(detail["info"], Mapping)):
        complete = False
    if "seasons" in detail and not isinstance(detail["seasons"], (Mapping, list)):
        complete = False
    if str(detail.get("status", "")).casefold() in {"0", "false", "error", "failed", "failure", "unauthorized", "forbidden"}:
        complete = False
    for envelope in (detail, detail.get("user_info")):
        if isinstance(envelope, Mapping):
            if "auth" in envelope and str(envelope["auth"]).casefold() not in {"1", "true"}:
                complete = False
            if "success" in envelope and str(envelope["success"]).casefold() in {"0", "false"}:
                complete = False
            if str(envelope.get("status", "")).casefold() in {"expired", "disabled", "banned"}:
                complete = False
    groups = sound.seasons(payload)
    episodes: dict[str, dict[str, Any]] = {}
    seen_rows = 0
    for season_hint, rows in groups:
        if not isinstance(rows, list):
            complete = False
            continue
        for row in rows:
            seen_rows += 1
            if seen_rows > MAX_EPISODES_PER_SERIES:
                raise vod.CatalogBuildError("Series episode metadata exceeds its item limit.")
            if not isinstance(row, Mapping):
                complete = False
                continue
            item = _episode(row, season_hint, config)
            if item is None:
                complete = False
                continue
            previous = episodes.get(item["id"])
            if previous is not None and previous != item:
                raise vod.CatalogBuildError("Series contains conflicting episode IDs.")
            episodes[item["id"]] = item
    return sorted(episodes.values(), key=lambda row: (row["seasonNumber"], row["episodeNumber"], row["id"])), complete


def _tells(episode: Mapping[str, Any]) -> bool:
    return any(episode[fact] for fact in EPISODE_FACTS)


def _is_bare(episodes: list[dict[str, Any]]) -> bool:
    """Whether a list of episodes tells nothing about any of them."""
    return bool(episodes) and not any(map(_tells, episodes))


def _with_known_facts(episodes: list[dict[str, Any]], known: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The episodes of an answer, with what the server said earlier of those about which it says nothing now.

    On 26 December 2026 one show in five of server 1 came as a bare list, "Stranger Things" among them, which
    had the text and the length of all its episodes three hours before.
    """
    before = {row["id"]: row for row in known}
    return [row if _tells(row) or before.get(row["id"], {}).get("title") != row["title"]
            else dict(row, **{fact: before[row["id"]][fact] for fact in EPISODE_FACTS}) for row in episodes]


def normalize_episodes(detail: Any, config: vod.ServerConfig | None = None) -> list[dict[str, Any]]:
    """Normalize standard Xtream series details, preserving season/episode zero."""
    return _normalize_inventory(detail, config)[0]


def _inventory_facts(count: int | None = None, complete: bool = False, checked_at: str | None = None) -> dict[str, Any]:
    return {"serverEpisodeCount": count, "episodeInventoryComplete": complete, "episodeInventoryCheckedAt": checked_at}


def _episode_count(episodes: list[dict[str, Any]]) -> int:
    return len({(row["seasonNumber"], row["episodeNumber"]) for row in episodes})


def _validated_facts(value: Any, episodes: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not isinstance(value, Mapping) or not INVENTORY_KEYS <= value.keys():
        return None
    count, complete, checked_at = (value[key] for key in ("serverEpisodeCount", "episodeInventoryComplete", "episodeInventoryCheckedAt"))
    if (not isinstance(complete, bool)
            or (count is not None and (isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= MAX_EPISODES_PER_SERIES))
            or (checked_at is not None and (not isinstance(checked_at, str) or _timestamp(checked_at) != checked_at))
            or ((count is None) != (checked_at is None))
            or (complete and (count is None or count != _episode_count(episodes)))):
        return None
    return _inventory_facts(count, complete, checked_at)


def _last_modified(row: Mapping[str, Any]) -> Any:
    return row.get("last_modified", row.get("lastModified", row.get("modified", "")))


def _fingerprint(row: Mapping[str, Any]) -> str:
    return hashlib.sha256(vod.clean_text(_last_modified(row), 120).encode("utf-8")).hexdigest()


def _cache_path(cache_dir: Path, server_id: str, series_id: str) -> Path:
    folder = cache_dir / "series" / server_id
    for path in (cache_dir, cache_dir / "series", folder):
        if path.is_symlink():
            raise vod.CatalogBuildError("The episode cache cannot contain symbolic links.")
    return folder / (hashlib.sha256(series_id.encode("utf-8")).hexdigest() + ".json")


def _load_cache(path: Path, server_id: str, series_id: str, config: vod.ServerConfig | None) -> dict[str, Any] | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_CACHE_BYTES:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(value, dict)
            or (value.get("schemaVersion"), frozenset(value)) not in {
                (1, frozenset(LEGACY_CACHE_KEYS)), (2, frozenset(LEGACY_CACHE_KEYS | INVENTORY_KEYS)),
                (3, frozenset(LEGACY_CACHE_KEYS | INVENTORY_KEYS)),
                (SOUND_SCHEMA, frozenset(CACHE_KEYS - {"bareLists"})), (5, frozenset(CACHE_KEYS)),
                (CACHE_SCHEMA, frozenset(CACHE_KEYS)),
            }
            or value.get("serverId") != server_id or value.get("seriesId") != series_id
            or value.get("status") not in {"available", "stale", "unavailable"}
            or not isinstance(value.get("checkedAt"), str)
            or _timestamp(value.get("checkedAt")) != value.get("checkedAt")
            or (value.get("fetchedAt") is not None and (
                not isinstance(value["fetchedAt"], str)
                or _timestamp(value["fetchedAt"]) != value["fetchedAt"]
            ))
            or not isinstance(value.get("sourceFingerprint"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", value["sourceFingerprint"])
            or not isinstance(value.get("episodes"), list)
            or any(not isinstance(row, dict) or set(row) != EPISODE_KEYS for row in value["episodes"])
            or not sound.is_valid(value.get("sound"))
            or type(value.get("bareLists", 0)) is not int or value.get("bareLists", 0) < 0
        ):
            return None
        episodes = normalize_episodes({"episodes": value["episodes"]}, config)
        if episodes != value["episodes"]:
            return None
        if value["status"] in {"available", "stale"} and not episodes:
            return None
        facts = _inventory_facts() if value["schemaVersion"] == 1 else _validated_facts(value, episodes)
        if facts is None or (value["status"] == "stale" and facts["episodeInventoryComplete"]):
            return None
        if facts["episodeInventoryComplete"] and value["fetchedAt"] != facts["episodeInventoryCheckedAt"]:
            return None
        if (value["schemaVersion"] < SEASON_LIST_SCHEMA and value["status"] == "unavailable"
                and not facts["episodeInventoryComplete"]):
            # Older builds wrote this for a show whose seasons came as a list, and the
            # oldest for every show when the provider answered nobody. It says nothing
            # about the show, so its turn comes like that of one nobody asked for yet.
            return None
        return dict(value, sound=value.get("sound"), bareLists=value.get("bareLists", int(_is_bare(episodes))), **facts)
    except (OSError, ValueError, TypeError, vod.CatalogBuildError):
        return None


def _write_cache(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise vod.CatalogBuildError("The episode cache cannot contain symbolic links.")
    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(payload) > MAX_CACHE_BYTES:
        # The optional cache has a tighter bound than the sharded app export.
        # Preserve this run's normalized inventory even when it cannot be cached.
        return
    descriptor, temporary = tempfile.mkstemp(prefix=".episodes-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


# Why a show was asked for in vain. The index with these words is public, so nothing of an error's own text goes in.
FAILURES = (("too large", "tooLarge"), ("size limit", "sizeLimit"), ("item limit", "tooManyEpisodes"),
            ("conflicting episode", "conflictingIds"), ("were rejected", "refused"), ("returned HTTP", "httpError"),
            ("not valid UTF-8 JSON", "notJson"), ("request failed", "noAnswer"), ("download failed", "noAnswer"))


def _why_nothing(error: Exception | None, complete: bool) -> str:
    if error is None:
        return "empty" if complete else "unclear"
    return next((word for words, word in FAILURES if words in str(error)), "other")


class _LockedDownloadBudget(vod.DownloadBudget):
    """The shared provider byte budget, safe for concurrent requests."""

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()

    def consume(self, amount: int, server_id: str) -> None:
        with self._lock:
            super().consume(amount, server_id)


def enrich_series(
    source: dict[str, Any],
    server_id: str,
    cache_dir: Path,
    config: vod.ServerConfig | None = None,
    session: requests.Session | None = None,
    max_requests: int = 600,
    now: str = "",
    deadline_seconds: float = 90,
    previous: tuple[Mapping[str, Any], Mapping[str, Any]] | None = None,
    priority_series_ids: Sequence[str] = (),
    workers: int = 1,
    unheard_series_ids: Collection[str] = (),
    waiting_seconds: float | None = None,
    popularity: Mapping[str, float] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Return episodes and per-series availability using a bounded request budget.

    ``workers`` provider requests may be in flight at once; results are
    stored in the caller's thread in completion order.

    Explicit priorities come first, then once the ``unheard_series_ids``, whose
    language only their sound can settle, changed inventories and those that came
    as a bare list. Shows without episodes follow: those of the last 30 days, the
    newest provider change first, and then by their ``popularity``. The oldest
    inventories come last. Asking for these ends after ``deadline_seconds``; for
    all others it goes on for ``waiting_seconds``, because they wait for
    something. Failed attempts are timestamped: a few are tried again early in
    each run, and the others wait behind the shows nobody asked for yet, so the
    same failing titles cannot consume every later run's request budget. When
    the provider answers nobody, that is no failed attempt: the run stops
    asking, says ``providerRefused`` and leaves every show as it was.
    Cached episodes survive transient errors with an explicit ``stale`` status.
    A supplemental pass over the same source can retain its predecessor's
    validated inventories and attempts even when an optional cache was too big.
    """
    server_id = vod.normalize_server_id(server_id)
    if config is not None and vod.normalize_server_id(config.server_id) != server_id:
        raise vod.CatalogBuildError("The episode provider configuration has the wrong server ID.")
    if isinstance(max_requests, bool) or not isinstance(max_requests, int) or max_requests < 0:
        raise vod.CatalogBuildError("The series request limit must be a non-negative integer.")
    if isinstance(deadline_seconds, bool) or not isinstance(deadline_seconds, (int, float)) or not math.isfinite(deadline_seconds) or deadline_seconds < 0:
        raise vod.CatalogBuildError("The series time limit must be a finite non-negative number.")
    waiting_seconds = deadline_seconds if waiting_seconds is None else waiting_seconds
    if isinstance(waiting_seconds, bool) or not isinstance(waiting_seconds, (int, float)) or not math.isfinite(waiting_seconds) or waiting_seconds < 0:
        raise vod.CatalogBuildError("The time limit for waiting series must be a finite non-negative number.")
    if not isinstance(priority_series_ids, (tuple, list, set, frozenset)) or len(priority_series_ids) > 1000:
        raise vod.CatalogBuildError("Series priorities must be a bounded collection of identifiers.")
    priorities = {identifier for value in priority_series_ids if (identifier := vod.normalize_item_id(value))}
    started = time.monotonic()
    timestamp = vod.generated_timestamp(now)
    current = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    rows = vod.normalize_rows(source.get("get_series", []), f"{server_id} series")
    details = vod.normalize_detail_map(source.get("series_details", {}), kind="series", label=f"{server_id} series details")
    prior_episodes, prior_statuses, prior_attempted, prior_inventory, prior_sounds = {}, {}, set(), {}, {}
    if (isinstance(previous, tuple) and len(previous) == 2
            and isinstance(previous[0], Mapping) and isinstance(previous[1], Mapping)):
        prior_episodes = previous[0]
        statuses_value = previous[1].get("statusBySeries")
        prior_statuses = statuses_value if isinstance(statuses_value, Mapping) else {}
        inventory_value = previous[1].get("inventoryBySeries")
        prior_inventory = inventory_value if isinstance(inventory_value, Mapping) else {}
        sounds_value = previous[1].get("soundBySeries")
        prior_sounds = sounds_value if isinstance(sounds_value, Mapping) else {}
        attempted_value = previous[1].get("attemptedSeriesIds")
        if isinstance(attempted_value, list):
            # A real first pass cannot attempt more series than its source has.
            # Ignore excess/foreign identifiers rather than expanding work.
            current_ids = {vod.normalize_item_id(row.get("series_id", row.get("id"))) for row in rows}
            prior_attempted = {value for value in attempted_value[:len(rows)]
                               if isinstance(value, str) and value in current_ids}
    result: dict[str, list[dict[str, Any]]] = {}
    statuses: dict[str, str] = {}
    inventories: dict[str, dict[str, Any]] = {}
    sounds: dict[str, dict[str, Any] | None] = {}
    queue: list[tuple[int, str, tuple[float, ...], str, dict[str, Any] | None, Path, str]] = []
    read_before: list[tuple[str, str]] = []
    requests_used = 0
    cache_hits = 0
    deadline_reached = False
    provider_refused = False
    attempted_series_ids = []
    without_episodes: Counter[str] = Counter()

    def retain_inventory(series_id: str) -> None:
        old = inventories[series_id]
        inventories[series_id] = (
            _inventory_facts(old["serverEpisodeCount"], False, old["episodeInventoryCheckedAt"])
            if result[series_id] else _inventory_facts()
        )

    def store_inventory(series_id, episodes, complete, heard, cached, path, fingerprint):
        sounds[series_id] = heard or sounds[series_id]
        bare_lists = cached["bareLists"] if cached is not None else 0
        if episodes or complete:
            bare_lists = bare_lists + 1 if _is_bare(episodes) else 0
        episodes = _with_known_facts(episodes, result[series_id])
        fetched_at = cached.get("fetchedAt") if cached is not None else inventories[series_id]["episodeInventoryCheckedAt"]
        if complete:
            result[series_id] = episodes
            statuses[series_id] = "available" if episodes else "unavailable"
            inventories[series_id] = _inventory_facts(_episode_count(episodes), True, timestamp)
            fetched_at = timestamp
        elif episodes:
            had_episodes = bool(result[series_id])
            # A partially invalid response must not delete validated old rows.
            merged = {row["id"]: row for row in result[series_id]}
            merged.update((row["id"], row) for row in episodes)
            if len(merged) <= MAX_EPISODES_PER_SERIES:
                result[series_id] = sorted(merged.values(), key=lambda row: (row["seasonNumber"], row["episodeNumber"], row["id"]))
            statuses[series_id] = "stale" if had_episodes else "available"
            retain_inventory(series_id)
            fetched_at = timestamp
        else:
            statuses[series_id] = "stale" if result[series_id] else "unavailable"
            retain_inventory(series_id)
        _write_cache(path, {
            "schemaVersion": CACHE_SCHEMA, "serverId": server_id, "seriesId": series_id,
            "sourceFingerprint": fingerprint, "checkedAt": timestamp, "fetchedAt": fetched_at,
            "status": statuses[series_id], "episodes": result[series_id], "sound": sounds[series_id],
            "bareLists": bare_lists, **inventories[series_id],
        })

    for row in rows:
        series_id = vod.normalize_item_id(row.get("series_id", row.get("id")))
        if not series_id or series_id in statuses:
            continue
        prior_status = prior_statuses.get(series_id)
        prior_sound = prior_sounds.get(series_id)
        sounds[series_id] = prior_sound if sound.is_valid(prior_sound) else None
        prior_rows, prior_facts = None, _inventory_facts()
        if isinstance(prior_status, str) and prior_status in {"available", "stale", "unavailable"}:
            prior_rows = prior_episodes.get(series_id)
            if isinstance(prior_rows, list) and len(prior_rows) <= MAX_EPISODES_PER_SERIES:
                try:
                    normalized = normalize_episodes({"episodes": prior_rows}, config)
                except (ValueError, TypeError, vod.CatalogBuildError):
                    normalized = None
                if (normalized is not None and normalized == prior_rows
                        and (bool(normalized) if prior_status in {"available", "stale"} else not normalized)):
                    prior_rows = normalized
                    prior_facts = _validated_facts(prior_inventory.get(series_id), normalized) or _inventory_facts()
                    if prior_status == "stale":
                        prior_facts["episodeInventoryComplete"] = False
                    if prior_status == "available" or series_id in prior_attempted:
                        result[series_id] = normalized
                        statuses[series_id] = prior_status
                        inventories[series_id] = prior_facts
                        continue
                else:
                    prior_rows = None
            else:
                prior_rows = None
        path = _cache_path(Path(cache_dir), server_id, series_id)
        fingerprint = _fingerprint(row)
        cached = _load_cache(path, server_id, series_id, config)
        if cached is not None:
            sounds[series_id] = cached["sound"] or sounds[series_id]
        episodes = list(cached["episodes"]) if cached is not None else (prior_rows or [])
        result[series_id] = episodes
        inventories[series_id] = (
            {key: cached[key] for key in INVENTORY_KEYS} if cached is not None else prior_facts
        )
        if series_id in details:
            normalized, complete = _normalize_inventory(details[series_id], config)
            if normalized or complete:
                store_inventory(series_id, normalized, complete, sound.read(details[series_id]), cached, path, fingerprint)
                continue
        if cached is not None and episodes:
            read_before.append((cached["fetchedAt"] or "", series_id))
        checked_at = cached["checkedAt"] if cached is not None else ""
        age = current - datetime.fromisoformat(checked_at.replace("Z", "+00:00")) if checked_at else None
        changed = cached is not None and cached["sourceFingerprint"] != fingerprint
        # Caches of older builds hold no sound, so such a show was never asked for it.
        unheard = series_id in unheard_series_ids and (cached is None or cached["schemaVersion"] < SOUND_SCHEMA)
        bare = cached is not None and 0 < cached["bareLists"] < BARE_LISTS
        fresh = (cached is not None and not changed and series_id not in priorities and not unheard and not bare
                 and age is not None and timedelta(0) <= age < CACHE_TTL)
        if fresh:
            statuses[series_id] = cached["status"]
            cache_hits += 1
            continue
        # What gave nothing last time keeps that mark until the provider changes it or answers.
        gave_nothing = cached is not None and not changed and cached["status"] == "unavailable"
        statuses[series_id] = "stale" if episodes else ("unavailable" if gave_nothing else "pending")
        retain_inventory(series_id)
        # Priorities explicitly refresh even a fresh cache. Changed provider
        # fingerprints come next. A show nobody could read yet gains more from
        # a request than one whose provider entry has not changed since. A bare
        # list was read for nothing, so its show doesn't lose its turn.
        unread = cached is None or not episodes and not cached["episodeInventoryComplete"]
        rank = (PRIORITY if series_id in priorities else UNHEARD if unheard else CHANGED if changed
                else BARE if bare else UNREAD if unread else KNOWN)
        modified = _timestamp(_last_modified(row))
        newest_first = -datetime.fromisoformat(modified.replace("Z", "+00:00")).timestamp() if modified else 0.0
        place = (newest_first,)
        if rank == UNREAD:
            is_new = -newest_first >= (current - NEW_SHOW).timestamp()
            place = (0.0, newest_first) if is_new else (1.0, -float((popularity or {}).get(series_id) or 0), newest_first)
        queue.append((rank, checked_at, place, series_id, cached, path, fingerprint))
    if session is not None and config is not None:
        if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 16:
            raise vod.CatalogBuildError("The series worker count must be from 1 to 16.")
        budget = _LockedDownloadBudget()

        def fetch(series_id: str) -> tuple[list[dict[str, Any]], bool, dict[str, Any] | None, Exception | None]:
            try:
                detail = vod.request_panel_json(session, config, "get_series_info", item_id=series_id, maximum_bytes=vod.MAX_DETAIL_RESPONSE_BYTES, budget=budget)
                return *_normalize_inventory(detail, config), sound.read(detail), None
            except (vod.CatalogBuildError, requests.RequestException) as error:
                return [], False, None, error

        def record_unanswered() -> None:
            for series_id, *place in unanswered:
                store_inventory(series_id, [], False, None, *place)
            unanswered.clear()

        failed_before = sorted((entry[:4] for entry in queue if entry[0] == UNREAD and entry[1]))
        retried = {series_id for *_, series_id in failed_before[:RETRIED_SHOWS]}
        pending_queue = iter(sorted(queue, key=lambda entry: (CHANGED if entry[3] in retried else entry[0], *entry[1:4])))
        known_shows = [series_id for _, series_id in sorted(read_before, reverse=True)[:KNOWN_SHOWS_ASKED]]
        # Shows whose request brought nothing since the last usable answer. They
        # may be at fault, or the provider answers nobody.
        unanswered: list[tuple[str, Any, Path, str]] = []
        with ThreadPoolExecutor(max_workers=workers) as executor:
            in_flight: dict[Any, tuple[str, Any, Path, str]] = {}
            exhausted = size_limit_reached = False
            while True:
                while not exhausted and len(in_flight) < workers and len(unanswered) < UNANSWERED_LIMIT:
                    entry = next(pending_queue, None) if requests_used < max_requests else None
                    if entry is None:
                        exhausted = True
                        break
                    rank, _, _, series_id, cached, path, fingerprint = entry
                    if time.monotonic() - started >= (deadline_seconds if rank == KNOWN else waiting_seconds):
                        deadline_reached = exhausted = True
                        break
                    requests_used += 1
                    attempted_series_ids.append(series_id)
                    in_flight[executor.submit(fetch, series_id)] = (series_id, cached, path, fingerprint)
                if in_flight:
                    done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
                    for future in done:
                        series_id, cached, path, fingerprint = in_flight.pop(future)
                        episodes, complete, heard, error = future.result()
                        nothing = "" if episodes else _why_nothing(error, complete)
                        if nothing:
                            without_episodes[nothing] += 1
                        if nothing == "sizeLimit":
                            # The limit is this build's own. It says nothing about the
                            # show or the provider, so the show keeps its turn.
                            attempted_series_ids.remove(series_id)
                            exhausted = size_limit_reached = True
                        elif episodes or complete:
                            record_unanswered()  # The provider answers, so those failures were theirs.
                            store_inventory(series_id, episodes, complete, heard, cached, path, fingerprint)
                        else:
                            unanswered.append((series_id, cached, path, fingerprint))
                    continue
                if unanswered and not size_limit_reached:
                    streak = len(unanswered)
                    requests_used += len(known_shows)
                    answers = any(episodes or complete for episodes, complete, *_rest in executor.map(fetch, known_shows))
                    if answers or not known_shows:
                        record_unanswered()
                    provider_refused = not answers and (bool(known_shows) or streak >= UNANSWERED_LIMIT)
                if exhausted or provider_refused:
                    break
    if provider_refused:
        print(f"WARNING: {server_id}: the provider stopped answering requests for episodes; "
              "the remaining shows wait for the next run.", file=sys.stderr)
    return result, {"requests": requests_used, "cacheHits": cache_hits, "statusBySeries": statuses,
                    "budgetDeferred": len(queue) - len(attempted_series_ids), "deadlineReached": deadline_reached,
                    "waiting": len({entry[3] for entry in queue if entry[0] != KNOWN}.difference(attempted_series_ids)),
                    "providerRefused": provider_refused, "withoutEpisodes": dict(sorted(without_episodes.items())),
                    "attemptedSeriesIds": attempted_series_ids, "inventoryBySeries": inventories,
                    "soundBySeries": {series_id: heard for series_id, heard in sounds.items() if heard}}
