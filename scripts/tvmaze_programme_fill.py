#!/usr/bin/env python3
"""Fill empty programme details from TVmaze's public broadcast schedule.

TVmaze's public schedule (https://www.tvmaze.com/api) lists the TV episodes
airing in a country on a given day. A guide programme is filled only when:

* its schedule is a real guide (never a channel-derived placeholder),
* its channel identity matches exactly one TVmaze network of the same country
  (UK, US, Canada or India) by normalized name,
* its start time is within five minutes of the TVmaze airstamp, and
* its title equals the TVmaze show name after normalization,

and when that combination identifies exactly one TVmaze episode, which in turn
matches only that programme start on that channel. Only empty fields are
filled; source-supplied text, numbering, artwork, genres and dates always win.
Every filled programme carries a CC BY-SA 4.0 attribution to TVmaze.

TVmaze data license: https://creativecommons.org/licenses/by-sa/4.0/
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence
from urllib.parse import urlparse

try:
    from .epg_programme_details import details_json, parse_details_json
except ImportError:  # pragma: no cover - script execution path
    from epg_programme_details import details_json, parse_details_json


SCHEMA = "skytv-tvmaze-schedule-v1"
API_URL = "https://api.tvmaze.com/schedule"
COUNTRIES = ("GB", "US", "CA", "IN")
# EPG ID suffixes used by the guide sources for the supported markets.
EPG_SUFFIX_COUNTRIES = {"uk": "GB", "gb": "GB", "us": "US", "ca": "CA", "in": "IN"}
COUNTRY_NAME_TOKENS = {
    "GB": {"uk", "gb"},
    "US": {"us", "usa"},
    "CA": {"ca", "can", "canada"},
    "IN": {"in", "ind", "india"},
}
QUALITY_TOKENS = {"hd", "fhd", "uhd", "sd", "4k", "hq"}
START_TOLERANCE_SECONDS = 300
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_ENTRIES_PER_FILE = 25_000
MAX_DESCRIPTION_CHARS = 2_000
MAX_CATEGORY_VALUES = 64
REQUEST_SPACING_SECONDS = 0.6
REQUEST_TIMEOUT_SECONDS = 30
USER_AGENT = "skytv-epg-guide-builder (+https://github.com/sky2135/skytv-epg)"

ATTRIBUTION_SOURCE = "TVmaze"
ATTRIBUTION_LICENSE = "CC BY-SA 4.0"
ATTRIBUTION_LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
XMLTV_ATTRIBUTION_TEXT = "Episode details from TVmaze (tvmaze.com), CC BY-SA 4.0."
FILLABLE_FIELDS = ("subtitle", "episode", "description", "icon", "categories", "date")
# Fields that are also written to the XMLTV output and therefore need a
# visible attribution there.
XMLTV_VISIBLE_FIELDS = frozenset({"subtitle", "description", "categories"})

_GENERIC_EPISODE_NAME_RE = re.compile(
    r"^(?:episode|ep|chapter|part|show|programme|program)\s*#?\s*\d+$|^(?:tba|tbd|tbc)$",
    re.IGNORECASE,
)
_PLACEHOLDER_TITLE_RE = re.compile(r"^\s*schedule\s+unavailable\b", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]*>")
_TOKEN_RE = re.compile(r"[^\w]+", re.UNICODE)


class TvmazeError(RuntimeError):
    """A safe, data-free error about the TVmaze schedule cache."""


@dataclass(frozen=True)
class TvmazeEpisode:
    episode_id: int
    url: str
    name: str
    season: int | None
    number: int | None
    airdate: str
    airstamp: int
    summary: str
    image: str
    show_id: int
    show_name: str
    show_genres: tuple[str, ...]
    show_summary: str
    show_image: str
    network_id: int
    network_name: str
    country: str


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------

def _clean_text(value: object, maximum: int = 300) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\x00", " ")).strip()[:maximum]


def _tokens(value: object) -> list[str]:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = text.replace("&", " and ").replace("+", " plus ")
    return [token for token in _TOKEN_RE.split(text) if token and token != "_"]


def normalize_title(value: object) -> str:
    """Exact-comparison key for programme titles and show names."""
    return "".join(_tokens(value))


def normalize_channel_name(value: object, country: str) -> str:
    """Comparison key for a channel/network name within one country."""
    tokens = _tokens(value)
    removable = QUALITY_TOKENS | COUNTRY_NAME_TOKENS.get(country, set())
    while tokens and tokens[-1] in removable:
        tokens.pop()
    if tokens and tokens[0] == "the":
        tokens.pop(0)
    return "".join(tokens)


def epg_id_country_and_stem(epg_id: str) -> tuple[str, str]:
    """Return (country, name stem) for IDs such as ``BBC.One.HD.uk``."""
    text = str(epg_id or "").strip()
    if "." not in text:
        return "", ""
    stem, suffix = text.rsplit(".", 1)
    country = EPG_SUFFIX_COUNTRIES.get(suffix.casefold(), "")
    if not country or not stem:
        return "", ""
    if "dummy" in (token.casefold() for token in re.split(r"[^A-Za-z0-9]+", stem)):
        return "", ""
    return country, stem


def _strip_html(value: object) -> str:
    text = _TAG_RE.sub(" ", str(value or ""))
    return _clean_text(html.unescape(text), MAX_DESCRIPTION_CHARS)


def _public_https_url(value: object, *, hosts: Iterable[str]) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 2_000:
        return ""
    try:
        parsed = urlparse(text)
    except ValueError:
        return ""
    allowed = tuple(hosts)
    host = (parsed.hostname or "").casefold()
    if (parsed.scheme != "https" or not host or parsed.username or parsed.password
            or parsed.query or parsed.fragment
            or not any(host == item or host.endswith("." + item) for item in allowed)):
        return ""
    return text


def _image_url(value: object) -> str:
    if not isinstance(value, Mapping):
        return ""
    for key in ("original", "medium"):
        url = _public_https_url(value.get(key), hosts=("tvmaze.com",))
        if url:
            return url
    return ""


def _parse_airstamp(value: object) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return int(parsed.timestamp())


def _positive_int(value: object, maximum: int = 100_000) -> int | None:
    return value if type(value) is int and 0 < value < maximum else None


def _identifier(value: object) -> int | None:
    return _positive_int(value, 10**12)


# ---------------------------------------------------------------------------
# Reduced, validated schedule records
# ---------------------------------------------------------------------------

def reduce_schedule_item(item: object, country: str) -> dict[str, Any] | None:
    """Keep only the fields used for matching/filling, in a bounded shape."""
    if not isinstance(item, Mapping):
        return None
    show = item.get("show")
    if not isinstance(show, Mapping):
        return None
    network = show.get("network")
    if not isinstance(network, Mapping):
        return None
    network_country = network.get("country")
    country_code = (network_country or {}).get("code") if isinstance(network_country, Mapping) else None
    if country_code != country:
        return None
    episode_id = _identifier(item.get("id"))
    show_id = _identifier(show.get("id"))
    network_id = _identifier(network.get("id"))
    airstamp = _parse_airstamp(item.get("airstamp"))
    show_name = _clean_text(show.get("name"))
    network_name = _clean_text(network.get("name"))
    if None in (episode_id, show_id, network_id, airstamp) or not show_name or not network_name:
        return None
    genres = show.get("genres")
    airdate = str(item.get("airdate") or "")
    return {
        "id": episode_id,
        "url": _public_https_url(item.get("url"), hosts=("tvmaze.com",)),
        "name": _clean_text(item.get("name")),
        "season": _positive_int(item.get("season")),
        "number": _positive_int(item.get("number")),
        "airdate": airdate if re.fullmatch(r"\d{4}-\d{2}-\d{2}", airdate) else "",
        "airstamp": airstamp,
        "summary": _strip_html(item.get("summary")),
        "image": _image_url(item.get("image")),
        "show": {
            "id": show_id,
            "name": show_name,
            "genres": [
                _clean_text(genre, 100) for genre in genres[:MAX_CATEGORY_VALUES]
                if isinstance(genre, str) and _clean_text(genre, 100)
            ] if isinstance(genres, list) else [],
            "summary": _strip_html(show.get("summary")),
            "image": _image_url(show.get("image")),
            "network": {"id": network_id, "name": network_name, "country": country},
        },
    }


def _episode_from_record(record: Mapping[str, Any]) -> TvmazeEpisode:
    show = record["show"]
    network = show["network"]
    return TvmazeEpisode(
        episode_id=record["id"], url=record["url"], name=record["name"],
        season=record["season"], number=record["number"], airdate=record["airdate"],
        airstamp=record["airstamp"], summary=record["summary"], image=record["image"],
        show_id=show["id"], show_name=show["name"], show_genres=tuple(show["genres"]),
        show_summary=show["summary"], show_image=show["image"],
        network_id=network["id"], network_name=network["name"], country=network["country"],
    )


def _validated_record(record: object) -> Mapping[str, Any]:
    """Re-validate a cached record so a tampered cache cannot inject data."""
    if not isinstance(record, Mapping):
        raise TvmazeError("TVmaze cache record is invalid.")
    show = record.get("show")
    network = show.get("network") if isinstance(show, Mapping) else None
    if not isinstance(show, Mapping) or not isinstance(network, Mapping):
        raise TvmazeError("TVmaze cache record is invalid.")
    country = network.get("country")
    rebuilt = reduce_schedule_item({
        "id": record.get("id"), "url": record.get("url"), "name": record.get("name"),
        "season": record.get("season"), "number": record.get("number"),
        "airdate": record.get("airdate"),
        "airstamp": datetime.fromtimestamp(record["airstamp"], tz=timezone.utc).isoformat()
        if type(record.get("airstamp")) is int else None,
        "summary": html.escape(str(record.get("summary") or ""), quote=False),
        "image": {"original": record.get("image")},
        "show": {
            "id": show.get("id"), "name": show.get("name"), "genres": show.get("genres"),
            "summary": html.escape(str(show.get("summary") or ""), quote=False),
            "image": {"original": show.get("image")},
            "network": {"id": network.get("id"), "name": network.get("name"),
                        "country": {"code": country}},
        },
    }, str(country))
    if rebuilt is None or country not in COUNTRIES:
        raise TvmazeError("TVmaze cache record is invalid.")
    return rebuilt


# ---------------------------------------------------------------------------
# Fetch and cache
# ---------------------------------------------------------------------------

def schedule_dates(start_epoch: int, end_epoch: int) -> list[str]:
    """Local schedule dates to request; one day of slack covers time zones."""
    first = datetime.fromtimestamp(start_epoch, tz=timezone.utc).date() - timedelta(days=1)
    last = datetime.fromtimestamp(end_epoch, tz=timezone.utc).date()
    days = (last - first).days
    if days < 0 or days > 15:
        raise TvmazeError("TVmaze schedule window must be 0..14 days.")
    return [(first + timedelta(days=offset)).isoformat() for offset in range(days + 1)]


def _write_json_atomic(path: Path, payload: Any) -> bytes:
    data = (json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=path.name, dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as output:
            output.write(data)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return data


def fetch_schedules(
    destination: Path,
    *,
    start_epoch: int,
    end_epoch: int,
    countries: Sequence[str] = COUNTRIES,
    session: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Download the public schedule for each country/date into ``destination``.

    A failed country/date is recorded and skipped; the manifest is written last
    so a missing manifest always means "no usable TVmaze data".
    """
    if session is None:
        import requests

        session = requests.Session()
    destination.mkdir(parents=True, exist_ok=True)
    files: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    first_request = True
    for country in countries:
        if country not in COUNTRIES:
            raise TvmazeError(f"Unsupported TVmaze country {country!r}.")
        for day in schedule_dates(start_epoch, end_epoch):
            payload: Any = None
            result = "request error"
            for attempt in range(4):
                if not first_request:
                    sleep(REQUEST_SPACING_SECONDS * (1 + attempt * 4))
                first_request = False
                try:
                    response = session.get(
                        API_URL, params={"country": country, "date": day},
                        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                        timeout=REQUEST_TIMEOUT_SECONDS,
                    )
                except Exception:  # noqa: BLE001 - network errors are retried
                    result = "request error"
                    continue
                status = int(getattr(response, "status_code", 0) or 0)
                if status == 429 or status >= 500:
                    result = f"HTTP {status}"
                    continue
                if status != 200:
                    result = f"HTTP {status}"
                    break
                content = getattr(response, "content", b"") or b""
                if len(content) > MAX_FILE_BYTES:
                    result = "oversized response"
                    break
                try:
                    payload = json.loads(content)
                except ValueError:
                    result = "invalid JSON"
                    break
                break
            if not isinstance(payload, list):
                failures.append({"country": country, "date": day, "result": result})
                continue
            records = [record for record in (reduce_schedule_item(item, country)
                                             for item in payload[:MAX_ENTRIES_PER_FILE]) if record]
            name = f"{country}-{day}.json"
            data = _write_json_atomic(destination / name, records)
            files.append({"file": name, "country": country, "date": day,
                          "entries": len(records), "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {
        "schema": SCHEMA,
        "source": API_URL,
        "fetchedAt": int(now()),
        "windowStart": int(start_epoch),
        "windowEnd": int(end_epoch),
        "countries": list(countries),
        "files": files,
        "failures": failures,
        "attribution": attribution_summary(),
    }
    _write_json_atomic(destination / "manifest.json", manifest)
    return manifest


def load_schedules(directory: Path | None) -> tuple[list[TvmazeEpisode], dict[str, Any]]:
    """Load and verify a cached schedule directory.

    Returns no episodes (and a disclosed status) when the cache is absent or
    fails verification; the guide build then proceeds without TVmaze data.
    """
    if directory is None:
        return [], {"status": "disabled"}
    manifest_path = Path(directory) / "manifest.json"
    if not manifest_path.is_file():
        return [], {"status": "unavailable", "reason": "no schedule manifest"}
    try:
        if manifest_path.stat().st_size > 1024 * 1024:
            raise TvmazeError("TVmaze manifest is oversized.")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
            raise TvmazeError("TVmaze manifest schema is unsupported.")
        files = manifest.get("files")
        if not isinstance(files, list):
            raise TvmazeError("TVmaze manifest file list is invalid.")
        episodes: dict[int, TvmazeEpisode] = {}
        for entry in files:
            if not isinstance(entry, dict) or not re.fullmatch(
                    r"(?:GB|US|CA|IN)-\d{4}-\d{2}-\d{2}\.json", str(entry.get("file", ""))):
                raise TvmazeError("TVmaze manifest file entry is invalid.")
            path = Path(directory) / entry["file"]
            if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
                raise TvmazeError("TVmaze schedule file is missing or oversized.")
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
                raise TvmazeError("TVmaze schedule file checksum mismatch.")
            records = json.loads(data)
            if not isinstance(records, list) or len(records) > MAX_ENTRIES_PER_FILE:
                raise TvmazeError("TVmaze schedule file is invalid.")
            for record in records:
                episode = _episode_from_record(_validated_record(record))
                if episode.country != entry.get("country"):
                    raise TvmazeError("TVmaze schedule country mismatch.")
                # The same episode can appear on adjacent local dates.
                episodes.setdefault(episode.episode_id, episode)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, TvmazeError) as exc:
        reason = str(exc) if isinstance(exc, TvmazeError) else "schedule cache failed validation"
        return [], {"status": "unavailable", "reason": reason}
    return sorted(episodes.values(), key=lambda item: item.episode_id), {
        "status": "loaded",
        "fetchedAt": manifest.get("fetchedAt"),
        "countries": [value for value in manifest.get("countries", []) if value in COUNTRIES],
        "files": len(files),
        "episodes": len(episodes),
        "failedRequests": len(manifest.get("failures") or []),
    }


