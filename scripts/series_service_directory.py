"""Complete, optional original-service routes and metadata-only series witnesses.

This codec uses only finalized publication records.  It performs no enrichment,
network access, classification, account policy, or episode-inventory loading.
Witnesses deliberately are not ordinary full-series/playback records.
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import io
import ipaddress
import json
import math
import os
import re
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit


class DirectoryError(ValueError):
    """An optional directory is unsupported, inconsistent, or over a bound."""


MAX_SERVICES = 64
MAX_LANGUAGES_PER_SERVICE = 64
MAX_LANGUAGE_BUCKETS = 4096
MAX_ORDINAL_REFERENCES = 65536
MAX_OPTIONAL_INDEX_BYTES = 262144
MAX_PREVIEW_IDS = 12
MAX_PAGE_RECORDS = 100
MAX_PAGE_COMPRESSED_BYTES = 262144
MAX_PAGE_EXPANDED_BYTES = 2097152
MAX_WITNESS_INDEX_COMPRESSED_BYTES = 524288
MAX_WITNESS_INDEX_EXPANDED_BYTES = 4194304
MAX_PAGES_PER_BUCKET = 4096

LANGUAGE_CODES = frozenset("ar bn cs da de el en es fa fi fr gu he hi hu id it ja km kn ko lo ml mr ms mul ne nl no pa pl pt ro ru si sk so sv sw ta te th tl tr uk und ur vi zh".split())
AUTOMATIC_MATCHES = frozenset({"matched_id", "matched_search", "matched_poster"})
METADATA_MATCHES = AUTOMATIC_MATCHES | {"no_match", "unavailable", "reviewed_correction"}
WITNESS_FIELDS = frozenset({
    "id", "contentId", "providerSeriesId", "title", "category", "adult", "language", "languages",
    "languageSource", "originalLanguage", "isMultilingual", "languageListComplete", "originalPlatforms",
    "tmdbId", "metadataMatch", "episodesStatus", "airedEpisodeCount", "serverEpisodeCount",
    "episodeInventoryComplete", "episodeInventoryCheckedAt", "seriesSource",
})
_DISPLAY_FIELDS = frozenset({"artwork", "overview", "rating", "releaseDate", "seasonCount", "episodeCount",
                             "latestEpisodeAddedAt", "firstSeenAt"})
_REF_FIELDS = frozenset({"file", "sha256", "compressedBytes", "uncompressedBytes", "recordCount"})
_HEADER_FIELDS = frozenset({"schemaVersion", "dataset", "serverId", "generatedAt", "tmdbNetworkId", "language"})
_INDEX_DATASET = "vod-series-service-witness-index"
_PAGE_DATASET = "vod-series-service-witnesses"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,119}\Z")
_SERVER = re.compile(r"server_[1-9][0-9]?\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_FILE = re.compile(r"[a-z0-9_.-]+\.([0-9a-f]{16})\.json(?:\.gz)?\Z")
_NETWORK = re.compile(r"[1-9][0-9]{0,9}\Z")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
_NUMBER = re.compile(r"0|[1-9][0-9]*\Z")


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise DirectoryError(reason)


def _integer(value: object, maximum: int | None = None, *, minimum: int = 0) -> bool:
    return type(value) is int and value >= minimum and (maximum is None or value <= maximum)


def _scalar_string(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8", "strict")
        return True
    except UnicodeError:
        return False


def _text(value: object, maximum: int, *, nullable: bool = False) -> bool:
    return value is None and nullable or (_scalar_string(value) and 0 < len(value) <= maximum
        and value == value.strip() and all(ord(character) >= 32 for character in value))


def _keys(value: object, required, optional=frozenset()) -> dict:
    _require(isinstance(value, dict) and required <= value.keys()
             and not value.keys() - required - optional, "Unsupported directory fields.")
    return value


def _utc(value: object) -> datetime | None:
    if not isinstance(value, str) or not _UTC.fullmatch(value):
        return None
    try:
        result = datetime.fromisoformat(value[:-1] + "+00:00")
        return result if 1970 <= result.year <= 2200 else None
    except ValueError:
        return None


def _date(value: object) -> bool:
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _tree(value: object, *, allow_floats: bool = False) -> None:
    """Validate the restricted v1 canonical domain without coercion or defaults."""
    if value is None or type(value) is bool or _integer(value):
        return
    if allow_floats and type(value) is float:
        _require(math.isfinite(value), "Invalid directory numeric scalar.")
        return
    if isinstance(value, str):
        _require(_scalar_string(value), "Invalid directory Unicode scalar.")
    elif isinstance(value, list):
        for child in value:
            _tree(child, allow_floats=allow_floats)
    elif isinstance(value, dict):
        for key, child in value.items():
            _require(isinstance(key, str) and key.isascii(), "Invalid directory object key.")
            _tree(child, allow_floats=allow_floats)
    else:
        raise DirectoryError("Invalid directory scalar type.")


def _encode(value: Any, *, allow_floats: bool) -> bytes:
    try:
        _tree(value, allow_floats=allow_floats)
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False).encode("utf-8", "strict")
    except (RecursionError, UnicodeError, TypeError, ValueError) as error:
        if isinstance(error, DirectoryError):
            raise
        raise DirectoryError("Invalid directory canonical value.") from error


def canonical_bytes(value: Any) -> bytes:
    """Pinned inline-index UTF-8 serialization on its integer-only domain."""
    return _encode(value, allow_floats=False)


def validate_manifest_tokens(raw: bytes) -> None:
    """Check raw optional-index tokens before an ordinary parser loses them.

    The caller retains its existing parent-artifact byte cap and reader. This
    temporary parse preserves numeric spelling only to inspect the root optional
    value; ordinary sibling numbers (including display-rating floats) are not
    subject to the index's integer-only domain. No parsed graph is retained.
    """
    _require(isinstance(raw, bytes) and len(raw) <= 67108864, "Manifest token input exceeds its byte bound.")

    class NumberToken(str):
        pass

    def pairs(values):
        result = {}
        for key, value in values:
            _require(key not in result, "Duplicate manifest JSON key.")
            result[key] = value
        return result

    def checked(value):
        if isinstance(value, NumberToken):
            _require(_NUMBER.fullmatch(value) is not None, "Invalid inline directory integer token.")
            return int(value)
        if isinstance(value, list):
            return [checked(child) for child in value]
        if isinstance(value, dict):
            return {key: checked(child) for key, child in value.items()}
        return value

    try:
        manifest = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=pairs,
                              parse_int=NumberToken, parse_float=NumberToken, parse_constant=NumberToken)
        _require(isinstance(manifest, dict), "Manifest token input is not an object.")
        value = manifest.get("originalPlatformIndex")
        if value is not None:
            # Conversion validates original spellings; nothing is defaulted,
            # omitted, deduplicated, normalized, or coerced from string facts.
            value = checked(value)
            _require(isinstance(value, dict), "Inline directory is not an object.")
            _require(len(canonical_bytes(value)) <= MAX_OPTIONAL_INDEX_BYTES,
                     "Directory inline byte bound exceeded.")
    except DirectoryError:
        raise
    except (UnicodeError, ValueError, RecursionError) as error:
        raise DirectoryError("Invalid manifest token encoding.") from error


def _child_bytes(value: Any) -> bytes:
    # Optional display ratings are finite floats. All integer fields remain
    # type-checked by their schema; the inline directory never uses this domain.
    return _encode(value, allow_floats=True)


def _strict_json(raw: bytes) -> dict:
    def pairs(values):
        result = {}
        for key, value in values:
            _require(key not in result, "Duplicate directory JSON key.")
            _require(key.isascii(), "Invalid directory object key.")
            result[key] = value
        return result

    def integer(token):
        _require(_NUMBER.fullmatch(token) is not None, "Invalid directory integer token.")
        return int(token)

    def invalid_number(_token):
        raise DirectoryError("Invalid directory numeric token.")

    try:
        value = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=pairs,
                           parse_int=integer, parse_float=float, parse_constant=invalid_number)
        _require(isinstance(value, dict), "Directory child is not an object.")
        _tree(value, allow_floats=True)
        return value
    except DirectoryError:
        raise
    except (UnicodeError, ValueError, RecursionError) as error:
        raise DirectoryError("Invalid directory JSON encoding.") from error


def _ref(value: object, *, index: bool, source: bool = False) -> dict:
    ref = _keys(value, _REF_FIELDS, {"providerCategoryIds", "languages"} if source else frozenset())
    name, digest = ref["file"], ref["sha256"]
    match = _FILE.fullmatch(name) if isinstance(name, str) else None
    compressed = 524288 if source else (MAX_WITNESS_INDEX_COMPRESSED_BYTES if index else MAX_PAGE_COMPRESSED_BYTES)
    expanded = 67108864 if source else (MAX_WITNESS_INDEX_EXPANDED_BYTES if index else MAX_PAGE_EXPANDED_BYTES)
    _require(match is not None and isinstance(digest, str) and _HASH.fullmatch(digest) is not None
             and match[1] == digest[:16], "Invalid directory artifact identity.")
    _require(_integer(ref["compressedBytes"], compressed, minimum=1)
             and _integer(ref["uncompressedBytes"], expanded, minimum=1)
             and _integer(ref["recordCount"]), "Invalid directory artifact bounds.")
    if not source:
        _require(ref["recordCount"] <= (MAX_PAGES_PER_BUCKET if index else MAX_PAGE_RECORDS),
                 "Directory artifact record bound exceeded.")
    return ref


def _public_artwork(value: object) -> bool:
    if value is None:
        return True
    if not _text(value, 2048) or any(character.isspace() for character in value):
        return False
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment or "\\" in value
                or parsed.port not in {None, 80, 443}):
            return False
        host = parsed.hostname.lower()
        if host == "localhost" or "." not in host or host.endswith((".local", ".localhost", ".internal")):
            return False
        try:
            if not ipaddress.ip_address(host).is_global:
                return False
        except ValueError:
            pass
        # These are media playback/API routes, not public catalogue artwork.
        if re.search(r"/(?:live|movie|series|timeshift)/|(?:player_api|panel_api)\.php", parsed.path, re.I):
            return False
        return True
    except ValueError:
        return False


def _display(row: Mapping[str, Any]) -> dict:
    display = {}
    for key in _DISPLAY_FIELDS:
        if key not in row:
            continue
        value = row[key]
        if key == "overview":
            if value is not None and not _scalar_string(value):
                continue
            value = value[:500] if value is not None else None
        elif key == "artwork":
            if not isinstance(value, dict) or value.keys() != {"posterUrl", "backdropUrl"} \
                    or not all(_public_artwork(url) for url in value.values()):
                # Display facts are optional. An otherwise usable ordinary
                # catalogue may support assets outside this narrow codec.
                continue
        elif key == "releaseDate":
            if isinstance(value, str) and re.fullmatch(r"[0-9]{4}", value):
                # Ordinary catalogues can retain a premiere year. Do not
                # manufacture a month/day or disable complete browse routes.
                continue
            if value is not None and not _date(value):
                continue
        elif key == "rating":
            if value is not None and not (type(value) in {int, float} and 0 <= value <= 10 and math.isfinite(value)):
                continue
        elif key in {"seasonCount", "episodeCount"}:
            if value is not None and not _integer(value, 1_000_000):
                continue
        else:
            if value is not None and _utc(value) is None:
                continue
        display[key] = copy.deepcopy(value)
    return display


def _validate_projection(row: object, server_id: str, generated_at: str) -> dict:
    row = _keys(row, WITNESS_FIELDS, _DISPLAY_FIELDS | {"discoveryAvailability"})
    _tree(row, allow_floats=True)
    identity = row["id"]
    _require(isinstance(identity, str) and _ID.fullmatch(identity) is not None
             and row["providerSeriesId"] == identity
             and row["contentId"] == f"{server_id}:series:{identity}", "Invalid witness edition identity.")
    _require(_text(row["title"], 300) and "://" not in row["title"], "Invalid witness title.")
    category = _keys(row["category"], {"id", "name"})
    _require((category["id"] is None or isinstance(category["id"], str) and _ID.fullmatch(category["id"]) is not None)
             and _text(category["name"], 160, nullable=True)
             and (category["name"] is None or "://" not in category["name"]), "Invalid witness category.")
    _require(row["adult"] is None or type(row["adult"]) is bool, "Invalid witness adult fact.")
    language, languages = row["language"], row["languages"]
    _require(isinstance(language, str) and language in LANGUAGE_CODES and isinstance(languages, list)
             and 1 <= len(languages) <= 64
             and all(isinstance(code, str) and code in LANGUAGE_CODES for code in languages)
             and len(set(languages)) == len(languages), "Invalid witness language facts.")
    _require((language == "und" and languages == ["und"])
             or (language == "mul" and len(languages) >= 2 and not {"mul", "und"}.intersection(languages))
             or (language not in {"mul", "und"} and languages == [language]), "Inconsistent witness languages.")
    _require(row["originalLanguage"] is None or isinstance(row["originalLanguage"], str)
             and re.fullmatch(r"[a-z]{2,3}", row["originalLanguage"]) is not None,
             "Invalid witness original language.")
    _require(type(row["isMultilingual"]) is bool and type(row["languageListComplete"]) is bool
             and isinstance(row["languageSource"], str)
             and row["languageSource"] in {"provider_audio", "title_suffix", "provider_multilingual", "verified_original", "unknown"}
             and (language != "mul" or row["isMultilingual"])
             and (language != "und" or not row["languageListComplete"])
             and (not row["isMultilingual"] or not row["languageListComplete"] or len(languages) >= 2),
             "Invalid witness language evidence.")
    platforms = row["originalPlatforms"]
    _require(isinstance(platforms, list) and len(platforms) <= 40, "Invalid witness original platforms.")
    seen = set()
    for platform in platforms:
        platform = _keys(platform, {"name", "type"}, {"tmdbNetworkId"})
        _require(_text(platform["name"], 160) and "://" not in platform["name"]
                 and isinstance(platform["type"], str)
                 and platform["type"] in {"streaming_service", "tv_channel", "network"}
                 and ("tmdbNetworkId" not in platform or isinstance(platform["tmdbNetworkId"], str)
                      and _NETWORK.fullmatch(platform["tmdbNetworkId"]) is not None), "Invalid witness original platform.")
        key = (platform["name"].casefold(), platform["type"], platform.get("tmdbNetworkId"))
        _require(key not in seen, "Duplicate witness original platform.")
        seen.add(key)
    status, tmdb_id = row["metadataMatch"], row["tmdbId"]
    _require(isinstance(status, str) and status in METADATA_MATCHES, "Unsupported witness metadata match.")
    _require(tmdb_id is None or isinstance(tmdb_id, str) and _NETWORK.fullmatch(tmdb_id) is not None
             and int(tmdb_id) <= 1_000_000_000, "Invalid witness TMDB identity.")
    _require((status not in AUTOMATIC_MATCHES or tmdb_id is not None)
             and (status not in {"no_match", "unavailable"} or tmdb_id is None), "Contradictory witness metadata identity.")
    _require(isinstance(row["episodesStatus"], str)
             and row["episodesStatus"] in {"available", "stale", "pending", "unavailable"}
             and (row["airedEpisodeCount"] is None or _integer(row["airedEpisodeCount"], 1_000_000))
             and (row["serverEpisodeCount"] is None or _integer(row["serverEpisodeCount"], 50_000))
             and type(row["episodeInventoryComplete"]) is bool, "Invalid witness inventory facts.")
    checked = row["episodeInventoryCheckedAt"]
    _require(checked is None or _utc(checked) is not None and _utc(checked) <= _utc(generated_at),
             "Invalid witness inventory timestamp.")
    _require((row["serverEpisodeCount"] is None or checked is not None)
             and (not row["episodeInventoryComplete"] or row["serverEpisodeCount"] is not None and checked is not None),
             "Incomplete witness inventory evidence.")
    source = _keys(row["seriesSource"], {"shardOrdinal", "shardSha256"})
    _require(_integer(source["shardOrdinal"]) and isinstance(source["shardSha256"], str)
             and _HASH.fullmatch(source["shardSha256"]) is not None, "Invalid witness source locator.")
    if "discoveryAvailability" in row:
        availability = _keys(row["discoveryAvailability"], {"evidence", "episodeCount"})
        _require(availability["evidence"] == "provider_episode_inventory"
                 and _integer(availability["episodeCount"], 50_000, minimum=1)
                 and row["episodesStatus"] in {"available", "stale"}, "Invalid witness discovery evidence.")
    display = _display(row)
    _require(_child_bytes(display) == _child_bytes({key: row[key] for key in _DISPLAY_FIELDS if key in row}),
             "Invalid witness display projection.")
    return row


def _projection(item: object, ordinal: int, manifest: Mapping[str, Any]) -> dict:
    _require(isinstance(item, dict) and WITNESS_FIELDS - {"seriesSource"} <= item.keys(),
             "Source edition lacks witness facts.")
    row = {key: copy.deepcopy(item[key]) for key in WITNESS_FIELDS if key != "seriesSource"}
    row["seriesSource"] = {"shardOrdinal": ordinal, "shardSha256": manifest["shards"][ordinal]["sha256"]}
    row.update(_display(item))
    count = item.get("availableEpisodeCount")
    _require(_integer(count, 50_000), "Invalid source inventory count.")
    if isinstance(item["episodesStatus"], str) and item["episodesStatus"] in {"available", "stale"} and count > 0:
        row["discoveryAvailability"] = {"evidence": "provider_episode_inventory", "episodeCount": count}
    return _validate_projection(row, manifest["serverId"], manifest["generatedAt"])


def _memberships(row: Mapping[str, Any]) -> dict[str, str]:
    services = {}
    for platform in row["originalPlatforms"]:
        if platform["type"] != "streaming_service" or "tmdbNetworkId" not in platform:
            continue
        identifier, name = platform["tmdbNetworkId"], platform["name"]
        _require(len(name) <= 100, "Directory service name bound exceeded.")
        _require(identifier not in services or services[identifier] == name, "Conflicting directory service names.")
        services[identifier] = name
    return services


def _model(manifest: object, located_items) -> dict:
    _require(isinstance(manifest, dict) and type(manifest.get("schemaVersion")) is int
             and manifest["schemaVersion"] == 1 and manifest.get("dataset") == "vod-series"
             and isinstance(manifest.get("serverId"), str) and _SERVER.fullmatch(manifest["serverId"]) is not None
             and _utc(manifest.get("generatedAt")) is not None and _integer(manifest.get("totalRecords"))
             and isinstance(manifest.get("shards"), list), "Invalid directory source manifest.")
    refs = manifest["shards"]
    for ref in refs:
        _ref(ref, index=False, source=True)
    _require(sum(ref["recordCount"] for ref in refs) == manifest["totalRecords"], "Source manifest counts disagree.")
    seen, counts, groups = set(), [0] * len(refs), {}
    ordinal_refs = 0
    for located in located_items:
        _require(isinstance(located, (tuple, list)) and len(located) == 2, "Invalid source edition assignment.")
        item, ordinal = located
        _require(_integer(ordinal, len(refs) - 1), "Invalid source shard ordinal.")
        _require(isinstance(item, dict) and isinstance(item.get("id"), str)
                 and _ID.fullmatch(item["id"]) is not None
                 and item.get("providerSeriesId") == item["id"]
                 and item.get("contentId") == f"{manifest['serverId']}:series:{item['id']}",
                 "Invalid source edition identity.")
        content_id = item["contentId"]
        _require(content_id not in seen, "Duplicate source edition identity.")
        seen.add(content_id)
        counts[ordinal] += 1
        _require(counts[ordinal] <= refs[ordinal]["recordCount"], "Source shard count disagrees.")
        # Ordinary non-service records are outside this optional projection.
        # Their existing validators own their metadata and display fields.
        platforms = item.get("originalPlatforms")
        _require(isinstance(platforms, list), "Source edition lacks platform facts.")
        if not any(isinstance(platform, dict) and platform.get("type") == "streaming_service"
                   and "tmdbNetworkId" in platform for platform in platforms):
            continue
        row = _projection(item, ordinal, manifest)
        for identifier, name in _memberships(row).items():
            if identifier not in groups:
                _require(len(groups) < MAX_SERVICES, "Directory service bound exceeded.")
                groups[identifier] = {"name": name, "rows": {}, "languages": {}}
            group = groups[identifier]
            _require(group["name"] == name, "Conflicting directory service names.")
            group["rows"][content_id] = row
            for language in row["languages"]:
                if language not in group["languages"]:
                    _require(len(group["languages"]) < MAX_LANGUAGES_PER_SERVICE
                             and sum(len(value["languages"]) for value in groups.values()) < MAX_LANGUAGE_BUCKETS,
                             "Directory language bucket bound exceeded.")
                    group["languages"][language] = {"rows": {}, "ordinals": set()}
                bucket = group["languages"][language]
                bucket["rows"][content_id] = row
                if ordinal not in bucket["ordinals"]:
                    ordinal_refs += 1
                    _require(ordinal_refs <= MAX_ORDINAL_REFERENCES, "Directory ordinal bound exceeded.")
                    bucket["ordinals"].add(ordinal)
    _require(len(seen) == manifest["totalRecords"] and counts == [ref["recordCount"] for ref in refs],
             "Source edition coverage is incomplete.")
    return groups


def _work_count(rows) -> int:
    return len({row["tmdbId"] for row in rows if row["metadataMatch"] in AUTOMATIC_MATCHES})


def _header(manifest: Mapping[str, Any], identifier: str, language: str, *, index: bool) -> dict:
    return {"schemaVersion": 1, "dataset": _INDEX_DATASET if index else _PAGE_DATASET,
            "serverId": manifest["serverId"], "generatedAt": manifest["generatedAt"],
            "tmdbNetworkId": identifier, "language": language}


def _seal(prefix: str, payload: dict, *, count: int, index: bool) -> dict:
    raw = _child_bytes(payload)
    _require(len(raw) <= (MAX_WITNESS_INDEX_EXPANDED_BYTES if index else MAX_PAGE_EXPANDED_BYTES),
             "Directory child expanded bound exceeded.")
    data = gzip.compress(raw, mtime=0)
    _require(len(data) <= (MAX_WITNESS_INDEX_COMPRESSED_BYTES if index else MAX_PAGE_COMPRESSED_BYTES),
             "Directory child compressed bound exceeded.")
    digest = hashlib.sha256(data).hexdigest()
    return {"file": f"{prefix}.{digest[:16]}.json.gz", "sha256": digest,
            "compressedBytes": len(data), "uncompressedBytes": len(raw), "recordCount": count}


def _inline(groups: dict) -> dict:
    entries = []
    for identifier in sorted(groups, key=int):
        group = groups[identifier]
        languages = {}
        for language, bucket in sorted(group["languages"].items()):
            rows = list(bucket["rows"].values())
            eligible = sorted(row["contentId"] for row in rows
                              if row["adult"] is False and "discoveryAvailability" in row)
            languages[language] = {"catalogEditionCount": len(rows), "verifiedWorkCount": _work_count(rows),
                "discoveryEligibleEditionCount": len(eligible), "shardOrdinals": sorted(bucket["ordinals"]),
                "previewContentIds": eligible[:MAX_PREVIEW_IDS]}
        entries.append({"tmdbNetworkId": identifier, "name": group["name"], "type": "streaming_service",
                        "catalogEditionCount": len(group["rows"]),
                        "verifiedWorkCount": _work_count(group["rows"].values()), "byLanguage": languages})
    return {"schemaVersion": 1, "basis": "original_networks", "classificationPolicy": 1,
            "complete": True, "entries": entries}


def build_directory(manifest, located_items, write_child) -> dict:
    """Preflight a complete optional graph, then write children using the owner writer.

    The callback is the existing deterministic gzip artifact writer. All payload
    and cumulative bounds are checked before its first invocation. Filesystem
    errors from that writer propagate; they are not optional-data omissions.
    """
    groups = _model(manifest, located_items)
    directory = _inline(groups)
    plans = []
    for entry in directory["entries"]:
        identifier = entry["tmdbNetworkId"]
        for language, bucket in entry["byLanguage"].items():
            rows = list(groups[identifier]["languages"][language]["rows"].values())
            rows.sort(key=lambda row: row["contentId"])
            pages = []
            cursor = 0
            while cursor < len(rows):
                _require(len(pages) < MAX_PAGES_PER_BUCKET, "Directory page count bound exceeded.")
                size = min(MAX_PAGE_RECORDS, len(rows) - cursor)
                while True:
                    payload = {**_header(manifest, identifier, language, index=False), "pageIndex": len(pages),
                               "recordCount": size, "items": rows[cursor:cursor + size]}
                    prefix = f"{manifest['serverId']}_series_service_{identifier}_{language}_page_{len(pages):04d}"
                    try:
                        ref = _seal(prefix, payload, count=size, index=False)
                        break
                    except DirectoryError as error:
                        if str(error) not in {"Directory child expanded bound exceeded.", "Directory child compressed bound exceeded."}:
                            raise
                        _require(size > 1, "Single directory witness exceeds its byte bound.")
                        size //= 2
                pages.append(ref)
                plans.append((prefix, payload, size, ref))
                cursor += size
            payload = {**_header(manifest, identifier, language, index=True), "complete": True,
                       "totalRecords": len(rows), "pages": pages}
            prefix = f"{manifest['serverId']}_series_service_{identifier}_{language}_index"
            ref = _seal(prefix, payload, count=len(pages), index=True)
            bucket["witnessIndex"] = ref
            plans.append((prefix, payload, len(pages), ref))
    _require(len(canonical_bytes(directory)) <= MAX_OPTIONAL_INDEX_BYTES, "Directory inline byte bound exceeded.")
    for prefix, payload, count, expected in plans:
        actual = write_child(prefix, payload, count=count)
        _ref(actual, index=payload["dataset"] == _INDEX_DATASET)
        _require(canonical_bytes(actual) == canonical_bytes(expected), "Directory writer seal disagrees.")
    return directory


def _io_path(value) -> Path:
    """Preserve safe basenames while supporting deep Windows publication roots."""
    if os.name != "nt":
        return Path(value)
    raw = os.path.normpath(os.path.abspath(os.fspath(value)))
    _require(not raw.startswith("\\\\.\\"), "Invalid directory filesystem root.")
    if raw.startswith("\\\\?\\"):
        _require(re.match(r"[A-Za-z]:\\", raw[4:]) is not None or raw[4:].upper().startswith("UNC\\"),
                 "Invalid directory filesystem root.")
        return Path(raw)
    if raw.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + raw[2:])
    _require(re.match(r"[A-Za-z]:\\", raw) is not None, "Invalid directory filesystem root.")
    return Path("\\\\?\\" + raw)


def _child_shape(payload: dict, reference: dict, *, index: bool) -> None:
    _keys(payload, _HEADER_FIELDS | ({"complete", "totalRecords", "pages"} if index
                                    else {"pageIndex", "recordCount", "items"}))
    _require(type(payload["schemaVersion"]) is int and payload["schemaVersion"] == 1
             and payload["dataset"] == (_INDEX_DATASET if index else _PAGE_DATASET)
             and isinstance(payload["serverId"], str) and _SERVER.fullmatch(payload["serverId"]) is not None
             and _utc(payload["generatedAt"]) is not None
             and isinstance(payload["tmdbNetworkId"], str) and _NETWORK.fullmatch(payload["tmdbNetworkId"]) is not None
             and isinstance(payload["language"], str) and payload["language"] in LANGUAGE_CODES - {"mul"},
             "Invalid directory child header.")
    if index:
        pages = payload["pages"]
        _require(payload["complete"] is True and _integer(payload["totalRecords"])
                 and isinstance(pages, list) and len(pages) <= MAX_PAGES_PER_BUCKET
                 and len(pages) == reference["recordCount"], "Invalid witness index counts.")
        for ref in pages:
            _ref(ref, index=False)
        _require(sum(ref["recordCount"] for ref in pages) == payload["totalRecords"], "Witness index coverage disagrees.")
    else:
        rows = payload["items"]
        _require(_integer(payload["pageIndex"], MAX_PAGES_PER_BUCKET - 1)
                 and isinstance(rows, list) and 1 <= len(rows) <= MAX_PAGE_RECORDS
                 and type(payload["recordCount"]) is int and payload["recordCount"] == len(rows)
                 and reference["recordCount"] == len(rows), "Invalid witness page counts.")
        seen = set()
        for row in rows:
            _validate_projection(row, payload["serverId"], payload["generatedAt"])
            _require(_memberships(row).get(payload["tmdbNetworkId"]) is not None
                     and payload["language"] in row["languages"] and row["contentId"] not in seen,
                     "Witness page membership disagrees.")
            seen.add(row["contentId"])


def read_witness_artifact(output, reference, *, index: bool) -> dict:
    """Read a sealed child with its own pre-DOM caps, including cached files."""
    _require(type(index) is bool, "Invalid directory child type.")
    ref = _ref(reference, index=index)
    compressed = MAX_WITNESS_INDEX_COMPRESSED_BYTES if index else MAX_PAGE_COMPRESSED_BYTES
    expanded = MAX_WITNESS_INDEX_EXPANDED_BYTES if index else MAX_PAGE_EXPANDED_BYTES
    directory = _io_path(output).resolve(strict=True)
    path = directory / ref["file"]
    _require(not path.is_symlink() and path.is_file() and path.resolve().parent == directory,
             "Directory artifact is missing or outside its root.")
    _require(path.stat().st_size == ref["compressedBytes"], "Directory artifact compressed size disagrees.")
    with path.open("rb") as handle:
        data = handle.read(compressed + 1)
    _require(len(data) == ref["compressedBytes"] and hashlib.sha256(data).hexdigest() == ref["sha256"],
             "Directory artifact checksum disagrees.")
    try:
        if path.name.endswith(".gz"):
            with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as handle:
                raw = handle.read(expanded + 1)
        else:
            raw = data
    except (gzip.BadGzipFile, EOFError, zlib.error) as error:
        raise DirectoryError("Invalid directory gzip stream.") from error
    _require(len(raw) <= expanded and len(raw) == ref["uncompressedBytes"], "Directory artifact expanded size disagrees.")
    payload = _strict_json(raw)
    _child_shape(payload, ref, index=index)
    return payload


def _inline_shape(directory: object, manifest: Mapping[str, Any]) -> dict:
    _keys(directory, {"schemaVersion", "basis", "classificationPolicy", "complete", "entries"})
    _tree(directory)
    _require(len(canonical_bytes(directory)) <= MAX_OPTIONAL_INDEX_BYTES, "Directory inline byte bound exceeded.")
    _require(type(directory["schemaVersion"]) is int and directory["schemaVersion"] == 1
             and directory["basis"] == "original_networks" and type(directory["classificationPolicy"]) is int
             and directory["classificationPolicy"] == 1 and directory["complete"] is True
             and isinstance(directory["entries"], list) and len(directory["entries"]) <= MAX_SERVICES,
             "Unsupported directory version or completeness.")
    entries, buckets, ordinals = {}, 0, 0
    for entry in directory["entries"]:
        _keys(entry, {"tmdbNetworkId", "name", "type", "catalogEditionCount", "verifiedWorkCount", "byLanguage"})
        identifier = entry["tmdbNetworkId"]
        _require(isinstance(identifier, str) and _NETWORK.fullmatch(identifier) is not None
                 and identifier not in entries and _text(entry["name"], 100)
                 and "://" not in entry["name"] and entry["type"] == "streaming_service",
                 "Invalid directory service identity.")
        _require(_integer(entry["catalogEditionCount"], manifest["totalRecords"], minimum=1)
                 and _integer(entry["verifiedWorkCount"], entry["catalogEditionCount"])
                 and isinstance(entry["byLanguage"], dict)
                 and 1 <= len(entry["byLanguage"]) <= MAX_LANGUAGES_PER_SERVICE, "Invalid directory service counts.")
        entries[identifier] = entry
        for language, bucket in entry["byLanguage"].items():
            buckets += 1
            _require(language in LANGUAGE_CODES - {"mul"} and buckets <= MAX_LANGUAGE_BUCKETS,
                     "Directory language bucket bound exceeded.")
            _keys(bucket, {"catalogEditionCount", "verifiedWorkCount", "discoveryEligibleEditionCount", "shardOrdinals"},
                  {"previewContentIds", "witnessIndex"})
            count = bucket["catalogEditionCount"]
            _require(_integer(count, entry["catalogEditionCount"], minimum=1)
                     and _integer(bucket["verifiedWorkCount"], count)
                     and _integer(bucket["discoveryEligibleEditionCount"], count), "Invalid directory language counts.")
            route = bucket["shardOrdinals"]
            _require(isinstance(route, list) and len(route) <= len(manifest["shards"])
                     and all(_integer(ordinal, len(manifest["shards"]) - 1) for ordinal in route)
                     and route == sorted(set(route)), "Invalid directory shard route.")
            ordinals += len(route)
            _require(ordinals <= MAX_ORDINAL_REFERENCES, "Directory ordinal bound exceeded.")
            if "previewContentIds" in bucket:
                ids = bucket["previewContentIds"]
                _require(isinstance(ids, list) and len(ids) <= MAX_PREVIEW_IDS
                         and all(isinstance(value, str) for value in ids) and len(set(ids)) == len(ids),
                         "Invalid directory preview identifiers.")
            if "witnessIndex" in bucket:
                _ref(bucket["witnessIndex"], index=True)
    return entries


def validate_directory(output, manifest, located_items) -> list[dict]:
    """Prove complete routes and any witness children against finalized sources.

    Missing/null is the legacy absent capability, not an empty catalogue. An
    optional witness may be absent from a route-only v1 index; if present its
    complete edition population, source ownership and every byte seal are proven.
    """
    _require(isinstance(manifest, dict), "Invalid directory source manifest.")
    directory = manifest.get("originalPlatformIndex")
    if directory is None:
        return []
    # Measure the supplied semantic value before any source-model construction.
    _tree(directory)
    _require(len(canonical_bytes(directory)) <= MAX_OPTIONAL_INDEX_BYTES, "Directory inline byte bound exceeded.")
    groups = _model(manifest, located_items)
    entries = _inline_shape(directory, manifest)
    expected = {entry["tmdbNetworkId"]: entry for entry in _inline(groups)["entries"]}
    _require(entries.keys() == expected.keys(), "Directory service coverage disagrees.")
    children, child_names = [], set()

    def retain(ref):
        if ref["file"] not in child_names:
            child_names.add(ref["file"])
            children.append(ref)

    for identifier, entry in entries.items():
        source = expected[identifier]
        for field in ("name", "type", "catalogEditionCount", "verifiedWorkCount"):
            _require(canonical_bytes(entry[field]) == canonical_bytes(source[field]), "Directory service facts disagree.")
        _require(entry["byLanguage"].keys() == source["byLanguage"].keys(), "Directory language coverage disagrees.")
        for language, bucket in entry["byLanguage"].items():
            source_bucket = source["byLanguage"][language]
            for field in ("catalogEditionCount", "verifiedWorkCount", "discoveryEligibleEditionCount", "shardOrdinals"):
                _require(canonical_bytes(bucket[field]) == canonical_bytes(source_bucket[field]), "Directory route or counts disagree.")
            rows = groups[identifier]["languages"][language]["rows"]
            _require(all(content_id in rows for content_id in bucket.get("previewContentIds", [])),
                     "Directory preview membership disagrees.")
            if "witnessIndex" not in bucket:
                continue
            reference = bucket["witnessIndex"]
            index_payload = read_witness_artifact(output, reference, index=True)
            retain(reference)
            for field, value in _header(manifest, identifier, language, index=True).items():
                _require(canonical_bytes(index_payload[field]) == canonical_bytes(value), "Witness index ownership disagrees.")
            _require(index_payload["totalRecords"] == len(rows), "Witness index total disagrees.")
            seen = set()
            for ordinal, ref in enumerate(index_payload["pages"]):
                payload = read_witness_artifact(output, ref, index=False)
                retain(ref)
                for field, value in _header(manifest, identifier, language, index=False).items():
                    _require(canonical_bytes(payload[field]) == canonical_bytes(value), "Witness page ownership disagrees.")
                _require(payload["pageIndex"] == ordinal, "Witness page order disagrees.")
                for row in payload["items"]:
                    content_id = row["contentId"]
                    _require(content_id not in seen and content_id in rows
                             and _child_bytes(row) == _child_bytes(rows[content_id]),
                             "Witness edition projection or membership disagrees.")
                    seen.add(content_id)
            _require(seen == rows.keys(), "Witness edition coverage is incomplete.")
    return children