def attribution_summary() -> dict[str, str]:
    return {
        "source": ATTRIBUTION_SOURCE,
        "sourceUrl": "https://www.tvmaze.com/",
        "license": ATTRIBUTION_LICENSE,
        "licenseUrl": ATTRIBUTION_LICENSE_URL,
    }


# ---------------------------------------------------------------------------
# Matching and filling
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ScheduleTarget:
    source_key: str
    channel_key: str
    country: str
    name_candidates: tuple[str, ...]


def schedule_targets(rows: Iterable[Any], connection: sqlite3.Connection) -> list[ScheduleTarget]:
    """Real (non-placeholder) schedules of supported-country channels."""
    seen: dict[tuple[str, str], ScheduleTarget] = {}
    for row in rows:
        if (not getattr(row, "runtime_eligible", False) or getattr(row, "uses_local_synthetic", True)
                or str(row.source_key).startswith("synthetic:")):
            continue
        key = (row.source_key, row.schedule_channel_key)
        if key in seen:
            continue
        country, stem = epg_id_country_and_stem(row.schedule_channel_key)
        if not country:
            continue
        names = [stem]
        names.extend(
            str(value) for (value,) in connection.execute(
                "SELECT display_name FROM channels WHERE source_key = ? AND channel_key = ?", key)
            if value
        )
        seen[key] = ScheduleTarget(key[0], key[1], country, tuple(dict.fromkeys(names)))
    return [seen[key] for key in sorted(seen)]


def _network_index(episodes: Sequence[TvmazeEpisode]) -> dict[tuple[str, str], list[TvmazeEpisode]]:
    """Map (country, normalized network name) to episodes.

    Two different TVmaze networks sharing a normalized name in one country are
    ambiguous and are dropped entirely.
    """
    by_key: dict[tuple[str, str], list[TvmazeEpisode]] = defaultdict(list)
    networks: dict[tuple[str, str], set[int]] = defaultdict(set)
    for episode in episodes:
        key = (episode.country, normalize_channel_name(episode.network_name, episode.country))
        if not key[1]:
            continue
        by_key[key].append(episode)
        networks[key].add(episode.network_id)
    return {key: values for key, values in by_key.items() if len(networks[key]) == 1}


def _episode_numbers(episode: TvmazeEpisode) -> list[dict[str, str]]:
    if episode.season is None or episode.number is None:
        return []
    return [
        {"system": "xmltv_ns", "value": f"{episode.season - 1}.{episode.number - 1}."},
        {"system": "onscreen", "value": f"S{episode.season:02d}E{episode.number:02d}"},
    ]


def _episode_title(episode: TvmazeEpisode) -> str:
    name = episode.name
    if (not name or _GENERIC_EPISODE_NAME_RE.match(name)
            or normalize_title(name) == normalize_title(episode.show_name)):
        return ""
    return name


def filled_values(
    episode: TvmazeEpisode,
    *,
    subtitle: str,
    description: str,
    categories: list[Any],
    details: dict[str, Any],
) -> tuple[str, str, list[Any], dict[str, Any], list[str]]:
    """Return updated values, changing only fields that are empty."""
    filled: list[str] = []
    details = dict(details)
    if not subtitle:
        candidate = _episode_title(episode)
        if candidate:
            subtitle = candidate
            filled.append("subtitle")
    if not details.get("episode"):
        numbers = _episode_numbers(episode)
        if numbers:
            details["episode"] = numbers
            filled.append("episode")
    if not description:
        candidate = episode.summary or episode.show_summary
        if candidate:
            description = candidate
            filled.append("description")
    if not details.get("icon"):
        candidate = episode.image or episode.show_image
        if candidate:
            details["icon"] = candidate
            filled.append("icon")
    if not categories and episode.show_genres:
        categories = list(episode.show_genres)
        filled.append("categories")
    if not details.get("date") and episode.airdate:
        details["date"] = episode.airdate.replace("-", "")
        filled.append("date")
    if filled:
        details["metadataAttribution"] = {
            "source": ATTRIBUTION_SOURCE,
            "sourceUrl": episode.url or "https://www.tvmaze.com/",
            "license": ATTRIBUTION_LICENSE,
            "licenseUrl": ATTRIBUTION_LICENSE_URL,
            "fields": filled,
        }
    return subtitle, description, categories, details, filled


def fill_programmes(
    connection: sqlite3.Connection,
    rows: Sequence[Any],
    episodes: Sequence[TvmazeEpisode],
    *,
    tolerance_seconds: int = START_TOLERANCE_SECONDS,
) -> dict[str, Any]:
    """Fill empty details in the build database. Returns aggregate counts."""
    stats: Counter[str] = Counter()
    field_counts: Counter[str] = Counter()
    index = _network_index(episodes)
    for target in schedule_targets(rows, connection):
        keys = {
            (target.country, normalize_channel_name(name, target.country))
            for name in target.name_candidates
        }
        matched = {key for key in keys if key in index}
        if len(matched) != 1:
            stats["ambiguousChannels" if len(matched) > 1 else "unmatchedChannels"] += 1
            continue
        stats["matchedChannels"] += 1
        channel_episodes = index[next(iter(matched))]
        lower = min(item.airstamp for item in channel_episodes) - tolerance_seconds
        upper = max(item.airstamp for item in channel_episodes) + tolerance_seconds
        programmes = connection.execute(
            "SELECT start_epoch, stop_epoch, title, subtitle, description, categories_json, details_json "
            "FROM programmes WHERE source_key = ? AND channel_key = ? AND start_epoch BETWEEN ? AND ? "
            "ORDER BY start_epoch, stop_epoch, title",
            (target.source_key, target.channel_key, lower, upper),
        ).fetchall()
        by_title: dict[str, list[TvmazeEpisode]] = defaultdict(list)
        for episode in channel_episodes:
            by_title[normalize_title(episode.show_name)].append(episode)

        candidates: list[tuple[tuple[Any, ...], TvmazeEpisode]] = []
        starts_by_episode: dict[int, set[int]] = defaultdict(set)
        for programme in programmes:
            title = str(programme[2])
            key = normalize_title(title)
            if not key or _PLACEHOLDER_TITLE_RE.match(title):
                stats["placeholderProgrammesSkipped"] += 1
                continue
            hits = {
                episode.episode_id: episode for episode in by_title.get(key, ())
                if abs(episode.airstamp - int(programme[0])) <= tolerance_seconds
            }
            if not hits:
                continue
            if len(hits) > 1:
                stats["ambiguousProgrammes"] += 1
                continue
            episode = next(iter(hits.values()))
            candidates.append((programme, episode))
            starts_by_episode[episode.episode_id].add(int(programme[0]))

        for programme, episode in candidates:
            if len(starts_by_episode[episode.episode_id]) != 1:
                stats["ambiguousProgrammes"] += 1
                continue
            stats["matchedProgrammes"] += 1
            try:
                categories = json.loads(programme[5])
                details = parse_details_json(programme[6])
            except (TypeError, ValueError):
                stats["invalidProgrammesSkipped"] += 1
                continue
            if not isinstance(categories, list) or details.get("metadataAttribution"):
                stats["invalidProgrammesSkipped"] += 1
                continue
            subtitle, description, categories, details, filled = filled_values(
                episode, subtitle=str(programme[3]), description=str(programme[4]),
                categories=categories, details=details,
            )
            if not filled:
                stats["alreadyCompleteProgrammes"] += 1
                continue
            try:
                encoded_details = details_json(details)
            except ValueError:
                stats["invalidProgrammesSkipped"] += 1
                continue
            connection.execute(
                "UPDATE programmes SET subtitle = ?, description = ?, categories_json = ?, details_json = ? "
                "WHERE source_key = ? AND channel_key = ? AND start_epoch = ? AND stop_epoch = ? AND title = ?",
                (subtitle, description,
                 json.dumps(categories, ensure_ascii=False, separators=(",", ":")),
                 encoded_details, target.source_key, target.channel_key,
                 int(programme[0]), int(programme[1]), str(programme[2])),
            )
            stats["filledProgrammes"] += 1
            field_counts.update(filled)
    connection.commit()
    return {
        **{key: int(stats.get(key, 0)) for key in (
            "matchedChannels", "unmatchedChannels", "ambiguousChannels",
            "matchedProgrammes", "filledProgrammes", "ambiguousProgrammes",
            "alreadyCompleteProgrammes", "placeholderProgrammesSkipped",
            "invalidProgrammesSkipped",
        )},
        "filledFieldCounts": dict(sorted(field_counts.items())),
        "startToleranceSeconds": int(tolerance_seconds),
        "policy": "EMPTY_FIELDS_ONLY_EXACT_CHANNEL_TITLE_START_SINGLE_EPISODE",
        "attribution": attribution_summary(),
    }


def xmltv_description(description: str, details: Mapping[str, Any]) -> str:
    """Append the TVmaze credit when TVmaze-filled text reaches XMLTV."""
    attribution = details.get("metadataAttribution")
    if not isinstance(attribution, Mapping) or attribution.get("source") != ATTRIBUTION_SOURCE:
        return description
    if not XMLTV_VISIBLE_FIELDS.intersection(attribution.get("fields") or ()):
        return description
    return f"{description} {XMLTV_ATTRIBUTION_TEXT}" if description else XMLTV_ATTRIBUTION_TEXT


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="Download public TVmaze schedules.")
    fetch.add_argument("--destination", type=Path, required=True)
    fetch.add_argument("--past-hours", type=int, default=6)
    fetch.add_argument("--future-hours", type=int, default=72)
    fetch.add_argument("--now-epoch", type=int, default=0, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not 0 <= args.past_hours <= 72 or not 1 <= args.future_hours <= 14 * 24:
        parser.error("--past-hours must be 0..72 and --future-hours 1..336.")
    now_epoch = args.now_epoch or int(time.time())
    try:
        manifest = fetch_schedules(
            args.destination,
            start_epoch=now_epoch - args.past_hours * 3600,
            end_epoch=now_epoch + args.future_hours * 3600,
        )
    except (OSError, TvmazeError) as exc:
        print(f"TVmaze schedule fetch failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    entries = sum(item["entries"] for item in manifest["files"])
    print(f"Cached {len(manifest['files'])} TVmaze schedule file(s) with {entries:,} episodes; "
          f"{len(manifest['failures'])} request(s) failed.")
    return 0 if manifest["files"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
