#!/usr/bin/env python3
"""Build SKY TV XMLTV, app EPG, and personalization metadata safely.

The production workflow gives this builder an ephemeral CSV snapshot read from
the private Google Sheet, then it parses the EPGShare ALL_SOURCES1 XML exactly
once. Selected programme rows are spooled to
SQLite, so memory usage is bounded by the mapping and one output schedule rather
than by the 1.9+ GiB expanded source document.

The existing SKY TV app EPG remains schema v1.  Personalization data is emitted
as a separate ``server_X_metadata.json.gz`` companion so already-deployed app
parsers cannot be broken by the new metadata fields.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import io
import json
import math
import os
import random
import re
import shutil
import sqlite3
import sys
import time
import unicodedata
import xml.parsers.expat as expat
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Generator
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache, partial
from itertools import chain
from pathlib import Path
from typing import Any, BinaryIO, Iterable, Iterator, Mapping, NamedTuple, Sequence
from urllib.parse import quote, urljoin, urlparse

import requests
from lxml import etree

if __package__:
    from . import adult_channels
    from .adult_channels import fold as _security_normalize_text
    from .app_guide_check import app_keeps
    from .channel_metadata_enrichment import (
        COUNTRY_REGIONS, ChannelRegistry, RegistryError, enrich_metadata, language_evidence)
    from .logo_enrichment import RegistryLogoIndex, normalize_logo_url, logo_provenance, load_logo_verification
    from .epg_selection_spool import SpoolError, copy_and_open_verified_spool
    from .epg_programme_details import details_json, parse_details_json, xmltv_programme_details
    from . import event_name_clock, event_name_history
    from . import provider_event_guide, provider_event_slots, provider_presentation
    from . import private_panel_cache
    from . import provider_guide_links, verified_guide_connections, tivimate_entries, tivimate_guide_health
    from . import market_name_guide_connections
    from . import channel_countries, channel_groups, channel_names
    from . import provider_list_profile
    from . import tvmaze_programme_fill
    from . import provider_logo_policy
    from . import live_genre_evidence
    from . import live_sports_feed
    from . import source_clock
    from . import doubled_programmes
    from . import guide_lengthening
    from . import guide_repair
    from . import kept_listings
    from . import listing_clocks
    from . import provider_guide_owner
    from . import register_names
    from . import same_programmes, second_guide_source
    from . import borrowed_listings
    from . import brand_logos
    from . import commons_logos
    from . import event_days, event_replays
    from . import faith_channels
    from . import west_feeds
    from .side_by_side import MANY_CHANNELS, for_each, side_by_side
    from .xmltv_programmes import (
        INVALID_XML_RE, MAX_CATEGORY_VALUES, MAX_RECORD_CHILD_ELEMENTS, child_texts, clean_identifier, clean_text, local_name,
        parse_xmltv_time, preferred_child_text, programme_quality, read_programme,
    )
else:
    import adult_channels
    from adult_channels import fold as _security_normalize_text
    from app_guide_check import app_keeps
    from channel_metadata_enrichment import (
        COUNTRY_REGIONS, ChannelRegistry, RegistryError, enrich_metadata, language_evidence)
    from logo_enrichment import RegistryLogoIndex, normalize_logo_url, logo_provenance, load_logo_verification
    from epg_selection_spool import SpoolError, copy_and_open_verified_spool
    from epg_programme_details import details_json, parse_details_json, xmltv_programme_details
    import event_name_clock
    import event_name_history
    import provider_event_guide
    import provider_event_slots
    import provider_presentation
    import private_panel_cache
    import tvmaze_programme_fill
    import provider_guide_links
    import verified_guide_connections
    import market_name_guide_connections
    import channel_countries
    import channel_groups
    import channel_names
    import provider_list_profile
    import tivimate_entries
    import tivimate_guide_health
    import provider_logo_policy
    import live_genre_evidence
    import live_sports_feed
    import source_clock
    import doubled_programmes
    import guide_lengthening
    import guide_repair
    import kept_listings
    import listing_clocks
    import provider_guide_owner
    import register_names
    import same_programmes
    import second_guide_source
    import borrowed_listings
    import brand_logos
    import commons_logos
    import event_days
    import event_replays
    import faith_channels
    import west_feeds
    from side_by_side import MANY_CHANNELS, for_each, side_by_side
    from xmltv_programmes import (
        INVALID_XML_RE, MAX_CATEGORY_VALUES, MAX_RECORD_CHILD_ELEMENTS, child_texts, clean_identifier, clean_text, local_name,
        parse_xmltv_time, preferred_child_text, programme_quality, read_programme,
    )


PIPELINE_VERSION = "1.0"
PIPELINE_BUILD_ID = "SKYTV-EPG-V1-2026-09-15"
APP_SCHEMA_VERSION = 1
RICH_APP_SCHEMA_VERSION = 2
METADATA_SCHEMA_VERSION = 1
LOGO_POLICY = "SHEET_OR_EXACT_SOURCE_REGISTRY_REVIEWED_BRAND_WITH_DISCLOSED_ARTWORK_FALLBACK"
MAPPING_SNAPSHOT_MANIFEST_SCHEMA = "skytv-private-mapping-snapshot-v1"
MAX_MAPPING_SNAPSHOT_MANIFEST_BYTES = 256 * 1024
EFFECTIVE_QUARANTINE_REASON = (
    "Effective snapshot quarantine: provider identity or schema review; "
    "the Google Sheet Mappings row was not changed."
)
LEGACY_EFFECTIVE_QUARANTINE_REASON = (
    "Effective snapshot quarantine: OPEN Sync Alerts stream-ID reuse "
    "review; the Google Sheet Mappings row was not changed."
)
RESERVED_EFFECTIVE_QUARANTINE_REASONS = frozenset(
    {EFFECTIVE_QUARANTINE_REASON, LEGACY_EFFECTIVE_QUARANTINE_REASON}
)
PROVIDER_EVENT_RUNTIME_REASON = "providerEventInventory"
RENAMED_CHANNEL_REASON = (
    "Read again under the provider's current name; nothing of the stream's "
    "earlier channel is kept."
)
GROUP_HEADER_RUNTIME_REASON = "providerGroupHeader"
SOURCE_CLOCK_RUNTIME_REASON = "sourceClockUnproven"
SISTER_GUIDE_RUNTIME_REASON = "stationsOtherChannel"
FOREIGN_GUIDE_RUNTIME_REASON = "providerGuideOfAnotherChannel"
BORROWED_LISTING_RUNTIME_REASON = "listingOfAnotherChannel"
# A real guide was there, and was taken off because it told the viewer something wrong.
WITHHELD_GUIDE_REASONS = frozenset({
    SOURCE_CLOCK_RUNTIME_REASON, SISTER_GUIDE_RUNTIME_REASON, FOREIGN_GUIDE_RUNTIME_REASON,
    BORROWED_LISTING_RUNTIME_REASON})
# The app keeps the whole guide in memory, and up to beta 23 two of them while it
# reads a new one: with more programmes than this, devices that give an app
# 128 MB close it. From beta 24 on 480,000 fit; no app takes more than 500,000.
MAX_APP_PROGRAMMES = 325_000
# A provider's own guide that ends sooner than this is filled up to here.
FILLED_GUIDE_SECONDS = 36 * 3600
# Source clock for provider ISO timestamps that omit their own time zone, as in
# "start:2026-10-16 01:00:00".  A stamp in parentheses after an event name
# belongs to the event's service instead (provider_event_guide).
PROVIDER_EVENT_NAIVE_ISO_TIMEZONES = {"server_3": "+01:00"}
PROVIDER_EVENT_REVIEW_ACTIONS = frozenset(
    {"REVIEW", "UNMATCHED", "NO_EPG", "UNRESOLVED"}
)
DEFAULT_ALL_SOURCE_URL = (
    "https://epgshare01.online/epgshare01/"
    "epg_ripper_ALL_SOURCES1.xml.gz"
)
DEFAULT_SERVERS = ("server_1", "server_2", "server_3")
REJECTED_ACTIONS = frozenset(
    {
        "REVIEW",
        "UNMATCHED",
        "NO_EPG",
        "UNRESOLVED",
        "SKIP",
        "IGNORE",
        "REJECTED",
    }
)
ACTIVE_ACTIONS = frozenset(
    {"KEEP_PANEL", "AUTO_EPGSHARE", "AUTO_DUMMY", "MANUAL", "APPROVED"}
)
ALLOWED_ACTIONS = ACTIVE_ACTIONS | REJECTED_ACTIONS
TRUE_VALUES = frozenset({"1", "true", "yes", "y", "on", "enabled"})
FALSE_VALUES = frozenset({"0", "false", "no", "n", "off", "disabled"})
MAX_MAPPING_BYTES = 50 * 1024 * 1024
MAX_MAPPING_ROWS = 250_000
MAX_PROVIDER_INVENTORY_BYTES = 80 * 1024 * 1024
MAX_SOURCE_COMPRESSED_BYTES = 1024 * 1024 * 1024
MAX_SOURCE_EXPANDED_BYTES = 4 * 1024 * 1024 * 1024
MAX_SOURCE_ELEMENTS = 20_000_000
MAX_XML_PROLOG_BYTES = 2 * 1024 * 1024
SQLITE_BATCH_SIZE = 2_000
PROGRESS_EVERY_ELEMENTS = 250_000
# Per-stream schedules are intentionally day-sized by default. At production
# scale (roughly thirteen thousand placeholder streams), shorter repeated
# blocks add hundreds of thousands of rows without adding real programme facts.
DEFAULT_SYNTHETIC_BLOCK_HOURS = 24
DEFAULT_SYNTHETIC_EVENT_WINDOW_HOURS = 6
DEFAULT_SYNTHETIC_FUTURE_DAYS = 7
MAX_SYNTHETIC_PROGRAMME_ROWS = 2_000_000

SHEET_COLUMNS = (
    "server_id",
    "server_label",
    "region_code",
    "genre",
    "primary_language",
    "stream_id",
    "enabled",
    "channel_name",
    "canonical_name",
    "category_id",
    "category_name",
    "channel_number",
    "country_codes",
    "language_codes",
    "subgenres",
    "sport_codes",
    "religion_codes",
    "audience_codes",
    "content_rating",
    "channel_role",
    "tags",
    "sort_priority",
    "action",
    "source",
    "epg_feed",
    "epg_id",
    "logo_url",
    "metadata_status",
    "metadata_source",
    "metadata_confidence",
    "metadata_locked",
    "reason",
    "notes",
)

REGIONS = frozenset(
    {
        "global",
        "north_america",
        "latin_america",
        "caribbean",
        "europe",
        "middle_east",
        "africa",
        "south_asia",
        "southeast_asia",
        "east_asia",
        "oceania",
        "unknown",
    }
)
GENRES = frozenset(
    {
        "sports",
        "religion",
        "news",
        "entertainment",
        "movies",
        "kids",
        "documentary",
        "music",
        "lifestyle",
        "education",
        "shopping",
        "general",
        "events",
        "adult",
        "unknown",
    }
)
SPORTS = frozenset(
    {
        "cricket",
        "soccer",
        "american_football",
        "canadian_football",
        "rugby_union",
        "rugby_league",
        "field_hockey",
        "ice_hockey",
        "basketball",
        "baseball",
        "tennis",
        "golf",
        "motorsport",
        "boxing",
        "mma",
        "wrestling",
        "kabaddi",
        "badminton",
        "athletics",
        "cycling",
        "multi_sport",
        "other_sport",
        "unknown",
    }
)
RELIGIONS = frozenset(
    {
        "sikhism",
        "hinduism",
        "islam",
        "christianity",
        "buddhism",
        "jainism",
        "judaism",
        "multi_faith",
        "general_spirituality",
        "unknown",
    }
)
AUDIENCES = frozenset({"general", "family", "kids", "teens", "adults"})
CONTENT_RATINGS = frozenset(
    {"general", "parental_guidance", "mature", "adult", "unknown"}
)
CHANNEL_ROLES = frozenset(
    {"linear", "event", "ppv", "timeshift", "radio", "virtual", "unknown"}
)
METADATA_STATUSES = frozenset({"approved", "auto", "review", "unknown"})
METADATA_SOURCES = frozenset(
    {
        "manual",
        "registry",
        "epgshare",
        "provider_category",
        "channel_name",
        "default",
    }
)
TOKEN_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
SERVER_RE = re.compile(r"^server_(\d+)$")

class BuildError(RuntimeError):
    """A safe production error that never includes credentials."""


class PanelSourceUnavailable(BuildError):
    """A transient native-panel outage that may use a truthful runtime guide."""

    def __init__(
        self, server_id: str, last_result: str, *, attempts: int = 3,
        next_attempt_at: int | None = None,
    ) -> None:
        self.server_id = clean_text(server_id, 40)
        self.last_result = clean_text(last_result, 80) or "request error"
        self.attempts = attempts
        self.next_attempt_at = next_attempt_at
        super().__init__(
            f"{self.server_id} panel XMLTV download failed after {attempts} attempt(s) "
            f"(last result: {self.last_result})."
        )


class _XmlRootReached(RuntimeError):
    """Private control-flow signal used to stop the bounded prolog parser."""


@dataclass
class ChannelMetadata:
    region: str
    countries: list[str]
    primary_language: str
    languages: list[str]
    genre: str
    subgenres: list[str]
    sports: list[str]
    religions: list[str]
    audiences: list[str]
    content_rating: str
    channel_role: str
    tags: list[str]
    status: str
    source: str
    confidence: float
    locked: bool


@dataclass
class MappingRow:
    row_number: int
    server_id: str
    server_label: str
    stream_id: str
    enabled: bool
    channel_name: str
    canonical_name: str
    category_id: str
    category_name: str
    channel_number: str
    action: str
    requested_source: str
    effective_source: str
    epg_feed: str
    epg_id: str
    logo_url: str
    sort_priority: int
    reason: str
    notes: str
    metadata: ChannelMetadata
    runtime_synthetic_reason: str = ""
    provider_name_aliases: tuple[str, ...] = ()
    provider_epg_id_aliases: tuple[str, ...] = ()
    metadata_evidence: dict[str, Any] = field(default_factory=dict)
    runtime_epg_id: str = ""
    channel_group: dict[str, Any] | None = None
    display_name: str = ""
    # When this stream first carried its present name, and the last time it did not
    # (event_name_history).  Unknown for names whose time does not depend on it.
    name_seen_epoch: int | None = None
    name_absent_epoch: int | None = None
    # The game in this stream's name was played before (event_replays).
    shows_replay: bool = False
    # When it begins by the guides of other channels: its name gives no day or no time zone (event_days).
    proven_start_epoch: int | None = None
    # Its name is only a number, in a series whose games the provider names (provider_event_slots).
    is_place_without_a_game: bool = False
    # Its folder and name as the list writes them, where category_name and channel_name are written for the steps that
    # read them: "United Kingdom: BBC One" in "Sports | United Kingdom" (list_habits, unnamed_countries).
    listed_category: str = ""
    listed_name: str = ""

    @property
    def schedule_channel_key(self) -> str:
        """A source-bound runtime key; authoritative mapping spelling stays intact."""
        return self.runtime_epg_id or self.epg_id

    @property
    def uses_local_synthetic(self) -> bool:
        return self.requested_source == "dummy" or bool(
            self.runtime_synthetic_reason
        )

    @property
    def source_key(self) -> str:
        if self.uses_local_synthetic:
            # Runtime panel-outage fallbacks are deliberately per stream too.
            # They never reuse a native ID in the EPGShare namespace and never
            # mutate the authoritative Sheet mapping.
            return f"synthetic:{self.synthetic_identity}"
        if self.effective_source == "panel":
            return f"panel:{self.server_id}"
        return "epgshare01"

    @property
    def synthetic_identity(self) -> str:
        identity = f"{self.server_id}\0{self.stream_id}".encode("utf-8")
        return hashlib.sha256(identity).hexdigest()

    @property
    def schedule_key(self) -> str:
        if self.uses_local_synthetic:
            return f"DUMMY_CHANNELS::{self.synthetic_identity}"
        elif self.effective_source == "panel" or self.source_policy_blocked:
            prefix = "PANEL"
        else:
            prefix = self.epg_feed or "ALL_SOURCES1"
        return f"{prefix}::{self.schedule_channel_key}"

    @property
    def source_policy_blocked(self) -> bool:
        """Keep a native panel ID out of Server 1's EPGShare namespace.

        Native provider IDs are not interchangeable with EPGShare IDs.  Even
        when the same spelling happens to exist in both catalogs, treating it
        as an automatic match can attach an unrelated schedule.  A reviewer
        enables the row by selecting an EPGShare ID and changing its source.
        """
        return (
            not self.uses_local_synthetic
            and self.server_id == "server_1"
            and self.requested_source == "panel"
        )

    @property
    def runtime_eligible(self) -> bool:
        return (
            self.enabled
            and self.action.upper() not in REJECTED_ACTIONS
            and bool(self.epg_id)
            and not self.source_policy_blocked
        )


@dataclass
class SourceStats:
    source_key: str
    compressed_bytes: int = 0
    expanded_bytes: int = 0
    total_elements: int = 0
    channel_elements: int = 0
    unique_channel_ids: int = 0
    duplicate_channel_ids: int = 0
    programme_elements: int = 0
    selected_channels: int = 0
    selected_programmes: int = 0
    duplicate_programmes: int = 0
    invalid_start: int = 0
    synthesized_stop: int = 0
    blank_title: int = 0
    outside_window: int = 0

    def public_dict(self) -> dict[str, Any]:
        return {
            "sourceKey": self.source_key,
            "compressedBytes": self.compressed_bytes,
            "expandedBytes": self.expanded_bytes,
            "totalElements": self.total_elements,
            "channelElements": self.channel_elements,
            "uniqueChannelIds": self.unique_channel_ids,
            "duplicateChannelIds": self.duplicate_channel_ids,
            "programmeElements": self.programme_elements,
            "selectedChannels": self.selected_channels,
            "selectedProgrammes": self.selected_programmes,
            "duplicateProgrammes": self.duplicate_programmes,
            "invalidStartRows": self.invalid_start,
            "synthesizedStopRows": self.synthesized_stop,
            "blankTitleRows": self.blank_title,
            "outsideWindowRows": self.outside_window,
        }


class LimitedReader:
    """Count expanded bytes and stop unexpected decompression growth."""

    def __init__(
        self, raw: BinaryIO, maximum: int, *, close_raw: bool = True
    ) -> None:
        self.raw = raw
        self.maximum = int(maximum)
        self.count = 0
        self.close_raw = bool(close_raw)

    def read(self, size: int = -1) -> bytes:
        data = self.raw.read(size)
        self.count += len(data)
        if self.count > self.maximum:
            raise BuildError(
                f"Expanded XML exceeded the configured {self.maximum:,}-byte limit."
            )
        return data

    def close(self) -> None:
        if self.close_raw:
            self.raw.close()

    def __enter__(self) -> "LimitedReader":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


def utc_iso(epoch: int | None) -> str | None:
    if epoch is None:
        return None
    return (
        datetime.fromtimestamp(int(epoch), tz=timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def unescape_spreadsheet_text(value: object) -> str:
    """Undo the standard spreadsheet literal-text escape when reading CSV."""
    text = str(value or "")
    if len(text) >= 2 and text[0] == "'" and text[1] in "=+-@":
        return text[1:]
    return text


def spreadsheet_safe_cell(value: object) -> object:
    """Prevent spreadsheet software from executing report/seed text as code."""
    if not isinstance(value, str):
        return value
    if value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def json_compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_open_file(handle: BinaryIO) -> str:
    """Hash one already-open regular file without changing its position.

    Callers which must bind provenance to later reads should keep ``handle``
    open and pass that same handle to :func:`open_limited_xml_handle`.  Hashing
    a path and opening the path again leaves an atomic-replacement race between
    those two operations.
    """
    position = handle.tell()
    digest = hashlib.sha256()
    try:
        handle.seek(0)
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    finally:
        handle.seek(position)
    return digest.hexdigest()


def stream_sort_key(value: object) -> tuple[object, ...]:
    text = str(value or "").strip()
    try:
        return (0, int(text), text)
    except (TypeError, ValueError):
        return (1, text.casefold(), text)


def parse_bool(value: object, *, default: bool, field_name: str) -> bool:
    text = str(value or "").strip().casefold()
    if not text:
        return default
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    raise BuildError(f"{field_name} must be TRUE or FALSE, not {value!r}.")


def normalize_server_id(value: object) -> str:
    text = clean_text(value, 40).casefold().replace("-", "_")
    text = re.sub(r"\s+", "_", text)
    match = re.fullmatch(r"(?:server_?)?(\d+)", text)
    if match:
        return f"server_{int(match.group(1))}"
    if SERVER_RE.fullmatch(text):
        return text
    raise BuildError(f"Invalid server_id {value!r}; use Server 1 or server_1 form.")


def split_values(value: object, *, lowercase: bool = True) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for item in str(value or "").split("|"):
        item = clean_text(item, 80)
        if lowercase:
            item = item.casefold().replace(" ", "_").replace("-", "_")
        key = item.casefold()
        if item and key not in seen:
            seen.add(key)
            values.append(item)
    return values


def validate_token_list(
    values: list[str], allowed: frozenset[str] | None, field_name: str
) -> None:
    invalid = [value for value in values if not TOKEN_RE.fullmatch(value)]
    if allowed is not None:
        invalid.extend(value for value in values if value not in allowed)
    if invalid:
        raise BuildError(
            f"Invalid {field_name} value(s): {', '.join(sorted(set(invalid)))}."
        )
    if "unknown" in values and len(values) > 1:
        raise BuildError(f"{field_name}: unknown cannot coexist with a specific value.")


def infer_region_country(
    text: str, epg_id: str, epg_feed: str = ""
) -> tuple[str, list[str], float]:
    folded = text.casefold()
    structured_india = re.search(
        r"(?m)^\s*in(?:\s*[|:/]|\s+-\s+)", folded
    ) or re.search(
        r"(?m)^\s*IN-(?:PUNJ|HIN|ENG|TAM|TEL|MAL|KAN|MAR|GUJ|BENG|URD|SPORTS?)\b",
        text,
    )
    if structured_india:
        return "south_asia", ["IN"], 0.78
    rules = (
        (r"\b(?:pakistan|pakistani)\b", "south_asia", "PK"),
        (r"\b(?:india|indian)\b", "south_asia", "IN"),
        (r"\b(?:bangladesh|bangladeshi)\b", "south_asia", "BD"),
        (r"\b(?:sri lanka|sri lankan)\b", "south_asia", "LK"),
        (r"\b(?:nepal|nepali)\b", "south_asia", "NP"),
        (r"\bcanada|canadian\b", "north_america", "CA"),
        (r"\b(?:usa|u\.s\.|united states)\b", "north_america", "US"),
        (r"\b(?:uk|british|united kingdom)\b", "europe", "GB"),
        (r"\b(?:australia|australian)\b", "oceania", "AU"),
        (r"\b(?:new zealand)\b", "oceania", "NZ"),
        (r"\b(?:uae|united arab emirates|emirati)\b", "middle_east", "AE"),
        (r"\bmiddle east(?:ern)?\b", "middle_east", ""),
        (r"\bcaribbean\b", "caribbean", ""),
        (r"\b(?:latin america|latino)\b", "latin_america", ""),
        (r"\bafrica(?:n)?\b", "africa", ""),
        (r"\bsouth asia(?:n)?\b", "south_asia", ""),
        (r"\bsoutheast asia(?:n)?\b", "southeast_asia", ""),
        (r"\beast asia(?:n)?\b", "east_asia", ""),
        (r"\boceania\b", "oceania", ""),
        (r"\beurope(?:an)?\b", "europe", ""),
    )
    for pattern, region, country in rules:
        if re.search(pattern, folded, re.I):
            return region, [country] if country else [], 0.78
    suffix = epg_id.casefold().rsplit(".", 1)[-1]
    country_by_suffix = {
        "in": ("south_asia", "IN"),
        "pk": ("south_asia", "PK"),
        "bd": ("south_asia", "BD"),
        "lk": ("south_asia", "LK"),
        "np": ("south_asia", "NP"),
        "ca": ("north_america", "CA"),
        "ca2": ("north_america", "CA"),
        "us": ("north_america", "US"),
        "us2": ("north_america", "US"),
        "us_locals1": ("north_america", "US"),
        "uk": ("europe", "GB"),
        "gb": ("europe", "GB"),
        "ae": ("middle_east", "AE"),
        "au": ("oceania", "AU"),
        "nz": ("oceania", "NZ"),
    }
    if suffix in country_by_suffix:
        region, country = country_by_suffix[suffix]
        return region, [country], 0.88
    feed_key = clean_text(epg_feed, 80).upper()
    feed_defaults = {
        "CA2": ("north_america", "CA"),
        "IN1": ("south_asia", "IN"),
        "IN2": ("south_asia", "IN"),
        "IN4": ("south_asia", "IN"),
        "UK1": ("europe", "GB"),
        "US2": ("north_america", "US"),
        "US_LOCALS1": ("north_america", "US"),
        "US_SPORTS1": ("north_america", "US"),
        "FANDUEL1": ("north_america", "US"),
    }
    if feed_key in feed_defaults:
        region, country = feed_defaults[feed_key]
        return region, [country], 0.80
    return "unknown", [], 0.45


LANGUAGE_RULES: tuple[tuple[str, str], ...] = (
    (r"\b(?:punjabi|panjabi|punjab|punj|pjb|gurbani|kirtan)\b|(?:^|[\s|:/-])pb(?:[\s|:/-]|$)", "pa"),
    (r"\bhindi\b|(?:^|[\s|:/-])hin(?:[\s|:/-]|$)", "hi"),
    (r"\burdu\b", "ur"),
    (r"\btamil\b", "ta"),
    (r"\btelugu\b", "te"),
    (r"\b(?:bengali|bangla)\b", "bn"),
    (r"\bgujarati\b|(?:^|[\s|:/-])gjr(?:[\s|:/-]|$)", "gu"),
    (r"\bmarathi\b", "mr"),
    (r"\bmalayalam\b", "ml"),
    (r"\bkannada\b", "kn"),
    (r"\bbhojpuri\b", "bho"),
    (r"\b(?:odia|oriya)\b", "or"),
    (r"\bassamese\b", "as"),
    (r"\bnepali\b", "ne"),
    (r"\b(?:sinhala|sinhalese)\b", "si"),
    (r"\benglish\b|(?:^|[\s|:/-])eng(?:[\s|:/-]|$)", "en"),
    (r"\bfrench\b", "fr"),
    (r"\bspanish\b", "es"),
    (r"\barabic\b", "ar"),
    (r"\b(?:mandarin|cantonese|chinese)\b", "zh"),
    (r"\bjapanese\b", "ja"),
    (r"\bkorean\b", "ko"),
    (r"\bportuguese\b", "pt"),
    (r"\bgerman\b", "de"),
    (r"\bitalian\b", "it"),
)


def infer_language(text: str) -> tuple[str, list[str], float]:
    """The languages that the lines of ``text``, a channel's names and guide ID, say it is in."""
    text = "\n".join(map(language_evidence, text.splitlines()))
    found: list[str] = []
    for pattern, code in LANGUAGE_RULES:
        if re.search(pattern, text, re.I) and code not in found:
            found.append(code)
    if not found:
        return "und", ["und"], 0.45
    return (found[0] if len(found) == 1 else "mul"), found, 0.82


def infer_genre(text: str) -> tuple[str, list[str], float]:
    # Adult content must win before movie/lifestyle keywords so parental
    # exclusion cannot be bypassed by a label such as "PORNO MOVIES".
    if adult_channels.says_adult(text):
        return "adult", [], 0.97
    if faith_channels.says_religious(text):
        return "religion", ["worship"], 0.88
    folded = _security_normalize_text(text)
    rules: tuple[tuple[str, str, list[str], float], ...] = (
        (r"\b(?:sports?|sportowe|desporto|eurosport|fightbox|sporting tv|cricket|cric|willow|football|soccer|nfl|nba|nhl|mlb|tennis|golf|racing|boxing|mma|wrestling|kabaddi|badminton|espn|dazn)\b", "sports", ["linear_sports"], 0.86),
        (r"\b(?:news|current affairs|weather|cnn|msnbc|newsmax)\b", "news", [], 0.86),
        (r"\b(?:kids?|children|cartoon|nickelodeon|disney junior|baby)\b", "kids", [], 0.86),
        (r"\b(?:movies?|cinema|film|bollywood|hollywood|cineplex)\b", "movies", [], 0.84),
        (r"\b(?:documentary|documentaries|history|science|nature|discovery|nat geo)\b", "documentary", [], 0.82),
        (r"\b(?:music|radio|mtv|stingray|songs?|singers?)\b", "music", [], 0.78),
        (r"\b(?:shopping|shop|qvc)\b", "shopping", [], 0.80),
        (r"\b(?:education|educational|learning)\b", "education", [], 0.80),
        (r"\b(?:lifestyle|food|travel|cooking|fashion|home|hgtv)\b", "lifestyle", [], 0.74),
        (r"\b(?:events?|ppv|pay per view)\b", "events", [], 0.72),
        (r"\b(?:entertainment|drama|comedy|series|general)\b", "entertainment", ["general_entertainment"], 0.70),
    )
    for pattern, genre, subgenres, confidence in rules:
        if re.search(pattern, folded, re.I):
            return genre, subgenres, confidence
    return "unknown", [], 0.45


def infer_sports(text: str, genre: str) -> list[str]:
    if genre != "sports":
        return []
    folded = text.casefold()
    if live_sports_feed.HORSE_RACING_RE.search(folded):
        return ["other_sport"]
    rules = (
        (r"\b(?:cricket|willow|ipl|psl|bbl|wpl|t20|odi|the ashes|cric)\b", "cricket"),
        (r"\b(?:soccer|football|epl|uefa|fifa|la liga|bundesliga)\b", "soccer"),
        (r"\b(?:nfl|american football)\b", "american_football"),
        (r"\b(?:nhl|ice hockey)\b", "ice_hockey"),
        (r"\b(?:nba|basketball)\b", "basketball"),
        (r"\b(?:mlb|baseball)\b", "baseball"),
        (r"\btennis\b", "tennis"),
        (r"\bgolf\b", "golf"),
        (r"\b(?:formula ?1|f1|motogp|racing|motorsport)\b", "motorsport"),
        (r"\bboxing\b", "boxing"),
        (r"\b(?:mma|ufc)\b", "mma"),
        (r"\bwrestling\b", "wrestling"),
        (r"\bkabaddi\b", "kabaddi"),
        (r"\bbadminton\b", "badminton"),
    )
    found = [code for pattern, code in rules if re.search(pattern, folded, re.I)]
    return list(dict.fromkeys(found)) or ["multi_sport"]


def infer_religions(text: str, genre: str) -> list[str]:
    if genre != "religion":
        return []
    return faith_channels.faiths(text) or ["general_spirituality"]


_RADIO_ROLE_RE = re.compile(
    # "AM" alone is not radio evidence: providers use "|AM|" for the Americas
    # region and "9:00 AM" for event clocks.  Accept an AM band only with a
    # frequency (for example "1010 AM"), never after a clock separator.
    r"\bradio\b|(?<![|\w])fm(?![|\w])|(?<![:\d.])\b\d{3,4}\s*am\b"
)


# "+1" marks a one-hour timeshift whether or not it is spaced ("HBO +1",
# "HBO+1", "Channel 4+1", "(+1)").  "+10" or "++1" are not that marker, and
# the Ukrainian brand "1+1" is a channel name, not a shifted feed.
_TIMESHIFT_ROLE_RE = re.compile(
    r"(?<!\+)\+\s?1(?![\d+])|\b(?:plus one|timeshift)\b"
)
_ONE_PLUS_ONE_BRAND_RE = re.compile(r"(?<![\w+])1\+1(?![\d+])")


def infer_role(text: str) -> str:
    folded = text.casefold()
    dated_slot = any(
        provider_event_slots.dated_event_slot(line) is not None
        for line in text.splitlines()
    )
    if not dated_slot and _RADIO_ROLE_RE.search(folded):
        return "radio"
    if re.search(r"\b(?:ppv|pay per view)\b", folded):
        return "ppv"
    if dated_slot:
        return "event"
    if re.search(r"\b(?:event|stream|feed|slot)\s*\d+\b|\bvs\.?\b", folded):
        return "event"
    if _TIMESHIFT_ROLE_RE.search(_ONE_PLUS_ONE_BRAND_RE.sub(" ", folded)):
        return "timeshift"
    if re.search(r"\b24\s*[/x.-]\s*7\b", folded):
        return "virtual"
    return "linear"


def _row_identity_text(row: MappingRow) -> str:
    return "\n".join(
        value for value in (row.channel_name, row.canonical_name, row.epg_id) if value
    )


def apply_live_genre_evidence(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *, now_epoch: int,
) -> tuple[list[MappingRow], dict[str, int]]:
    """Fill unknown genres only where group label, exact schedule and other servers agree."""

    def row_sports(row: MappingRow, genre: str) -> list[str]:
        sports = infer_sports(_row_identity_text(row), genre)
        if sports == ["multi_sport"]:
            sports = infer_sports(row.category_name + "\n" + _row_identity_text(row), genre)
        return sports

    def row_religions(row: MappingRow, genre: str) -> list[str]:
        religions = infer_religions(_row_identity_text(row), genre)
        if religions == ["general_spirituality"]:
            religions = infer_religions(row.category_name + "\n" + _row_identity_text(row), genre)
        return religions

    return live_genre_evidence.apply_genre_evidence(
        rows, connection, now_epoch=now_epoch,
        identity_genre=lambda row: infer_genre(_row_identity_text(row))[0],
        infer_sports=row_sports, infer_religions=row_religions,
    )


def build_metadata(raw: Mapping[str, str], row_number: int) -> ChannelMetadata:
    locked = parse_bool(
        raw.get("metadata_locked", ""), default=False,
        field_name=f"row {row_number} metadata_locked",
    )
    dummy_mapping = (
        clean_text(raw.get("source", ""), 40).casefold() == "dummy"
        or clean_text(raw.get("epg_feed", ""), 80).casefold()
        == "dummy_channels"
    )
    evidence_fields = ["category_name", "channel_name", "canonical_name"]
    base_evidence = "\n".join(
        clean_text(raw.get(name, ""), 300)
        for name in evidence_fields
    )
    epg_id_evidence = clean_text(raw.get("epg_id", ""), 300)
    classification_evidence = "\n".join(
        value for value in (base_evidence, epg_id_evidence) if value
    )
    identity_evidence = "\n".join(
        clean_text(raw.get(name, ""), 300)
        for name in ("channel_name", "canonical_name", "epg_id")
    )
    location_evidence = base_evidence if dummy_mapping else classification_evidence
    explicit_fields = any(
        clean_text(raw.get(name, ""), 200)
        for name in (
            "region_code", "genre", "primary_language", "country_codes",
            "language_codes", "subgenres", "sport_codes", "religion_codes",
            "audience_codes", "content_rating", "channel_role", "tags",
        )
    )

    inferred_region, inferred_countries, region_confidence = infer_region_country(
        location_evidence,
        "" if dummy_mapping else clean_text(raw.get("epg_id", ""), 240),
        "" if dummy_mapping else clean_text(raw.get("epg_feed", ""), 80),
    )
    inferred_primary, inferred_languages, language_confidence = infer_language(
        # Provider categories describe browsing groups, not a channel's audio.
        identity_evidence
    )
    inferred_genre, inferred_subgenres, genre_confidence = infer_genre(
        classification_evidence
    )

    region = clean_text(raw.get("region_code", ""), 40).casefold() or (
        "unknown" if locked else inferred_region
    )
    sheet_genre = clean_text(raw.get("genre", ""), 40).casefold()
    if sheet_genre == "unknown" and not locked:
        # Discovery seeds the Sheet with its inferred values, including
        # "unknown".  On an unlocked row that is not a reviewer decision, so it
        # must not stop current rules from classifying the channel.
        sheet_genre = ""
    # Another stored guess. An ESPN channel was for adults since it once showed an
    # "Adult Kickball Tournament"; its own name says that it is a sports channel.
    outdated_adult_guess = (
        sheet_genre == "adult" and not locked
        and clean_text(raw.get("metadata_status", ""), 30).casefold() != "approved"
        and infer_genre(identity_evidence)[0] not in {"adult", "unknown"}
    )
    # And another. A college game was religious for "Dallas Christian College", and Daystar entertainment.
    outdated_faith_guess = (
        sheet_genre not in {"", "adult"} and not locked
        and clean_text(raw.get("metadata_status", ""), 30).casefold() != "approved"
        and clean_text(raw.get("metadata_source", ""), 40).casefold() != "manual"
        and (sheet_genre == "religion") != faith_channels.says_religious(classification_evidence)
    )
    if outdated_adult_guess or outdated_faith_guess:
        sheet_genre = ""
    genre = sheet_genre or ("unknown" if locked else inferred_genre)
    if inferred_genre == "adult":
        # Strong adult evidence is a parental-safety boundary and cannot be
        # weakened by a contradictory Sheet genre cell.
        genre = "adult"
    countries = split_values(raw.get("country_codes", ""), lowercase=False)
    countries = [value.upper() for value in countries]
    if not countries and not locked:
        countries = inferred_countries
    languages = split_values(raw.get("language_codes", ""), lowercase=False)
    if not languages and not locked:
        languages = inferred_languages
    primary_language = clean_text(raw.get("primary_language", ""), 24) or (
        "und" if locked else inferred_primary
    )
    subgenres = [] if outdated_faith_guess else split_values(raw.get("subgenres", ""))
    if not subgenres and not locked:
        subgenres = inferred_subgenres
    sports = [] if outdated_faith_guess else split_values(raw.get("sport_codes", ""))
    if sports == ["motorsport"] and not locked and live_sports_feed.HORSE_RACING_RE.search(identity_evidence):
        # Discovery stored a guess: an older rule took every race for one of cars.
        sports = []
    if not sports and not locked:
        sports = infer_sports(identity_evidence, genre)
        if sports == ["multi_sport"]:
            sports = infer_sports(classification_evidence, genre)
    religions = [] if outdated_faith_guess else split_values(raw.get("religion_codes", ""))
    if not religions and not locked:
        religions = infer_religions(identity_evidence, genre)
        if religions == ["general_spirituality"]:
            religions = infer_religions(classification_evidence, genre)
    audiences = [] if outdated_adult_guess else split_values(raw.get("audience_codes", ""))
    if genre == "adult":
        audiences = ["adults"]
    elif not audiences:
        audiences = ["kids"] if genre == "kids" else ["general"]
    content_rating = "" if outdated_adult_guess else clean_text(raw.get("content_rating", ""), 40).casefold()
    if genre == "adult":
        # Parental exclusion is a safety boundary, not an editable suggestion.
        content_rating = "adult"
    elif not content_rating:
        content_rating = "general"
    channel_role = clean_text(raw.get("channel_role", ""), 40).casefold()
    if channel_role == "radio" and not locked:
        # Discovery stored a guess: an older rule read "|AM| CANADA" as AM
        # radio. The row's own words decide.
        channel_role = infer_role(base_evidence)
    if not channel_role:
        channel_role = "unknown" if locked else infer_role(classification_evidence)
    tags = split_values(raw.get("tags", ""))

    if region not in REGIONS:
        raise BuildError(f"Row {row_number}: invalid region_code {region!r}.")
    if genre not in GENRES:
        raise BuildError(f"Row {row_number}: invalid genre {genre!r}.")
    if any(not re.fullmatch(r"[A-Z]{2}", value) for value in countries):
        raise BuildError(f"Row {row_number}: country_codes must be ISO alpha-2 codes.")
    if any(not LANGUAGE_RE.fullmatch(value) for value in languages):
        raise BuildError(f"Row {row_number}: invalid BCP-47 language_codes value.")
    if not LANGUAGE_RE.fullmatch(primary_language) and primary_language not in {"und", "mul"}:
        raise BuildError(f"Row {row_number}: invalid primary_language.")
    if primary_language not in {"und", "mul"} and primary_language not in languages:
        raise BuildError(
            f"Row {row_number}: primary_language must also occur in language_codes."
        )
    validate_token_list(subgenres, None, f"row {row_number} subgenres")
    validate_token_list(sports, SPORTS, f"row {row_number} sport_codes")
    validate_token_list(religions, RELIGIONS, f"row {row_number} religion_codes")
    validate_token_list(audiences, AUDIENCES, f"row {row_number} audience_codes")
    validate_token_list(tags, None, f"row {row_number} tags")
    if "multi_sport" in sports and len(sports) > 1:
        raise BuildError(f"Row {row_number}: multi_sport cannot coexist with a specific sport.")
    if "multi_faith" in religions and len(religions) > 1:
        raise BuildError(f"Row {row_number}: multi_faith cannot coexist with a specific faith.")
    if sports and genre != "sports":
        raise BuildError(f"Row {row_number}: sport_codes require genre=sports.")
    if religions and genre != "religion":
        raise BuildError(f"Row {row_number}: religion_codes require genre=religion.")
    if content_rating not in CONTENT_RATINGS:
        raise BuildError(f"Row {row_number}: invalid content_rating.")
    if channel_role not in CHANNEL_ROLES:
        raise BuildError(f"Row {row_number}: invalid channel_role.")

    status = clean_text(raw.get("metadata_status", ""), 30).casefold()
    if not status:
        status = "approved" if locked else ("auto" if not explicit_fields else "review")
    source = clean_text(raw.get("metadata_source", ""), 40).casefold()
    if not source:
        source = (
            "manual"
            if explicit_fields
            else (
                "provider_category"
                if clean_text(raw.get("category_name", ""), 200)
                else "channel_name"
            )
        )
    if status not in METADATA_STATUSES:
        raise BuildError(f"Row {row_number}: invalid metadata_status.")
    if source not in METADATA_SOURCES:
        raise BuildError(f"Row {row_number}: invalid metadata_source.")
    confidence_text = clean_text(raw.get("metadata_confidence", ""), 20)
    if confidence_text:
        try:
            confidence = float(confidence_text)
        except ValueError as exc:
            raise BuildError(f"Row {row_number}: invalid metadata_confidence.") from exc
    elif locked:
        confidence = 1.0
    elif explicit_fields:
        confidence = 0.75
    else:
        known_facet_confidences: list[float] = []
        if region != "unknown":
            known_facet_confidences.append(region_confidence)
        if languages and languages != ["und"]:
            known_facet_confidences.append(language_confidence)
        if genre != "unknown":
            known_facet_confidences.append(genre_confidence)
        confidence = min(known_facet_confidences, default=0.45)
    if not 0.0 <= confidence <= 1.0:
        raise BuildError(f"Row {row_number}: metadata_confidence must be 0..1.")

    return ChannelMetadata(
        region=region,
        countries=countries,
        primary_language=primary_language,
        languages=languages,
        genre=genre,
        subgenres=subgenres,
        sports=sports,
        religions=religions,
        audiences=audiences,
        content_rating=content_rating,
        channel_role=channel_role,
        tags=tags,
        status=status,
        source=source,
        confidence=round(confidence, 3),
        locked=locked,
    )


def normalized_header(value: object) -> str:
    text = clean_text(value, 100).casefold()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    aliases = {
        "provider_category": "category_name",
        "display_name": "canonical_name",
        "selected_epg_id": "epg_id",
        "chosen_epg_id": "epg_id",
        "selected_feed": "epg_feed",
        "chosen_feed": "epg_feed",
        "stream_icon": "logo_url",
        "language": "primary_language",
        "languages": "language_codes",
        "region": "region_code",
        "countries": "country_codes",
        "sports": "sport_codes",
        "religions": "religion_codes",
        "audiences": "audience_codes",
    }
    return aliases.get(text, text)


def normalize_requested_source(
    source: str, epg_feed: str, *, row_number: int
) -> str:
    source_key = clean_text(source, 40).casefold()
    feed_key = clean_text(epg_feed, 80).casefold()
    panel_feed = feed_key in {"panel", "server xmltv.php"}
    dummy_feed = feed_key == "dummy_channels"
    aliases = {
        "epgshare": "epgshare01",
        "epgshare01": "epgshare01",
        "panel": "panel",
        "dummy": "dummy",
    }
    if source_key and source_key not in aliases:
        raise BuildError(
            f"Row {row_number}: invalid source {source!r}; use epgshare01, "
            "panel, or dummy."
        )
    normalized = aliases.get(source_key, "")
    inferred = "panel" if panel_feed else ("dummy" if dummy_feed else "epgshare01")
    if normalized and (
        (panel_feed and normalized != "panel")
        or (dummy_feed and normalized != "dummy")
        or (normalized in {"panel", "dummy"} and feed_key and normalized != inferred)
    ):
        raise BuildError(
            f"Row {row_number}: source and epg_feed describe different source types."
        )
    return normalized or inferred


def parse_mapping_csv(
    content: bytes,
    selected_servers: set[str],
    *,
    require_enabled_servers: bool = True,
    channel_registry: ChannelRegistry | None = None,
) -> list[MappingRow]:
    if len(content) > MAX_MAPPING_BYTES:
        raise BuildError(
            f"Mapping CSV exceeds the configured {MAX_MAPPING_BYTES:,}-byte limit."
        )
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BuildError("Mapping CSV must be UTF-8 encoded.") from exc
    prefix = text.lstrip()[:200].casefold()
    if prefix.startswith("<!doctype html") or prefix.startswith("<html"):
        raise BuildError(
            "Mapping input is HTML instead of CSV. Check the private Sheet sync input."
        )

    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        raw_headers = next(reader)
    except StopIteration as exc:
        raise BuildError("Mapping CSV is empty.") from exc
    headers = [normalized_header(value) for value in raw_headers]
    if not headers or any(not header for header in headers):
        raise BuildError("Mapping CSV contains a blank column header.")
    duplicates = sorted(
        header for header, count in Counter(headers).items() if count > 1
    )
    if duplicates:
        raise BuildError(
            "Mapping CSV contains duplicate normalized headers: "
            + ", ".join(duplicates)
        )
    required = {"server_id", "stream_id", "channel_name"}
    missing_headers = sorted(required - set(headers))
    if missing_headers:
        raise BuildError(
            "Mapping CSV is missing required headers: " + ", ".join(missing_headers)
        )

    rows: list[MappingRow] = []
    listed: list[tuple[dict[str, str], int]] = []
    keys: dict[tuple[str, str], int] = {}
    for row_number, values in enumerate(reader, start=2):
        if row_number > MAX_MAPPING_ROWS + 1:
            raise BuildError(
                f"Mapping CSV exceeds the configured {MAX_MAPPING_ROWS:,}-row limit."
            )
        if not values or not any(str(value).strip() for value in values):
            continue
        if len(values) > len(headers):
            raise BuildError(f"Row {row_number}: more values than headers.")
        values.extend([""] * (len(headers) - len(values)))
        raw = {
            headers[index]: unescape_spreadsheet_text(value)
            for index, value in enumerate(values)
        }

        server_id = normalize_server_id(raw.get("server_id", ""))
        if server_id not in selected_servers:
            continue
        stream_id = clean_identifier(raw.get("stream_id", ""), 120)
        channel_name = clean_identifier(raw.get("channel_name", ""), 300)
        if not stream_id or not channel_name:
            raise BuildError(
                f"Row {row_number}: stream_id and channel_name are required."
            )
        duplicate_key = (server_id, stream_id)
        if duplicate_key in keys:
            raise BuildError(
                f"Rows {keys[duplicate_key]} and {row_number} duplicate "
                f"({server_id}, {stream_id})."
            )
        keys[duplicate_key] = row_number

        action = clean_text(raw.get("action", "APPROVED"), 40).upper() or "APPROVED"
        if action not in ALLOWED_ACTIONS:
            raise BuildError(
                f"Row {row_number}: invalid action {action!r}; use an approved "
                "mapping or review-state action."
            )
        enabled = parse_bool(
            raw.get("enabled", ""),
            default=action not in {"SKIP", "IGNORE", "REJECTED"},
            field_name=f"row {row_number} enabled",
        )
        epg_id = clean_identifier(raw.get("epg_id", ""), 300)
        epg_feed = clean_text(raw.get("epg_feed", ""), 100)
        requested_source = normalize_requested_source(
            raw.get("source", ""), epg_feed, row_number=row_number
        )
        required_source_by_action = {
            "KEEP_PANEL": "panel",
            "AUTO_EPGSHARE": "epgshare01",
            "AUTO_DUMMY": "dummy",
        }
        expected_source = required_source_by_action.get(action)
        if expected_source and requested_source != expected_source:
            raise BuildError(
                f"Row {row_number}: action {action} requires source={expected_source}."
            )
        # This is the non-negotiable Server 1 boundary: its native schedule is
        # never requested or read.  runtime_eligible also quarantines old panel
        # IDs because provider and EPGShare ID namespaces are not equivalent.
        effective_source = (
            "epgshare01"
            if server_id == "server_1" and requested_source == "panel"
            else requested_source
        )
        try:
            sort_priority = int(clean_text(raw.get("sort_priority", ""), 20) or 1000)
        except ValueError as exc:
            raise BuildError(f"Row {row_number}: sort_priority must be an integer.") from exc

        row = MappingRow(
            row_number=row_number,
            server_id=server_id,
            server_label=clean_text(raw.get("server_label", ""), 80)
            or server_id.replace("_", " ").title(),
            stream_id=stream_id,
            enabled=enabled,
            channel_name=channel_name,
            canonical_name=clean_text(raw.get("canonical_name", ""), 300)
            or channel_name,
            category_id=clean_text(raw.get("category_id", ""), 120),
            category_name=clean_text(raw.get("category_name", ""), 200),
            channel_number=clean_text(raw.get("channel_number", ""), 40),
            action=action,
            requested_source=requested_source,
            effective_source=effective_source,
            epg_feed=epg_feed,
            epg_id=epg_id,
            logo_url=normalize_logo_url(raw.get("logo_url", "")),
            sort_priority=sort_priority,
            reason=clean_text(raw.get("reason", ""), 500),
            notes=clean_text(raw.get("notes", ""), 500),
            metadata=None,  # follows below
            listed_category=clean_text(raw.get("listed_category", ""), 200),
            listed_name=clean_identifier(raw.get("listed_name", ""), 300),
        )
        if row.enabled and action not in REJECTED_ACTIONS and not row.epg_id:
            raise BuildError(
                f"Row {row_number}: enabled {action} row requires epg_id."
            )
        rows.append(row)
        listed.append((raw, row_number))

    def describe(row: tuple[dict[str, str], int]) -> tuple[ChannelMetadata, dict[str, Any]]:
        raw, row_number = row
        metadata = build_metadata(raw, row_number)
        return (metadata, {}) if channel_registry is None else enrich_metadata(raw, metadata, channel_registry)

    for row, (metadata, evidence) in zip(rows, for_each(describe, listed)):
        row.metadata, row.metadata_evidence = metadata, evidence

    if require_enabled_servers:
        missing_servers = sorted(
            selected_servers - {row.server_id for row in rows if row.enabled}
        )
        if missing_servers:
            raise BuildError(
                "No enabled mapping rows were found for: " + ", ".join(missing_servers)
            )
    return rows


def channel_under_current_name(
    row: MappingRow, *, name: str, category_name: str, category_id: str,
    channel_number: str, channel_registry: ChannelRegistry | None = None,
) -> MappingRow | None:
    """A withheld stream as the channel its provider lists today, or None.

    A changed name withholds the Sheet's row, because the guide, facts and logo
    on it belong to the channel the stream used to be. None of that comes back
    here: the stream starts again as a placeholder under the current name, and
    the name-based steps may then find a guide of its own. Event channels take
    a new name every match week, so without this they stay empty for good.

    A stream that was adult and is not named so today stays withheld.
    """
    epg_id = f"provider.renamed.{row.synthetic_identity}.local"
    raw = {
        "server_id": row.server_id, "stream_id": row.stream_id,
        "channel_name": name, "canonical_name": name,
        "category_id": category_id, "category_name": category_name,
        "channel_number": channel_number, "action": "AUTO_DUMMY",
        "source": "dummy", "epg_feed": "DUMMY_CHANNELS", "epg_id": epg_id,
    }
    metadata = build_metadata(raw, row.row_number)
    evidence: dict[str, Any] = {}
    if channel_registry is not None:
        metadata, evidence = enrich_metadata(raw, metadata, channel_registry)
    if "adult" in {row.metadata.genre, row.metadata.content_rating} and metadata.genre != "adult":
        return None
    return MappingRow(
        row_number=row.row_number, server_id=row.server_id, server_label=row.server_label,
        stream_id=row.stream_id, enabled=True, channel_name=name, canonical_name=name,
        category_id=category_id, category_name=category_name, channel_number=channel_number,
        action="AUTO_DUMMY", requested_source="dummy", effective_source="dummy",
        epg_feed="DUMMY_CHANNELS", epg_id=epg_id, logo_url="", sort_priority=1000,
        reason=RENAMED_CHANNEL_REASON, notes="", metadata=metadata, metadata_evidence=evidence,
    )


class _ListedChannel(NamedTuple):
    """One stream as the provider's list of this run names it."""

    name: str
    category_name: str
    playlist_names: tuple[str, ...]
    playlist_id: str
    category_id: str
    channel_number: str


def apply_provider_event_title_overrides(
    rows: Sequence[MappingRow],
    inventory_content: bytes,
    selected_servers: set[str],
    *,
    withheld_keys: Collection[tuple[str, str]] = (),
    channel_registry: ChannelRegistry | None = None,
) -> tuple[list[MappingRow], dict[str, Any]]:
    """Overlay current event payloads for exact, stable provider slot IDs.

    The private Sheet remains the authority for every external EPG mapping.
    This narrow runtime layer can update the title of a proven rotating slot
    and can give an unresolved slot its own local synthetic schedule.  It
    never assigns a third-party EPG ID or writes back to the Sheet.  A row
    qualifies only for the same numbered slot/category, or an unchanged
    descriptive event name outside quarantine. Authenticated playlist aliases
    link the provider's independently rotating M3U label to that same slot.

    ``withheld_keys`` are the streams that only the name-change quarantine took
    out of the build. They return as new channels under their current names
    (channel_under_current_name). An event's name also outranks the guide of an
    ordinary channel that an automatic match gave the stream.
    """

    if len(inventory_content) > MAX_PROVIDER_INVENTORY_BYTES:
        raise BuildError("Provider inventory title overlay exceeds its size limit.")
    try:
        text = inventory_content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BuildError("Provider inventory title overlay is not valid UTF-8.") from exc
    reader = csv.DictReader(io.StringIO(text, newline=""))
    required = {"server_id", "stream_id", "channel_name", "category_name"}
    missing = sorted(required - set(reader.fieldnames or ()))
    if missing:
        raise BuildError(
            "Provider inventory title overlay is missing: " + ", ".join(missing)
        )
    inventory: dict[tuple[str, str], _ListedChannel] = {}
    for row_number, raw in enumerate(reader, start=2):
        if row_number > MAX_MAPPING_ROWS + 1:
            raise BuildError("Provider inventory title overlay has too many rows.")
        server_id = normalize_server_id(raw.get("server_id", ""))
        if server_id not in selected_servers:
            raise BuildError(
                "Provider inventory title overlay contains an unselected server."
            )
        stream_id = clean_identifier(raw.get("stream_id", ""), 120)
        channel_name = clean_identifier(raw.get("channel_name", ""), 300)
        category_name = clean_text(raw.get("category_name", ""), 200)
        if not stream_id or not channel_name:
            raise BuildError(
                f"Provider inventory title overlay row {row_number} lacks identity."
            )
        key = (server_id, stream_id)
        if key in inventory:
            raise BuildError(
                "Provider inventory title overlay contains a duplicate identity."
            )
        playlist_name = str(raw.get("provider_event_name_alias") or "")
        playlist_id = str(raw.get("provider_event_epg_id_alias") or "")
        try:
            extra_names = json.loads(raw.get("provider_event_name_aliases") or "[]")
            if not isinstance(extra_names, list) or len(extra_names) > 2 or any(
                not isinstance(value, str) for value in extra_names
            ):
                raise ValueError("Invalid playlist alias list")
            playlist_names = tuple(dict.fromkeys(
                value for value in (playlist_name, *extra_names) if value
            ))
        except (ValueError, TypeError):
            playlist_names, playlist_id = (), ""
        # These optional hints come from the same run's authenticated M3U.
        # Never repair/truncate an identifier into a different public alias.
        if (
            len(playlist_names) > 2
            or any(value != clean_identifier(value, 300) for value in playlist_names)
            or playlist_id != clean_identifier(playlist_id, 300)
        ):
            playlist_names, playlist_id = (), ""
        inventory[key] = _ListedChannel(
            channel_name, category_name, playlist_names, playlist_id,
            clean_text(raw.get("category_id", ""), 120),
            clean_text(raw.get("channel_number", ""), 40),
        )

    playlist_id_counts = Counter(
        (key[0], item.playlist_id) for key, item in inventory.items() if item.playlist_id
    )
    applied_by_family: Counter[str] = Counter()
    runtime_synthetic_by_family: Counter[str] = Counter()
    group_header_rows = 0
    playlist_alias_rows = 0
    renamed_rows: Counter[str] = Counter()
    event_name_rows = 0
    withheld = frozenset(withheld_keys)
    overlaid: list[MappingRow] = []
    for row in rows:
        current = inventory.get((row.server_id, row.stream_id))
        if current is None:
            overlaid.append(row)
            continue
        current_name, current_category, playlist_names, playlist_id, *_ = current
        header_evidence = {
            "enabled": row.enabled,
            "action": row.action,
            "source": row.requested_source,
            "epg_feed": row.epg_feed,
            "epg_id": row.epg_id,
            "channel_name": row.channel_name,
            "category_name": row.category_name,
            "reason": row.reason,
            "notes": row.notes,
            "genre": row.metadata.genre,
            "content_rating": row.metadata.content_rating,
        }
        if (
            row.reason != EFFECTIVE_QUARANTINE_REASON
            and provider_presentation.is_machine_group_heading(header_evidence)
            and provider_presentation.is_same_group_heading(
                row.channel_name, current_name, row.category_name, current_category,
                require_category_corroboration=False,
            )
        ):
            group_header_rows += 1
            overlaid.append(replace(
                row,
                enabled=True,
                action="AUTO_DUMMY",
                requested_source="dummy",
                effective_source="dummy",
                epg_feed="DUMMY_CHANNELS",
                epg_id=f"provider.heading.{row.synthetic_identity}.local",
                channel_name=current_name,
                canonical_name=current_name,
                provider_name_aliases=(row.channel_name,),
                runtime_synthetic_reason=GROUP_HEADER_RUNTIME_REASON,
                metadata=replace(row.metadata, genre="general", channel_role="virtual"),
            ))
            continue
        same_slot = provider_event_slots.is_same_event_slot(
            row.channel_name,
            current_name,
            row.category_name,
            current_category,
        )
        if (
            not same_slot
            and row.reason == EFFECTIVE_QUARANTINE_REASON
            and (row.server_id, row.stream_id) in withheld
        ):
            renamed = channel_under_current_name(
                row, name=current_name, category_name=current_category,
                category_id=current.category_id, channel_number=current.channel_number,
                channel_registry=channel_registry,
            )
            if renamed is not None:
                renamed_rows[row.server_id] += 1
                row = renamed
                same_slot = provider_event_slots.event_slot_identity(
                    current_name, current_category
                ) is not None
        elif (
            not same_slot
            and row.runtime_eligible
            and row.action.upper() == "AUTO_EPGSHARE"
            and not row.uses_local_synthetic
            and event_name_clock.names_an_event(row.channel_name)
        ):
            event_name_rows += 1
            row = replace(
                row,
                action="AUTO_DUMMY",
                requested_source="dummy",
                effective_source="dummy",
                epg_feed="DUMMY_CHANNELS",
                epg_id=f"provider.event.{row.synthetic_identity}.local",
                runtime_synthetic_reason=PROVIDER_EVENT_RUNTIME_REASON,
                metadata=replace(row.metadata, channel_role="event"),
            )
        descriptive_family = provider_event_slots.descriptive_event_family(
            current_name, current_category
        )
        unchanged_descriptive_event = bool(
            descriptive_family
            and row.reason != EFFECTIVE_QUARANTINE_REASON
            and provider_event_slots.exact_text_key(row.channel_name)
            == provider_event_slots.exact_text_key(current_name)
            and provider_event_slots.exact_text_key(row.category_name)
            == provider_event_slots.exact_text_key(current_category)
        )
        if not same_slot and not unchanged_descriptive_event:
            overlaid.append(row)
            continue
        identity = provider_event_slots.event_slot_identity(
            current_name, current_category
        )
        if identity is None and not unchanged_descriptive_event:
            raise BuildError("Provider event-slot title overlay lost its identity.")
        family = identity[0] if identity else descriptive_family
        current_row = row
        if row.channel_name != current_name:
            applied_by_family[family] += 1
            current_row = replace(
                current_row,
                channel_name=current_name,
                canonical_name=current_name,
                provider_name_aliases=tuple(sorted(
                    set(current_row.provider_name_aliases) | {row.channel_name}
                )),
            )

        verified_playlist_names = {
            name for name in playlist_names
            if re.fullmatch(r"[0-9]+", row.stream_id)
            and provider_event_slots.is_same_event_presentation(
                current_name, name, current_category, current_category
            )
        }
        if verified_playlist_names:
            playlist_alias_rows += 1
            current_row = replace(
                current_row,
                provider_name_aliases=tuple(sorted(
                    set(current_row.provider_name_aliases) | verified_playlist_names
                )),
                provider_epg_id_aliases=(playlist_id,) if (
                    playlist_id and playlist_id_counts[(row.server_id, playlist_id)] == 1
                ) else (),
            )

        # A rotating event slot does not need an uncertain external schedule:
        # the current provider label is already the useful guide title.  Make
        # a build-only per-stream projection for unresolved review-queue rows.
        # Explicit IGNORE/SKIP/REJECTED decisions remain excluded.  An OPEN
        # possible-reuse quarantine may be bypassed only here, after the
        # authoritative/effective snapshot pair has already been validated,
        # because an exact unchanged-category numbered slot proves that the
        # provider changed only the event payload rather than the stream
        # identity.  The exception is build-only and never edits the Sheet.
        if (
            not current_row.runtime_eligible
            and current_row.action.upper() in PROVIDER_EVENT_REVIEW_ACTIONS
            and current_row.metadata.genre != "adult"
            and current_row.metadata.content_rating != "adult"
        ):
            runtime_synthetic_by_family[family] += 1
            current_row = replace(
                current_row,
                enabled=True,
                action="AUTO_DUMMY",
                epg_feed="DUMMY_CHANNELS",
                epg_id=(
                    "provider.event."
                    f"{current_row.synthetic_identity}.local"
                ),
                reason=(
                    PROVIDER_EVENT_RUNTIME_REASON
                    if current_row.reason == EFFECTIVE_QUARANTINE_REASON
                    else current_row.reason
                ),
                runtime_synthetic_reason=PROVIDER_EVENT_RUNTIME_REASON,
                metadata=replace(
                    current_row.metadata,
                    genre="events",
                    channel_role="event",
                ),
            )
        overlaid.append(current_row)
    return overlaid, {
        "inventoryRows": len(inventory),
        "inventoryServers": sorted({server_id for server_id, _ in inventory}),
        "appliedRows": sum(applied_by_family.values()),
        "families": dict(sorted(applied_by_family.items())),
        "runtimeSyntheticRows": sum(runtime_synthetic_by_family.values()),
        "runtimeSyntheticFamilies": dict(
            sorted(runtime_synthetic_by_family.items())
        ),
        "groupHeaderRows": group_header_rows,
        "playlistAliasRows": playlist_alias_rows,
        "renamedRows": dict(sorted(renamed_rows.items())),
        "eventNameRows": event_name_rows,
        "sha256": hashlib.sha256(inventory_content).hexdigest(),
    }


def validate_private_mapping_snapshots(
    authoritative_content: bytes,
    effective_content: bytes,
    selected_servers: set[str],
) -> dict[str, Any]:
    """Prove that the build snapshot is only a quarantined Sheet snapshot.

    The fixed row floors protect the final authoritative Google Sheet read.
    The effective snapshot remains the only input used for publication.  Every
    difference between the two must be the exact, fail-closed safety
    quarantine transform; rows may never be added, dropped, reordered, or
    otherwise edited between these private hand-off files.
    """
    authoritative_rows = parse_mapping_csv(
        authoritative_content,
        selected_servers,
        require_enabled_servers=False,
    )
    effective_rows = parse_mapping_csv(
        effective_content,
        selected_servers,
        require_enabled_servers=False,
    )
    authoritative_keys = [
        (row.server_id, row.stream_id) for row in authoritative_rows
    ]
    effective_keys = [(row.server_id, row.stream_id) for row in effective_rows]
    if authoritative_keys != effective_keys:
        raise BuildError(
            "Private mapping snapshot pair has a row identity or order mismatch."
        )

    server_stats: dict[str, dict[str, int]] = {
        server_id: {
            "authoritative_rows": 0,
            "authoritative_runnable_rows": 0,
            "effective_rows": 0,
            "effective_runnable_rows": 0,
            "quarantined_rows": 0,
            "quarantined_authoritative_runnable_rows": 0,
            "quarantined_already_ineligible_rows": 0,
        }
        for server_id in sorted(selected_servers)
    }
    changed_keys: list[list[str]] = []
    withheld_keys: set[tuple[str, str]] = set()
    for authoritative, effective in zip(
        authoritative_rows, effective_rows, strict=True
    ):
        stats = server_stats[authoritative.server_id]
        stats["authoritative_rows"] += 1
        stats["effective_rows"] += 1
        if authoritative.runtime_eligible:
            stats["authoritative_runnable_rows"] += 1
        if effective.runtime_eligible:
            stats["effective_runnable_rows"] += 1

        if effective == authoritative:
            continue
        expected = replace(
            authoritative,
            enabled=False,
            action="REVIEW",
            reason=EFFECTIVE_QUARANTINE_REASON,
            metadata=replace(authoritative.metadata, status="review"),
        )
        if effective != expected:
            raise BuildError(
                "Private mapping snapshot pair contains a change other than "
                "the exact safety quarantine transform at "
                f"{authoritative.server_id} row {authoritative.row_number}."
            )
        if effective.runtime_eligible:
            raise BuildError(
                "A safety-quarantined row remained runtime eligible."
            )
        stats["quarantined_rows"] += 1
        if authoritative.runtime_eligible:
            stats["quarantined_authoritative_runnable_rows"] += 1
            withheld_keys.add((authoritative.server_id, authoritative.stream_id))
        else:
            stats["quarantined_already_ineligible_rows"] += 1
        changed_keys.append([authoritative.server_id, authoritative.stream_id])

    for server_id, stats in server_stats.items():
        expected_effective = (
            stats["authoritative_runnable_rows"]
            - stats["quarantined_authoritative_runnable_rows"]
        )
        if stats["effective_runnable_rows"] != expected_effective:
            raise BuildError(
                "Private mapping snapshot quarantine accounting failed for "
                f"{server_id}."
            )

    changed_keys.sort(key=lambda item: (item[0], stream_sort_key(item[1])))
    return {
        "authoritative_sha256": hashlib.sha256(authoritative_content).hexdigest(),
        "effective_sha256": hashlib.sha256(effective_content).hexdigest(),
        "quarantine_keys_sha256": hashlib.sha256(
            json_compact(changed_keys).encode("utf-8")
        ).hexdigest(),
        "authoritative_rows": len(authoritative_rows),
        "effective_rows": len(effective_rows),
        "servers": server_stats,
        # Streams that would be published but for the quarantine. Private: not
        # part of the manifest or any summary.
        "withheld_keys": frozenset(withheld_keys),
    }


def expected_mapping_snapshot_manifest(
    validation: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "schema": MAPPING_SNAPSHOT_MANIFEST_SCHEMA,
        "authoritative_sha256": validation["authoritative_sha256"],
        "effective_sha256": validation["effective_sha256"],
        "quarantine_keys_sha256": validation["quarantine_keys_sha256"],
        "authoritative_rows": validation["authoritative_rows"],
        "effective_rows": validation["effective_rows"],
        "servers": validation["servers"],
    }


def parse_and_validate_mapping_snapshot_manifest(
    content: bytes,
    validation: Mapping[str, Any],
) -> dict[str, Any]:
    if len(content) > MAX_MAPPING_SNAPSHOT_MANIFEST_BYTES:
        raise BuildError("Private mapping snapshot manifest is unexpectedly large.")
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BuildError("Private mapping snapshot manifest must be UTF-8 JSON.") from exc

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise BuildError(
                    "Private mapping snapshot manifest contains duplicate JSON keys."
                )
            result[key] = value
        return result

    try:
        payload = json.loads(text, object_pairs_hook=unique_object)
    except json.JSONDecodeError as exc:
        raise BuildError("Private mapping snapshot manifest is not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise BuildError("Private mapping snapshot manifest must be a JSON object.")
    canonical_payload = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    canonical_expected = json.dumps(
        expected_mapping_snapshot_manifest(validation),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    if canonical_payload != canonical_expected:
        raise BuildError(
            "Private mapping snapshot manifest does not match the authoritative "
            "and effective snapshot files."
        )
    return payload


def canonical_mapping_sha256(rows: Sequence[MappingRow]) -> str:
    stable: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda item: (item.server_id, stream_sort_key(item.stream_id))):
        stable.append(
            {
                "server_id": row.server_id,
                "stream_id": row.stream_id,
                "enabled": row.enabled,
                "channel_name": row.channel_name,
                "canonical_name": row.canonical_name,
                "category_id": row.category_id,
                "category_name": row.category_name,
                "channel_number": row.channel_number,
                "action": row.action,
                "requested_source": row.requested_source,
                "effective_source": row.effective_source,
                "epg_feed": row.epg_feed,
                "epg_id": row.epg_id,
                "logo_url": row.logo_url,
                "sort_priority": row.sort_priority,
                "metadata": metadata_dict(row.metadata),
            }
        )
    return hashlib.sha256(json_compact(stable).encode("utf-8")).hexdigest()


def apply_verified_epgshare_aliases(
    rows: Sequence[MappingRow], aliases: Mapping[str, str]
) -> list[MappingRow]:
    """Bind legacy spellings to verified spool keys without changing mapping data."""
    for alias, canonical in aliases.items():
        if (not isinstance(alias, str) or not isinstance(canonical, str)
                or not alias or not canonical or alias == canonical
                or alias.casefold() != canonical.casefold()):
            raise BuildError("The verified EPGShare alias map is invalid.")
    return [
        replace(row, runtime_epg_id=aliases[row.epg_id])
        if row.runtime_eligible and row.source_key == "epgshare01" and row.epg_id in aliases
        else row
        for row in rows
    ]


def metadata_dict(metadata: ChannelMetadata) -> dict[str, Any]:
    return {
        "region": metadata.region,
        "countries": metadata.countries,
        "primaryLanguage": metadata.primary_language,
        "languages": metadata.languages,
        "genre": metadata.genre,
        "subgenres": metadata.subgenres,
        "sports": metadata.sports,
        "religions": metadata.religions,
        "audiences": metadata.audiences,
        "contentRating": metadata.content_rating,
        "channelRole": metadata.channel_role,
        "tags": metadata.tags,
        "classification": {
            "status": metadata.status,
            "source": metadata.source,
            "confidence": metadata.confidence,
            "locked": metadata.locked,
        },
    }


def valid_http_url(value: object, *, base_url: str = "") -> str:
    text = clean_text(value, 2_000)
    if not text:
        return ""
    if base_url:
        text = urljoin(base_url, text)
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    # These URLs are copied into public XML/JSON.  Reject every URL component
    # that can carry private credentials instead of attempting to redact it:
    # redaction can change the resource being referenced and query/fragment
    # values are routinely used for signed or bearer-token URLs.
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return ""
    return text


def public_url_without_query(value: object) -> str:
    """Remove query credentials and fragments from published provenance."""
    parsed = urlparse(str(value or ""))
    return parsed._replace(query="", fragment="").geturl()


def declared_epgshare_file_origin(value: object) -> tuple[str, str]:
    """Validate a caller-declared origin without claiming we fetched it.

    ``--all-source-file`` deliberately bypasses this builder's downloader.  A
    workflow may still tell us where it downloaded that file, but that claim is
    weaker than the final response URL observed by :func:`safe_download`.  Keep
    the accepted declaration narrowly scoped to the same EPGShare HTTPS host
    boundary and return the public URL plus its *declared* host.
    """

    text = str(value or "").strip()
    parsed = urlparse(text)
    host = (parsed.hostname or "").casefold()
    allowed = host == "epgshare01.online" or host.endswith(
        ".epgshare01.online"
    )
    if (
        parsed.scheme != "https"
        or not host
        or not allowed
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise BuildError(
            "--all-source-file-origin-url must be a public EPGShare HTTPS URL "
            "without credentials, a query, or a fragment."
        )
    return parsed.geturl(), host


def _keep_source_date(path: Path, last_modified: str | None) -> None:
    """Give a download the date of its source file, for the build that reads it later."""
    try:
        modified = parsedate_to_datetime(last_modified or "").timestamp()
    except (TypeError, ValueError):
        return  # Without a date the time of the download stands.
    if 0 < modified <= time.time():
        os.utime(path, (modified, modified))


def safe_download(
    url: str,
    destination: Path,
    *,
    maximum_bytes: int,
    expected_gzip: bool,
    allowed_host_suffixes: Sequence[str],
    attempts: int = 4,
) -> tuple[Path, dict[str, Any]]:
    def approved_url(value: str) -> tuple[str, str]:
        parsed_url = urlparse(str(value).strip())
        host = (parsed_url.hostname or "").casefold()
        allowed = any(
            host == suffix.casefold().lstrip(".")
            or host.endswith("." + suffix.casefold().lstrip("."))
            for suffix in allowed_host_suffixes
        )
        if (
            parsed_url.scheme != "https"
            or not host
            or not allowed
            or parsed_url.username
            or parsed_url.password
        ):
            raise BuildError("Remote input URL uses an unapproved HTTPS host.")
        return str(value), host

    initial_url, _initial_host = approved_url(str(url).strip())
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    session = requests.Session()
    session.headers.update({"User-Agent": f"SKYTV-EPG/{PIPELINE_VERSION}"})
    last_status = "network error"
    try:
        for attempt in range(1, attempts + 1):
            temporary.unlink(missing_ok=True)
            # A failed attempt may have followed one or more redirects. Start
            # every retry from the originally approved URL so a transient
            # redirect target cannot become persistent retry state.
            request_url = initial_url
            try:
                for redirect_number in range(6):
                    response = session.get(
                        request_url,
                        stream=True,
                        timeout=(20, 180),
                        allow_redirects=False,
                    )
                    if response.status_code not in {301, 302, 303, 307, 308}:
                        break
                    location = response.headers.get("Location", "").strip()
                    next_url = urljoin(response.url, location)
                    response.close()
                    if not location:
                        raise BuildError("Remote input returned an empty redirect.")
                    request_url, _redirect_host = approved_url(next_url)
                else:
                    raise BuildError("Remote input exceeded the redirect limit.")
                last_status = f"HTTP {response.status_code}"
                if response.status_code in {429, 500, 502, 503, 504}:
                    response.close()
                    raise requests.RequestException(last_status)
                if response.status_code != 200:
                    response.close()
                    raise BuildError(f"Remote input returned {last_status}.")
                final = urlparse(response.url)
                final_host = (final.hostname or "").casefold()
                approved_url(response.url)
                declared = response.headers.get("Content-Length", "").strip()
                content_encoding = response.headers.get(
                    "Content-Encoding", "identity"
                ).strip().casefold()
                if declared.isdigit() and int(declared) > maximum_bytes:
                    response.close()
                    raise BuildError("Remote input exceeds its configured size limit.")

                digest = hashlib.sha256()
                total = 0
                prefix = b""
                with temporary.open("wb") as output:
                    for chunk in response.iter_content(chunk_size=4 * 1024 * 1024):
                        if not chunk:
                            continue
                        if len(prefix) < 256:
                            prefix = (prefix + chunk)[:256]
                        total += len(chunk)
                        if total > maximum_bytes:
                            raise BuildError("Remote input exceeds its configured size limit.")
                        output.write(chunk)
                        digest.update(chunk)
                    output.flush()
                    os.fsync(output.fileno())
                response.close()
                if (
                    declared.isdigit()
                    and content_encoding in {"", "identity"}
                    and total != int(declared)
                ):
                    raise requests.RequestException("incomplete response body")
                if expected_gzip and prefix[:2] != b"\x1f\x8b":
                    raise BuildError("EPG source is not a gzip file.")
                lowered = prefix.lstrip().lower()
                if lowered.startswith(b"<!doctype html") or lowered.startswith(b"<html"):
                    raise BuildError("Remote input returned HTML instead of data.")
                os.replace(temporary, destination)
                _keep_source_date(destination, response.headers.get("Last-Modified"))
                return destination, {
                    "sha256": digest.hexdigest(),
                    "bytes": total,
                    "etag": response.headers.get("ETag", ""),
                    "lastModified": response.headers.get("Last-Modified", ""),
                    "finalHost": final_host,
                }
            except BuildError:
                temporary.unlink(missing_ok=True)
                raise
            except (OSError, requests.RequestException):
                temporary.unlink(missing_ok=True)
                if attempt == attempts:
                    break
                time.sleep(min(2 ** (attempt - 1), 8))
    finally:
        session.close()
    raise BuildError(f"Remote input download failed after {attempts} attempts ({last_status}).")


def mapping_bytes_from_args(args: argparse.Namespace, work_dir: Path) -> bytes:
    if args.mapping_file:
        path = Path(args.mapping_file).resolve()
        if not path.is_file():
            raise BuildError(f"Mapping file does not exist: {path}")
        if path.stat().st_size > MAX_MAPPING_BYTES:
            raise BuildError("Mapping file exceeds its configured size limit.")
        content = path.read_bytes()
        if len(content) > MAX_MAPPING_BYTES:
            raise BuildError("Mapping file exceeds its configured size limit.")
        return content
    url = str(args.mapping_url or "").strip()
    if not url:
        raise BuildError(
            "Provide --mapping-file (production) or --mapping-url (diagnostic only)."
        )
    path, _details = safe_download(
        url,
        work_dir / "downloads" / "mapping.csv",
        maximum_bytes=MAX_MAPPING_BYTES,
        expected_gzip=False,
        allowed_host_suffixes=("docs.google.com", "googleusercontent.com"),
    )
    return path.read_bytes()


def bounded_private_file_bytes(
    path_value: Path,
    *,
    label: str,
    maximum_bytes: int,
) -> bytes:
    source = Path(path_value)
    if source.is_symlink():
        raise BuildError(f"{label} must not be a symbolic link.")
    path = source.resolve()
    if not path.is_file():
        raise BuildError(f"{label} does not exist: {path}")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise BuildError(f"{label} could not be inspected.") from exc
    if size > int(maximum_bytes):
        raise BuildError(f"{label} exceeds its configured size limit.")
    try:
        content = path.read_bytes()
    except OSError as exc:
        raise BuildError(f"{label} could not be read.") from exc
    if len(content) > int(maximum_bytes):
        raise BuildError(f"{label} exceeds its configured size limit.")
    return content


_SYNTHETIC_LANGUAGE_NAMES = (
    "hindi",
    "punjabi",
    "tamil",
    "telugu",
    "malayalam",
    "kannada",
    "marathi",
    "bengali",
    "gujarati",
    "urdu",
    "english",
)
_SYNTHETIC_ACRONYMS = {
    "abc": "ABC",
    "atp": "ATP",
    "cbs": "CBS",
    "fifa": "FIFA",
    "ncaa": "NCAA",
    "nbc": "NBC",
    "uefa": "UEFA",
    "ufc": "UFC",
    "wnba": "WNBA",
    "wsl": "WSL",
    "wta": "WTA",
    "wwe": "WWE",
    "am": "AM",
    "bbc": "BBC",
    "ca": "CA",
    "cfl": "CFL",
    "chl": "CHL",
    "ctv": "CTV",
    "dstv": "DSTV",
    "et": "ET",
    "espn": "ESPN",
    "f1": "F1",
    "hbo": "HBO",
    "itv": "ITV",
    "lhjmq": "LHJMQ",
    "mlb": "MLB",
    "mls": "MLS",
    "nba": "NBA",
    "nfl": "NFL",
    "nhl": "NHL",
    "ohl": "OHL",
    "pga": "PGA",
    "pm": "PM",
    "ppv": "PPV",
    "tv": "TV",
    "tnt": "TNT",
    "tsn": "TSN",
    "uae": "UAE",
    "ufc": "UFC",
    "uk": "UK",
    "us": "US",
    "wsl": "WSL",
    "wwe": "WWE",
}
_SYNTHETIC_GENRE_LABELS = {
    "adult": "Adult",
    "documentary": "Documentary",
    "education": "Education",
    "entertainment": "Entertainment",
    "events": "Live Event",
    "general": "General",
    "kids": "Kids",
    "lifestyle": "Lifestyle",
    "movies": "Movies",
    "music": "Music",
    "news": "News",
    "religion": "Religion",
    "shopping": "Shopping",
    "sports": "Sports",
}


def _mixed_case_word(match: re.Match[str]) -> str:
    word = match.group(0)
    letters = re.sub(r"[`'’]", "", word)
    if len(letters) >= 5 and letters.isalpha() and letters.isupper():
        return word[:1] + word[1:].lower()
    return word[:1].upper() + word[1:]


def _smart_synthetic_title(value: object) -> str:
    """Render provider text readably without adding facts not in that text."""

    text = clean_text(value, 180)
    if not text:
        return ""
    if any(character.islower() for character in text):
        # A mixed-case provider name already spells its brands and acronyms
        # (``CBS Reality``, ``UltraTV``); only raise each word's first letter.
        # Longer all-capital words are shouting, not acronyms, and may come
        # from an all-capital provider name that gained a word here
        # (``HINDI Movies``), so they are title-cased.
        titled = re.sub(
            r"[^\W_][\w`'’]*",
            _mixed_case_word,
            text,
        )
    else:
        titled = text.title()
        titled = re.sub(r"(?<=\w[`'’])S\b", "s", titled)
    for word, replacement in _SYNTHETIC_ACRONYMS.items():
        titled = re.sub(
            rf"(?<![\w]){re.escape(word)}(?![\w])",
            replacement,
            titled,
            flags=re.I,
        )
    for connector in (
        "an", "and", "at", "by", "for", "in", "of", "on", "the", "to",
        "v", "vs", "with", "x",
    ):
        titled = re.sub(
            rf"(?<=\s){connector}(?=\s)", connector, titled, flags=re.I
        )
    titled = re.sub(
        r"\b(?P<hour>\d{1,2})(?P<minute>:\d{2})?\s*(?P<period>am|pm)\b",
        lambda match: (
            f"{match.group('hour')}{match.group('minute') or ''} "
            f"{match.group('period').upper()}"
        ),
        titled,
        flags=re.I,
    )
    titled = re.sub(r"\bVs\.(?=\s|$)", "vs.", titled)
    return clean_text(titled, 180)


def _clean_synthetic_channel_label(value: object) -> str:
    """Remove provider slot/quality decoration while retaining real event text."""

    text = unicodedata.normalize(
        "NFKC", clean_text(value, 300).replace("\u24e7", " ")
    )
    text = re.sub(r"[#*_]{2,}", " ", text)
    text = re.sub(
        r"\[(?:live[\s_-]*event|event|live|4k|uhd|fhd|hd|sd|hevc|"
        r"[a-z]{2}|s[ᴛt][ᴠv]\+?)\]",
        " ",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\((?:live[\s_-]*event|event|all\s+day\s+one\s+movie|"
        r"4k|uhd|fhd|hd|sd|hevc|local)\)",
        " ",
        text,
        flags=re.I,
    )
    # Codec/quality tags written as `` -HD`` or ``''hevc h.265''``.
    text = re.sub(r"\s-(?:4K|UHD|FHD|HD|SD)\b", " ", text, flags=re.I)
    text = re.sub(
        r"(?:''|\")\s*(?:hevc|h\.?26[45])[^'\"]{0,20}(?:''|\")", " ", text, flags=re.I
    )
    text = clean_text(text, 300)
    route = (
        r"US|USA|UK|GB|CA|CAN|CANADA|IN|INDIA|FR|DE|ES|NL|MT|IS|"
        r"BR|LAT|PK|AU|NZ|RS|UAE"
    )
    # Country/market wrappers are presentation metadata, not the unique title
    # of a 24/7 channel or event. Require an anchored bracket or delimiter so
    # brands such as USA Network remain intact.
    text = re.sub(
        rf"^\[\s*(?:{route})\s*\]\s*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        rf"^(?:{route})\s*(?:4K|UHD|FHD|HD|SD)?\s*(?:\||:|\s[-–—]\s)\s*",
        "",
        text,
        flags=re.I,
    )
    text = clean_text(text, 300)
    text = re.sub(
        r"^(?:[A-Z]{2}\s*)?\(\s*ESPN\+\s*\d+\s*\)\s*[|:\-]*\s*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"^\(\s*FLSP\s+\d{1,4}\s*\)\s*[|:\-]*\s*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"^(?:US\s*)?\(\s*FLO\s+\d{1,4}\s*\)\s*[|:\-]*\s*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"^(?:NFL|NBA|WNBA|NHL|MLB|MLS|UEFA|CFL|CHL|UFC|WWE)"
        r"\s*\|\s*\d{1,3}\s*[-–—:]\s*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"^(?:DAZN\+?|NETFLIX)\s+PPV\s+\d{1,3}\s*[-–—:]\s*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"^BTN\+\s*\d{1,3}\s+(?:4K|UHD|FHD|HD|SD)\s*"
        r"(?:\(D\))?\s*:\s*(?:B1G\+\s*\|\s*)?",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"^FLO\s+\d{1,4}\s*:\s*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"^(?:PPV\s*)?(?:LIVE\s*)?EVENT(?:\s*(?:NO\.?|#)?\s*\d+)?"
        r"\s*[|:\-]*\s*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(r"^24\s*[/x]\s*7\s*[|:\-]*\s*", "", text, flags=re.I)
    text = re.sub(r"[|]+", " ", text)
    text = re.sub(r"(?<=\w)[_\-](?=\w)", " ", text)
    text = re.sub(r"\s+[\-–—]\s+", " ", text)
    text = re.sub(
        r"(?:\s+|^)(?:(?:4K|UHD|FHD|HD|SD|HEVC|H\.?(?:264|265)|"
        r"1080P?|2160P?)\s*)+$",
        "",
        text,
        flags=re.I,
    )
    return clean_text(text.strip(" |:-–—"), 180)


# Upper-case tokens that look like a market prefix but are channel brands or
# leagues; ``ESPN: ...`` or ``NFL | ...`` keep the token in the title.
_MARKET_WRAPPER_BRANDS = frozenset({
    "ABC", "ACC", "AFL", "AMC", "BBC", "BBL", "BEIN", "BTN", "CBC", "CBS",
    "CNBC", "CNN", "DAZN", "ESPN", "FIFA", "FOX", "HBO", "HGTV", "ITV", "MLB",
    "MLS", "MTV", "NBA", "NBC", "NFL", "NHL", "NRL", "PPV", "RAI", "RTE",
    "SEC", "SKY", "SONY", "STAR", "TBS", "TLC", "TNT", "TSN", "TVP", "UEFA",
    "UFC", "WWE", "ZEE",
})
_MARKET_WRAPPER_RES = (
    # ``.UK = Nation Radio``
    re.compile(r"^\.[A-Z]{2,3}\s*=\s*(?=\S)"),
    # ``[UK] Channel`` / ``|NO| Channel``
    re.compile(r"^\[\s*[A-Z]{2,4}\s*\]\s*(?:\|{1,2}|:)?\s*(?=\S)"),
    re.compile(r"^\|\s*[A-Z]{2,4}\s*\|\s*(?=\S)"),
)
_MARKET_WRAPPER_TOKEN_RE = re.compile(
    r"^\s*(?P<token>[A-Z]{2,4}(?:-[A-Z]{1,3})?)\s*(?:\|{1,2}|:)\s*(?=\S)"
)
# ``(MX) (IZ) Azteca Uno``, ``CA (FR) ICI Tele``, ``IN (TO) Zee Punjabi``.
_PAREN_MARKET_WRAPPER_RE = re.compile(
    r"^(?:[A-Z]{2,3}\s+)?(?:\(\s*[A-Z]{2,4}\s*\)\s*){1,2}(?=[^\s(|:\-])"
)
_PLATFORM_SEGMENT_RE = re.compile(
    r"^(?P<platform>[^\s|]{2,20})\s*\|\s*(?P<rest>[^|]{1,160})$"
)
_QUALITY_ONLY_RE = re.compile(
    r"^\s*(?:(?:4K|UHD|FHD|HD|SD|HEVC|H\.?26[45]|1080P?|2160P?)\s*)+$", re.I
)


def strip_provider_market_wrapper(value: object) -> str:
    """Remove one provider market prefix and a following platform segment.

    ``IT:  SKY CALCIO 1 HD`` -> ``SKY CALCIO 1 HD``;
    ``PL | PolsatBoxGo | Polsat HD`` -> ``Polsat HD``;
    ``NPL | METV  | HD`` -> ``METV``.  The market token must be written in
    capitals in the provider name and be followed by ``:`` or ``|``; brand
    and league tokens (``ESPN:``, ``NFL |``) are kept.  The platform segment
    is dropped only after a market prefix, when exactly one more segment
    follows it.
    """

    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    original = text
    for pattern in _MARKET_WRAPPER_RES:
        text = pattern.sub("", text, count=1)
    if text == original:
        matched = _MARKET_WRAPPER_TOKEN_RE.match(text)
        if matched and matched.group("token") not in _MARKET_WRAPPER_BRANDS:
            text = text[matched.end():]
    if text == original:
        matched = _PAREN_MARKET_WRAPPER_RE.match(text)
        if matched and not any(
            token in _MARKET_WRAPPER_BRANDS
            for token in re.findall(r"[A-Z]{2,4}", matched.group(0))
        ):
            text = text[matched.end():]
    if text == original:
        return original
    # A trailing market code segment: ``SPORT KLUB 3 | HR``.
    text = re.sub(r"\s*\|\s*[A-Z]{2,3}\s*$", "", text.strip())
    segments = _PLATFORM_SEGMENT_RE.fullmatch(text.strip())
    if segments:
        rest = segments.group("rest").strip()
        # A trailing quality or market code (``| HD``, ``| SI``) decorates the
        # first segment; otherwise the first segment is the platform.
        text = (
            segments.group("platform")
            if _QUALITY_ONLY_RE.fullmatch(rest) or re.fullmatch(r"[A-Z]{2,3}", rest)
            else rest
        )
    # Provider genre tags glued to the name: ``Musical,Vostok TV``.
    text = re.sub(r"^[A-Z][a-z]{2,14},(?=\S)", "", text.strip())
    return text.strip() or original


_SYNTHETIC_PROGRAMME_CLASSES = (
    "adult",
    "groupHeader",
    "artist",
    "continuous24x7",
    "event",
    "movie",
    "musicChoice",
    "channelName",
)


SyntheticEventTitle = provider_event_guide.ProviderEventGuide
EMPTY_EVENT_SLOT = SyntheticEventTitle(
    "No Event Scheduled", timing_status="no_event", timing_evidence="provider_empty_slot"
)


def _synthetic_event_like(row: MappingRow, *, live_event_category: bool = True) -> bool:
    """Return whether approved metadata identifies an event-style stream.

    ``live_event_category`` counts a category such as "CANADA (LIVE EVENT ONLY)"
    even when nothing else about the row speaks of an event.
    """

    epg_id = row.epg_id.casefold()
    evidence = f"{row.category_name} {row.channel_name}"
    return (
        row.runtime_synthetic_reason == PROVIDER_EVENT_RUNTIME_REASON
        or provider_event_slots.event_slot_identity(
            row.channel_name, row.category_name
        )
        is not None
        or bool(provider_event_slots.descriptive_event_family(
            row.channel_name, row.category_name
        ))
        or provider_event_slots.dated_event_slot(row.channel_name) is not None
        or event_name_clock.names_an_event(row.channel_name)
        or row.metadata.genre == "events"
        or row.metadata.channel_role in {"event", "ppv"}
        or "ppv.events" in epg_id
        or "flo.events" in epg_id
        or bool(re.search(r"\bPPV\b", row.category_name, re.I))
        or live_event_category and bool(re.search(r"\bLIVE\s+EVENTS?\b", row.category_name, re.I))
        or bool(re.search(r"\bESPN\+\s*\d+\b", row.channel_name, re.I))
        or bool(
            re.search(
                r"\bBIG\s+BROTHER\s+(?:CAMERA|FEED)\s+\d+\b",
                row.channel_name,
                re.I,
            )
        )
        or bool(
            re.search(
                r"(?:\(\s*FLSP\s+\d+\s*\)|\bFLO\s+\d+\s*:)",
                evidence,
                re.I,
            )
        )
        or bool(
            re.search(
                r"\b(?:NFL|NBA|WNBA|NHL|MLB|MLS|UEFA|CFL|CHL|UFC|WWE)"
                r"\s*\|\s*\d{1,3}\s*[-–—:]",
                row.channel_name,
                re.I,
            )
        )
    )


def shown_channel_name(row: MappingRow) -> str:
    """The name viewers read on this channel (channel_names), or "" when none was made.

    What tells it apart from a neighbour ("HBO · Canal+"), the dashes of a
    heading and "24/7" are no part of it.
    """
    name = row.display_name.partition(" · ")[0].strip("— ")
    return clean_text(re.sub(r"^24\s*/\s*7\b[\s:-]*", "", name), 180)


def _name_words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def _event_in_shown_words(row: MappingRow, event: SyntheticEventTitle) -> SyntheticEventTitle:
    """The event as the channel's shown name writes it.

    A name that announces nothing ("BTN+ 30 HD (D)") is only the channel's own.
    One that does often names its service and says the game twice: "US (ESPN+ 01)
    | ESPN+: A vs. B (A vs. B)" is shown as "ESPN+ 01: A vs. B".
    """
    if event.timing_status in {"no_event", "off_air", "tba"}:
        return event
    said = _name_words(event.name)
    own = shown_channel_name(row)
    if own and not event.time_label and _name_words(own) <= said:
        return replace(event, name=own)
    shown = clean_text(row.display_name.partition(": ")[2], 180)
    if len(words := _name_words(shown)) > 1 and words <= said:
        return replace(event, name=shown)
    return event


def synthetic_programme_classification(row: MappingRow) -> str:
    """Classify what a generated guide title can truthfully claim.

    Generated schedules never invent programme details.  Explicit
    continuous/event/movie/artist/adult families retain their specialized
    treatment; every other local guide displays only the cleaned channel name.
    """

    if row.metadata.genre == "adult" or row.metadata.content_rating == "adult":
        return "adult"
    if (
        row.runtime_synthetic_reason == GROUP_HEADER_RUNTIME_REASON
        or provider_presentation.decorated_heading_label(row.channel_name)
    ):
        return "groupHeader"
    if _synthetic_event_like(row):
        return "event"

    category = _security_normalize_text(row.category_name)
    if re.search(r"\bsingers?\b", category):
        return "artist"
    if row.metadata.genre == "movies" or "movie.dummy" in row.epg_id.casefold():
        return "movie"
    if "music.choice" in row.epg_id.casefold():
        return "musicChoice"

    continuous_evidence = " ".join(
        (
            row.channel_name,
            row.category_name,
            row.canonical_name,
            row.epg_id,
        )
    )
    if (
        row.metadata.channel_role == "virtual"
        or "24.7.dummy" in row.epg_id.casefold()
        or re.search(
            r"\b(?:24\s*[/x.-]\s*7|24\s*hours?|continuous|"
            r"all\s+day\s+one\s+movie|movie\s+loop)\b",
            continuous_evidence,
            re.I,
        )
    ):
        return "continuous24x7"
    return "channelName"


def mark_places_without_a_game(rows: Sequence[MappingRow]) -> dict[str, int]:
    """Find the numbered event channels that have no game now, although their names don't say so.

    Which services name their games is learned from each server's list, see
    ``provider_event_slots.places_without_a_game``.
    """
    by_server: dict[str, list[MappingRow]] = {}
    for row in rows:
        if row.runtime_eligible:
            by_server.setdefault(row.server_id, []).append(row)
    found = {}
    for server_id, listed in by_server.items():
        empty = provider_event_slots.places_without_a_game(
            (row.channel_name, row.category_name, _synthetic_event_like(row)) for row in listed)
        for row in listed:
            row.is_place_without_a_game = (row.channel_name, row.category_name) in empty
        found[server_id] = sum(row.is_place_without_a_game for row in listed)
    return found


def decode_synthetic_event_title(
    row: MappingRow,
    *,
    reference_epoch: int,
) -> SyntheticEventTitle | None:
    event = _decode_event_name(row, reference_epoch=reference_epoch)
    if event is None:
        return None
    if row.proven_start_epoch is not None and event.timing_status == "unscheduled":
        event = provider_event_guide.with_proven_start(event, row.proven_start_epoch)
    if row.shows_replay and event.timing_status == "scheduled":
        return replace(event, timing_status="replay")
    return event


def _decode_event_name(
    row: MappingRow,
    *,
    reference_epoch: int,
) -> SyntheticEventTitle | None:
    is_empty = row.is_place_without_a_game or provider_event_slots.is_empty_place(row.channel_name)
    if not is_empty and not _synthetic_event_like(row):
        return None
    identity = provider_event_slots.event_slot_identity(
        row.channel_name, row.category_name
    )
    dated = provider_event_slots.dated_event_slot(row.channel_name)
    if dated is not None and (dated.empty or identity is None):
        return _decode_dated_event_slot(
            dated, row, reference_epoch=reference_epoch
        )
    decoded = provider_event_guide.parse_provider_event(
        row.channel_name,
        reference_epoch=reference_epoch,
        family=identity[0] if identity else "",
        category=row.category_name,
        naive_iso_timezone=PROVIDER_EVENT_NAIVE_ISO_TIMEZONES.get(row.server_id, ""),
        seen_epoch=row.name_seen_epoch,
        absent_epoch=row.name_absent_epoch,
    )
    if decoded.timing_status in {"no_event", "off_air", "tba"}:
        return decoded
    return EMPTY_EVENT_SLOT if is_empty else replace(decoded, name=_smart_synthetic_title(decoded.name))


def _dated_slot_payload_text(payload: str) -> str:
    """Undo the provider's underscore separators without adding words."""

    text = re.sub(r"(?<=\w)_\s+", ", ", payload)
    text = re.sub(r"\s+_\s+", " - ", text)
    return clean_text(text, 400)


def _decode_dated_event_slot(
    dated: "provider_event_slots.DatedEventSlot",
    row: MappingRow,
    *,
    reference_epoch: int,
) -> SyntheticEventTitle:
    """Decode ``WRAPPER | payload (YYYY-MM-DD HH:MM:SS)`` slot names.

    The slot wrapper (market, service and slot number) is presentation only.
    An empty payload or the provider's far-future sentinel date means the slot
    has no event.  The stamp has the clock of the slot's service. When that is
    not known, only the day counts: once it has passed in every time zone, the
    event is certainly over.
    """

    if dated.empty:
        return EMPTY_EVENT_SLOT
    payload = _dated_slot_payload_text(dated.payload)
    stamp_timezone = provider_event_guide.stamp_zone(dated.wrapper, category=row.category_name)
    if not stamp_timezone:
        name = _smart_synthetic_title(
            provider_event_guide.parse_provider_event(
                payload, reference_epoch=reference_epoch
            ).name
        )
        naive = datetime.strptime(dated.stamp, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc
        )
        if naive.timestamp() + event_name_clock.OVER_EVERYWHERE_SECONDS < reference_epoch:
            return SyntheticEventTitle(
                name, time_label=dated.stamp[:16],
                timing_status="past", timing_evidence="day_has_passed",
            )
        return SyntheticEventTitle(
            name, time_label=dated.stamp[:16], timing_evidence="unknown_timezone"
        )
    decoded = provider_event_guide.parse_provider_event(
        f"{payload} ({dated.stamp})",
        reference_epoch=reference_epoch,
        category=row.category_name,
        naive_iso_timezone=PROVIDER_EVENT_NAIVE_ISO_TIMEZONES.get(row.server_id, ""),
        stamp_timezone=stamp_timezone,
    )
    return (
        decoded if decoded.timing_status in {"no_event", "off_air", "tba"}
        else replace(decoded, name=_smart_synthetic_title(decoded.name))
    )


def _event_programme_details(
    event: SyntheticEventTitle,
    *,
    start_epoch: int,
    event_window_hours: int = DEFAULT_SYNTHETIC_EVENT_WINDOW_HOURS,
) -> tuple[str, str]:
    if event.timing_status == "past":
        return "No upcoming event announced", (
            f"Last announced event: {event.name} ({event.time_label}). "
            "Check this channel again for the next event."
        )
    if event.start_epoch is None:
        description = (
            "Provider event information. A reliable date and time have not been supplied."
            if event.timing_status not in {"no_event", "off_air", "tba"}
            else "Check this channel again for the next announced event."
        )
        # The provider's own words for a time that is not certain. Names stay up
        # long after the game, so a clock without a date must not read as today's.
        words = event.time_label
        if words and not event_name_clock.gives_a_date(words):
            words += ", date not given"
        return clean_text(f"{event.name} ({words})" if words else event.name, 240), description
    announced = f"{event.name} on {event.time_label}"
    read_elsewhere = (
        "The provider gives only a part of this time, the rest is from the guides of other channels. "
        if event.timing_evidence == provider_event_guide.COMPLETED_BY_OTHER_GUIDES else ""
    )
    event_end = event.explicit_end_epoch or (
        event.start_epoch + event_window_hours * 3600
    )
    replayed = event.timing_status == "replay"
    if start_epoch < event.start_epoch:
        if replayed:
            return clean_text(f"Next event: Replay of {announced}", 240), (
                f"The provider announces {announced}. The game was played before."
            )
        kind = "game" if re.search(
            r"\b(?:vs?\.?|versus|at|x)\s+|\s@\s", event.name, re.I
        ) else "event"
        return clean_text(f"Next {kind}: {announced}", 240), (
            f"Provider-announced event: {announced}. {read_elsewhere}Times are shown with their time zone."
        )
    if start_epoch < event_end:
        if replayed:
            return clean_text(f"Replay: {event.name}", 240), (
                f"Provider-announced start: {event.time_label}. The game was played before."
            )
        description = f"Provider-announced start: {event.time_label}. {read_elsewhere}"
        if event.explicit_end_epoch is None:
            description += (
                f"The provider did not supply an end time; this listing uses a bounded "
                f"{event_window_hours}-hour scheduled window. "
            )
        description += "Live status is based on the announced schedule, not a verified stream signal."
        return clean_text(f"Live (scheduled): {event.name}", 240), description
    return "No upcoming event announced", (
        f"Last announced event: {announced}. Check this channel again for the next event."
    )


def synthetic_programme_title(
    row: MappingRow,
    *,
    reference_epoch: int | None = None,
) -> str:
    """Create a truthful placeholder title from approved channel metadata.

    The function intentionally does not invent episodes, performers, scores,
    descriptions, dates, or times. Event dates are accepted only from supported
    provider label formats and bounded relative to this build; slot numbers and
    technical decoration are removed.
    """

    programme_class = synthetic_programme_classification(row)

    if programme_class == "adult":
        return "Adult Programming"
    if programme_class == "groupHeader":
        return provider_presentation.BRAND_TITLE

    event = decode_synthetic_event_title(
        row,
        reference_epoch=int(reference_epoch or 0),
    ) if reference_epoch is not None else None
    if event is not None:
        return _event_programme_details(
            _event_in_shown_words(row, event), start_epoch=int(reference_epoch)
        )[0]

    own = shown_channel_name(row)
    if own:
        sings = programme_class == "artist" and not re.search(r"\bsongs?$", own, re.I)
        return clean_text(f"{own} Songs", 180) if sings else own

    # No name was made for this channel: read the provider's.
    channel_label = row.channel_name
    if programme_class == "continuous24x7":
        # Provider market wrappers are not programme information.  Restrict
        # the broad two/three-letter cleanup to positively classified 24/7
        # streams so a real brand such as USA Network remains untouched.
        channel_label = re.sub(
            r"^[#*_\s]*(?:\[\s*[A-Z]{2,3}\s*\]|[A-Z]{2,3})"
            r"\s*(?:\||:|[-–—])\s*",
            "",
            channel_label,
            flags=re.I,
        )
    if programme_class in {"channelName", "continuous24x7", "movie", "musicChoice"}:
        channel_label = strip_provider_market_wrapper(channel_label)
    title = _clean_synthetic_channel_label(channel_label)
    if programme_class == "artist":
        language_pattern = "|".join(_SYNTHETIC_LANGUAGE_NAMES)
        artist = re.sub(
            rf"^(?:{language_pattern})\s*[|:\-]*\s*",
            "",
            title,
            flags=re.I,
        )
        artist = re.sub(r"\b(?:singer|songs?)\b\s*$", "", artist, flags=re.I)
        artist = clean_text(artist, 150)
        if artist:
            return clean_text(f"{_smart_synthetic_title(artist)} Songs", 180)

    if programme_class == "movie" and title:
        generic_numbered = re.fullmatch(
            rf"({'|'.join(_SYNTHETIC_LANGUAGE_NAMES)})\s+movies?\s+\d+",
            title,
            flags=re.I,
        )
        if generic_numbered:
            title = f"{generic_numbered.group(1)} Movies"
        else:
            title = re.sub(r"\bmovies?\s+\d+\s*$", "Movies", title, flags=re.I)
        language_prefix = re.match(
            rf"^({'|'.join(_SYNTHETIC_LANGUAGE_NAMES)})\s+(.+)$",
            title,
            flags=re.I,
        )
        if language_prefix and language_prefix.group(2).casefold() not in {
            "movie",
            "movie loop",
            "movies",
            "movies loop",
        }:
            title = language_prefix.group(2)
        title = re.sub(r"\bmovie\s+loop\b", "Movies", title, flags=re.I)
        title = re.sub(
            r"\baction\s+(?:and\s+|&\s*)?adventure\b",
            "Action & Adventure",
            title,
            flags=re.I,
        )

    rendered = _smart_synthetic_title(title)
    if rendered:
        return rendered
    genre_label = _SYNTHETIC_GENRE_LABELS.get(row.metadata.genre, "")
    return f"{genre_label} Programming" if genre_label else "Channel Programming"


def synthetic_programme_categories(row: MappingRow) -> list[str]:
    label = _SYNTHETIC_GENRE_LABELS.get(row.metadata.genre, "")
    return [label] if label else []


@dataclass(frozen=True)
class SyntheticGuideStats:
    schedules: int
    programme_rows: int
    block_hours: int
    event_window_hours: int
    window_start: int
    window_end: int


def insert_synthetic_guides(
    *,
    connection: sqlite3.Connection,
    rows: Sequence[MappingRow],
    window_start: int,
    window_end: int,
    block_hours: int = DEFAULT_SYNTHETIC_BLOCK_HOURS,
    event_window_hours: int = DEFAULT_SYNTHETIC_EVENT_WINDOW_HOURS,
    reference_epoch: int | None = None,
) -> SyntheticGuideStats:
    """Insert deterministic, per-stream guide blocks for approved dummy rows."""

    hours = int(block_hours)
    if hours < 4 or hours > 24:
        raise BuildError("Synthetic guide block hours must be between 4 and 24.")
    event_hours = int(event_window_hours)
    if event_hours < 1 or event_hours > 24:
        raise BuildError("Synthetic event window hours must be between 1 and 24.")
    block_seconds = hours * 3600
    aligned_start = (int(window_start) // block_seconds) * block_seconds
    final_end = int(window_end)
    title_reference_epoch = int(
        reference_epoch if reference_epoch is not None else window_start
    )
    if final_end <= aligned_start:
        raise BuildError("Synthetic guide window must end after it starts.")
    synthetic_rows = sorted(
        (
            row
            for row in rows
            if row.runtime_eligible and row.uses_local_synthetic
        ),
        key=lambda row: (
            row.server_id,
            stream_sort_key(row.stream_id),
            row.channel_name.casefold(),
            row.channel_name,
        ),
    )
    slots_per_schedule = (
        final_end - aligned_start + block_seconds - 1
    ) // block_seconds
    # Splitting an exact-time event out of the day-aligned grid can add at most
    # two boundaries per stream.
    expected_programmes = len(synthetic_rows) * (slots_per_schedule + 2)
    if expected_programmes > MAX_SYNTHETIC_PROGRAMME_ROWS:
        raise BuildError(
            "Synthetic guide would exceed the configured programme-row limit "
            f"({expected_programmes:,} > {MAX_SYNTHETIC_PROGRAMME_ROWS:,})."
        )
    if not synthetic_rows:
        return SyntheticGuideStats(
            0, 0, hours, event_hours, aligned_start, final_end
        )

    connection.executemany(
        "INSERT INTO channels "
        "(source_key, channel_key, source_channel_id, display_name, icon_url) "
        "VALUES (?, ?, ?, ?, '')",
        (
            (
                row.source_key,
                row.epg_id,
                f"synthetic:{row.synthetic_identity}",
                row.channel_name,
            )
            for row in synthetic_rows
        ),
    )
    programme_batch: list[tuple[Any, ...]] = []
    programme_rows = 0
    insert_sql = (
        "INSERT INTO programmes "
        "(source_key, channel_key, start_epoch, stop_epoch, title, subtitle, "
        "description, categories_json, quality, details_json) "
        "VALUES (?, ?, ?, ?, ?, '', ?, ?, 1000, '{}')"
    )
    for row in synthetic_rows:
        categories_json = json_compact(synthetic_programme_categories(row))
        event = None
        if synthetic_programme_classification(row) not in {"adult", "groupHeader"}:
            event = decode_synthetic_event_title(
                row,
                reference_epoch=title_reference_epoch,
            )
        if event is not None:
            event = _event_in_shown_words(row, event)
        if event is None:
            regular_title = synthetic_programme_title(
                row,
                reference_epoch=title_reference_epoch,
            )
        elif event.time_label:
            regular_title = clean_text(
                f"{event.name} — {event.time_label}", 180
            )
        else:
            regular_title = event.name
        if event is not None and event.start_epoch is not None:
            event_start = event.start_epoch
            event_end = event.explicit_end_epoch or (event_start + event_hours * 3600)
        for base_start in range(aligned_start, final_end, block_seconds):
            base_stop = base_start + block_seconds
            split_points = [base_start]
            if event is not None and event.start_epoch is not None:
                if base_start < event_start < base_stop:
                    split_points.append(event_start)
                if base_start < event_end < base_stop:
                    split_points.append(event_end)
            split_points.append(base_stop)
            split_points.sort()
            for start, stop in zip(split_points, split_points[1:]):
                if event is not None:
                    title, description = _event_programme_details(
                        event, start_epoch=start, event_window_hours=event_hours
                    )
                    if event.start_epoch is None and event.timing_status not in {"no_event", "off_air", "tba", "past"}:
                        description += f" Provider listing: {row.listed_name or row.channel_name}"
                else:
                    title = regular_title
                    description = (
                        "WhatsApp: +12368462036 — https://wa.me/12368462036"
                        if row.runtime_synthetic_reason == GROUP_HEADER_RUNTIME_REASON
                        else ""
                    )
                programme_batch.append(
                    (
                        row.source_key,
                        row.epg_id,
                        start,
                        stop,
                        title,
                        description,
                        categories_json,
                    )
                )
                programme_rows += 1
                if len(programme_batch) >= SQLITE_BATCH_SIZE:
                    connection.executemany(insert_sql, programme_batch)
                    programme_batch.clear()
    if programme_batch:
        connection.executemany(insert_sql, programme_batch)
    connection.commit()
    return SyntheticGuideStats(
        schedules=len(synthetic_rows),
        programme_rows=programme_rows,
        block_hours=hours,
        event_window_hours=event_hours,
        window_start=aligned_start,
        window_end=final_end,
    )


PROGRAMMES_TABLE = """
    CREATE TABLE programmes (
        source_key TEXT NOT NULL,
        channel_key TEXT NOT NULL,
        start_epoch INTEGER NOT NULL,
        stop_epoch INTEGER NOT NULL,
        title TEXT NOT NULL,
        subtitle TEXT NOT NULL,
        description TEXT NOT NULL,
        categories_json TEXT NOT NULL,
        quality INTEGER NOT NULL,
        details_json TEXT NOT NULL DEFAULT '{}',
        PRIMARY KEY (source_key, channel_key, start_epoch, stop_epoch, title)
    ) WITHOUT ROWID;
    """


def create_database(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        PRAGMA temp_store=FILE;
        PRAGMA cache_size=-32768;
        PRAGMA mmap_size=0;
        CREATE TABLE channels (
            source_key TEXT NOT NULL,
            channel_key TEXT NOT NULL,
            source_channel_id TEXT NOT NULL,
            display_name TEXT NOT NULL,
            icon_url TEXT NOT NULL,
            PRIMARY KEY (source_key, channel_key)
        ) WITHOUT ROWID;
        CREATE TABLE source_channel_ids (
            source_key TEXT NOT NULL,
            source_channel_id TEXT NOT NULL,
            PRIMARY KEY (source_key, source_channel_id)
        ) WITHOUT ROWID;
        """
        + PROGRAMMES_TABLE
    )
    return connection


def keep_used_listings(connection: sqlite3.Connection, rows: Iterable[MappingRow]) -> None:
    """Leave only the programmes of the guides that the rows have, so that the steps to come are quick.

    They stand in a new table, because taking millions of others out of the old one takes longer.
    """
    connection.executescript("ALTER TABLE programmes RENAME TO all_programmes;" + PROGRAMMES_TABLE)
    connection.executemany(
        "INSERT INTO programmes SELECT * FROM all_programmes WHERE source_key=? AND channel_key=?",
        sorted({(row.source_key, row.schedule_channel_key) for row in rows if row.runtime_eligible}))
    connection.commit()


def open_limited_xml(path: Path, maximum_expanded: int) -> LimitedReader:
    raw = Path(path).open("rb")
    try:
        return open_limited_xml_handle(
            raw, maximum_expanded, close_raw_file=True
        )
    except Exception:
        raw.close()
        raise


def open_limited_xml_handle(
    raw: BinaryIO,
    maximum_expanded: int,
    *,
    close_raw_file: bool = False,
) -> LimitedReader:
    """Open XML/gzip data through an already-open, seekable file handle.

    The gzip signature, decompression, and XML reads all use ``raw``.  Keeping
    the default ``close_raw_file=False`` lets a provenance-sensitive caller
    retain and re-check the same descriptor after parsing.
    """
    raw.seek(0)
    magic = raw.read(2)
    raw.seek(0)
    if magic == b"\x1f\x8b":
        source: BinaryIO = gzip.GzipFile(fileobj=raw, mode="rb")
        # GzipFile does not close a caller-supplied file object.  Wrap its
        # close method when ownership of the underlying regular file belongs
        # to this helper's caller.
        if close_raw_file:
            source = _CloseWithRaw(source, raw)
        return LimitedReader(source, maximum_expanded)
    return LimitedReader(
        raw,
        maximum_expanded,
        close_raw=close_raw_file,
    )


class _CloseWithRaw:
    """Close a transform and its caller-owned backing file together."""

    def __init__(self, source: BinaryIO, raw: BinaryIO) -> None:
        self.source = source
        self.raw = raw

    def read(self, size: int = -1) -> bytes:
        return self.source.read(size)

    def close(self) -> None:
        try:
            self.source.close()
        finally:
            self.raw.close()


def release_top_level(element: etree._Element) -> None:
    element.clear()
    parent = element.getparent()
    if parent is not None:
        while element.getprevious() is not None:
            del parent[0]


def _xml_source_label(source_label: str) -> str:
    return clean_text(source_label, 100) or "XMLTV input"


def _safe_xmltv_system_identifier(system_id: str | None) -> bool:
    """Allow only the inert local identifier used by standard XMLTV feeds.

    Neither the Expat preflight nor lxml loads this identifier.  Keeping the
    allowlist exact also prevents a future parser-option change from turning a
    network URL or local-file path into an external fetch.
    """
    return system_id in {None, "xmltv.dtd"}


def _preflight_xml_prolog(
    source: BinaryIO,
    *,
    allow_inert_xmltv_doctype: bool,
    source_label: str,
) -> None:
    """Structurally inspect a bounded XML prolog without loading any DTD.

    A raw byte search both misses alternate encodings and mistakes declaration
    text inside comments for a real DTD.  Expat reports the declaration before
    processing an internal subset, so an unsafe subset can be rejected before
    lxml sees it.  Parsing stops at the first root element.
    """
    label = _xml_source_label(source_label)
    parser = expat.ParserCreate()
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    declared_root = ""

    def start_doctype(
        name: str,
        system_id: str | None,
        public_id: str | None,
        has_internal_subset: int,
    ) -> None:
        nonlocal declared_root
        if not allow_inert_xmltv_doctype:
            raise BuildError(f"{label} contains a forbidden DTD declaration.")
        if name != "tv":
            raise BuildError(
                f"{label} contains a forbidden non-XMLTV DTD declaration."
            )
        if has_internal_subset:
            raise BuildError(f"{label} contains a forbidden DTD internal subset.")
        if public_id is not None or not _safe_xmltv_system_identifier(system_id):
            raise BuildError(
                f"{label} contains a forbidden external DTD identifier."
            )
        declared_root = name

    def entity_declaration(*_arguments: object) -> None:
        raise BuildError(f"{label} contains a forbidden entity declaration.")

    def external_entity(*_arguments: object) -> int:
        raise BuildError(f"{label} attempted to load a forbidden external entity.")

    def root_element(name: str, _attributes: Mapping[str, str]) -> None:
        if declared_root and name != declared_root:
            raise BuildError(f"{label} has a DTD/root-name mismatch.")
        raise _XmlRootReached()

    parser.StartDoctypeDeclHandler = start_doctype
    parser.EntityDeclHandler = entity_declaration
    parser.ExternalEntityRefHandler = external_entity
    parser.StartElementHandler = root_element

    total = 0
    try:
        while total < MAX_XML_PROLOG_BYTES:
            chunk = source.read(min(64 * 1024, MAX_XML_PROLOG_BYTES - total))
            if not chunk:
                parser.Parse(b"", True)
                break
            total += len(chunk)
            parser.Parse(chunk, False)
    except _XmlRootReached:
        return
    except BuildError:
        raise
    except expat.ExpatError as exc:
        raise BuildError(f"{label} is malformed or truncated XMLTV.") from exc
    if total >= MAX_XML_PROLOG_BYTES:
        raise BuildError(
            f"{label} XML prolog exceeds the {MAX_XML_PROLOG_BYTES:,}-byte limit."
        )
    raise BuildError(f"{label} is malformed or truncated XMLTV.")


def reject_unsafe_xml_prefix(
    path: Path,
    *,
    allow_inert_xmltv_doctype: bool = False,
    source_label: str = "XMLTV input",
) -> None:
    """Preflight an XML or gzip source before the full streaming parse."""
    try:
        with open_limited_xml(path, MAX_XML_PROLOG_BYTES) as source:
            _preflight_xml_prolog(
                source,
                allow_inert_xmltv_doctype=allow_inert_xmltv_doctype,
                source_label=source_label,
            )
    except (gzip.BadGzipFile, EOFError, OSError) as exc:
        raise BuildError(
            f"{_xml_source_label(source_label)} is malformed or truncated XMLTV."
        ) from exc


def reject_unsafe_xml_prefix_handle(
    raw: BinaryIO,
    *,
    allow_inert_xmltv_doctype: bool = False,
    source_label: str = "XMLTV input",
) -> None:
    """Apply the structural prolog preflight to an open source descriptor."""
    position = raw.tell()
    try:
        with open_limited_xml_handle(raw, MAX_XML_PROLOG_BYTES) as source:
            _preflight_xml_prolog(
                source,
                allow_inert_xmltv_doctype=allow_inert_xmltv_doctype,
                source_label=source_label,
            )
    except (gzip.BadGzipFile, EOFError, OSError) as exc:
        raise BuildError(
            f"{_xml_source_label(source_label)} is malformed or truncated XMLTV."
        ) from exc
    finally:
        raw.seek(position)


def reject_parsed_doctype(
    element: etree._Element,
    *,
    allow_inert_xmltv_doctype: bool = False,
    source_label: str = "XMLTV input",
) -> None:
    """Cross-check a declaration after lxml has parsed the document root."""
    document = element.getroottree().docinfo
    if not clean_text(document.doctype, 2_000):
        return
    label = _xml_source_label(source_label)
    if not allow_inert_xmltv_doctype:
        raise BuildError(f"{label} contains a forbidden DTD declaration.")
    if (
        document.root_name != "tv"
        or local_name(element.tag) != "tv"
        or document.public_id is not None
        or not _safe_xmltv_system_identifier(document.system_url)
    ):
        raise BuildError(f"{label} contains a forbidden DTD declaration.")
    internal_dtd = document.internalDTD
    if internal_dtd is not None and (
        any(internal_dtd.iterentities()) or any(internal_dtd.iterelements())
    ):
        raise BuildError(f"{label} contains forbidden internal DTD declarations.")


def wanted_target(
    source_channel_id: str,
    wanted_exact: set[str],
    wanted_by_fold: Mapping[str, set[str]],
    source_ids_by_fold: Mapping[str, set[str]],
) -> str:
    if source_channel_id in wanted_exact:
        return source_channel_id
    folded = source_channel_id.casefold()
    wanted = wanted_by_fold.get(folded, set())
    source_variants = source_ids_by_fold.get(folded, set())
    if len(wanted) == 1 and len(source_variants) == 1:
        return next(iter(wanted))
    return ""


def first_channel_icon(element: etree._Element, base_url: str) -> str:
    for child in element:
        if local_name(child.tag) != "icon":
            continue
        value = normalize_logo_url(child.get("src") or "", base_url=base_url)
        if value:
            return value
    return ""


# Two entries of a listing for one hour with one title: the one that says more stays.
ADD_PROGRAMME = """
    INSERT INTO programmes (
        source_key, channel_key, start_epoch, stop_epoch, title,
        subtitle, description, categories_json, quality, details_json
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (
        source_key, channel_key, start_epoch, stop_epoch, title
    ) DO UPDATE SET
        subtitle = excluded.subtitle,
        description = excluded.description,
        categories_json = excluded.categories_json,
        quality = excluded.quality,
        details_json = excluded.details_json
    WHERE (
        excluded.quality,
        excluded.subtitle,
        excluded.description,
        excluded.categories_json,
        length(excluded.details_json),
        excluded.details_json
    ) > (
        programmes.quality,
        programmes.subtitle,
        programmes.description,
        programmes.categories_json,
        length(programmes.details_json),
        programmes.details_json
    )
"""


def ingest_xmltv_source(
    *,
    connection: sqlite3.Connection,
    path: Path,
    source_key: str,
    wanted_ids: set[str],
    window_start: int,
    source_base_url: str = "",
    allow_source_icons: bool = True,
    allow_inert_xmltv_doctype: bool = False,
    maximum_expanded_bytes: int = MAX_SOURCE_EXPANDED_BYTES,
) -> SourceStats:
    """Strictly parse one XMLTV source and spool only mapped schedules."""
    if allow_inert_xmltv_doctype and (not source_key.startswith("panel:") or source_key == "panel:server_1"):
        raise BuildError("The inert XMLTV DOCTYPE allowance is restricted to native panel inputs, but never Server 1's.")
    reject_unsafe_xml_prefix(
        path,
        allow_inert_xmltv_doctype=allow_inert_xmltv_doctype,
        source_label=source_key,
    )
    stats = SourceStats(source_key=source_key, compressed_bytes=path.stat().st_size)
    wanted_by_fold: dict[str, set[str]] = defaultdict(set)
    for channel_id in wanted_ids:
        wanted_by_fold[channel_id.casefold()].add(channel_id)
    source_ids_by_fold: dict[str, set[str]] = defaultdict(set)
    actual_to_target: dict[str, str] = {}
    programme_batch: list[tuple[Any, ...]] = []
    counts: Counter[str] = Counter()
    initial_programme_rows = int(
        connection.execute(
            "SELECT COUNT(*) FROM programmes WHERE source_key = ?", (source_key,)
        ).fetchone()[0]
    )
    root_name = ""
    root_element: etree._Element | None = None
    active_top_level: etree._Element | None = None
    active_child_elements = 0
    programme_phase_started = False
    started = time.monotonic()

    def flush_programmes() -> None:
        connection.executemany(ADD_PROGRAMME, programme_batch)
        programme_batch.clear()

    try:
        with open_limited_xml(path, maximum_expanded_bytes) as source:
            context = etree.iterparse(
                source,
                events=("start", "end"),
                recover=False,
                huge_tree=False,
                load_dtd=False,
                no_network=True,
                resolve_entities=False,
                remove_comments=True,
                remove_pis=True,
            )
            for event, element in context:
                if event == "start":
                    if root_element is None:
                        root_element = element
                        root_name = local_name(element.tag)
                        reject_parsed_doctype(
                            element,
                            allow_inert_xmltv_doctype=allow_inert_xmltv_doctype,
                            source_label=source_key,
                        )
                        if root_name != "tv":
                            raise BuildError(
                                f"{source_key} is not an XMLTV <tv> document."
                            )
                    elif element.getparent() is root_element:
                        child_name = local_name(element.tag)
                        if child_name not in {"channel", "programme"}:
                            raise BuildError(
                                f"{source_key} contains unsupported top-level "
                                f"XMLTV element <{child_name}>."
                            )
                        active_top_level = element
                        active_child_elements = 0
                    elif active_top_level is not None:
                        active_child_elements += 1
                        if active_child_elements > MAX_RECORD_CHILD_ELEMENTS:
                            raise BuildError(
                                f"{source_key} XMLTV record exceeds the "
                                "configured child-element limit."
                            )
                    continue
                if root_element is None or element.getparent() is not root_element:
                    continue
                name = local_name(element.tag)
                stats.total_elements += 1
                if stats.total_elements > MAX_SOURCE_ELEMENTS:
                    raise BuildError("XML source exceeds its configured element limit.")

                if name == "channel":
                    stats.channel_elements += 1
                    source_channel_id = clean_identifier(element.get("id") or "", 300)
                    if source_channel_id:
                        inserted = connection.execute(
                            "INSERT OR IGNORE INTO source_channel_ids VALUES (?, ?)",
                            (source_key, source_channel_id),
                        ).rowcount
                        if inserted:
                            stats.unique_channel_ids += 1
                        else:
                            stats.duplicate_channel_ids += 1
                        folded = source_channel_id.casefold()
                        if folded in wanted_by_fold:
                            source_ids_by_fold[folded].add(source_channel_id)
                        wanted_variants = wanted_by_fold.get(folded, set())
                        source_variants = source_ids_by_fold.get(folded, set())
                        if len(wanted_variants) != 1 or len(source_variants) != 1:
                            invalidated = [
                                variant
                                for variant in source_variants
                                if variant not in wanted_ids
                                and variant in actual_to_target
                            ]
                            if invalidated and programme_phase_started:
                                raise BuildError(
                                    f"{source_key} exposed an ambiguous case-only "
                                    "channel ID after programme rows began."
                                )
                            for variant in invalidated:
                                actual_to_target.pop(variant, None)
                        target = wanted_target(
                            source_channel_id,
                            wanted_ids,
                            wanted_by_fold,
                            source_ids_by_fold,
                        )
                        if target:
                            actual_to_target[source_channel_id] = target
                            display_name = preferred_child_text(element, "display-name")
                            icon_url = (
                                first_channel_icon(element, source_base_url)
                                if allow_source_icons
                                else ""
                            )
                            connection.execute(
                                """
                                INSERT INTO channels (
                                    source_key, channel_key, source_channel_id,
                                    display_name, icon_url
                                ) VALUES (?, ?, ?, ?, ?)
                                ON CONFLICT(source_key, channel_key) DO UPDATE SET
                                  display_name = CASE
                                    WHEN channels.display_name = '' THEN excluded.display_name
                                    ELSE channels.display_name END,
                                  icon_url = CASE
                                    WHEN channels.icon_url = '' THEN excluded.icon_url
                                    ELSE channels.icon_url END
                                """,
                                (
                                    source_key,
                                    target,
                                    source_channel_id,
                                    display_name,
                                    icon_url,
                                ),
                            )
                            stats.selected_channels += 1
                    release_top_level(element)
                else:
                    programme_phase_started = True
                    stats.programme_elements += 1
                    source_channel_id = clean_identifier(
                        element.get("channel") or "", 300
                    )
                    target = actual_to_target.get(source_channel_id, "")
                    if not target and source_channel_id in wanted_ids:
                        target = source_channel_id
                    if target and (programme := read_programme(
                            element, window_start=window_start, counts=counts,
                            allow_icons=allow_source_icons, source_base_url=source_base_url)):
                        programme_batch.append((source_key, target, *programme))
                        stats.selected_programmes += 1
                        if len(programme_batch) >= SQLITE_BATCH_SIZE:
                            flush_programmes()
                            connection.commit()
                    release_top_level(element)

                active_top_level = None
                active_child_elements = 0
                if stats.total_elements % PROGRESS_EVERY_ELEMENTS == 0:
                    elapsed = max(0.001, time.monotonic() - started)
                    print(
                        f"{source_key}: parsed {stats.total_elements:,} top-level "
                        f"elements, kept {stats.selected_programmes:,} programmes "
                        f"({stats.total_elements / elapsed:,.0f} elements/s)",
                        flush=True,
                    )
            del context
            stats.expanded_bytes = source.count
        for outcome in ("invalid_start", "blank_title", "synthesized_stop", "outside_window"):
            setattr(stats, outcome, counts[outcome])
        flush_programmes()
        connection.commit()
        final_programme_rows = int(
            connection.execute(
                "SELECT COUNT(*) FROM programmes WHERE source_key = ?", (source_key,)
            ).fetchone()[0]
        )
        stats.duplicate_programmes = max(
            0,
            stats.selected_programmes
            - max(0, final_programme_rows - initial_programme_rows),
        )
    except (etree.XMLSyntaxError, gzip.BadGzipFile, EOFError, OSError) as exc:
        raise BuildError(f"{source_key} XMLTV input is malformed or truncated.") from exc

    if root_name != "tv":
        raise BuildError(f"{source_key} is not an XMLTV <tv> document.")
    return stats


def panel_credentials(server_id: str) -> tuple[str, str, str]:
    prefix = server_id.upper()
    base_url = os.environ.get(f"{prefix}_BASE_URL", "").strip().rstrip("/")
    username = os.environ.get(f"{prefix}_USERNAME", "").strip()
    password = os.environ.get(f"{prefix}_PASSWORD", "")
    if not base_url or not username or not password:
        raise BuildError(
            f"{server_id} requests panel EPG, but its BASE_URL/USERNAME/PASSWORD "
            "GitHub secrets are incomplete."
        )
    if len(password) < 4:
        raise BuildError(
            f"{server_id} panel password is too short for safe output scanning."
        )
    parsed = urlparse(base_url)
    allow_insecure_http = parse_bool(
        os.environ.get("ALLOW_INSECURE_PANEL_HTTP", ""),
        default=False,
        field_name="ALLOW_INSECURE_PANEL_HTTP",
    )
    allowed_schemes = {"https", "http"} if allow_insecure_http else {"https"}
    if (
        parsed.scheme not in allowed_schemes
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise BuildError(
            f"{server_id} panel base URL must be an approved HTTP(S) address "
            "without embedded credentials, query text, or a fragment. HTTPS is "
            "required unless ALLOW_INSECURE_PANEL_HTTP is explicitly TRUE."
        )
    if parsed.scheme == "http":
        print(
            f"WARNING: {server_id} native panel transport is unencrypted because "
            "ALLOW_INSECURE_PANEL_HTTP is TRUE.",
            flush=True,
        )
    return base_url, username, password


def panel_payload_is_non_xmltv(prefix: bytes) -> bool:
    """Recognize common status-200 HTML/JSON panel error responses."""
    lowered = prefix.lstrip(b"\xef\xbb\xbf\x00\t\r\n ").lower()
    if lowered.startswith(b"<?xml"):
        declaration_end = lowered.find(b"?>")
        if declaration_end >= 0:
            lowered = lowered[declaration_end + 2 :].lstrip()
    return lowered.startswith((b"<html", b"<!doctype html", b"{", b"["))


PANEL_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
PANEL_TRANSIENT_HTTP_STATUSES = frozenset({408, 425, 429})
# A panel that refuses access (expired or blocked account) is treated as an
# outage for this run: no retries or cooldown, but the saved guide or truthful
# placeholders keep the rest of the build publishing.
PANEL_ACCESS_REFUSED_HTTP_STATUSES = frozenset({401, 403})
PANEL_MAX_REDIRECTS = 5
PANEL_REQUEST_TIMEOUT = (25, 300)
PANEL_RETRY_DELAYS = (15.0, 45.0)
PANEL_RETRY_JITTER_SECONDS = 3.0
PANEL_MAX_RETRY_WAIT_SECONDS = 300
PANEL_CREDENTIALLESS_REDIRECT_HOSTS = frozenset(
    {
        # Server 2's legacy panel host redirects XMLTV here.  The endpoint is
        # HTTPS and serves the feed without account parameters.  Keep this
        # explicit rather than trusting arbitrary cross-host redirects.
        "epg.irathomas08.com",
        # Server 2's current public XMLTV location, verified on 2026-10-15
        # to return XMLTV over HTTPS without account credentials.
        "epg-xml.treertt.xyz",
        # Server 2's public XMLTV redirect target, verified on 2026-10-18
        # to return XMLTV over HTTPS without account credentials.
        "epg-xml.dunze.org",
    }
)
PANEL_ACCEPT_HEADER = (
    "application/json,application/xml,text/xml,text/plain,"
    "application/gzip,application/octet-stream,*/*"
)


class PanelCredentiallessAuth(requests.auth.AuthBase):
    """Suppress ambient netrc authentication on a credentialless redirect."""

    def __call__(self, request: Any) -> Any:
        request.headers.pop("Authorization", None)
        return request


class UnsafePanelRedirect(BuildError):
    """A fixed diagnostic reason, never provider-controlled URL text."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"Panel returned an unsafe redirect ({reason}).")


def panel_hostname_key(value: object) -> str:
    """Return a DNS-safe comparison key without Unicode case folding."""

    host = str(value or "").rstrip(".")
    # Requests converts Unicode hostnames to IDNA before connecting.  Unicode
    # casefolding here would conflate distinct DNS names (for example, ``ss``
    # and a sharp-s label) before that conversion and could leak credentials.
    if not host:
        raise UnsafePanelRedirect("missing hostname")
    if not host.isascii():
        raise UnsafePanelRedirect("non-ASCII hostname")
    return host.lower()


def panel_redirect_target(
    current_url: str,
    location: str,
    *,
    original_host: str,
    original_scheme: str,
) -> tuple[str, bool]:
    """Return a safe target and whether panel credentials may accompany it.

    Panel credentials are query parameters rather than an Authorization header.
    A redirect on the configured panel hostname may receive them again.  A
    different HTTPS hostname is followed only through a clean session with no
    parameters or inherited cookies.  Redirect query text is discarded in both
    cases so a provider cannot reflect credentials into a new URL.
    """

    if not str(location or "").strip():
        raise UnsafePanelRedirect("missing Location header")
    try:
        parsed = urlparse(urljoin(current_url, str(location).strip()))
    except (TypeError, ValueError):
        raise UnsafePanelRedirect("malformed URL or authority") from None
    try:
        # Accessing ``port`` validates malformed or out-of-range port text.
        _port = parsed.port
    except (TypeError, ValueError):
        raise UnsafePanelRedirect("invalid port") from None

    scheme = parsed.scheme.casefold()
    host = panel_hostname_key(parsed.hostname)
    trusted_host = panel_hostname_key(original_host)
    # Xtream providers commonly redirect between service ports on one exact
    # hostname.  That hostname already received the authenticated request, so
    # its ports share the panel trust boundary; another hostname never does.
    if scheme not in {"http", "https"}:
        raise UnsafePanelRedirect("unsupported scheme")
    if parsed.username or parsed.password:
        raise UnsafePanelRedirect("embedded credentials")
    same_host = host == trusted_host
    if same_host:
        if original_scheme.casefold() == "https" and scheme != "https":
            raise UnsafePanelRedirect("HTTPS downgrade")
    elif scheme != "https":
        # Credentials and cookies are withheld even from an HTTPS external
        # target.  Never follow an external redirect over plaintext HTTP.
        raise UnsafePanelRedirect("external HTTP redirect is forbidden")
    elif host not in PANEL_CREDENTIALLESS_REDIRECT_HOSTS:
        raise UnsafePanelRedirect("unapproved external hostname")
    return parsed._replace(query="", fragment="").geturl(), same_host


def close_panel_transport(transport: Any) -> None:
    """Best-effort close without masking a completed download or safe error."""

    try:
        transport.close()
    except Exception:
        # Closing a fully consumed response/session is cleanup only.  Exception
        # text may also contain the credential-bearing request URL, so neither
        # propagate nor log it here.
        pass


def panel_retry_after_seconds(value: object, *, now: float) -> int | None:
    """Parse only bounded delta-seconds or an HTTP date, without logging it."""

    if not isinstance(value, str) or len(value) > 200:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value):
        return int(value)
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            return None
        return max(0, math.ceil(parsed.timestamp() - now))
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def download_panel_xmltv(
    server_id: str, destination: Path, *, maximum_attempts: int = 3,
) -> tuple[Path, dict[str, Any]]:
    if type(maximum_attempts) is not int or not 1 <= maximum_attempts <= 3:
        raise BuildError("Panel attempt limit must be an integer from 1 to 3.")
    base_url, username, password = panel_credentials(server_id)
    cache_value = os.environ.get("SKYTV_PANEL_CACHE_DIR", "").strip()
    cache_dir = Path(cache_value) if cache_value else None
    cache_credentials = (base_url, username, password)
    if cache_dir is not None:
        cooldown = private_panel_cache.load_cooldown(
            server_id, cache_dir, credentials=cache_credentials,
            now_epoch=int(time.time()),
        )
        if cooldown is not None:
            raise PanelSourceUnavailable(
                server_id, "provider cooldown", attempts=0,
                next_attempt_at=cooldown,
            )
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "SKYTV-EPG-Builder/2.0",
            "Accept": PANEL_ACCEPT_HEADER,
        }
    )
    endpoint = f"{base_url}/xmltv.php"
    parsed_endpoint = urlparse(endpoint)
    original_host = parsed_endpoint.hostname or ""
    original_scheme = parsed_endpoint.scheme.casefold()
    credentials = {"username": username, "password": password}
    redirect_session = None
    last_issue = "request error"
    last_failure_kind = "network"
    last_http_status: int | None = None
    next_attempt_at: int | None = None
    try:
        for attempt in range(1, maximum_attempts + 1):
            temporary.unlink(missing_ok=True)
            response = None
            last_issue = "request error"
            last_failure_kind = "network"
            last_http_status = None
            retry_after = None
            next_attempt_at = None
            try:
                request_url = endpoint
                request_session = session
                request_params: Mapping[str, str] | None = credentials
                for _redirect_number in range(PANEL_MAX_REDIRECTS + 1):
                    response = request_session.get(
                        request_url,
                        params=request_params,
                        stream=True,
                        timeout=PANEL_REQUEST_TIMEOUT,
                        allow_redirects=False,
                    )
                    if response.status_code not in PANEL_REDIRECT_STATUSES:
                        break
                    location = response.headers.get("Location", "")
                    try:
                        next_url, send_credentials = panel_redirect_target(
                            request_url,
                            location,
                            original_host=original_host,
                            original_scheme=original_scheme,
                        )
                    except UnsafePanelRedirect as exc:
                        # The exception contains only a fixed reason. Never add
                        # Location or any parsed URL component: even a hostname
                        # or path can contain reflected panel credentials.
                        raise BuildError(
                            f"{server_id} panel redirect hop "
                            f"{_redirect_number + 1} "
                            f"(HTTP {response.status_code}): {exc}"
                        ) from None
                    close_panel_transport(response)
                    response = None
                    request_url = next_url
                    if send_credentials:
                        request_session = session
                        request_params = credentials
                    else:
                        if redirect_session is None:
                            redirect_session = requests.Session()
                            # A truthy explicit auth handler suppresses
                            # requests' automatic ~/.netrc lookup while still
                            # preserving environment proxy and CA settings.
                            redirect_session.auth = PanelCredentiallessAuth()
                            redirect_session.headers.update(
                                {
                                    "User-Agent": "SKYTV-EPG-Builder/2.0",
                                    "Accept": PANEL_ACCEPT_HEADER,
                                }
                            )
                        request_session = redirect_session
                        request_params = None
                else:
                    raise BuildError(
                        f"{server_id} panel exceeded the redirect limit."
                    )

                if response.status_code != 200:
                    last_http_status = int(response.status_code)
                    last_issue = f"HTTP {last_http_status}"
                    last_failure_kind = "http"
                    if last_http_status in {429, 503}:
                        now = time.time()
                        retry_after = panel_retry_after_seconds(
                            response.headers.get("Retry-After"), now=now,
                        )
                        if retry_after is not None:
                            next_attempt_at = math.ceil(now) + retry_after
                    if last_http_status in PANEL_ACCESS_REFUSED_HTTP_STATUSES:
                        raise PanelSourceUnavailable(
                            server_id, last_issue, attempts=attempt,
                        )
                    if not (
                        500 <= last_http_status <= 599
                        or last_http_status in PANEL_TRANSIENT_HTTP_STATUSES
                    ):
                        raise BuildError(
                            f"{server_id} panel XMLTV download failed after "
                            f"{attempt} attempt(s) (last result: {last_issue})."
                        )
                    raise requests.RequestException()
                total = 0
                digest = hashlib.sha256()
                prefix = b""
                with temporary.open("wb") as output:
                    for chunk in response.iter_content(4 * 1024 * 1024):
                        if not chunk:
                            continue
                        prefix = (prefix + chunk)[:256]
                        total += len(chunk)
                        if total > MAX_SOURCE_COMPRESSED_BYTES:
                            raise BuildError(f"{server_id} panel XMLTV is too large.")
                        digest.update(chunk)
                        output.write(chunk)
                    output.flush()
                    os.fsync(output.fileno())
                if total == 0:
                    raise BuildError(
                        f"{server_id} panel XMLTV download failed after "
                        f"{attempt} attempt(s) (last result: empty response)."
                    )
                if panel_payload_is_non_xmltv(prefix):
                    raise BuildError(f"{server_id} panel returned a non-XML response.")
                os.replace(temporary, destination)
                if cache_dir is not None:
                    private_panel_cache.clear_cooldown(server_id, cache_dir)
                return destination, {
                    "sha256": digest.hexdigest(),
                    "bytes": total,
                }
            except BuildError:
                temporary.unlink(missing_ok=True)
                raise
            except requests.exceptions.SSLError:
                temporary.unlink(missing_ok=True)
                raise BuildError(
                    f"{server_id} panel TLS validation failed."
                ) from None
            except requests.Timeout:
                last_issue = "timeout"
                last_failure_kind = "network"
                temporary.unlink(missing_ok=True)
            except requests.ConnectionError:
                last_issue = "connection error"
                last_failure_kind = "network"
                temporary.unlink(missing_ok=True)
            except requests.RequestException:
                temporary.unlink(missing_ok=True)
            except OSError:
                temporary.unlink(missing_ok=True)
                raise BuildError(
                    f"{server_id} panel XMLTV download failed "
                    "(last result: local I/O error)."
                ) from None
            finally:
                if response is not None:
                    close_panel_transport(response)
            if attempt == maximum_attempts:
                break
            # Close the failed response before pausing. A long provider cooldown
            # is returned to the caller instead of sleeping for hours or making
            # another request before its advertised Retry-After deadline.
            if retry_after is not None and retry_after > PANEL_MAX_RETRY_WAIT_SECONDS:
                break
            delay = PANEL_RETRY_DELAYS[attempt - 1] + random.uniform(
                0.0, PANEL_RETRY_JITTER_SECONDS,
            )
            if retry_after is not None:
                delay = max(delay, float(retry_after))
            time.sleep(delay)
    finally:
        if redirect_session is not None:
            close_panel_transport(redirect_session)
        close_panel_transport(session)
    transient_http = (
        last_http_status is not None
        and (
            500 <= last_http_status <= 599
            or last_http_status in PANEL_TRANSIENT_HTTP_STATUSES
        )
    )
    if last_failure_kind == "network" or transient_http:
        if cache_dir is not None and next_attempt_at is not None:
            private_panel_cache.save_cooldown(
                server_id, cache_dir, credentials=cache_credentials,
                next_attempt_at=next_attempt_at,
            )
        raise PanelSourceUnavailable(
            server_id, last_issue, attempts=attempt,
            next_attempt_at=next_attempt_at,
        )
    raise BuildError(
        f"{server_id} panel XMLTV download failed after {attempt} attempt(s) "
        f"(last result: {last_issue})."
    )


def activate_native_panel_runtime_fallback(
    rows: Sequence[MappingRow], server_id: str, *, epg_ids: set[str] | None = None
) -> int:
    """Use per-stream synthetic schedules without changing Sheet decisions."""

    if server_id not in {"server_2", "server_3"}:
        raise BuildError("Runtime native-panel fallback is restricted to Server 2/3.")
    selected = [
        row
        for row in rows
        if row.server_id == server_id
        and row.runtime_eligible
        and row.effective_source == "panel"
        and (epg_ids is None or row.epg_id in epg_ids)
    ]
    for row in selected:
        row.runtime_synthetic_reason = "nativePanelUnavailable"
    return len(selected)


def usable_cached_panel_ids(
    connection: sqlite3.Connection, source_key: str, *, now_epoch: int
) -> set[str]:
    """Reuse only exact source identities with programmes valid near now.

    A future endpoint elsewhere in the guide cannot qualify an expired channel.
    Original programme times are retained; nothing is shifted or extended.
    """
    return {
        row[0]
        for row in connection.execute(
            "SELECT p.channel_key, p.details_json FROM programmes p JOIN channels c "
            "ON c.source_key=p.source_key AND c.channel_key=p.channel_key "
            "WHERE p.source_key=? AND c.source_channel_id=c.channel_key "
            "AND p.start_epoch<=? AND p.stop_epoch>? AND p.title<>'' "
            "AND p.stop_epoch-p.start_epoch BETWEEN 1 AND 86400",
            (source_key, now_epoch + 6 * 3600, now_epoch),
        )
        if not parse_details_json(row[1]).get("stopInferred", False)
    }


def panel_cache_directory(work_dir: Path, public_dir: Path) -> Path | None:
    value = os.environ.get("SKYTV_PANEL_CACHE_DIR", "").strip()
    if not value:
        return None
    path = lexical_absolute_path(Path(value))
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise BuildError("Private panel cache path cannot contain symlinks.")
    resolved = path.resolve()
    for output in (work_dir, public_dir, public_dir.with_name(public_dir.name + ".staging")):
        if resolved == output or resolved.is_relative_to(output) or output.is_relative_to(resolved):
            raise BuildError("Private panel cache must be separate from build outputs.")
    return resolved


def ingest_native_panel_with_cache(
    *, connection: sqlite3.Connection, rows: Sequence[MappingRow],
    server_id: str, wanted_ids: set[str], destination: Path,
    window_start: int, now_epoch: int, maximum_expanded_bytes: int,
    cache_dir: Path | None, panel_file: Path | None = None,
) -> tuple[SourceStats | None, dict[str, Any]]:
    """Fresh source first; bounded, exact, still-valid private cache on outage."""
    source_key = f"panel:{server_id}"
    credentials = panel_credentials(server_id) if cache_dir and panel_file is None else None
    unavailable = None
    cached = False
    if panel_file is not None:
        path = panel_file
        details = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    else:
        try:
            cooldown = private_panel_cache.load_cooldown(
                server_id, cache_dir, credentials=credentials, now_epoch=now_epoch
            ) if cache_dir else None
            if cooldown is not None:
                raise PanelSourceUnavailable(
                    server_id, "provider cooldown", attempts=0, next_attempt_at=cooldown
                )
            path, details = download_panel_xmltv(server_id, destination)
        except PanelSourceUnavailable as exc:
            unavailable = exc
            if cache_dir and exc.next_attempt_at is not None:
                private_panel_cache.save_cooldown(
                    server_id, cache_dir, credentials=credentials,
                    next_attempt_at=exc.next_attempt_at,
                )
            loaded = private_panel_cache.load_source(
                server_id, cache_dir, credentials=credentials, now_epoch=now_epoch,
                snapshot_path=destination.with_name(server_id + "_saved.xmltv"),
            ) if cache_dir else None
            if loaded is not None:
                path, details = loaded
                cached = True
            else:
                fallback_rows = activate_native_panel_runtime_fallback(rows, server_id)
                provenance = {
                    "inputMode": "builder-download", "status": "unavailable",
                    "lastResult": exc.last_result,
                    "fallback": "CHANNEL_DERIVED_LOCAL_SYNTHETIC",
                    "fallbackStreams": fallback_rows,
                }
                if exc.next_attempt_at is not None:
                    provenance["nextAttemptAt"] = exc.next_attempt_at
                print(
                    f"WARNING: {server_id} native panel is temporarily unavailable "
                    f"({exc.last_result}); using truthful channel-derived synthetic "
                    f"guides for {fallback_rows:,} runtime streams. "
                    "The private Sheet mappings remain unchanged.", flush=True,
                )
                return None, provenance
    print(f"Parsing native panel XMLTV for {server_id}.", flush=True)
    try:
        stats = ingest_xmltv_source(
            connection=connection, path=path, source_key=source_key,
            wanted_ids=wanted_ids, window_start=window_start,
            source_base_url="", allow_source_icons=False,
            allow_inert_xmltv_doctype=True,
            maximum_expanded_bytes=maximum_expanded_bytes,
        )
    except BuildError:
        if not cached:
            raise
        # The parser commits bounded batches. Remove this source's partial rows
        # before falling back; never retain a partially parsed saved document.
        for table in ("programmes", "channels", "source_channel_ids"):
            connection.execute(f"DELETE FROM {table} WHERE source_key=?", (source_key,))
        fallback_rows = activate_native_panel_runtime_fallback(rows, server_id)
        print(f"WARNING: {server_id} saved native guide failed validation; using placeholders.", flush=True)
        return None, {
            "inputMode": "private-cache", "status": "unavailable",
            "lastResult": unavailable.last_result, "cacheRejected": True,
            "fallback": "CHANNEL_DERIVED_LOCAL_SYNTHETIC", "fallbackStreams": fallback_rows,
        }
    usable = usable_cached_panel_ids(connection, source_key, now_epoch=now_epoch)
    if not cached:
        if cache_dir and panel_file is None and usable:
            private_panel_cache.save_source(
                server_id, path, cache_dir, credentials=credentials, captured_at=now_epoch
            )
        return stats, {**details, **stats.public_dict()}
    rejected = wanted_ids - usable
    # Names and case-only spellings cannot establish a cached identity. Each
    # source row must bind to the exact configured native ID and a valid time.
    for channel_key in rejected:
        for table in ("programmes", "channels"):
            connection.execute(
                f"DELETE FROM {table} WHERE source_key=? AND channel_key=?",
                (source_key, channel_key),
            )
    fallback_rows = activate_native_panel_runtime_fallback(rows, server_id, epg_ids=rejected)
    stats.selected_channels = len(usable)
    stats.selected_programmes = connection.execute(
        "SELECT COUNT(*) FROM programmes WHERE source_key=?", (source_key,)
    ).fetchone()[0]
    print(
        f"WARNING: {server_id} native source unavailable; reusing {len(usable):,} exact "
        f"saved schedules still valid near now; {fallback_rows:,} streams require placeholders.",
        flush=True,
    )
    return stats, {
        **details, **stats.public_dict(), "inputMode": "private-cache",
        "status": "cache_reused", "lastResult": unavailable.last_result,
        "cacheReused": True, "cacheUsableChannelIds": len(usable),
        "fallback": "VALIDATED_PRIVATE_CACHE_THEN_CHANNEL_DERIVED_LOCAL_SYNTHETIC",
        "fallbackStreams": fallback_rows,
    }


@dataclass(frozen=True)
class IconOverride:
    server_id: str
    stream_id: str
    epg_id: str
    channel_name: str
    icon_url: str
    priority: int
    notes: str = ""


@dataclass
class IconOverrides:
    rows: list[IconOverride]
    by_stream: dict[tuple[str, str], list[IconOverride]]
    by_epg_id: dict[tuple[str, str], list[IconOverride]]
    by_channel_name: dict[tuple[str, str], list[IconOverride]]
    verification: dict[str, dict] = field(default_factory=dict)
    # (server_id, stream_id) -> the provider's own vetted stream_icon.
    provider_logos: dict[tuple[str, str], str] = field(default_factory=dict)
    # (server_id, stream_id) -> the one logo that every other server's row
    # with the identical approved EPGShare mapping already publishes.
    shared_mapping_logos: dict[tuple[str, str], str] = field(default_factory=dict)
    # (server_id, stream_id) -> the note and the logo of the row's network, where a row has no other.
    network_logos: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    # (server_id, stream_id) -> the public channel list's channel and its logo, where a row has no other.
    listed_logos: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    # (server_id, stream_id) -> the public list's logo by the row's own name, for a row whose others all fail.
    spare_logos: dict[tuple[str, str], IconOverride] = field(default_factory=dict)
    # Place of a picture at Wikimedia Commons -> this site's copy of it.
    copies: dict[str, str] = field(default_factory=dict)


SUPPORTED_LOGO_EXTENSIONS = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
)


def empty_icon_overrides() -> IconOverrides:
    return IconOverrides(rows=[], by_stream={}, by_epg_id={}, by_channel_name={})


def load_icon_overrides(
    path: Path | None,
    *,
    repository_root: Path,
    staging_public: Path,
    public_base_url: str,
) -> IconOverrides:
    if path is None or not Path(path).is_file():
        return empty_icon_overrides()
    result = empty_icon_overrides()
    logo_root = (repository_root / "assets" / "logos").resolve()
    staged_local_files: set[Path] = set()
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row_number, row in enumerate(reader, start=2):
            try:
                enabled = parse_bool(
                    row.get("enabled", ""),
                    default=True,
                    field_name=f"icon row {row_number} enabled",
                )
            except BuildError as exc:
                raise BuildError(str(exc)) from exc
            if not enabled:
                continue
            server_id = clean_text(row.get("server_id", "*"), 40).casefold() or "*"
            if server_id != "*":
                server_id = normalize_server_id(server_id)
            stream_id = clean_identifier(row.get("stream_id", ""), 120)
            icon_url = normalize_logo_url(row.get("icon_url", ""))
            local_file = clean_text(row.get("local_file", ""), 500)
            # A reviewed direct URL wins when both fields are present, matching
            # the documented configuration contract. A local file is copied
            # only when it is the selected source.
            if local_file and not icon_url:
                if "\\" in local_file:
                    raise BuildError(f"Icon row {row_number}: unsafe local_file path.")
                relative = Path(local_file)
                if (
                    relative.is_absolute()
                    or ".." in relative.parts
                    or relative.suffix.casefold() not in SUPPORTED_LOGO_EXTENSIONS
                ):
                    raise BuildError(f"Icon row {row_number}: unsafe local_file path.")
                source = (logo_root / relative).resolve()
                if logo_root not in source.parents or not source.is_file():
                    raise BuildError(f"Icon row {row_number}: local_file does not exist.")
                destination = staging_public / "logos" / relative
                if source not in staged_local_files:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
                    staged_local_files.add(source)
                if public_base_url:
                    encoded = "/".join(
                        quote(part, safe="") for part in relative.parts
                    )
                    icon_url = valid_http_url(
                        f"{public_base_url.rstrip('/')}/logos/{encoded}"
                    )
            if not icon_url:
                continue
            try:
                priority = int(clean_text(row.get("priority", ""), 20) or 100)
            except ValueError as exc:
                raise BuildError(f"Icon row {row_number}: priority must be an integer.") from exc
            epg_id = clean_identifier(row.get("epg_id", ""), 300)
            channel_name = clean_identifier(row.get("channel_name", ""), 300)
            if not stream_id and not epg_id and not channel_name:
                raise BuildError(
                    f"Icon row {row_number}: stream_id, epg_id, or channel_name "
                    "is required."
                )
            item = IconOverride(
                server_id=server_id,
                stream_id=stream_id,
                epg_id=epg_id,
                channel_name=channel_name,
                icon_url=icon_url,
                priority=priority,
                notes=clean_text(row.get("notes", ""), 1_200),
            )
            if item.notes.startswith(SPARE_LOGO):
                result.spare_logos[server_id, stream_id] = item
                continue
            result.rows.append(item)
            for value, index in (
                (stream_id, result.by_stream),
                (epg_id.casefold(), result.by_epg_id),
                (channel_name.casefold(), result.by_channel_name),
            ):
                if value:
                    index.setdefault((server_id, value), []).append(item)
    if staged_local_files:
        attribution = logo_root / "ATTRIBUTION.md"
        if attribution.is_file():
            destination = staging_public / "logos" / "ATTRIBUTION.txt"
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(attribution, destination)
    return result


def configured_icon(
    overrides: IconOverrides | Sequence[IconOverride], row: MappingRow,
    *, with_notes: bool = False,
) -> str | tuple[str, str]:
    # Keep the earlier public helper contract: callers that do not configure
    # icons may still pass an empty sequence. Production uses the indexed
    # IconOverrides form so per-row lookup remains bounded.
    if not isinstance(overrides, IconOverrides):
        if not overrides:
            return ("", "") if with_notes else ""
        indexed = empty_icon_overrides()
        for item in overrides:
            indexed.rows.append(item)
            for value, index in (
                (item.stream_id, indexed.by_stream),
                (item.epg_id.casefold(), indexed.by_epg_id),
                (item.channel_name.casefold(), indexed.by_channel_name),
            ):
                if value:
                    index.setdefault((item.server_id, value), []).append(item)
        overrides = indexed
    candidates: dict[int, IconOverride] = {}
    for scope in (row.server_id, "*"):
        for value, index in (
            (row.stream_id, overrides.by_stream),
            (row.epg_id.casefold(), overrides.by_epg_id),
            (row.channel_name.casefold(), overrides.by_channel_name),
        ):
            if not value:
                continue
            for item in index.get((scope, value), ()):
                candidates[id(item)] = item
    eligible = [
        item
        for item in candidates.values()
        if item.server_id in {"*", row.server_id}
        and (not item.stream_id or item.stream_id == row.stream_id)
        and (not item.epg_id or item.epg_id.casefold() == row.epg_id.casefold())
        and (
            not item.channel_name
            or item.channel_name.casefold() == row.channel_name.casefold()
        )
    ]
    if not eligible:
        return ("", "") if with_notes else ""
    chosen = max(
        eligible,
        key=lambda item: (
            item.priority,
            1 if item.server_id == row.server_id else 0,
            1 if item.stream_id else 0,
            sum(bool(value) for value in (item.stream_id, item.epg_id, item.channel_name)),
            1 if item.epg_id else 0,
            item.icon_url,
        ),
    )
    return (chosen.icon_url, chosen.notes) if with_notes else chosen.icon_url


@dataclass(frozen=True)
class ScheduleStats:
    programme_rows: int
    future_rows: int
    earliest_start: int
    latest_stop: int
    latest_future_stop: int
    conflicting_slots: int
    overlapping_rows: int = 0
    current_rows: int | None = None


def load_schedule_stats(
    connection: sqlite3.Connection, now_epoch: int
) -> dict[tuple[str, str], ScheduleStats]:
    stats: dict[tuple[str, str], ScheduleStats] = {}
    query = """
        SELECT source_key, channel_key,
               COUNT(*) AS programme_rows,
               SUM(CASE WHEN stop_epoch > ? THEN 1 ELSE 0 END) AS future_rows,
               MIN(start_epoch), MAX(stop_epoch),
               MAX(CASE WHEN stop_epoch > ? THEN stop_epoch ELSE 0 END),
               SUM(CASE WHEN title_count > 1 THEN 1 ELSE 0 END),
               SUM(CASE WHEN prior_max_stop > start_epoch THEN 1 ELSE 0 END),
               SUM(CASE WHEN start_epoch <= ? AND stop_epoch > ? THEN 1 ELSE 0 END)
        FROM (
            SELECT source_key, channel_key, start_epoch, stop_epoch,
                   title_count,
                   MAX(stop_epoch) OVER (
                     PARTITION BY source_key, channel_key
                     ORDER BY start_epoch, stop_epoch
                     ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ) AS prior_max_stop
            FROM (
                SELECT source_key, channel_key, start_epoch, stop_epoch,
                       COUNT(*) AS title_count
                FROM programmes
                GROUP BY source_key, channel_key, start_epoch, stop_epoch
            ) AS slots
        )
        GROUP BY source_key, channel_key
    """
    for row in connection.execute(query, (now_epoch, now_epoch, now_epoch, now_epoch)):
        stats[(str(row[0]), str(row[1]))] = ScheduleStats(
            programme_rows=int(row[2] or 0),
            future_rows=int(row[3] or 0),
            earliest_start=int(row[4] or 0),
            latest_stop=int(row[5] or 0),
            latest_future_stop=int(row[6] or 0),
            conflicting_slots=int(row[7] or 0),
            overlapping_rows=int(row[8] or 0),
            current_rows=int(row[9] or 0),
        )
    return stats


def schedule_quality(stats: ScheduleStats | None, source_key: str) -> tuple[int, ...]:
    if stats is None:
        return (0, 0, 0, 0, 0, 0, 0)
    return (
        1 if stats.future_rows else 0,
        stats.latest_future_stop,
        stats.future_rows,
        stats.programme_rows,
        1 if source_key.startswith("epgshare") else 0,
        -stats.conflicting_slots,
        -stats.overlapping_rows,
    )


def _programme_shown(title: str, subtitle: str) -> str:
    """What tells two programmes of a guide apart. A channel that only shows
    "The Price Is Right" names the episode in the subtitle."""
    return clean_text(f"{title}\n{subtitle}", 2000).casefold()


def usable_epgshare_schedule_ids(
    connection: sqlite3.Connection, wanted: Iterable[str], *, now_epoch: int, lasting: int = 6 * 3600,
) -> set[str]:
    """Return selected EPGShare IDs with a real current-or-upcoming schedule.

    A schedule qualifies only with at least two informative programme slots,
    two distinct programmes, and coverage that starts by now + 6 h and lasts
    past now + ``lasting`` seconds.
    The second programme may be weeks away: a team's guide says "Next game: Buffalo
    Bills at Miami Dolphins" until that game.
    Reuses the normal placeholder classifier on already selected rows; this
    reads no source XML and performs no network I/O.
    """
    wanted = sorted(set(wanted))
    if not wanted:
        return set()
    from epg_catalog_stream import informative_programme_title
    evidence: dict[str, dict[str, Any]] = {}
    for offset in range(0, len(wanted), 500):
        chunk = wanted[offset:offset + 500]
        placeholders = ",".join("?" for _ in chunk)
        for channel, start, stop, title, subtitle in connection.execute(
            "SELECT channel_key,start_epoch,stop_epoch,title,subtitle FROM programmes "
            "WHERE source_key='epgshare01' "
            f"AND channel_key IN ({placeholders}) AND stop_epoch > ? AND start_epoch < ?",
            (*chunk, now_epoch, now_epoch + 72 * 3600),
        ):
            if (not informative_programme_title(title) or not 0 < stop - start <= 86400
                    or stop > now_epoch + 96 * 3600):
                continue
            item = evidence.setdefault(channel, {"slots": set(), "programmes": set(), "first": start, "last": stop})
            if len(item["slots"]) < 8:
                item["slots"].add((start, stop))
            if len(item["programmes"]) < 2:
                item["programmes"].add(_programme_shown(title, subtitle))
            item["first"] = min(item["first"], start)
            item["last"] = max(item["last"], stop)

    def shows_another(channel: str, one: set[str]) -> bool:
        return any(informative_programme_title(title) and _programme_shown(title, subtitle) not in one
                   for title, subtitle in connection.execute(
                       "SELECT DISTINCT title, subtitle FROM programmes "
                       "WHERE source_key='epgshare01' AND channel_key=? AND stop_epoch>?", (channel, now_epoch)))

    return {channel for channel, item in evidence.items()
            if len(item["slots"]) >= 2
            and item["first"] <= now_epoch + 6 * 3600 and item["last"] >= now_epoch + lasting
            and (len(item["programmes"]) >= 2 or shows_another(channel, item["programmes"]))}


def watched_source_channels(connection: sqlite3.Connection) -> set[str]:
    """The EPGShare channels whose source ``source_clock`` corrects."""
    return {channel for (channel,) in connection.execute(
        "SELECT DISTINCT channel_key FROM programmes WHERE source_key='epgshare01'"
    ) if source_clock.source_of(channel) in source_clock.WATCHED_SOURCES}


def listing_marks(connection: sqlite3.Connection) -> dict[str, tuple[int, int]]:
    """Of each EPGShare listing what changes when a build moves it or takes programmes out."""
    return {channel: (programmes, starts) for channel, programmes, starts in connection.execute(
        "SELECT channel_key, COUNT(*), SUM(start_epoch) FROM programmes "
        "WHERE source_key='epgshare01' GROUP BY channel_key")}


def apply_source_clock_corrections(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    kept: Mapping[str, Sequence[kept_listings.Programme]] | None = None, now_epoch: int = 0,
) -> dict[str, Any]:
    """Correct EPGShare sources that publish their schedule at the wrong time.

    Runs before anything looks at programme times.  ``source_clock`` moves the
    channels whose right time the games prove, and drops the schedules of the
    source's other channels.  ``kept`` are the corrected listings of the build
    before.  They fill the time until a new listing begins.  A channel that has
    no schedule after that gets a placeholder.
    """

    channels = watched_source_channels(connection)
    channels.update(
        row.schedule_channel_key for row in rows
        if row.runtime_eligible and row.source_key == "epgshare01"
        and source_clock.source_of(row.schedule_channel_key) in source_clock.WATCHED_SOURCES
    )
    sources, unproven = source_clock.correct_sources(connection)
    bridged = kept_listings.bridge(connection, kept or {}, channels, now=now_epoch)
    placeholders = 0
    for row in rows:
        if (
            row.runtime_eligible and row.source_key == "epgshare01"
            and row.schedule_channel_key in unproven
            and row.schedule_channel_key not in bridged
        ):
            row.runtime_synthetic_reason = SOURCE_CLOCK_RUNTIME_REASON
            placeholders += 1
    return {
        "sources": sources, "placeholderRows": placeholders,
        "bridgedChannels": len(bridged), "bridgedProgrammes": sum(bridged.values()),
    }


_REUSE_MARKET_RE = re.compile(
    r"^\s*\(?([a-z]{2,4}(?:-[a-z]{2,5})?)\)?\s*(?::|\|+|\s-\s)\s*(.+)$"
)
_REUSE_QUALITY_TOKENS = frozenset({
    "hd", "fhd", "uhd", "sd", "4k", "8k", "hevc", "h265", "h264", "hdr",
    "1080p", "720p", "50fps", "60fps",
})
_REUSE_DONOR_ACTIONS = frozenset({"AUTO_EPGSHARE", "MANUAL", "APPROVED"})
_REUSE_ROLES = frozenset({"linear", "unknown"})


def same_name_reuse_key(channel_name: str) -> tuple[str, str] | None:
    """Return a (market, name) identity key, or None when it is not safe.

    Only a leading market code, case, separators and trailing picture-quality
    words are treated as presentation. '+', digits and every other word stay,
    so ITV +1, ITV 1 and ITV 2 remain different channels.
    """
    text = unicodedata.normalize("NFKC", str(channel_name or "")).casefold()
    match = _REUSE_MARKET_RE.match(text)
    if not match:
        return None
    market, name = match.group(1).upper(), match.group(2)
    name = re.sub(r"[_|]+", " ", name)
    name = re.sub(r"\+", " + ", name)
    name = re.sub(r"[()\[\].,:;'\"!?*#~-]+", " ", name)
    tokens = name.split()
    while tokens and tokens[-1] in _REUSE_QUALITY_TOKENS:
        tokens.pop()
    if not tokens or not any(c.isalpha() for c in "".join(tokens)):
        return None
    core = " ".join(tokens)
    if len(core.replace(" ", "")) < 3:
        return None
    return market, core


def apply_same_name_guide_reuse(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *, now_epoch: int,
) -> tuple[list[MappingRow], dict[str, int]]:
    """Give machine-chosen placeholder rows the real schedule of a same-named channel.

    A row qualifies only when all of these hold:
      * it is an enabled AUTO_DUMMY placeholder (never a reviewer's choice),
        linear or unknown role, not an event slot, group header, runtime
        fallback or quarantined row;
      * its (market, name) key matches enabled real EPGShare mappings that
        all agree on exactly one schedule; a code that means different
        countries on different servers ("SW") only matches within its server;
      * that schedule passes the same current-and-upcoming programme gate used
        for reviewed connections.
    The private Sheet mapping is not changed; this is a build-time projection.
    """
    def reuse_key(row: MappingRow) -> tuple[str, ...] | None:
        key = same_name_reuse_key(row.channel_name)
        if key is not None and provider_list_profile.ambiguous_code(key[0]):
            return row.server_id, *key  # one server's "SW" is Sweden, another's Switzerland
        return key

    donors: dict[tuple[str, ...], set[tuple[str, str, str]]] = {}
    for row in rows:
        if (not row.runtime_eligible or row.uses_local_synthetic
                or row.source_key != "epgshare01"
                or row.action.upper() not in _REUSE_DONOR_ACTIONS
                or row.metadata.channel_role not in _REUSE_ROLES
                or row.reason in RESERVED_EFFECTIVE_QUARANTINE_REASONS):
            continue
        key = reuse_key(row)
        if key is not None:
            donors.setdefault(key, set()).add((row.epg_feed, row.epg_id, row.runtime_epg_id))
    unique = {key: next(iter(values)) for key, values in donors.items() if len(values) == 1}
    stats = {"consideredRows": 0, "connectedRows": 0, "ambiguousRows": 0,
             "noCurrentScheduleRows": 0}
    candidates: list[tuple[int, tuple[str, str, str]]] = []
    for index, row in enumerate(rows):
        if not _placeholder_guide_recipient(row):
            continue
        key = reuse_key(row)
        if key is None or key not in donors:
            continue
        stats["consideredRows"] += 1
        if key not in unique:
            stats["ambiguousRows"] += 1
            continue
        if not _withheld_guides(row).isdisjoint(unique[key]):
            continue
        candidates.append((index, unique[key]))
    usable = usable_epgshare_schedule_ids(
        connection, {runtime or epg_id for _, (_, epg_id, runtime) in candidates},
        now_epoch=now_epoch,
    )
    output = list(rows)
    for index, (feed, epg_id, runtime) in candidates:
        if (runtime or epg_id) not in usable:
            stats["noCurrentScheduleRows"] += 1
            continue
        row = output[index]
        output[index] = replace(
            row, action="AUTO_EPGSHARE", requested_source="epgshare01",
            effective_source="epgshare01", epg_feed=feed, epg_id=epg_id,
            runtime_epg_id=runtime, runtime_synthetic_reason="",
            metadata_evidence={**row.metadata_evidence, "guideReuse": {
                "method": "same-market-same-name-unique-real-mapping",
                "programmeGate": "CURRENT_OR_UPCOMING_WITHIN_6H",
                "minimumInformativeIntervals": 2, "minimumDistinctTitles": 2,
                "minimumFutureCoverageHours": 6,
            }},
        )
        stats["connectedRows"] += 1
    return output, stats


def _withheld_guides(row: MappingRow) -> set[str]:
    """Another channel's listings that an earlier step took from the row. Its name would lead back to them."""
    return {guide for what, guide in row.metadata_evidence.get("guideWithheld", {}).items() if what != "method"}


def _placeholder_guide_recipient(row: MappingRow, *, live_event_category: bool = True) -> bool:
    """A machine-chosen linear placeholder that a real schedule may replace."""
    return not (
        not row.enabled or row.action.upper() != "AUTO_DUMMY"
        or row.requested_source != "dummy" or row.runtime_synthetic_reason
        or row.reason in RESERVED_EFFECTIVE_QUARANTINE_REASONS
        or row.metadata.channel_role not in _REUSE_ROLES
        or _synthetic_event_like(row, live_event_category=live_event_category)
        or provider_presentation.decorated_heading_label(row.channel_name)
    )


def apply_market_name_guide_connections(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *, now_epoch: int,
) -> tuple[list[MappingRow], dict[str, int]]:
    """Give placeholder rows the EPGShare schedule with their market and name.

    ``FRA | France 4 HD`` connects to ``France.4.fr`` only when the market
    prefix maps to that ID's country feed and the whole channel name matches
    (quality words and bracketed notes aside). The schedule must pass the
    same current-and-upcoming programme gate as every other connection, and
    the selection spool must already hold it. The private Sheet mapping is
    not changed; this is a build-time projection.
    """
    stats = {"consideredRows": 0, "connectedRows": 0, "noCurrentScheduleRows": 0}
    index = market_name_guide_connections.index_epgshare_ids(
        str(key) for (key,) in connection.execute(
            "SELECT channel_key FROM channels WHERE source_key='epgshare01'"
        )
    )
    candidates: list[tuple[int, tuple[str, ...]]] = []
    for position, row in enumerate(rows):
        if not _placeholder_guide_recipient(row):
            continue
        withheld = _withheld_guides(row)
        found = tuple(epg_id for epg_id in market_name_guide_connections.candidate_ids(row.channel_name, index)
                      if epg_id not in withheld)
        if not found:
            continue
        stats["consideredRows"] += 1
        candidates.append((position, found))
    usable = usable_epgshare_schedule_ids(
        connection, {epg_id for _, found in candidates for epg_id in found},
        now_epoch=now_epoch,
    )
    output = list(rows)
    for position, found in candidates:
        selected = next((epg_id for epg_id in found if epg_id in usable), None)
        if selected is None:
            stats["noCurrentScheduleRows"] += 1
            continue
        row = output[position]
        output[position] = replace(
            row, action="AUTO_EPGSHARE", requested_source="epgshare01",
            effective_source="epgshare01", epg_feed="ALL_SOURCES1", epg_id=selected,
            runtime_epg_id="", runtime_synthetic_reason="",
            metadata_evidence={**row.metadata_evidence, "guideConnection": {
                "method": "same-market-whole-name-epgshare-id",
                "programmeGate": "CURRENT_OR_UPCOMING_WITHIN_6H",
                "minimumInformativeIntervals": 2, "minimumDistinctTitles": 2,
                "minimumFutureCoverageHours": 6,
            }},
        )
        stats["connectedRows"] += 1
    return output, stats


def read_guide_catalog_ids(path: Path) -> tuple[str, ...]:
    """Every EPGShare ID in the official text catalog."""
    from epg_catalog_stream import CatalogStreamError, parse_all_sources_text
    try:
        return tuple(entry.epg_id for entry in parse_all_sources_text(Path(path).read_bytes()).entries)
    except (OSError, CatalogStreamError) as exc:
        raise BuildError("--all-source-catalog-file could not be read.") from exc


def _channel_placeholder(row: MappingRow) -> bool:
    """A machine placeholder whose own name shows a channel, whatever was guessed.

    "NFL | New York Jets" or "Eleven Sports 1" was guessed to be an event. A
    guide with that whole name shows it is a channel, also in a category such as
    "CANADA (LIVE EVENT ONLY)", which holds ordinary channels too. Rows whose
    own name or pay-per-view category is an event slot still stay out.
    """
    return _placeholder_guide_recipient(replace(
        row, epg_id="Synthetic.Channel.local",
        metadata=replace(row.metadata, channel_role="linear", genre="unknown"),
    ), live_event_category=False)


def _guide_country_correctable(row: MappingRow) -> bool:
    """A machine-chosen EPGShare guide, never a reviewer's or reviewed one."""
    return (
        row.runtime_eligible and row.action.upper() == "AUTO_EPGSHARE"
        and row.requested_source == "epgshare01" and row.source_key == "epgshare01"
        and row.reason not in RESERVED_EFFECTIVE_QUARANTINE_REASONS
        and "guideConnection" not in row.metadata_evidence
    )


def _first_readable(
    guides: Sequence[str], schedule: Callable[[str], Sequence[tuple[Any, ...]]],
) -> str | None:
    """The first guide. India's channels are listed twice; then the one with titles in Latin letters."""
    if not guides or provider_list_profile.guide_market(guides[0]) != "in" or (
            guide_lengthening.in_latin_letters(schedule(guides[0]))):
        return next(iter(guides), None)
    return next((
        epg_id for epg_id in guides[1:] if guide_lengthening.in_latin_letters(schedule(epg_id))
        and guide_lengthening.same_broadcast(schedule(epg_id), schedule(guides[0]))), guides[0])


def apply_learned_guide_connections(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    catalog_ids: Iterable[str], now_epoch: int,
    names: provider_list_profile.TodaysNames = provider_list_profile.NO_NAMES,
) -> tuple[list[MappingRow], dict[str, Any]]:
    """Use each provider list's own labels to find its channels' guides.

    The list's codes and categories are learned from the list itself (see
    provider_list_profile). A schedule must pass the same current-and-upcoming
    gate as every connection. Three kinds of row change:
      * a machine placeholder gets its own country's same-name schedule, or
        the one under the name the channel has today (``register_names``), or
        the one that every country of its area lists alike
        (``ListProfile.alike``): "LAT - FORO TV";
      * an automatic guide from another country ("TR: Disney Channel" on
        India's schedule) is replaced by its own country's same-name one, or
        the one under the channel's name of today, or by a placeholder, unless
        it is the same channel there (``ListProfile.foreign_guide``);
      * an automatic guide of a neighbour in the same country is replaced by
        the channel's own (``ListProfile.own_listing``), unless both show the
        same programmes, or by a placeholder where the name proves that it is
        another channel's: "Bangla Vision" is not Channel Vision.
    The private Sheet mapping is not changed; this is a build-time projection.
    """
    stats: dict[str, Any] = {
        "consideredRows": 0, "connectedRows": 0, "correctedCountryRows": 0, "otherCountryPlaceholderRows": 0,
        "ownListingRows": 0, "otherChannelPlaceholderRows": 0, "noCurrentScheduleRows": 0,
    }
    catalog_ids = tuple(catalog_ids)
    catalog = provider_list_profile.GuideCatalog.from_ids(catalog_ids)
    profiles = provider_list_profile.profiles_by_server(
        ((row.server_id, row.channel_name, row.category_name) for row in rows), catalog,
    )

    def look(row: MappingRow) -> tuple[str, provider_list_profile.OwnListing, tuple[tuple[str, ...], ...]] | None:
        profile = profiles[row.server_id]
        kind, stays, siblings, listed = "connectedRows", True, (), ()
        if _guide_country_correctable(row):
            machine_choice = row.channel_name, row.category_name, row.schedule_channel_key
            kind, (found, stays) = "correctedCountryRows", profile.foreign_guide(*machine_choice)
            if not found and stays:
                kind, (found, stays, siblings) = "ownListingRows", profile.own_listing(*machine_choice)
            elif not found:  # "AU - SKY NEWS" on Britain's guide is News24 in Australia's.
                found = profile.renamed(profile.read(row.channel_name, row.category_name), names)
        else:
            reading = profile.read(row.channel_name, row.category_name)
            if row.metadata.channel_role == "virtual" and "24x7" not in reading.words:
                return None  # a looped "24/7: Friends", unlike the channel "NDTV 24x7"
            found = tuple(dict.fromkeys((*profile.candidates(reading), *profile.renamed(reading, names))))
            listed = () if found else profile.alike(reading, names)
            if not (found or listed) or not _channel_placeholder(row):
                return None
        if found or not stays or siblings or listed:
            return kind, provider_list_profile.OwnListing(found, stays, siblings), listed
        return None

    candidates: list[tuple[int, str, provider_list_profile.OwnListing]] = []
    in_every_country: dict[int, tuple[tuple[str, ...], ...]] = {}
    for position, seen in enumerate(for_each(look, rows)):
        if seen:
            stats["consideredRows"] += 1
            candidates.append((position, *seen[:2]))
            if seen[2]:
                in_every_country[position] = seen[2]
    usable = usable_epgshare_schedule_ids(
        connection, {epg_id for *_, found in candidates for epg_id in (*found.better, *found.siblings)}.union(
            *(ids for listed in in_every_country.values() for ids in listed)),
        now_epoch=now_epoch,
    )

    spelled_otherwise = provider_list_profile.behind_empty_ones({
        position: ((profile := profiles[rows[position].server_id]),
                   profile.read(rows[position].channel_name, rows[position].category_name), found.better)
        for position, kind, found in candidates
        if kind == "connectedRows" and found.better and usable.isdisjoint(found.better)}, catalog_ids, names)
    usable |= usable_epgshare_schedule_ids(
        connection, {epg_id for epg_ids in spelled_otherwise.values() for epg_id in epg_ids}, now_epoch=now_epoch)

    @lru_cache(maxsize=None)
    def schedule(channel: str) -> tuple[tuple[int, int, str], ...]:
        return tuple(connection.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes "
            "WHERE source_key='epgshare01' AND channel_key=? AND stop_epoch > ?", (channel, now_epoch)))

    output = list(rows)
    for position, kind, (found, stays, siblings) in candidates:
        found = (*found, *spelled_otherwise.get(position, ()))
        selected = _first_readable([epg_id for epg_id in found if epg_id in usable], schedule) or _shown_in_every_country(
            [[epg_id for epg_id in ids if epg_id in usable] for ids in in_every_country.get(position, ())], usable, schedule)
        if kind == "ownListingRows" and selected:
            present = output[position].schedule_channel_key
            if _first_readable((present, selected), schedule) == present and guide_lengthening.same_broadcast(
                    schedule(present), schedule(selected)):
                continue  # Nick is one channel in every language
        row = output[position]
        if selected is None and (listed := [epg_id for epg_id in siblings if epg_id in usable]):
            # Zee News has other programmes in every language, Discovery Kids the same. Two
            # news channels can start at the same minutes by chance, so most must agree.
            present = schedule(row.schedule_channel_key)
            stays = 2 * sum(guide_lengthening.same_broadcast(present, schedule(epg_id)) for epg_id in listed) > len(listed)
        if selected is None and stays:
            stats["noCurrentScheduleRows"] += bool(found)
            continue
        if selected is None:  # "AL: Cartoon Network" on America's, "Bangla Vision" on Channel Vision's
            prefix, evidence, counted = {
                "ownListingRows": ("otherchannel", "otherChannelGuide", "otherChannelPlaceholderRows"),
            }.get(kind, ("othercountry", "otherCountryGuide", "otherCountryPlaceholderRows"))
            output[position] = replace(
                row, action="AUTO_DUMMY", requested_source="dummy", effective_source="dummy",
                epg_feed="DUMMY_CHANNELS", epg_id=f"provider.{prefix}.{row.synthetic_identity}.local",
                runtime_epg_id="", runtime_synthetic_reason="",
                metadata_evidence={**row.metadata_evidence, "guideWithheld": {
                    "method": provider_list_profile.METHOD, evidence: row.schedule_channel_key,
                }},
            )
            stats[counted] += 1
            continue
        output[position] = replace(
            row, action="AUTO_EPGSHARE", requested_source="epgshare01",
            effective_source="epgshare01", epg_feed="ALL_SOURCES1", epg_id=selected,
            runtime_epg_id="", runtime_synthetic_reason="",
            metadata_evidence={**row.metadata_evidence, "guideConnection": {
                "method": provider_list_profile.METHOD,
                "programmeGate": "CURRENT_OR_UPCOMING_WITHIN_6H",
                "minimumInformativeIntervals": 2, "minimumDistinctTitles": 2,
                "minimumFutureCoverageHours": 6,
                **({"correctedCountryRows": {"replacedOtherCountryGuide": row.schedule_channel_key},
                    "ownListingRows": {"replacedNeighbourGuide": row.schedule_channel_key}}.get(kind, {})),
            }},
        )
        stats[kind] += 1
    return output, stats


def _shown_in_every_country(
    listed: Iterable[Sequence[str]], usable: Collection[str], schedule: Callable[[str], Sequence[Sequence[Any]]],
) -> str | None:
    """Of a name's listings in several countries the first ``usable`` one that each country has: then it is one channel.

    One country's alone proves nothing. Only the English-speaking islands of the Caribbean get the same channels, so
    there it is enough that none of them lists something else.
    """
    countries = [ids for ids in listed if ids]
    islands = provider_list_profile.ISLANDS.issuperset(
        provider_list_profile.guide_market(second_guide_source.source_id(epg_id)) for ids in countries for epg_id in ids)

    def same(own: str, other: str) -> bool:
        shown, there = schedule(own), schedule(other)
        return guide_lengthening.same_broadcast(shown, there) or guide_lengthening.repeats(shown, there) or (
            islands and guide_lengthening.compare(shown, there).same_clock)

    if len(countries) < 2 and not islands:
        return None
    first_source_first = sorted((epg_id for ids in countries for epg_id in ids if epg_id in usable), key=second_guide_source.is_listing)
    return next((own for own in first_source_first if all(
        own in ids or any(same(own, other) for other in ids) for ids in countries)), None)


def with_country_of_its_list(row: MappingRow, reader: channel_countries.CountryReader) -> ChannelMetadata:
    """The row's metadata with the country its list means (see channel_countries).

    Until here a code was read by a fixed table, so "IS - " was Iceland in the
    folder ISRAEL. Reviewers' choices stay.
    """
    metadata = row.metadata
    if (metadata.locked or metadata.status == "approved" or metadata.source == "manual"
            or metadata.channel_role in {"event", "ppv", "virtual"}):
        return metadata
    countries = list(reader.country(row.channel_name, row.category_name, metadata.countries))
    if countries == metadata.countries:
        return metadata
    if countries:
        region = COUNTRY_REGIONS.get(countries[0], metadata.region)
    else:
        region = infer_region_country(f"{row.category_name}\n{row.channel_name}", "")[0]
    return replace(metadata, countries=countries, region=region)


def apply_channel_groups(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    catalog_ids: Iterable[str], now_epoch: int,
) -> tuple[list[MappingRow], dict[str, Any]]:
    """Mark the streams that are the same channel and give each its name for the
    viewer (see channel_groups and channel_names).

    Only app metadata changes. Every stream keeps its own row, ID, guide and
    provider name, so the XMLTV output is the same with or without this step.
    """
    catalog_ids = tuple(catalog_ids)
    catalog = provider_list_profile.GuideCatalog.from_ids(catalog_ids)
    published = [row for row in rows if row.runtime_eligible]
    profiles = provider_list_profile.profiles_by_server(
        ((row.server_id, row.channel_name, row.category_name) for row in published), catalog,
    )
    real = {row.schedule_channel_key for row in published if row.source_key == "epgshare01"}
    usable = usable_epgshare_schedule_ids(connection, real, now_epoch=now_epoch)
    by_server: dict[str, list[channel_groups.SourceRow]] = defaultdict(list)
    for row in published:
        proven = not row.uses_local_synthetic and (
            row.effective_source == "panel" or row.schedule_channel_key in usable)
        role = row.metadata.channel_role
        if role in {"radio", "ppv"} and not row.metadata.locked:
            # Discovery stored a guess: an older rule read "|AM| CANADA" as AM
            # radio, and the pay-per-view placeholder guide made a channel such
            # as "TR: beIN Sports 1" pay-per-view. The row's own words decide.
            role = infer_role("\n".join((row.category_name, row.channel_name, row.canonical_name)))
        by_server[row.server_id].append(channel_groups.SourceRow(
            stream_id=row.stream_id, name=row.channel_name, category=row.category_name,
            role=role, adult=row.metadata.content_rating == "adult",
            real_guide=row.schedule_channel_key if proven else "",
            slot=row.metadata.channel_role == "ppv" and not proven,
        ))
    groups = dict(zip(by_server, side_by_side(
        lambda server_id: channel_groups.group_channels(by_server[server_id], profiles[server_id]), list(by_server),
        worth_it=len(published) >= MANY_CHANNELS)))
    names = channel_names.names_by_server(by_server, profiles, groups, catalog_ids)
    lands = {
        server_id: channel_countries.CountryReader(((row.name, row.category) for row in found), profiles[server_id])
        for server_id, found in by_server.items()
    }
    corrected: Counter[str] = Counter()
    output = []
    for row in rows:
        if row.runtime_eligible:
            name = names[row.server_id][row.stream_id]
            group = groups[row.server_id].get(row.stream_id)
            metadata = with_country_of_its_list(row, lands[row.server_id])
            corrected[row.server_id] += metadata is not row.metadata
            row = replace(row, display_name=name, metadata=metadata,
                          channel_group=group.payload() | {"name": name} if group else row.channel_group)
        output.append(row)
    return output, {
        "policyVersion": channel_groups.POLICY_VERSION,
        "namePolicyVersion": channel_names.POLICY_VERSION,
        "servers": {
            server_id: {
                "streams": len(by_server[server_id]), "groupedStreams": len(found),
                "groups": len({item.group_id for item in found.values()}),
                "cleanedNames": sum(names[server_id][row.stream_id] != row.name for row in by_server[server_id]),
                "correctedCountries": corrected[server_id],
            } for server_id, found in sorted(groups.items())
        },
    }


def withhold_foreign_provider_guides(
    rows: Sequence[MappingRow], *, catalog_ids: Iterable[str],
) -> tuple[list[MappingRow], dict[str, dict[str, int]]]:
    """Take the provider's own guide off a channel when it is another channel's.

    See ``provider_guide_owner`` for the proof it needs. The channel keeps a
    placeholder until ``apply_guide_repairs`` finds its own guide. Reviewers'
    choices stay, and the private Sheet mapping is not changed; this is a
    build-time projection.
    """
    catalog_ids = frozenset(catalog_ids)
    listed: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for row in rows:
        listed[row.server_id].add((row.channel_name, row.category_name))
    provided = {
        (row.server_id, row.stream_id): row for row in rows
        if row.runtime_eligible and row.action.upper() == "KEEP_PANEL" and row.effective_source == "panel"
        and not row.runtime_synthetic_reason and row.reason not in RESERVED_EFFECTIVE_QUARANTINE_REASONS
    }
    servers = {server_id for server_id, _ in provided}
    foreign = provider_guide_owner.foreign_guides(
        (provider_guide_owner.ProviderGuideRow(key, row.channel_name, row.category_name, row.epg_id)
         for key, row in provided.items()),
        listed,
        provider_list_profile.profiles_by_server(
            ((server_id, name, category) for server_id in servers for name, category in sorted(listed[server_id])),
            provider_list_profile.GuideCatalog.from_ids(catalog_ids)),
        catalog_ids,
    )
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for (server_id, _), proof in foreign.items():
        counts[server_id][proof] += 1
    return [
        replace(row, runtime_synthetic_reason=FOREIGN_GUIDE_RUNTIME_REASON)
        if (row.server_id, row.stream_id) in foreign else row for row in rows
    ], {server_id: dict(sorted(found.items())) for server_id, found in sorted(counts.items())}


def upcoming_programme_counts(
    connection: sqlite3.Connection, source_key: str, *, now_epoch: int,
) -> dict[str, int]:
    """How many different programmes each guide still has to show: 0, 1 or 2 for more."""
    from epg_catalog_stream import informative_programme_title
    shown: dict[str, set[str]] = defaultdict(set)
    for channel, title, subtitle in connection.execute(
        "SELECT DISTINCT channel_key, title, subtitle FROM programmes WHERE source_key=? AND stop_epoch>?",
        (source_key, now_epoch),
    ):
        if len(shown[channel]) < 2 and informative_programme_title(title):
            shown[channel].add(_programme_shown(title, subtitle))
    return {channel: len(found) for channel, found in shown.items()}


def film_schedule_ids(
    connection: sqlite3.Connection, wanted: Iterable[str], *, now_epoch: int,
) -> set[str]:
    """The EPGShare guides that show films: most programmes last 75 minutes or more."""
    result = set()
    for channel in sorted(set(wanted)):
        lengths = sorted(stop - start for start, stop in connection.execute(
            "SELECT DISTINCT start_epoch, stop_epoch FROM programmes WHERE source_key='epgshare01' "
            "AND channel_key=? AND stop_epoch>? AND start_epoch<?",
            (channel, now_epoch, now_epoch + 72 * 3600),
        ))
        if lengths and lengths[len(lengths) // 2] >= 75 * 60:
            result.add(channel)
    return result


def _on_listing(row: MappingRow, epg_id: str, epg_feed: str, method: str, **evidence: str) -> MappingRow:
    """The row with an EPGShare listing instead of what it has."""
    return replace(
        row, action="AUTO_EPGSHARE", requested_source="epgshare01", effective_source="epgshare01",
        epg_feed=epg_feed, epg_id=epg_id, runtime_epg_id="", runtime_synthetic_reason="",
        metadata_evidence={**row.metadata_evidence, "guideConnection": {
            "method": method,
            "programmeGate": "CURRENT_OR_UPCOMING_WITHIN_6H",
            **evidence,
            **({} if row.uses_local_synthetic else {"replacedGuide": row.schedule_key}),
        }},
    )


def _replaceable_guide(row: MappingRow) -> bool:
    """A real guide that a machine chose, also when it could not be loaded."""
    return (
        row.runtime_eligible and row.action.upper() in {"KEEP_PANEL", "AUTO_EPGSHARE"}
        and row.runtime_synthetic_reason in {
            "", "nativePanelUnavailable", SOURCE_CLOCK_RUNTIME_REASON, FOREIGN_GUIDE_RUNTIME_REASON,
            BORROWED_LISTING_RUNTIME_REASON}
        and row.reason not in RESERVED_EFFECTIVE_QUARANTINE_REASONS
        and not provider_presentation.decorated_heading_label(row.channel_name)
    )


def guide_finders(
    rows: Sequence[MappingRow], catalog_ids: Iterable[str],
    names: provider_list_profile.TodaysNames = provider_list_profile.NO_NAMES,
) -> dict[str, guide_repair.GuideFinder]:
    """For each server, what finds other guides for its channels."""
    return guide_repair.finders_by_server(
        ((row.server_id, row.channel_name, row.category_name) for row in rows), catalog_ids, names=names,
        own_ids=((row.server_id, row.channel_name, row.category_name, row.epg_id)
                 for row in rows if row.effective_source == "panel"))


def learn_station_networks(
    rows: Sequence[MappingRow], connection: sqlite3.Connection,
    finders: Mapping[str, guide_repair.GuideFinder],
) -> dict[tuple[str, str], str]:
    """Tell the finders which network every American station's guide shows.

    Returns the same for the guides the rows have now, the providers' included.
    """
    claims: list[tuple[tuple[str, str], str]] = []
    guides: set[tuple[str, str]] = set()
    main_channels: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for row in rows:
        finder = finders[row.server_id]
        found = finder.station(row.channel_name, row.category_name) if row.runtime_eligible else None
        if found is None or not found.network:
            continue
        stations = finder.stations
        guides.update(("epgshare01", epg_id) for epg_id in stations.by_sign[found.sign])
        if not row.uses_local_synthetic:
            guides.add((row.source_key, row.schedule_channel_key))
        if not found.channel:
            main_channels[row.server_id].add((found.sign, found.network))
            if finder.named_by_lists(row.channel_name):
                claims.extend((("epgshare01", epg_id), found.network)
                              for epg_id in stations.ids.get((found.sign, ""), ())[:1])
    # A short list names too few stations to learn from, so the stations that are written down teach as well.
    stations = next((finder.stations for finder in finders.values()), guide_repair.Stations({}))
    written_down = []
    for sign, network in guide_repair.claims_written_down().items():
        guides.update(("epgshare01", epg_id) for epg_id in stations.by_sign.get(sign, ()))
        written_down.extend((("epgshare01", epg_id), network) for epg_id in stations.ids.get((sign, ""), ())[:1])
    titles = {
        guide: {title for (title,) in connection.execute(
            "SELECT DISTINCT title FROM programmes WHERE source_key=? AND channel_key=?", guide)}
        for guide in sorted(guides)
    }
    learned, recognised = guide_repair.learn_networks(claims, titles)
    shown, sure = guide_repair.learn_networks(written_down, titles)
    # The CW and MyNetworkTV stay out of it: their stations mostly show programmes that others show as well.
    learned |= {guide: network for guide, network in shown.items() if network in sure}
    recognised |= sure
    for server_id, finder in finders.items():
        finder.networks = {channel: network for (source, channel), network in learned.items()
                           if source == "epgshare01"}
        finder.recognised = recognised
        finder.main_channels = frozenset(main_channels[server_id])
    return learned


def apply_guide_repairs(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    finders: Mapping[str, guide_repair.GuideFinder], now_epoch: int,
) -> tuple[list[MappingRow], dict[str, Any]]:
    """Give a channel its own guide where the present one is empty or another's.

    Runs after the providers' own guides are loaded, because only then it shows
    which of their IDs carry programmes. A guide with one single programme counts
    as empty when a better one exists. Candidates come from ``guide_repair`` and
    must pass the same current-and-upcoming gate as every connection. A channel
    without one takes the guide of the same channel elsewhere in the list, see
    ``channel_groups``. An American station's second channel that shows the
    first one's programmes gets a placeholder when no guide of its own exists.
    Reviewers' choices stay, and the private Sheet mapping is not changed; this
    is a build-time projection.
    """
    networks = learn_station_networks(rows, connection, finders)
    upcoming = {
        source_key: upcoming_programme_counts(connection, source_key, now_epoch=now_epoch)
        for source_key in {row.source_key for row in rows if not row.uses_local_synthetic}
    }
    feeds = {row.epg_id: row.epg_feed for row in rows if row.source_key == "epgshare01" and row.epg_feed}

    def programmes(row: MappingRow) -> int:
        return 0 if row.uses_local_synthetic else upcoming[row.source_key].get(row.schedule_channel_key, 0)

    @lru_cache(maxsize=None)
    def titles(source_key: str, channel: str) -> frozenset[str]:
        return frozenset(title.casefold() for (title,) in connection.execute(
            "SELECT DISTINCT title FROM programmes WHERE source_key=? AND channel_key=? AND stop_epoch>?",
            (source_key, channel, now_epoch)))

    def shows_network(row: MappingRow, epg_ids: Iterable[str]) -> bool:
        """Whether the station's guide has the network's programmes, be it at other hours."""
        shown = titles(row.source_key, row.schedule_channel_key)
        return any(listed and 2 * len(shown & listed) >= len(listed)
                   for listed in (titles("epgshare01", epg_id) for epg_id in epg_ids))

    wanting: dict[int, tuple[dict[str, str], tuple[str, ...]]] = {}
    sisters: set[int] = set()
    for position, row in enumerate(rows):
        finder = finders[row.server_id]
        name, category = row.channel_name, row.category_name
        if _replaceable_guide(row):
            if programmes(row) >= 2:
                shown = networks.get((row.source_key, row.schedule_channel_key), "")
                found = dict.fromkeys(
                    finder.other_station(name, category, row.schedule_channel_key, shown), "other-station")
                if finder.sister_guide(name, shown):
                    sisters.add(position)
                elif not found:
                    network = finder.network_on_a_station(name, category)
                    if not network or shows_network(row, network):
                        continue
                    found = dict.fromkeys(network, "network-on-a-station")
                wanting[position] = found, ()
                continue
            found = finder.candidates(
                name, category, row.schedule_channel_key, native=row.effective_source == "panel")
        elif _channel_placeholder(row):
            found = {**dict.fromkeys(finder.by_call_sign(name, category), "own-call-sign"),
                     **dict.fromkeys(finder.network_on_a_station(name, category), "network-on-a-station")}
        else:
            continue
        wanting[position] = found, finder.film_channels(name, category)
    film_ids = {epg_id for _, films in wanting.values() for epg_id in films}
    usable = usable_epgshare_schedule_ids(
        connection, film_ids.union(*(found for found, _ in wanting.values())), now_epoch=now_epoch,
    )
    showing_films = film_schedule_ids(connection, film_ids & usable, now_epoch=now_epoch)
    output = list(rows)
    counts: Counter[tuple[str, str]] = Counter()

    def change(position: int, method: str, **guide: str) -> None:
        row = output[position]
        output[position] = replace(
            row, **{"runtime_synthetic_reason": "", **guide},
            metadata_evidence={**row.metadata_evidence, "guideConnection": {
                "method": method,
                "programmeGate": "CURRENT_OR_UPCOMING_WITHIN_6H",
                **({} if row.uses_local_synthetic else {"replacedGuide": row.schedule_key}),
            }},
        )
        counts[row.server_id, method] += 1

    for position, (found, films) in wanting.items():
        choices = {
            **{epg_id: method for epg_id, method in found.items() if epg_id in usable},
            **{epg_id: "film-channel-name" for epg_id in films if epg_id in showing_films},
        }
        if choices:
            epg_id = _first_readable(tuple(choices), lambda channel: _schedule(connection, "epgshare01", channel))
            change(position, choices[epg_id], action="AUTO_EPGSHARE", requested_source="epgshare01",
                   effective_source="epgshare01", epg_feed=feeds.get(epg_id, "ALL_SOURCES1"),
                   epg_id=epg_id, runtime_epg_id="")
        elif position in sisters:
            change(position, "none-for-this-network",
                   runtime_synthetic_reason=SISTER_GUIDE_RUNTIME_REASON)
    guide_fields = ("action", "requested_source", "effective_source", "epg_feed", "epg_id", "runtime_epg_id")
    in_group: dict[tuple[str, str], Counter[tuple[str, ...]]] = defaultdict(Counter)
    for row in output:
        if row.channel_group and row.runtime_eligible and programmes(row) >= 2:
            in_group[row.server_id, row.channel_group["id"]][
                tuple(getattr(row, field) for field in guide_fields)] += 1
    for position in wanting:
        row = output[position]
        shared = in_group.get((row.server_id, (row.channel_group or {}).get("id", "")))
        if shared and programmes(row) < 2:
            guide = min(shared, key=lambda item: (-shared[item], item))
            change(position, "same-channel-in-list", **dict(zip(guide_fields, guide)))
    result: dict[str, Any] = defaultdict(dict)
    for (server_id, method), count in sorted(counts.items()):
        result[server_id][method] = count
    return output, dict(result)


def _schedule(connection: sqlite3.Connection, source_key: str, channel: str) -> tuple[tuple[Any, ...], ...]:
    """A stored guide, without its two keys."""
    return tuple(connection.execute(
        "SELECT start_epoch, stop_epoch, title, subtitle, description, categories_json, "
        "quality, details_json FROM programmes WHERE source_key=? AND channel_key=? "
        "ORDER BY start_epoch, stop_epoch, title", (source_key, channel),
    ))


def _add_programmes(
    connection: sqlite3.Connection, source_key: str, channel: str, programmes: Iterable[Sequence[Any]],
) -> None:
    connection.executemany(
        "INSERT OR IGNORE INTO programmes VALUES (?,?,?,?,?,?,?,?,?,?)",
        ((source_key, channel, *programme) for programme in programmes),
    )


def _named_listings(
    channels: Iterable[tuple[str, str, str]], guide: tuple[str, str], finders: Mapping[str, guide_repair.GuideFinder],
) -> tuple[str, ...]:
    """The EPGShare listings that the (server, name, category) of a guide's channels point at."""
    source_key, channel = guide
    return tuple(dict.fromkeys(
        epg_id for server_id, name, category in channels
        for epg_id in finders[server_id].candidates(name, category, channel, native=source_key != "epgshare01")))


def lengthen_short_guides(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    finders: Mapping[str, guide_repair.GuideFinder], now_epoch: int,
) -> dict[str, Any]:
    """Add what another EPGShare listing has later to guides that end soon.

    Some providers send only the next 12 to 18 hours, so their channels were
    empty in the evening until the next build. EPGShare's own Indian listings
    stop every night too, while the same channel's other listing goes on
    ("STAR.PLUS.in", "Star.Plus.HD.in"). ``guide_lengthening`` tells whether
    both guides are the same channel by the same clock; it also finds a
    provider's guide that stands a fixed time too late or too early, which is
    moved first.
    """
    filled = now_epoch + FILLED_GUIDE_SECONDS
    ends = dict(connection.execute(
        "SELECT channel_key, MAX(stop_epoch) FROM programmes WHERE source_key='epgshare01' GROUP BY channel_key"))
    guides: dict[tuple[str, str], dict[tuple[str, str, str], None]] = defaultdict(dict)
    for row in rows:
        if row.runtime_eligible and not row.uses_local_synthetic and (
                row.effective_source == "panel" or ends.get(row.schedule_channel_key, filled) < filled):
            guides[row.source_key, row.schedule_channel_key][
                row.server_id, row.channel_name, row.category_name] = None

    schedule = lru_cache(maxsize=None)(partial(_schedule, connection))
    result: dict[str, Counter[str]] = defaultdict(Counter)
    for (source_key, channel), found in guides.items():
        own = schedule(source_key, channel)
        if not own:
            continue
        native = source_key != "epgshare01"
        others = [other for epg_id in _named_listings(found, (source_key, channel), finders)
                  if (other := schedule("epgshare01", epg_id))]
        if not others:
            continue
        counts = result[next(iter(found))[0]]
        counts["comparedGuides"] += 1
        agreement, other = max(
            ((guide_lengthening.compare(own, other), other) for other in others),
            key=lambda item: (item[0].same_clock, bool(item[0].clock_error), item[0].agreeing, item[1][-1][1]),
        )
        if agreement.clock_error and native:
            source_clock.move_programmes(
                connection, (channel,), agreement.clock_error, source_key=source_key)
            own = tuple((start + agreement.clock_error, stop + agreement.clock_error, *rest)
                        for start, stop, *rest in own)
            counts["correctedClocks"] += 1
        elif not agreement.same_clock:  # or only written in another script, as India's second listings are
            other = max((other for other in others if guide_lengthening.same_broadcast(own, other)),
                        key=lambda other: other[-1][1], default=())
            if not other:
                counts["differentProgrammes"] += 1
                continue
            counts["otherScripts"] += 1
        if max(stop for _, stop, *_ in own) >= filled:
            continue
        later = [programme for programme in guide_lengthening.later_programmes(own, other)
                 if programme[0] < filled]
        if later:
            _add_programmes(connection, source_key, channel, later)
            counts["lengthenedGuides"] += 1
            counts["addedProgrammes"] += len(later)
    connection.commit()
    return {server_id: dict(counts) for server_id, counts in result.items()}


def channels_with_another_guide(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    finders: Mapping[str, guide_repair.GuideFinder], now_epoch: int,
) -> dict[int, str]:
    """{row: the listing with its own name}, where the provider's guide shows something else.

    That alone proves nothing: the listing may belong to a namesake. Which
    channel the guide really is, ``connect_by_programmes`` finds out. American
    stations are left to ``guide_repair``, which knows their networks.
    """
    named: dict[int, list[str]] = {}
    for position, row in enumerate(rows):
        if not _replaceable_guide(row) or row.source_key != f"panel:{row.server_id}":
            continue
        finder, channel = finders[row.server_id], (row.channel_name, row.category_name)
        if finder.station(*channel) is None and not finder.is_named(*channel, row.schedule_channel_key):
            named[position] = list(finder.candidates(*channel, row.schedule_channel_key, native=True))
    usable = usable_epgshare_schedule_ids(
        connection, {epg_id for epg_ids in named.values() for epg_id in epg_ids}, now_epoch=now_epoch)
    schedule = lru_cache(maxsize=None)(partial(_schedule, connection))
    return {
        position: own[0] for position, epg_ids in named.items()
        if (own := [epg_id for epg_id in epg_ids if epg_id in usable]) and guide_lengthening.another_channel(
            schedule(rows[position].source_key, rows[position].schedule_channel_key),
            [schedule("epgshare01", epg_id) for epg_id in epg_ids])
    }


def connect_by_programmes(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    finders: Mapping[str, guide_repair.GuideFinder], source_path: Path | None, listings_path: Path,
    catalog_ids: Iterable[str], window_start: int, now_epoch: int,
    maximum_expanded_bytes: int = MAX_SOURCE_EXPANDED_BYTES, repeated_ids: Collection[str] = (),
) -> tuple[list[MappingRow], dict[str, Any]]:
    """Find out by the programmes whose guide it is.

    ``same_programmes`` reads the whole source once more and finds the listings
    that show the same programmes, whatever they are called; the ones this build
    didn't have yet are written to ``listings_path`` and loaded like the source
    itself. Without ``source_path`` the database holds all of them already.
    ``guide_lengthening.twin`` decides. Two uses:

    * a guide that still ends soon goes on with that listing. ``lengthen_short_guides``
      looked only where the channel's name points;
    * a provider's guide that is another channel's by its programmes and its ID
      (Wild Earth has WGN's, Eurosport 2 has Eurosport 1's) makes way for the
      listing with the channel's own name. While it is not clear whose guide it
      is, it stays as it is, and as short as it is.
    """
    filled = now_epoch + FILLED_GUIDE_SECONDS
    channels: dict[tuple[str, str], list[int]] = defaultdict(list)
    for position, row in enumerate(rows):
        if row.runtime_eligible and not row.uses_local_synthetic:
            channels[row.source_key, row.schedule_channel_key].append(position)
    own_listings = channels_with_another_guide(rows, connection, finders=finders, now_epoch=now_epoch)
    doubted = {(rows[position].source_key, rows[position].schedule_channel_key) for position in own_listings}
    asked = {guide: programmes for guide in channels if (programmes := _schedule(connection, *guide))
             and (guide in doubted or max(stop for _, stop, *_ in programmes) < filled)}
    output = list(rows)
    if not asked:
        return output, {}
    xmltv = b""
    if source_path is None:
        found = same_programmes.find_stored(asked, connection.execute(
            "SELECT channel_key, start_epoch, title FROM programmes WHERE source_key='epgshare01' ORDER BY channel_key"),
            repeated_ids)
    else:
        with open_limited_xml(source_path, maximum_expanded_bytes) as stream:
            found, xmltv = same_programmes.find(asked, stream, parse_xmltv_time)
    wanted = {clean_identifier(epg_id) for epg_ids in found.values() for epg_id in epg_ids}
    known = {channel for (channel,) in connection.execute(
        "SELECT channel_key FROM channels WHERE source_key='epgshare01'")}
    if new := wanted - known:
        listings_path.parent.mkdir(parents=True, exist_ok=True)
        listings_path.write_bytes(xmltv)
        try:
            ingest_xmltv_source(
                connection=connection, path=listings_path, source_key="epgshare01", wanted_ids=new,
                window_start=window_start, maximum_expanded_bytes=maximum_expanded_bytes)
        except BuildError as exc:  # the guides simply stay as they are
            print(f"WARNING: The listings under another name could not be read: {exc}", flush=True)
            return output, {}
        finally:
            listings_path.unlink()
        close_repeated_days(connection, catalog_ids)
        correct_late_parts(connection)

    feeds = {row.epg_id: row.epg_feed for row in rows if row.source_key == "epgshare01" and row.epg_feed}
    result: dict[str, Counter[str]] = defaultdict(Counter)
    for guide, epg_ids in found.items():
        own, counts = _schedule(connection, *guide), result[rows[channels[guide][0]].server_id]
        listings = {epg_id: _schedule(connection, "epgshare01", epg_id)
                    for epg_id in map(clean_identifier, epg_ids) if guide != ("epgshare01", epg_id)}
        counts["comparedGuides"] += 1
        twin = guide_lengthening.twin(own, listings)
        if not twin:
            continue
        kept = []
        for position in channels[guide]:
            row, own_listing = rows[position], own_listings.get(position)
            if own_listing and not finders[row.server_id].is_named(row.channel_name, row.category_name, twin):
                output[position] = _on_listing(
                    row, own_listing, feeds.get(own_listing, "ALL_SOURCES1"), "provider-sends-another-channels",
                    guideOf=twin)
                counts["correctedChannels"] += 1
            else:
                kept.append((row.server_id, row.channel_name, row.category_name))
        if not kept or max(stop for _, stop, *_ in own) >= filled:
            continue
        named = [other for epg_id in _named_listings(kept, guide, finders)
                 if (other := _schedule(connection, "epgshare01", epg_id))]
        if guide_lengthening.another_channel(own, named):
            counts["otherProgrammesUnderOwnName"] += 1
            continue
        later = guide_lengthening.before_a_break(
            (programme for programme in guide_lengthening.later_programmes(own, listings[twin])
             if programme[0] < filled), listing_clocks.BREAK)
        if later:
            _add_programmes(connection, *guide, later)
            counts.update(lengthenedGuides=1, lengthenedChannels=len(kept), addedProgrammes=len(later))
    connection.commit()
    return output, {server_id: dict(counts) for server_id, counts in result.items()}


def take_second_source(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *, second: second_guide_source.Kept,
    catalog_ids: Iterable[str], window_start: int, now_epoch: int, maximum_expanded_bytes: int = MAX_SOURCE_EXPANDED_BYTES,
    names: provider_list_profile.TodaysNames = provider_list_profile.NO_NAMES,
) -> tuple[list[MappingRow], dict[str, dict[str, int]]]:
    """Use the second guide source where everything else left a channel without a guide.

    ``second_guide_source`` chooses a listing by each channel's name and category, or by another
    of its ``names``. Its daily job has proven the clock of all that can be chosen. Where several
    countries of a channel's area list the name, they must show the same (``_shown_in_every_country``),
    also in the hours before now. A channel that has a guide keeps it.
    When that ends soon, it goes on with the listing's later programmes, if both show the same
    ones before.
    """
    filled = now_epoch + FILLED_GUIDE_SECONDS
    upcoming = {source_key: upcoming_programme_counts(connection, source_key, now_epoch=now_epoch)
                for source_key in {row.source_key for row in rows if not row.uses_local_synthetic}}

    @lru_cache(maxsize=None)
    def ends_soon(*guide: str) -> bool:
        return connection.execute(
            "SELECT MAX(stop_epoch) FROM programmes WHERE source_key=? AND channel_key=?", guide).fetchone()[0] < filled

    def named(row: MappingRow) -> tuple[str, str, str]:
        return row.server_id, row.channel_name, row.category_name

    empty, short = {}, []
    for position, row in enumerate(rows):
        if row.metadata.channel_role not in {"linear", "timeshift"}:
            continue
        if not row.uses_local_synthetic and upcoming[row.source_key].get(row.schedule_channel_key, 0) >= 2:
            if ends_soon(row.source_key, row.schedule_channel_key):
                short.append(row)
        elif _channel_placeholder(row) or _replaceable_guide(row):
            empty[position] = row
    chosen, in_area = second_guide_source.choose(
        [named(row) for row in rows], [named(row) for row in (*empty.values(), *short)], second.listings, catalog_ids,
        names)
    without = {*map(named, empty.values())}
    in_area = {row: countries for row, countries in in_area.items() if row in without}
    guides: dict[tuple[str, str], tuple[str, str]] = {}
    for row in short:
        if epg_id := chosen.get(named(row)):
            guides.setdefault((row.source_key, row.schedule_channel_key), (row.server_id, epg_id))
    output = list(rows)
    if not (chosen or in_area):
        return output, {}
    listed = {*chosen.values(), *(epg_id for countries in in_area.values() for ids in countries for epg_id in ids)}
    try:
        _bring_second_listings(connection, second, listed, window_start, maximum_expanded_bytes)
    except (BuildError, OSError) as exc:  # the guides simply stay as they are
        print(f"WARNING: The second guide source could not be read: {exc}", flush=True)
        return output, {}
    result: dict[str, Counter[str]] = defaultdict(Counter)
    # The site has a new file once a day. Until then the last hours of the old one are better than nothing.
    usable = usable_epgshare_schedule_ids(connection, listed, now_epoch=now_epoch, lasting=3600)
    schedule = lru_cache(maxsize=None)(partial(_schedule, connection, "epgshare01"))

    def says_something(epg_id: str) -> bool:  # be it over by now
        return epg_id in usable or len(schedule(epg_id)) >= guide_lengthening.TWIN_PROGRAMMES

    for position, row in empty.items():
        epg_id, method = chosen.get(named(row)), "second-source"
        if epg_id is None and named(row) in in_area:
            epg_id, method = _shown_in_every_country(
                [list(filter(says_something, ids)) for ids in in_area[named(row)]], usable, schedule), "same-in-the-area"
        if epg_id in usable:
            output[position] = _on_listing(
                row, epg_id, second_guide_source.FEED if second_guide_source.is_listing(epg_id) else "ALL_SOURCES1", method)
            result[row.server_id]["connectedChannels"] += 1
    for guide, (server_id, epg_id) in guides.items():
        own, other = _schedule(connection, *guide), _schedule(connection, "epgshare01", epg_id)
        if not guide_lengthening.compare(own, other).same_clock and not guide_lengthening.same_broadcast(own, other):
            result[server_id]["differentProgrammes"] += 1
            continue
        if later := [programme for programme in guide_lengthening.later_programmes(own, other) if programme[0] < filled]:
            _add_programmes(connection, *guide, later)
            result[server_id].update(lengthenedGuides=1, addedProgrammes=len(later))
    connection.commit()
    return output, {server_id: dict(counts) for server_id, counts in sorted(result.items())}


def _bring_second_listings(
    connection: sqlite3.Connection, second: second_guide_source.Kept, wanted: Collection[str],
    window_start: int, maximum_expanded_bytes: int,
) -> None:
    """Put these listings of the second source next to EPGShare's."""
    if second.programmes is not None:
        ingest_xmltv_source(
            connection=connection, path=second.programmes, source_key="epgshare01", wanted_ids=set(wanted),
            window_start=window_start, maximum_expanded_bytes=maximum_expanded_bytes)
        return
    for table, columns in (("channels", "channel_key, source_channel_id, display_name, icon_url"), (
            "programmes", "channel_key, start_epoch, stop_epoch, title, subtitle, description, categories_json, quality, details_json")):
        connection.executemany(
            f"INSERT INTO {table} (source_key, {columns}) SELECT 'epgshare01', {columns} FROM {table} "
            f"WHERE source_key=? AND channel_key=?", ((second_guide_source.SOURCE, epg_id) for epg_id in wanted))


def correct_listing_clocks(
    connection: sqlite3.Connection, catalog_ids: Iterable[str],
    errors: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, dict[str, int]]:
    """Move the EPGShare listings that stand a fixed number of hours off.

    ``listing_clocks`` knows where to look and proves the error again in every
    build. Here are only the channels that our lists use, so ``errors`` has what
    the daily job of the second guide source found with all of EPGShare at hand.
    Runs before anything looks at programme times.
    """
    errors = errors or {}
    catalog = provider_list_profile.GuideCatalog.from_ids(catalog_ids)

    @lru_cache(maxsize=None)
    def schedule(channel: str) -> tuple[tuple[int, int, str], ...]:
        return tuple(connection.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes "
            "WHERE source_key='epgshare01' AND channel_key=? ORDER BY start_epoch, stop_epoch, title",
            (channel,),
        ))

    found = listing_clocks.clock_errors(
        dict(connection.execute("SELECT channel_key, icon_url FROM channels WHERE source_key='epgshare01'")),
        catalog.same_name, schedule,
        listing_clocks.to_check(errors), errors,
    )
    for seconds, channels, counts in found.values():
        if seconds:
            source_clock.move_programmes(connection, channels, seconds)
        counts["movedSeconds"] = seconds
    return {name: counts for name, (_, _, counts) in found.items()}


def close_repeated_days(
    connection: sqlite3.Connection, catalog_ids: Iterable[str],
) -> dict[str, dict[str, int]]:
    """Take out an evening that a listing prints twice, and move what follows back a day.

    ``listing_clocks.late_days`` finds and proves it in every build. beIN's
    listing has its own correction in ``source_clock``.
    """
    catalog = provider_list_profile.GuideCatalog.from_ids(catalog_ids)

    @lru_cache(maxsize=None)
    def schedule(channel: str) -> tuple[tuple[int, int, str], ...]:
        return tuple(connection.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes "
            "WHERE source_key='epgshare01' AND channel_key=? ORDER BY start_epoch, stop_epoch, title",
            (channel,),
        ))

    broken_off = [channel for (channel,) in connection.execute(
        "SELECT DISTINCT channel_key FROM (SELECT channel_key, start_epoch, LEAD(start_epoch) OVER "
        "(PARTITION BY channel_key ORDER BY start_epoch) AS following FROM programmes "
        "WHERE source_key='epgshare01') WHERE following - start_epoch >= ? ORDER BY channel_key",
        (listing_clocks.BREAK,),
    ) if source_clock.source_of(channel) not in source_clock.WATCHED_SOURCES]
    late, counts = listing_clocks.late_days(broken_off, catalog.same_name_anywhere, schedule)
    for channel, day in late.items():
        connection.execute(
            "DELETE FROM programmes WHERE source_key='epgshare01' AND channel_key=? "
            "AND start_epoch BETWEEN ? AND ?", (channel, day.since, day.until))
        source_clock.move_programmes(connection, (channel,), -listing_clocks.DAY, since=day.until + 1)
        # What was on when the listing broke off ran until the next day there.
        last = day.until - listing_clocks.DAY
        (following,), = connection.execute(
            "SELECT MIN(start_epoch) FROM programmes "
            "WHERE source_key='epgshare01' AND channel_key=? AND start_epoch>?", (channel, last))
        connection.execute(
            "UPDATE OR REPLACE programmes SET stop_epoch=? "
            "WHERE source_key='epgshare01' AND channel_key=? AND start_epoch=? AND stop_epoch>?",
            (following, channel, last, following))
    connection.commit()
    return counts


def correct_late_parts(connection: sqlite3.Connection) -> list[dict[str, object]]:
    """Move the channels back a day that came out of their listing a day late.

    ``listing_clocks.late_parts`` finds and proves them in every build. Runs
    after the corrections above, because it takes the other listings at their word.
    """
    programmes: dict[str, set[tuple[int, str]]] = defaultdict(set)
    for channel, start, title in connection.execute(
        "SELECT channel_key, start_epoch, title FROM programmes WHERE source_key='epgshare01'"
    ):
        programmes[channel].add((start, " ".join(title.casefold().split())))
    for channel in [name for name in programmes if source_clock.source_of(name) in source_clock.WATCHED_SOURCES]:
        del programmes[channel]
    late, counts = listing_clocks.late_parts(programmes, dict(connection.execute(
        "SELECT channel_key, icon_url FROM channels WHERE source_key='epgshare01'")))
    if late:
        source_clock.move_programmes(connection, late, -listing_clocks.DAY)
    return counts


def connect_west_feeds(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    finders: Mapping[str, guide_repair.GuideFinder], now_epoch: int,
) -> tuple[list[MappingRow], dict[str, dict[str, int]]]:
    """Give American West feeds and "+1" channels the guide of their own hours, see ``west_feeds``.

    Only a placeholder, an empty guide or one that shows the first feed's hours
    is replaced. A moved copy of the first feed's listing gets an ID of its own,
    so that feed keeps its hours. Reviewers' choices stay, and the private Sheet
    mapping is not changed; this is a build-time projection.
    """
    found = west_feeds.find({
        position: west_feeds.ListedChannel(
            finders[row.server_id].profile, row.channel_name, row.category_name,
            "" if row.uses_local_synthetic else row.schedule_channel_key)
        for position, row in enumerate(rows) if row.runtime_eligible
    }, {channel for (channel,) in connection.execute(
        "SELECT channel_key FROM channels WHERE source_key='epgshare01'")},
        next((finder.names for finder in finders.values()), provider_list_profile.NO_NAMES))
    usable = usable_epgshare_schedule_ids(
        connection, {epg_id for feed in found.values() for epg_id in (*feed.own, *feed.east)},
        now_epoch=now_epoch)
    feeds = {row.epg_id: row.epg_feed for row in rows if row.source_key == "epgshare01" and row.epg_feed}

    @lru_cache(maxsize=None)
    def schedule(source_key: str, channel: str) -> tuple[west_feeds.Programme, ...]:
        return tuple(
            west_feeds.Programme(start, stop, title, tuple(map(str, json.loads(categories))),
                                 "live" in parse_details_json(details).get("broadcastType", ()))
            for start, stop, title, categories, details in connection.execute(
                "SELECT start_epoch, stop_epoch, title, categories_json, details_json FROM programmes "
                "WHERE source_key=? AND channel_key=? AND stop_epoch>? ORDER BY start_epoch, stop_epoch, title",
                (source_key, channel, now_epoch - west_feeds.DELAY)))

    output = list(rows)
    moved: dict[str, tuple[str, int]] = {}
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for position, feed in found.items():
        row = rows[position]
        own = next((epg_id for epg_id in feed.own if epg_id in usable), "")
        east = next((epg_id for epg_id in feed.east if epg_id in usable), "")
        if _replaceable_guide(row):
            shown = () if row.uses_local_synthetic else schedule(row.source_key, row.schedule_channel_key)
            is_east = row.source_key == "epgshare01" and row.schedule_channel_key in feed.east
            if (len({programme.title.casefold() for programme in shown if programme.stop > now_epoch}) >= 2
                    and not is_east and not (
                        east and west_feeds.has_east_hours(shown, schedule("epgshare01", east), feed.delay))):
                continue
        elif not _channel_placeholder(row):
            continue
        if own:
            method, epg_id = "own-west-listing", own
        elif (east and row.metadata.genre not in {"news", "sports"} and (
                feed.delay == west_feeds.HOUR or west_feeds.runs_later(schedule("epgshare01", east)))):
            method = ("first-listing-one-hour-later" if feed.delay == west_feeds.HOUR
                      else "east-listing-three-hours-later")
            epg_id = west_feeds.moved_id(east, feed.delay)
            moved[epg_id] = east, feed.delay
        else:
            continue
        output[position] = _on_listing(
            row, epg_id, feeds.get(epg_id, "ALL_SOURCES1"), method,
            **({"movedGuide": east} if epg_id in moved else {}))
        counts[row.server_id][method] += 1
    for epg_id, (east, delay) in sorted(moved.items()):
        connection.execute("DELETE FROM programmes WHERE source_key='epgshare01' AND channel_key=?", (epg_id,))
        connection.execute(
            "INSERT INTO programmes SELECT source_key, ?, start_epoch + ?, stop_epoch + ?, title, subtitle, "
            "description, categories_json, quality, details_json FROM programmes "
            "WHERE source_key='epgshare01' AND channel_key=?", (epg_id, delay, delay, east))
        name, icon_url = source_channel_info(connection, "epgshare01", east)
        connection.execute("INSERT OR REPLACE INTO channels VALUES ('epgshare01', ?, ?, ?, ?)",
                           (epg_id, epg_id, west_feeds.moved_name(name or row.channel_name, delay), icon_url))
    connection.commit()
    return output, {server_id: dict(sorted(count.items())) for server_id, count in sorted(counts.items())}


def drop_doubled_programmes(
    rows: Sequence[MappingRow], connection: sqlite3.Connection,
) -> dict[str, int]:
    """Keep one of two entries that a published guide lists for the same hour."""
    guides = {(row.source_key, row.schedule_channel_key) for row in rows
              if row.runtime_eligible and not row.uses_local_synthetic}
    result = {"guides": 0, "droppedProgrammes": 0}
    for guide in sorted(guides):
        listed = [doubled_programmes.Entry(start, stop, title, bool(described))
                  for start, stop, title, described in connection.execute(
                      "SELECT start_epoch, stop_epoch, title, description<>'' FROM programmes "
                      "WHERE source_key=? AND channel_key=?", guide)]
        dropped = doubled_programmes.doubled(listed)
        connection.executemany(
            "DELETE FROM programmes WHERE source_key=? AND channel_key=? "
            "AND start_epoch=? AND stop_epoch=? AND title=?",
            ((*guide, entry.start, entry.stop, entry.title) for entry in dropped),
        )
        result["guides"] += bool(dropped)
        result["droppedProgrammes"] += len(dropped)
    connection.commit()
    return result


def drop_borrowed_listings(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    repeated: Mapping[str, Sequence[Sequence[str]]], now_epoch: int,
) -> dict[str, Any]:
    """Take the programmes off listings that show another channel's, see ``borrowed_listings``.

    Runs before any channel is connected. The channels of such a listing keep a
    placeholder unless a later step finds them another guide. That holds for
    reviewers' choices too: they chose the right name, but it carries the wrong
    programmes.
    """
    listings: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    for channel, *programme in connection.execute(
        "SELECT channel_key, start_epoch, stop_epoch, title FROM programmes "
        "WHERE source_key='epgshare01' AND stop_epoch>? ORDER BY channel_key, start_epoch, stop_epoch, title",
        (now_epoch,),
    ):
        listings[channel].append(tuple(programme))
    found = {channel: owner for runs in repeated.values()
             for channel, owner in borrowed_listings.borrowed(runs, listings).items()}
    found.update((channel, "") for channel in borrowed_listings.disowned(listings) if channel not in found)
    connection.executemany(
        "DELETE FROM programmes WHERE source_key='epgshare01' AND channel_key=?", ((channel,) for channel in found))
    connection.commit()
    placeholders = 0
    for row in rows:
        if row.runtime_eligible and row.source_key == "epgshare01" and row.schedule_channel_key in found:
            row.runtime_synthetic_reason = BORROWED_LISTING_RUNTIME_REASON
            placeholders += 1
    return {
        "feeds": dict(sorted(Counter(channel.rpartition(".")[2].casefold() for channel in found).items())),
        "programmesOf": dict(sorted(Counter(owner or "unknown" for owner in found.values()).items())),
        "placeholderRows": placeholders,
    }


def apply_reviewed_guide_connections(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *,
    now_epoch: int, provider_links: Mapping[tuple[str, str], Mapping[str, Any]],
) -> tuple[list[MappingRow], list[dict[str, Any]]]:
    """Project reviewed Server 1 identities onto fresh exact EPGShare schedules.

    The private snapshot remains unchanged. A current authenticated inventory
    must independently confirm the same provider stream/channel identity. No
    review quarantine or explicit exclusion is bypassed.
    """
    def _in_scope(row: MappingRow) -> bool:
        # Reviewed identities started on server 1; per-team league guides
        # (owner feedback on server 2, Dec 2026) apply to every server.
        if row.server_id == "server_1":
            return True
        rule = verified_guide_connections.connection_for_row(row, allow_review=True)
        return rule is not None and verified_guide_connections.is_league_team_connection(rule)

    wanted = verified_guide_connections.wanted_connection_ids(
        (row for row in rows if _in_scope(row)), allow_review=True,
    )
    if not wanted:
        return list(rows), []
    usable = usable_epgshare_schedule_ids(connection, wanted, now_epoch=now_epoch)
    output: list[MappingRow] = []
    audit: list[dict[str, Any]] = []
    for row in rows:
        key = row.server_id, row.stream_id
        link = provider_links.get(key, {})
        rule = verified_guide_connections.connection_for_row(row, allow_review=True)
        if (rule is None or not _in_scope(row)
                or row.reason in RESERVED_EFFECTIVE_QUARANTINE_REASONS
                or link.get("identity_verified") is not True):
            output.append(row)
            continue
        locked_languages = ({row.metadata.primary_language, *row.metadata.languages}
                            - {"", "und", "unknown", "mul"})
        if (row.metadata.locked and rule.languages
                and locked_languages - set(rule.languages)):
            output.append(row)
            continue
        selected = (
            row.schedule_channel_key
            if row.source_key == "epgshare01" and not row.uses_local_synthetic
            and row.schedule_channel_key in rule.candidate_ids
            and row.schedule_channel_key in usable
            else verified_guide_connections.select_usable_connection(rule, usable)
        )
        if not selected:
            audit.append({"streamId": row.stream_id, "channelName": row.channel_name,
                          "identity": rule.identity, "outcome": "no_current_or_upcoming_schedule"})
            output.append(row)
            continue
        if (row.runtime_eligible and not row.uses_local_synthetic
                and row.source_key == "epgshare01" and row.schedule_channel_key == selected):
            output.append(row)
            continue
        reviewed_metadata = row.metadata
        if not reviewed_metadata.locked:
            reviewed_metadata = replace(
                reviewed_metadata,
                countries=reviewed_metadata.countries or [rule.country],
                region=({"GB": "europe", "IN": "south_asia", "SG": "southeast_asia",
                         "AU": "oceania", "US": "north_america"}.get(
                    rule.country, reviewed_metadata.region
                ) if reviewed_metadata.region in {"", "unknown"} else reviewed_metadata.region),
                primary_language=rule.languages[0] if rule.languages else reviewed_metadata.primary_language,
                languages=list(rule.languages) if rule.languages else reviewed_metadata.languages,
            )
        output.append(replace(
            row, enabled=True, action="AUTO_EPGSHARE", requested_source="epgshare01",
            effective_source="epgshare01", epg_feed=rule.feed_for_id(selected), epg_id=selected,
            runtime_epg_id="", runtime_synthetic_reason="",
            metadata=reviewed_metadata,
            metadata_evidence={**row.metadata_evidence, "guideConnection": {
                "method": rule.evidence, "identity": rule.identity,
                "programmeGate": "CURRENT_OR_UPCOMING_WITHIN_6H",
                "minimumInformativeIntervals": 2, "minimumDistinctTitles": 2,
                "minimumFutureCoverageHours": 6,
                "providerIdentity": "same-run-authenticated-server-stream-and-name",
                "country": rule.country, "languages": list(rule.languages),
            }},
        ))
        audit.append({"streamId": row.stream_id, "channelName": row.channel_name,
                      "identity": rule.identity, "outcome": "connected",
                      "previousSource": row.requested_source, "previousEpgId": row.epg_id,
                      "epgId": selected, "source": "epgshare01"})
    return output, audit


def source_channel_info(
    connection: sqlite3.Connection, source_key: str, channel_key: str
) -> tuple[str, str]:
    row = connection.execute(
        "SELECT display_name, icon_url FROM channels "
        "WHERE source_key = ? AND channel_key = ?",
        (source_key, channel_key),
    ).fetchone()
    if row is None:
        return "", ""
    return str(row[0] or ""), str(row[1] or "")


@dataclass
class XmlEntry:
    channel_id: str
    display_names: set[str]
    source_key: str
    channel_key: str
    icon_url: str
    quality: tuple[int, ...]
    entry_type: str
    entry_priority: int


def build_xml_entries(
    *,
    rows: Sequence[MappingRow],
    connection: sqlite3.Connection,
    schedule_stats: Mapping[tuple[str, str], ScheduleStats],
    icon_overrides: IconOverrides,
) -> tuple[dict[str, XmlEntry], set[str], list[dict[str, str]]]:
    entries: dict[str, XmlEntry] = {}
    streams_with_programmes: set[str] = set()
    conflicts: list[dict[str, str]] = []

    def register(
        channel_id: str,
        display_names: Iterable[str],
        row: MappingRow,
        icon_url: str,
        entry_type: str,
    ) -> None:
        channel_id = clean_identifier(channel_id, 300)
        if not channel_id:
            return
        key = (row.source_key, row.schedule_channel_key)
        quality = schedule_quality(schedule_stats.get(key), row.source_key)
        entry_priority = (
            -1 if entry_type in {"provider_name_alias", "provider_epg_id_alias"}
            else 2
            if entry_type in {"canonical_epg_id", "synthetic_stream_id"}
            else (0 if row.uses_local_synthetic else 1)
        )
        # TiviMate looks for the name that the playlist has, "UK: BBC  3 HD". Whether it overlooks
        # the second space nobody knows, so both ways of writing stand in the file.
        candidate_names = {
            name for value in display_names for name in (clean_identifier(value), clean_text(value, 300)) if name
        }
        current = entries.get(channel_id)
        if current is None:
            entries[channel_id] = XmlEntry(
                channel_id=channel_id,
                display_names=candidate_names or {channel_id},
                source_key=row.source_key,
                channel_key=row.schedule_channel_key,
                icon_url=icon_url,
                quality=quality,
                entry_type=entry_type,
                entry_priority=entry_priority,
            )
            return
        if (current.source_key, current.channel_key) == key:
            current.display_names.update(candidate_names)
            if not current.icon_url and icon_url:
                current.icon_url = icon_url
            if entry_priority > current.entry_priority:
                current.entry_priority = entry_priority
                current.entry_type = entry_type
                current.quality = quality
            return
        resolution = "kept_existing"
        if (entry_priority, quality) > (current.entry_priority, current.quality):
            conflicts.append(
                {
                    "channel_id": channel_id,
                    "kept_source": row.source_key,
                    "kept_epg_id": row.epg_id,
                    "discarded_source": current.source_key,
                    "discarded_epg_id": current.channel_key,
                    "resolution": "used_better_schedule",
                }
            )
            current.source_key = row.source_key
            current.channel_key = row.schedule_channel_key
            current.display_names = candidate_names or {channel_id}
            current.quality = quality
            current.entry_type = entry_type
            current.entry_priority = entry_priority
            current.icon_url = icon_url
            return
        conflicts.append(
            {
                "channel_id": channel_id,
                "kept_source": current.source_key,
                "kept_epg_id": current.channel_key,
                "discarded_source": row.source_key,
                "discarded_epg_id": row.epg_id,
                "resolution": resolution,
            }
        )

    channel_name_counts = Counter(
        clean_identifier(row.channel_name, 300)
        for row in rows
        if row.runtime_eligible and clean_identifier(row.channel_name, 300)
    )

    # Shared channel-name aliases can point at more than one schedule. Iterate
    # in the same stable identity order used by the mapping hash so equal-
    # quality ties never depend on Google Sheet row order.
    for row in sorted(
        rows,
        key=lambda item: (
            item.server_id,
            stream_sort_key(item.stream_id),
            item.source_key.casefold(),
            item.source_key,
            item.epg_id.casefold(),
            item.epg_id,
        ),
    ):
        if not row.runtime_eligible:
            continue
        key = (row.source_key, row.schedule_channel_key)
        stats = schedule_stats.get(key)
        if stats is None or stats.programme_rows == 0:
            continue
        streams_with_programmes.add(row.stream_id)
        source_name, source_icon = source_channel_info(
            connection, row.source_key, row.schedule_channel_key
        )
        icon_url = resolve_row_icon(row, connection, icon_overrides)
        register(
            row.channel_name,
            [row.channel_name, row.canonical_name],
            row,
            icon_url,
            "channel_name",
        )
        for previous_name in row.provider_name_aliases:
            if previous_name != row.channel_name:
                register(
                    previous_name,
                    [previous_name, row.channel_name],
                    row,
                    icon_url,
                    "provider_name_alias",
                )
        for playlist_id in row.provider_epg_id_aliases:
            register(
                playlist_id,
                [row.channel_name, *row.provider_name_aliases],
                row,
                icon_url,
                "provider_epg_id_alias",
            )
        if row.uses_local_synthetic and channel_name_counts[
            clean_identifier(row.channel_name, 300)
        ] > 1:
            # Duplicate provider names cannot represent two per-stream guides
            # as one XMLTV ID. Preserve the shared name alias for existing
            # playlists and add a stable unique ID for each affected stream.
            register(
                row.schedule_key,
                [row.channel_name, row.canonical_name],
                row,
                icon_url,
                "synthetic_stream_id",
            )
        elif not row.uses_local_synthetic:
            register(
                row.epg_id,
                [source_name, row.canonical_name, row.channel_name],
                row,
                icon_url,
                "canonical_epg_id",
            )
    return entries, streams_with_programmes, conflicts


def playlist_channels(
    rows: Sequence[MappingRow], provider_links: Mapping[tuple[str, str], Mapping[str, Any]],
) -> Iterator[tivimate_entries.PlaylistChannel]:
    """What TiviMate knows of each channel: the names and the IDs that the provider's playlist gives it."""

    for row in rows:
        if not row.runtime_eligible:
            continue
        link = provider_links.get((row.server_id, row.stream_id), {})
        playlist_ids = {*row.provider_epg_id_aliases, link.get("provider_epg_id"), link.get("shared_epg_id")} - {None, ""}
        for name in dict.fromkeys((row.channel_name, *row.provider_name_aliases)):
            for playlist_id in sorted(playlist_ids) or [""]:
                yield tivimate_entries.PlaylistChannel(
                    clean_identifier(playlist_id), clean_identifier(name), (row.source_key, row.schedule_channel_key))


def iter_schedule_rows(
    connection: sqlite3.Connection,
    source_key: str,
    channel_key: str,
    *,
    window_start: int,
    window_end: int | None,
    include_details: bool = False,
) -> Iterator[tuple[Any, ...]]:
    upper_clause = "AND start_epoch < ?" if window_end is not None else ""
    parameters: list[Any] = [source_key, channel_key, int(window_start)]
    if window_end is not None:
        parameters.append(int(window_end))
    query = f"""
        SELECT start_epoch, stop_epoch, title, subtitle, description, categories_json,
               details_json
        FROM (
            SELECT start_epoch, stop_epoch, title, subtitle, description,
                   categories_json, quality, details_json,
                   ROW_NUMBER() OVER (
                     PARTITION BY start_epoch, stop_epoch
                     ORDER BY quality DESC, title COLLATE NOCASE, title
                   ) AS choice
            FROM programmes
            WHERE source_key = ? AND channel_key = ? AND stop_epoch > ?
              {upper_clause}
        )
        WHERE choice = 1
        ORDER BY start_epoch, stop_epoch, title COLLATE NOCASE, title
    """
    for row in connection.execute(query, parameters):
        basic = (
            int(row[0]), int(row[1]), str(row[2]), str(row[3]),
            str(row[4]), str(row[5]),
        )
        yield basic + (str(row[6]),) if include_details else basic


_UNAVAILABLE_OUTPUT_TITLE_RE = re.compile(
    r"^\s*(?:schedule\s+unavailable(?:\s*[—–:\-]\s*(?P<label>.+))?"
    r"|channel\s+no\s+longer\s+available|(?:the\s+)?schedule\s+is\s+not\s+available"
    r"|tv\s+guide\s+is\s+not\s+available|no\s+data)\s*$",
    re.IGNORECASE,
)


def output_programme_title(title: object, fallback_channel_name: object) -> str:
    """Show the channel's name instead of a title that only says there is no guide.

    New local guides no longer create "Schedule unavailable", but this final
    boundary also cleans a stale spool or an upstream source that supplies it.
    Any channel label already present after the dash is retained; otherwise the
    current channel name is used.  EPGShare also lists "Channel No Longer
    Available" for a channel that one American cable company dropped, while the
    provider still shows it.
    """

    cleaned = clean_text(title, 180).removesuffix("(lang=)")  # "blue Sport 1 Live(lang=)" between two games
    matched = _UNAVAILABLE_OUTPUT_TITLE_RE.fullmatch(cleaned)
    if matched is None:
        return cleaned
    replacement = matched.group("label") or str(fallback_channel_name or "")
    rendered = _smart_synthetic_title(
        _clean_synthetic_channel_label(replacement)
    )
    return clean_text(rendered or "Channel", 180)


_MATCHUP_SPORT_TITLE_RE = re.compile(
    r"\b(?:cricket|odi|t20i?|test match|one[- ]day|football|soccer|rugby|hockey|"
    r"basketball|baseball|tennis|kabaddi|league|cup|international)\b",
    re.IGNORECASE,
)
_MATCHUP_HAS_SIDES_RE = re.compile(r"\s(?:v|vs\.?|versus)\s", re.IGNORECASE)
_MATCHUP_TOUR_RE = re.compile(
    r"\b(?P<order>\d{1,2}(?:st|nd|rd|th))\s+(?P<format>ODI|T20I?|Test)\b[^.]{0,40}?\bof the\s+"
    r"(?P<visitor>[A-Z][A-Za-z .'&]{1,40}?)\s+tour of\s+(?P<host>[A-Z][A-Za-z .'&]{1,40}?)(?=[,.;:]|\s+\d{4}|\s+(?:takes|at|in)\b|$)",
)


def sports_title_with_matchup(title: str, description: object) -> str:
    """Give a sports title what only its description says: who plays, and whether it is live or an old game.

    Many guides title a live game "Live - One-Day International Cricket" and keep
    the teams in the description ("3rd ODI of the Sri Lanka tour of India"). The
    app's compact guide carries titles only, and TiviMate's rows show nothing else,
    so the matchup is appended to the title: "Live - One-Day International Cricket:
    India v Sri Lanka, 3rd ODI".
    A game with "LIVE coverage of Match Week 17" below it becomes "Live: Premier League:
    Everton v Sunderland", one with "Highlights of Match Week 16" becomes "Premier
    League: Arsenal v Man Utd (highlights)". Titles that already name both sides are
    not named again, and non-sports titles are unchanged.
    """

    if not description or not title:
        return title
    if not _MATCHUP_HAS_SIDES_RE.search(title):
        matchup = _described_matchup(title, description)
        if not matchup:
            return title
        title = clean_text(f"{title.rstrip(' :-')}: {matchup}", 180)
    airing = live_sports_feed.described_airing(title, str(description))
    if airing == "live":
        return f"Live: {title}"
    return f"{title[:177 - len(airing)].rstrip()} ({airing})" if airing else title


def _described_matchup(title: str, description: object) -> str:
    """"India v Sri Lanka, 3rd ODI" for a sports title that doesn't name the sides, or ""."""

    if not _MATCHUP_SPORT_TITLE_RE.search(title):
        return ""
    text = clean_text(description, 2_000)
    tour = _MATCHUP_TOUR_RE.search(text)
    if tour:
        return (f"{tour.group('host').strip()} v {tour.group('visitor').strip()}, "
                f"{tour.group('order')} {tour.group('format')}")
    teams = live_sports_feed.described_teams(text, title)
    # "NHL Hockey: Bruins at Islanders" and "Spain - Brazil" name them another way.
    if teams is None or live_sports_feed.parse_matchup(title, allow_at=True, allow_dash=True):
        return ""
    return f"{teams[0]} v {teams[1]}"


def xml_escape_text(value: object) -> str:
    return html.escape(clean_text(value, 10_000), quote=False)


def xml_escape_name(value: object) -> str:
    """A channel's name with the spaces that the playlist has."""
    return html.escape(clean_identifier(value), quote=False)


def xml_escape_attr(value: object) -> str:
    return html.escape(clean_text(value, 2_000), quote=True)


def xml_escape_identifier(value: object) -> str:
    return html.escape(clean_identifier(value, 300), quote=True)


def deterministic_gzip_text(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    raw = temporary.open("wb")
    compressed = gzip.GzipFile(
        filename="", fileobj=raw, mode="wb", compresslevel=9, mtime=0
    )
    text = io.TextIOWrapper(compressed, encoding="utf-8", newline="\n")
    return temporary, raw, compressed, text


def finish_deterministic_gzip(
    destination: Path,
    temporary: Path,
    raw: BinaryIO,
    compressed: gzip.GzipFile,
    text: io.TextIOWrapper,
) -> None:
    text.flush()
    text.detach()
    compressed.close()
    raw.flush()
    os.fsync(raw.fileno())
    raw.close()
    os.replace(temporary, destination)


# The packer looks back 32 KB. The next channel's copy of a programme has to come within that reach.
XMLTV_BLOCK_BYTES = 28_000


def _shortest_name(entry: XmlEntry) -> str:
    return min(
        entry.display_names or {entry.channel_id},
        key=lambda value: (len(value), value.casefold(), value),
    )


def _programme_xml(row: Sequence[Any], channel_name: str) -> tuple[str, str]:
    """One programme, as the text before and the text after its channel ID."""
    start, stop, _title, subtitle, description, categories_json, programme_details = row
    title = shown_programme_title(row, channel_name)
    if "metadataAttribution" in programme_details:
        description = tvmaze_programme_fill.xmltv_description(
            description, parse_details_json(programme_details)
        )
    try:
        categories = json.loads(categories_json)
    except json.JSONDecodeError:
        categories = []
    lines = [f"<title>{xml_escape_text(title)}</title>"]
    if subtitle:
        lines.append(f"<sub-title>{xml_escape_text(subtitle)}</sub-title>")
    if description:
        lines.append(f"<desc>{xml_escape_text(description)}</desc>")
    lines += [f"<category>{xml_escape_text(category)}</category>" for category in categories]
    return (
        f'  <programme start="{xmltv_timestamp(start)}" stop="{xmltv_timestamp(stop)}" channel="',
        '">\n' + "".join(f"    {line}\n" for line in lines) + "  </programme>\n",
    )


def write_tivimate_xmltv(
    *,
    destination: Path,
    entries: Mapping[str, XmlEntry],
    connection: sqlite3.Connection,
    window_start: int,
) -> dict[str, Any]:
    """Write every entry with its own copy of its programmes.

    A guide needs a second entry now and then (tivimate_entries), and event channels
    without a game all say the same. Such copies are written in turn, a block of
    programmes for each channel. XMLTV leaves the order free, and packed the file is
    far smaller than with one channel after the other.
    """

    def programmes(entry: XmlEntry) -> Iterator[tuple[Any, ...]]:
        return iter_schedule_rows(
            connection, entry.source_key, entry.channel_key,
            window_start=window_start, window_end=None, include_details=True,
        )

    ordered = [entries[key] for key in sorted(entries, key=lambda value: (value.casefold(), value))]
    marks: dict[tuple[str, str], tuple[bytes, bool]] = {}
    copies: dict[tuple[bytes, str], list[XmlEntry]] = defaultdict(list)
    for entry in ordered:
        schedule = entry.source_key, entry.channel_key
        if schedule not in marks:
            rows = list(programmes(entry))
            marks[schedule] = (
                hashlib.sha256(repr(rows).encode("utf-8")).digest(),
                any(_UNAVAILABLE_OUTPUT_TITLE_RE.match(row[2]) for row in rows),
            )
        mark, named = marks[schedule]
        copies[mark, _shortest_name(entry) if named else ""].append(entry)

    temporary, raw, compressed, output = deterministic_gzip_text(destination)
    programme_rows = 0
    try:
        output.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        output.write(
            f'<tv generator-info-name="SKY TV Streaming EPG {PIPELINE_VERSION}">\n'
        )
        for entry in ordered:
            output.write(f'  <channel id="{xml_escape_identifier(entry.channel_id)}">\n')
            if entry.icon_url:
                output.write(f'    <icon src="{xml_escape_attr(entry.icon_url)}"/>\n')
            for display_name in sorted(
                entry.display_names, key=lambda value: (value.casefold(), value)
            ):
                output.write(
                    f"    <display-name>{xml_escape_name(display_name)}</display-name>\n"
                )
            output.write("  </channel>\n")

        for channels in copies.values():
            channel_ids = [xml_escape_identifier(entry.channel_id) for entry in channels]
            id_bytes = max(len(channel_id.encode("utf-8")) for channel_id in channel_ids)
            block: list[tuple[str, str]] = []
            block_bytes = 0

            def write_block() -> None:
                for channel_id in channel_ids:
                    output.write("".join(before + channel_id + after for before, after in block))

            for row in programmes(channels[0]):
                programme = _programme_xml(row, _shortest_name(channels[0]))
                size = sum(len(part.encode("utf-8")) for part in programme) + id_bytes
                if block and block_bytes + size > XMLTV_BLOCK_BYTES:
                    write_block()
                    block, block_bytes = [], 0
                block.append(programme)
                block_bytes += size
                programme_rows += len(channels)
            write_block()
        output.write("</tv>\n")
        finish_deterministic_gzip(
            destination, temporary, raw, compressed, output
        )
    except Exception:
        try:
            output.close()
        finally:
            temporary.unlink(missing_ok=True)
        raise
    return {
        "channels": len(entries),
        "programmeRows": programme_rows,
        "canonicalEpgChannels": sum(
            1 for entry in entries.values() if entry.entry_type == "canonical_epg_id"
        ),
        "channelNameEntries": sum(
            1 for entry in entries.values() if entry.entry_type == "channel_name"
        ),
    }


def xmltv_timestamp(epoch: int) -> str:
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc).strftime(
        "%Y%m%d%H%M%S +0000"
    )


def _identity_row_icon(
    row: MappingRow,
    connection: sqlite3.Connection,
    overrides: IconOverrides,
) -> str:
    """The row's own Sheet, configured or exact EPGShare channel logo."""
    _source_name, source_icon = source_channel_info(
        connection, row.source_key, row.schedule_channel_key
    )
    if row.metadata_evidence.get("identityReview"):
        # A valid image from a positively disputed guide identity is not
        # evidence of this provider channel's branding.
        source_icon = ""
    configured, notes = configured_icon(overrides, row, with_notes=True)
    candidates = [row.logo_url, "" if notes.startswith(OWN_NAME_LOGO) else configured, source_icon]
    for candidate in candidates:
        url = normalize_logo_url(candidate)
        if not url:
            continue
        status = getattr(overrides, "verification", {}).get(url, {}).get("status")
        if status in {"http_error", "invalid_image"}:
            continue
        return url
    return ""


def _unless_broken(url: str, overrides: IconOverrides) -> str:
    status = getattr(overrides, "verification", {}).get(url, {}).get("status")
    return "" if status in {"http_error", "invalid_image"} else url


def shared_mapping_logo(row: MappingRow, overrides: IconOverrides) -> str:
    return _unless_broken(
        getattr(overrides, "shared_mapping_logos", {}).get((row.server_id, row.stream_id), ""), overrides)


def provider_stream_logo(row: MappingRow, overrides: IconOverrides) -> str:
    url = getattr(overrides, "provider_logos", {}).get((row.server_id, row.stream_id), "")
    if not url or not provider_logo_policy.provider_logo_publishable(
        url, getattr(overrides, "verification", {})
    ):
        return ""
    return url


OWN_NAME_LOGO = "OWN_NAME_LOGO:"
SPARE_LOGO = "SPARE_LOGO:"


def own_name_logo(row: MappingRow, overrides: IconOverrides) -> str:
    """The logo of the channel with this row's own name in its country (channel_logos)."""
    url, notes = configured_icon(overrides, row, with_notes=True)
    return _unless_broken(url, overrides) if notes.startswith(OWN_NAME_LOGO) else ""


def network_logo(row: MappingRow, overrides: IconOverrides) -> tuple[str, str]:
    """The note and the logo of the row's network, for a row that has no other (``find_network_logos``)."""
    notes, url = getattr(overrides, "network_logos", {}).get((row.server_id, row.stream_id), ("", ""))
    return notes, _unless_broken(url, overrides)


def listed_logo(row: MappingRow, overrides: IconOverrides) -> tuple[str, str]:
    """The public channel list's channel and its logo, for a row that has no other (``find_listed_logos``)."""
    channel, url = getattr(overrides, "listed_logos", {}).get((row.server_id, row.stream_id), ("", ""))
    return channel, _unless_broken(url, overrides)


def spare_logo(row: MappingRow, overrides: IconOverrides) -> tuple[str, str]:
    """The note and the public list's logo by the row's own name.

    It is there for a row whose chosen logo can't be loaded, or was that of a guide which the build took away.
    """
    spare = getattr(overrides, "spare_logos", {}).get((row.server_id, row.stream_id))
    if spare is None or spare.channel_name.casefold() != row.channel_name.casefold():  # an event channel's new title
        return "", ""
    return spare.notes, _unless_broken(spare.icon_url, overrides)


def found_row_icon(
    row: MappingRow,
    connection: sqlite3.Connection,
    overrides: IconOverrides,
    *,
    spare: bool = True,
) -> str:
    """Identity logo first, then cross-server reuse, the provider icon, the own name's, the network's and the list's."""
    return (
        _identity_row_icon(row, connection, overrides)
        or shared_mapping_logo(row, overrides)
        or provider_stream_logo(row, overrides)
        or own_name_logo(row, overrides)
        or network_logo(row, overrides)[1]
        or listed_logo(row, overrides)[1]
        or (spare_logo(row, overrides)[1] if spare else "")
    )


def find_network_logos(
    rows: Iterable[MappingRow],
    connection: sqlite3.Connection,
    overrides: IconOverrides,
    brands: Mapping[str, Mapping[str, str]],
) -> dict[tuple[str, str], tuple[str, str]]:
    """The logo of their network for the channels that have none under the name of today.

    The list of logos goes by the names in the Sheet. Since then event channels have taken the title of their next
    game, and the logo for "US (ESPN+ 500) | Duke vs. Lipscomb" is not found for "US (ESPN+ 500) | Kansas vs. Baylor".
    """
    found = {}
    for row in rows:
        brand = brands.get(brand_logos.network_id(
            {"channel_name": row.channel_name, "category_name": row.category_name}))
        if (brand and row.runtime_eligible and _unless_broken(brand["icon_url"], overrides)
                and not found_row_icon(row, connection, overrides, spare=False)):
            found[row.server_id, row.stream_id] = brand_logos.brand_note(brand), brand["icon_url"]
    return found


def find_listed_logos(
    rows: Sequence[MappingRow],
    connection: sqlite3.Connection,
    overrides: IconOverrides,
    registry_logos: RegistryLogoIndex,
) -> dict[tuple[str, str], tuple[str, str]]:
    """The public channel list's logo for the channels with a guide that have no other.

    "RS - PINK KUVAR" needs it because the picture that its guide's source names can't be loaded, and "PT: Panda"
    because only its guide, Canal.Panda.pt, says which channel it is.
    """
    found = {}
    for row in rows:
        if (not row.runtime_eligible or row.uses_local_synthetic
                or found_row_icon(row, connection, overrides, spare=False)):
            continue
        logo = registry_logos.lookup({
            "channel_name": row.channel_name, "canonical_name": row.canonical_name, "epg_id": row.epg_id,
            "countries": row.metadata.countries})
        if not logo and not row.metadata_evidence.get("identityReview"):
            listing = provider_list_profile.parse_guide_id(row.epg_id.removesuffix(".openepg"))  # the second source's
            logo = registry_logos.named(" ".join(listing[1]), listing[:1]) if listing else None
        if logo and _unless_broken(logo[1], overrides):
            found[row.server_id, row.stream_id] = logo
    return found


def published_logo(url: str, overrides: IconOverrides) -> str:
    """This site's copy of a logo that players can't load where it lies (``commons_logos``)."""
    return getattr(overrides, "copies", {}).get(commons_logos.place(url), url)


def resolve_row_icon(
    row: MappingRow,
    connection: sqlite3.Connection,
    overrides: IconOverrides,
) -> str:
    """The logo's address in the guides."""
    return published_logo(found_row_icon(row, connection, overrides), overrides)


def copy_commons_logos(
    rows: Sequence[MappingRow],
    connection: sqlite3.Connection,
    overrides: IconOverrides,
    directory: Path,
    *,
    staging_public: Path,
    public_base_url: str,
) -> dict[str, Any]:
    """Puts copies of the rows' logos at Wikimedia Commons on this site.

    A logo that Commons doesn't have any more counts as failed, so that the row shows its next one.
    """
    addresses = [found_row_icon(row, connection, overrides) for row in rows]
    pictures = commons_logos.refresh(addresses, directory)
    overrides.verification.update(commons_logos.checks(pictures, addresses))
    overrides.copies = commons_logos.publish(directory, staging_public, public_base_url)
    there = [place for address in addresses if (place := commons_logos.place(address))]
    return {"rows": len(there), "rowsWithCopy": sum(place in overrides.copies for place in there),
            "pictures": len(set(there)), "copies": len(overrides.copies)}


# Logo evidence that may be reused for the identical mapping on another
# server: exact guide-ID, exact registry, reviewed brand or configured logos.
# Name-only, category artwork and portraits are never propagated.
SHARED_LOGO_EVIDENCE = frozenset({
    ("source_channel_logo", "exact_epg_id"),
    ("source_channel_logo", "exact_registry_channel"),
    ("brand_logo", "exact_brand_family"),
    ("approved_override", "exact_stream"),
    ("provider_logo", "exact_stream"),
})


def _shared_mapping_key(row: MappingRow) -> tuple[str, str] | None:
    if (
        not row.runtime_eligible
        or row.uses_local_synthetic
        or row.source_key != "epgshare01"
        or row.metadata_evidence.get("identityReview")
        or not row.schedule_channel_key
    ):
        return None
    return (row.source_key, row.schedule_channel_key.casefold())


def build_shared_mapping_logos(
    rows: Sequence[MappingRow],
    connection: sqlite3.Connection,
    overrides: IconOverrides,
) -> dict[tuple[str, str], str]:
    """Reuse a logo only from the identical approved mapping on another server.

    A row without its own logo receives one only when every other-server row
    with the same EPGShare channel ID that has identity-grade logo evidence
    publishes the same single URL. Disagreement means no logo.
    """
    verification = getattr(overrides, "verification", {})
    donors: dict[tuple[str, str], dict[str, set[str]]] = {}
    missing: list[tuple[MappingRow, tuple[str, str]]] = []
    for row in rows:
        key = _shared_mapping_key(row)
        if key is None:
            continue
        url = _identity_row_icon(row, connection, overrides)
        if not url:
            missing.append((row, key))
            continue
        _source_name, source_icon = source_channel_info(
            connection, row.source_key, row.schedule_channel_key
        )
        configured_url, configured_notes = configured_icon(overrides, row, with_notes=True)
        provenance = logo_provenance(
            url, mapping_url=row.logo_url,
            override_notes=configured_notes if configured_url == url else "",
            source_icon=source_icon, verification=verification,
        )
        if (provenance["kind"], provenance["match"]) in SHARED_LOGO_EVIDENCE:
            donors.setdefault(key, {}).setdefault(row.server_id, set()).add(url)
    result: dict[tuple[str, str], str] = {}
    for row, key in missing:
        urls = {
            url
            for server_id, values in donors.get(key, {}).items()
            if server_id != row.server_id
            for url in values
        }
        if len(urls) == 1:
            result[(row.server_id, row.stream_id)] = next(iter(urls))
    return result


def app_window_that_fits(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *, window_start: int, window_end: int,
) -> int:
    """How many hours the app's guide can look ahead with the programmes it can hold.

    The file holds one listing once for every feed it is connected through
    ("US2::HGTV.us2" and "ALL_SOURCES1::HGTV.us2"), so it counts as often here.
    """
    guides = {row.schedule_key: (row.source_key, row.schedule_channel_key) for row in rows if row.runtime_eligible}
    starts = sorted(start for guide in guides.values() for start, in connection.execute(
        "SELECT start_epoch FROM programmes WHERE source_key=? AND channel_key=? "
        "AND stop_epoch>? AND start_epoch<?", (*guide, window_start, window_end)))
    while window_end > window_start + 24 * 3600 and bisect_left(starts, window_end) > MAX_APP_PROGRAMMES:
        window_end -= 3600
    return window_end


def shown_programme_title(item: Sequence[Any], channel_name: str) -> str:
    """What viewers read as a programme's title: in the app's guide, in TiviMate's and in the list of live games."""

    return sports_title_with_matchup(output_programme_title(item[2], channel_name), item[4])


def summary_tells_a_game(title: str, subtitle: str, description: str) -> bool:
    """Whether the list of live games reads the summary, or the app's title takes the teams from it."""

    return live_sports_feed.may_be_sports_programme(sports_title_with_matchup(title, description), subtitle)


def _app_programmes(schedule: Iterable[tuple[Any, ...]], channel_name: str) -> Iterator[tuple[tuple[Any, ...], str]]:
    """Each programme with the title the app shows.

    One without a title or a length stays out: the app skips it, finds fewer
    programmes than the manifest counts, and throws the whole guide away.
    """
    for item in schedule:
        title = shown_programme_title(item, channel_name)
        if app_keeps((item[0], item[1], title)):
            yield item, title


def write_app_epg(
    *,
    destination: Path,
    rows: Sequence[MappingRow],
    connection: sqlite3.Connection,
    generated_at: int,
    window_start: int,
    window_end: int,
    icon_overrides: IconOverrides,
    schema_version: int = APP_SCHEMA_VERSION,
) -> dict[str, Any]:
    if schema_version not in {APP_SCHEMA_VERSION, RICH_APP_SCHEMA_VERSION}:
        raise BuildError("Unsupported app EPG schema version.")
    runtime_rows = sorted(
        (row for row in rows if row.runtime_eligible),
        key=lambda item: stream_sort_key(item.stream_id),
    )
    schedules: dict[str, tuple[str, str]] = {}
    schedule_names: dict[str, str] = {}
    for row in runtime_rows:
        schedules.setdefault(row.schedule_key, (row.source_key, row.schedule_channel_key))
        schedule_names.setdefault(row.schedule_key, row.channel_name)

    temporary, raw, compressed, output = deterministic_gzip_text(destination)
    programme_count = 0
    schedules_with_programmes = 0
    streams_with_programmes = 0
    available_schedule_keys: set[str] = set()
    rich_field_counts: Counter[str] = Counter()
    try:
        output.write("{")
        scalar_fields = (
            ("schemaVersion", schema_version),
            ("serverId", rows[0].server_id),
            ("generatedAt", generated_at),
            ("windowStart", window_start),
            ("windowEnd", window_end),
        )
        first_field = True
        for key, value in scalar_fields:
            if not first_field:
                output.write(",")
            first_field = False
            output.write(json_compact(key) + ":" + json_compact(value))
        if schema_version == RICH_APP_SCHEMA_VERSION:
            output.write(',"programmeRowFormat":"object"')

        output.write(',"streamToEpg":{')
        for index, row in enumerate(runtime_rows):
            if index:
                output.write(",")
            output.write(json_compact(row.stream_id))
            output.write(":")
            output.write(json_compact(row.schedule_key))
        output.write("}")

        output.write(',"programmes":{')
        first_schedule = True
        for schedule_key in sorted(schedules, key=lambda value: (value.casefold(), value)):
            source_key, channel_key = schedules[schedule_key]
            iterator = _app_programmes(iter_schedule_rows(
                connection,
                source_key,
                channel_key,
                window_start=window_start,
                window_end=window_end,
                include_details=schema_version == RICH_APP_SCHEMA_VERSION,
            ), schedule_names.get(schedule_key, ""))
            first_row = next(iterator, None)
            if first_row is None:
                continue
            if not first_schedule:
                output.write(",")
            first_schedule = False
            available_schedule_keys.add(schedule_key)
            schedules_with_programmes += 1
            output.write(json_compact(schedule_key) + ":[")
            for row_index, (item, title) in enumerate(chain((first_row,), iterator)):
                if row_index:
                    output.write(",")
                if schema_version == RICH_APP_SCHEMA_VERSION:
                    rich = rich_programme_payload(item, title=title, source_key=source_key)
                    rich_field_counts.update(key for key, value in rich.items()
                                             if value and key not in {"start", "stop", "title", "sourceType"})
                    output.write(json_compact(rich))
                else:
                    output.write(json_compact([item[0], item[1], title]))
                programme_count += 1
            output.write("]")
        output.write("}")

        stream_logos: list[tuple[str, str]] = []
        for row in runtime_rows:
            logo = resolve_row_icon(row, connection, icon_overrides)
            if logo:
                stream_logos.append((row.stream_id, logo))
        output.write(',"streamLogos":{')
        for index, (stream_id, logo) in enumerate(stream_logos):
            if index:
                output.write(",")
            output.write(json_compact(stream_id) + ":" + json_compact(logo))
        output.write("}")
        output.write(
            ',"logoAttribution":'
            + json_compact(
                {
                    "mappingOverridesPreferred": True,
                    "source": "EPGShare, exact iptv-org channel registry, reviewed overrides, or disclosed project artwork",
                    "policy": LOGO_POLICY,
                    "panelSourceIconsUsed": False,
                }
            )
        )
        if rich_field_counts.get("metadataAttribution"):
            output.write(
                ',"programmeAttribution":'
                + json_compact([tvmaze_programme_fill.attribution_summary()])
            )
        output.write("}")
        finish_deterministic_gzip(
            destination, temporary, raw, compressed, output
        )
    except Exception:
        try:
            output.close()
        finally:
            temporary.unlink(missing_ok=True)
        raise

    streams_with_programmes = sum(
        1 for row in runtime_rows if row.schedule_key in available_schedule_keys
    )
    coverage_rows = [row for row in runtime_rows
                     if row.runtime_synthetic_reason != GROUP_HEADER_RUNTIME_REASON]
    coverage_streams = sum(
        1 for row in coverage_rows if row.schedule_key in available_schedule_keys
    )
    result = {
        "mappedStreams": len(runtime_rows),
        "streamsWithProgrammes": streams_with_programmes,
        "groupHeaderStreams": len(runtime_rows) - len(coverage_rows),
        "coverageEligibleStreams": len(coverage_rows),
        "coverageStreamsWithProgrammes": coverage_streams,
        "coverageBasis": "CHANNELS_EXCLUDING_GROUP_HEADERS",
        "coveragePercent": round(
            coverage_streams * 100.0 / max(1, len(coverage_rows)), 2
        ),
        "uniqueMappedSchedules": len(schedules),
        "uniqueSchedulesWithProgrammes": schedules_with_programmes,
        "programmeRows": programme_count,
        "logoStreams": len(stream_logos),
    }
    if schema_version == RICH_APP_SCHEMA_VERSION:
        result["programmeRowFormat"] = "object"
        result["programmeFieldCounts"] = dict(sorted(rich_field_counts.items()))
    return result


def rich_programme_payload(item: Sequence[Any], *, title: str, source_key: str) -> dict[str, Any]:
    """Build and validate one bounded v2 row before it reaches public output."""
    if len(item) != 7 or type(item[0]) is not int or type(item[1]) is not int:
        raise BuildError("Rich programme has invalid timing data.")
    if item[0] < 0 or item[1] <= item[0] or not isinstance(title, str) or not title.strip():
        raise BuildError("Rich programme has invalid timing or title data.")
    for value, maximum_bytes in ((title, 8_000), (item[3], 8_000), (item[4], 16_000)):
        if (not isinstance(value, str) or "\x00" in value
                or len(value.encode("utf-8")) > maximum_bytes):
            raise BuildError("Rich programme has invalid or oversized text.")
    try:
        details = parse_details_json(item[6])
        categories = json.loads(item[5])
    except (TypeError, ValueError) as exc:
        raise BuildError("Rich programme has invalid source details.") from exc
    if (not isinstance(categories, list) or len(categories) > MAX_CATEGORY_VALUES
            or any(not isinstance(value, str) or len(value) > 1_200 for value in categories)):
        raise BuildError("Rich programme has invalid categories.")
    result = {
        "start": item[0], "stop": item[1], "title": title,
        "sourceType": ("synthetic" if source_key.startswith("synthetic:")
                       else "panel" if source_key.startswith("panel:") else "epgshare"),
        "categories": categories,
        **details,
    }
    if item[3]:
        result["subtitle"] = str(item[3])
    if item[4]:
        result["description"] = str(item[4])
    return result


def write_metadata_json(
    *,
    destination: Path,
    rows: Sequence[MappingRow],
    connection: sqlite3.Connection,
    generated_at: int,
    mapping_sha256: str,
    icon_overrides: IconOverrides,
    names_read_at: int | None = None,
) -> dict[str, Any]:
    # Public metadata follows the same approval boundary as schedule output.
    # `enabled` alone is not approval: REVIEW/ignored rows and Server 1 native
    # panel placeholders must remain private even if a Sheet checkbox is set by
    # mistake.
    published_rows = sorted(
        (row for row in rows if row.runtime_eligible),
        key=lambda item: stream_sort_key(item.stream_id),
    )
    temporary, raw, compressed, output = deterministic_gzip_text(destination)
    eligible_count = 0
    try:
        output.write("{")
        output.write('"schemaVersion":1')
        output.write(',"metadataVersion":1')
        output.write(',"serverId":' + json_compact(rows[0].server_id))
        output.write(',"serverLabel":' + json_compact(rows[0].server_label))
        output.write(',"generatedAt":' + str(int(generated_at)))
        if names_read_at is not None:
            # The names below are the provider's names of this moment. SKytv reads
            # an event from a channel's name when it has a newer one.
            output.write(',"namesReadAt":' + str(int(names_read_at)))
        output.write(',"mappingSha256":' + json_compact(mapping_sha256))
        output.write(
            ',"filterSemantics":'
            + json_compact(
                {
                    "dimensions": "AND",
                    "valuesWithinDimension": "OR",
                    "unknownMatchesSpecific": False,
                    "parentalExclusionRunsFirst": True,
                    "minimumRecommendedConfidence": 0.70,
                    "requiredDimensionsMustBeEligible": True,
                }
            )
        )
        output.write(',"streamMetadata":{')
        for index, row in enumerate(published_rows):
            if index:
                output.write(",")
            metadata = metadata_dict(row.metadata)
            eligible_dimensions = personalization_dimensions(row.metadata)
            personalization_eligible = (
                row.metadata.status in {"approved", "auto"}
                and row.metadata.confidence >= 0.70
                and bool(eligible_dimensions)
            )
            if personalization_eligible:
                eligible_count += 1
            logo = found_row_icon(row, connection, icon_overrides, spare=False)
            spare_notes, spare_url = ("", "") if logo else spare_logo(row, icon_overrides)
            logo = logo or spare_url
            payload = {
                "channelName": row.channel_name,
                "canonicalName": row.canonical_name,
                "guideMode": (
                    "synthetic"
                    if row.uses_local_synthetic
                    else ("panel" if row.effective_source == "panel" else "epgshare")
                ),
                "providerCategory": row.listed_category or row.category_name,
                "categoryId": row.category_id,
                "channelNumber": row.channel_number,
                "sortPriority": row.sort_priority,
                "logoUrl": published_logo(logo, icon_overrides),
                "enabled": row.enabled,
                "personalizationEligible": personalization_eligible,
                "personalizationEligibleDimensions": eligible_dimensions,
                **metadata,
            }
            if row.display_name and row.display_name != row.channel_name:
                payload["displayName"] = row.display_name
            if row.runtime_synthetic_reason:
                payload["guideFallbackReason"] = row.runtime_synthetic_reason
            if row.channel_group:
                payload["channelGroup"] = row.channel_group
            if row.metadata_evidence:
                payload["metadataEvidence"] = row.metadata_evidence
            _source_name, source_icon = source_channel_info(connection, row.source_key, row.schedule_channel_key)
            configured_url, configured_notes = configured_icon(icon_overrides, row, with_notes=True)
            network_notes, network_url = network_logo(row, icon_overrides)
            listed_channel, listed_url = listed_logo(row, icon_overrides)
            payload["logoProvenance"] = logo_provenance(
                logo, mapping_url=row.logo_url,
                override_notes=(configured_notes if configured_url == logo else
                                network_notes if network_url == logo else
                                f"REGISTRY_LOGO: {listed_channel}" if listed_url == logo else spare_notes),
                source_icon=source_icon,
                verification=getattr(icon_overrides, "verification", {}),
                shared_mapping_icon=shared_mapping_logo(row, icon_overrides),
                provider_icon=provider_stream_logo(row, icon_overrides),
            )
            output.write(json_compact(row.stream_id) + ":" + json_compact(payload))
        output.write("}}")
        finish_deterministic_gzip(
            destination, temporary, raw, compressed, output
        )
    except Exception:
        try:
            output.close()
        finally:
            temporary.unlink(missing_ok=True)
        raise
    return {
        "metadataStreams": len(published_rows),
        "personalizationEligibleStreams": eligible_count,
        "reviewStreams": sum(
            1
            for row in published_rows
            if row.metadata.status in {"review", "unknown"}
            or row.metadata.confidence < 0.70
        ),
    }


def personalization_dimensions(metadata: ChannelMetadata) -> list[str]:
    """Return confidently usable discovery dimensions for one channel.

    This deliberately does not require genre in order to expose a known
    language or region.  Every requested app filter still has to match its own
    concrete value, so a Punjabi-only preference can include a channel whose
    genre awaits review, while Punjabi + religion cannot.
    """
    dimensions: list[str] = []
    if metadata.region != "unknown":
        dimensions.append("region")
    if metadata.countries:
        dimensions.append("countries")
    if any(value not in {"und", "mul"} for value in metadata.languages):
        dimensions.append("languages")
    if metadata.genre != "unknown":
        dimensions.append("genre")
    if metadata.subgenres:
        dimensions.append("subgenres")
    if metadata.sports:
        dimensions.append("sports")
    if metadata.religions:
        dimensions.append("religions")
    if metadata.audiences:
        dimensions.append("audiences")
    if metadata.channel_role != "unknown":
        dimensions.append("channelRole")
    if metadata.tags:
        dimensions.append("tags")
    return dimensions


def validate_gzip(path: Path) -> None:
    try:
        with gzip.open(path, "rb") as handle:
            for _chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
                pass
    except (gzip.BadGzipFile, EOFError, OSError) as exc:
        raise BuildError(f"Generated gzip failed validation: {path.name}") from exc


def validate_xmltv(path: Path) -> dict[str, int]:
    reject_unsafe_xml_prefix(path)
    channel_ids: set[str] = set()
    programme_channels: set[str] = set()
    duplicate_channels: set[str] = set()
    programmes = 0
    root_name = ""
    try:
        with open_limited_xml(path, MAX_SOURCE_EXPANDED_BYTES) as source:
            context = etree.iterparse(
                source,
                events=("start", "end"),
                recover=False,
                huge_tree=False,
                load_dtd=False,
                no_network=True,
                resolve_entities=False,
                remove_comments=True,
                remove_pis=True,
            )
            for event, element in context:
                if event == "start" and not root_name:
                    root_name = local_name(element.tag)
                    reject_parsed_doctype(element)
                    continue
                if event != "end":
                    continue
                name = local_name(element.tag)
                if name == "channel":
                    channel_id = clean_identifier(element.get("id") or "", 300)
                    if channel_id in channel_ids:
                        duplicate_channels.add(channel_id)
                    channel_ids.add(channel_id)
                    release_top_level(element)
                elif name == "programme":
                    programmes += 1
                    channel_id = clean_identifier(element.get("channel") or "", 300)
                    programme_channels.add(channel_id)
                    start = parse_xmltv_time(element.get("start"))
                    stop = parse_xmltv_time(element.get("stop"))
                    if start is None or stop is None or stop <= start:
                        raise BuildError("Generated XMLTV contains invalid programme times.")
                    if not preferred_child_text(element, "title"):
                        raise BuildError("Generated XMLTV contains a blank programme title.")
                    release_top_level(element)
            del context
    except etree.XMLSyntaxError as exc:
        raise BuildError("Generated XMLTV is malformed.") from exc
    undeclared = programme_channels - channel_ids
    if root_name != "tv" or not channel_ids or not programmes:
        raise BuildError("Generated XMLTV has no usable channel/programme data.")
    if duplicate_channels:
        raise BuildError("Generated XMLTV contains duplicate channel IDs.")
    if undeclared:
        raise BuildError("Generated XMLTV programmes reference undeclared channels.")
    return {
        "channels": len(channel_ids),
        "programmeRows": programmes,
        "programmeChannelIds": len(programme_channels),
        "duplicateChannelIds": 0,
        "undeclaredProgrammeChannels": 0,
    }


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def write_csv(path: Path, headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(
            [spreadsheet_safe_cell(value) for value in row]
            for row in rows
        )
    os.replace(temporary, path)


def write_server_reports(
    *,
    report_dir: Path,
    rows: Sequence[MappingRow],
    connection: sqlite3.Connection,
    schedule_stats: Mapping[tuple[str, str], ScheduleStats],
    conflicts: Sequence[Mapping[str, str]],
) -> dict[str, int]:
    missing_rows: list[list[Any]] = []
    for row in rows:
        if not row.runtime_eligible:
            continue
        stats = schedule_stats.get((row.source_key, row.schedule_channel_key))
        if stats is None or stats.programme_rows == 0:
            channel_found = connection.execute(
                "SELECT 1 FROM channels WHERE source_key = ? AND channel_key = ?",
                (row.source_key, row.schedule_channel_key),
            ).fetchone() is not None
            missing_rows.append(
                [
                    row.stream_id,
                    row.channel_name,
                    row.epg_id,
                    row.requested_source,
                    row.effective_source,
                    "yes" if channel_found else "no",
                    row.action,
                    "No retained programme rows",
                ]
            )
    write_csv(
        report_dir / f"{rows[0].server_id}_missing_epg_ids.csv",
        (
            "stream_id", "channel_name", "epg_id", "requested_source",
            "effective_source", "channel_found", "action", "reason",
        ),
        missing_rows,
    )
    review_rows = [
        row
        for row in rows
        if row.runtime_eligible
        and (
            row.metadata.status in {"review", "unknown"}
            or row.metadata.confidence < 0.70
        )
    ]
    write_csv(
        report_dir / f"{rows[0].server_id}_metadata_review.csv",
        (
            "stream_id", "channel_name", "category_name", "region_code",
            "genre", "primary_language", "sport_codes", "religion_codes",
            "metadata_status", "metadata_confidence",
        ),
        (
            (
                row.stream_id,
                row.channel_name,
                row.category_name,
                row.metadata.region,
                row.metadata.genre,
                row.metadata.primary_language,
                "|".join(row.metadata.sports),
                "|".join(row.metadata.religions),
                row.metadata.status,
                row.metadata.confidence,
            )
            for row in review_rows
        ),
    )
    write_csv(
        report_dir / f"{rows[0].server_id}_xmltv_id_conflicts.csv",
        (
            "channel_id", "kept_source", "kept_epg_id", "discarded_source",
            "discarded_epg_id", "resolution",
        ),
        (
            (
                item.get("channel_id", ""),
                item.get("kept_source", ""),
                item.get("kept_epg_id", ""),
                item.get("discarded_source", ""),
                item.get("discarded_epg_id", ""),
                item.get("resolution", ""),
            )
            for item in conflicts
        ),
    )
    return {
        "missingScheduleRows": len(missing_rows),
        "metadataReviewRows": len(review_rows),
        "xmltvIdConflicts": len(conflicts),
    }


def server_mapping_sha256(rows: Sequence[MappingRow]) -> str:
    return canonical_mapping_sha256(list(rows))


def _guide_coverage_percent(count: int, denominator: int) -> float:
    if int(denominator) <= 0:
        return 0.0
    return round(int(count) * 100.0 / int(denominator), 2)


def _guide_coverage_payload(
    *,
    scope: str,
    denominators: Mapping[str, int],
    counts: Mapping[str, int],
    synthetic_classes: Mapping[str, int],
    all_programme_streams_loaded: bool,
    server_1_external_panel_forbidden: bool,
) -> dict[str, Any]:
    """Render and enforce the all-row guide-coverage accounting contract."""

    literal_rows = int(denominators["literalLoadedMappingRows"])
    channel_rows = int(
        denominators["channelRowsExcludingIgnoredNonChannels"]
    )
    actionable_rows = int(
        denominators["actionableNonQuarantinedRows"]
    )
    values = {key: int(value) for key, value in counts.items()}
    classes = {
        key: int(synthetic_classes.get(key, 0))
        for key in _SYNTHETIC_PROGRAMME_CLASSES
    }

    reconciliation = {
        "realSourcesEqualRealGuide": (
            values["verifiedEpgShareReal"] + values["nativePanelReal"]
            == values["realGuide"]
        ),
        "realPlusSyntheticEqualsUsefulGuide": (
            values["realGuide"] + values["localSynthetic"]
            == values["usefulGuide"]
        ),
        "exclusiveOutcomesEqualLiteralLoadedRows": (
            values["usefulGuide"]
            + values["ignoredNonChannel"]
            + values["uncovered"]
            == literal_rows
        ),
        "usefulPlusUncoveredEqualsChannelRows": (
            values["usefulGuide"] + values["uncovered"] == channel_rows
        ),
        "usefulPlusActionableUncoveredEqualsActionableRows": (
            values["usefulGuide"] + values["actionableUncovered"]
            == actionable_rows
        ),
        "uncoveredBreakdownEqualsUncovered": (
            values["quarantinedReview"]
            + values["disabledReview"]
            + values["otherUncovered"]
            == values["uncovered"]
        ),
        "syntheticClassesEqualLocalSynthetic": (
            sum(classes.values()) == values["localSynthetic"]
        ),
        "allProgrammeStreamsLoaded": bool(all_programme_streams_loaded),
        "server1ExternalPanelForbidden": bool(
            server_1_external_panel_forbidden
        ),
    }
    failed = [key for key, passed in reconciliation.items() if not passed]
    if failed:
        raise BuildError(
            "Guide coverage reconciliation failed: " + ", ".join(failed)
        )

    literal_keys = (
        "verifiedEpgShareReal",
        "nativePanelReal",
        "localSynthetic",
        "realGuide",
        "usefulGuide",
        "ignoredNonChannel",
        "uncovered",
        "quarantinedReview",
        "disabledReview",
        "otherUncovered",
    )
    channel_keys = tuple(
        key for key in literal_keys if key != "ignoredNonChannel"
    )
    actionable_counts = {
        key: values[key]
        for key in (
            "verifiedEpgShareReal",
            "nativePanelReal",
            "localSynthetic",
            "realGuide",
            "usefulGuide",
        )
    }
    actionable_counts["uncovered"] = values["actionableUncovered"]

    return {
        "schemaVersion": 1,
        "scope": clean_text(scope, 80) or "server",
        "countUnit": "mappingRowsWithUniqueServerStreamIds",
        "coverageBasis": "ACTUAL_RETAINED_PROGRAMME_ROWS",
        "outcomeDefinitions": {
            "verifiedEpgShareReal": (
                "Eligible EPGShare mapping with at least one retained, "
                "externally sourced programme row."
            ),
            "nativePanelReal": (
                "Eligible native-panel mapping with at least one retained, "
                "externally sourced programme row."
            ),
            "localSynthetic": (
                "Eligible local generated guide with at least one retained row; "
                "the cleaned channel-name class is disclosed in "
                "localSyntheticClasses."
            ),
            "ignoredNonChannel": "Ignored non-channel rows, including presentation-only group headers.",
            "uncovered": (
                "Non-ignored channel row with no retained programme rows."
            ),
        },
        "denominatorDefinitions": {
            "literalLoadedMappingRows": "Every loaded mapping row.",
            "channelRowsExcludingIgnoredNonChannels": (
                "Loaded rows except rows explicitly marked IGNORE."
            ),
            "actionableNonQuarantinedRows": (
                "Rows eligible for runtime publication: enabled, active action, "
                "non-empty EPG ID, and not source-policy blocked."
            ),
        },
        "denominators": {
            "literalLoadedMappingRows": literal_rows,
            "channelRowsExcludingIgnoredNonChannels": channel_rows,
            "actionableNonQuarantinedRows": actionable_rows,
        },
        "counts": values,
        "percentages": {
            "ofLiteralLoadedMappingRows": {
                key: _guide_coverage_percent(values[key], literal_rows)
                for key in literal_keys
            },
            "ofChannelRowsExcludingIgnoredNonChannels": {
                key: _guide_coverage_percent(values[key], channel_rows)
                for key in channel_keys
            },
            "ofActionableNonQuarantinedRows": {
                key: _guide_coverage_percent(value, actionable_rows)
                for key, value in actionable_counts.items()
            },
        },
        "localSyntheticClasses": {
            key: {
                "count": classes[key],
                "percentOfLocalSynthetic": _guide_coverage_percent(
                    classes[key], values["localSynthetic"]
                ),
            }
            for key in _SYNTHETIC_PROGRAMME_CLASSES
        },
        "reconciliation": reconciliation,
    }


def build_guide_coverage(
    rows: Sequence[MappingRow],
    streams_with_programmes: set[str],
    *,
    scope: str,
) -> dict[str, Any]:
    """Account for every loaded mapping row in mutually exclusive outcomes."""

    row_by_stream: dict[str, MappingRow] = {}
    for row in rows:
        if row.stream_id in row_by_stream:
            raise BuildError(
                f"Guide coverage received duplicate stream ID {row.stream_id!r}."
            )
        row_by_stream[row.stream_id] = row
    programme_streams = {str(value) for value in streams_with_programmes}
    missing_streams = sorted(
        programme_streams - set(row_by_stream), key=stream_sort_key
    )
    if missing_streams:
        raise BuildError(
            "Guide coverage received programme streams absent from the loaded "
            "mapping: " + ", ".join(missing_streams[:10])
        )

    verified_epgshare = 0
    native_panel = 0
    local_synthetic = 0
    ignored_non_channel = 0
    quarantined_review = 0
    disabled_review = 0
    other_uncovered = 0
    synthetic_classes: Counter[str] = Counter()

    for row in rows:
        if row.runtime_synthetic_reason == GROUP_HEADER_RUNTIME_REASON:
            ignored_non_channel += 1
            continue
        if row.stream_id in programme_streams:
            if not row.runtime_eligible:
                raise BuildError(
                    "Guide coverage found programmes on an ineligible mapping "
                    f"row: {row.server_id}/{row.stream_id}."
                )
            if row.uses_local_synthetic:
                local_synthetic += 1
                synthetic_classes[synthetic_programme_classification(row)] += 1
            elif row.effective_source == "panel":
                native_panel += 1
            elif row.effective_source == "epgshare01":
                verified_epgshare += 1
            else:
                raise BuildError(
                    "Guide coverage cannot classify programme source for "
                    f"{row.server_id}/{row.stream_id}."
                )
            continue

        if row.action.upper() == "IGNORE":
            ignored_non_channel += 1
        elif row.reason == EFFECTIVE_QUARANTINE_REASON:
            quarantined_review += 1
        elif row.action.upper() == "REVIEW" and not row.enabled:
            disabled_review += 1
        else:
            other_uncovered += 1

    useful = verified_epgshare + native_panel + local_synthetic
    real = verified_epgshare + native_panel
    uncovered = quarantined_review + disabled_review + other_uncovered
    actionable_rows = sum(
        1 for row in rows if row.runtime_eligible
        and row.runtime_synthetic_reason != GROUP_HEADER_RUNTIME_REASON
    )
    actionable_uncovered = sum(
        1
        for row in rows
        if row.runtime_eligible and row.stream_id not in programme_streams
        and row.runtime_synthetic_reason != GROUP_HEADER_RUNTIME_REASON
    )
    denominators = {
        "literalLoadedMappingRows": len(rows),
        "channelRowsExcludingIgnoredNonChannels": (
            len(rows) - ignored_non_channel
        ),
        "actionableNonQuarantinedRows": actionable_rows,
    }
    counts = {
        "verifiedEpgShareReal": verified_epgshare,
        "nativePanelReal": native_panel,
        "localSynthetic": local_synthetic,
        "realGuide": real,
        "usefulGuide": useful,
        "ignoredNonChannel": ignored_non_channel,
        "uncovered": uncovered,
        "quarantinedReview": quarantined_review,
        "disabledReview": disabled_review,
        "otherUncovered": other_uncovered,
        "actionableUncovered": actionable_uncovered,
    }
    server_1_panel_forbidden = all(
        row.server_id != "server_1" or row.effective_source != "panel"
        for row in rows
    ) and all(
        row.server_id != "server_1"
        or row.requested_source != "panel"
        or row.stream_id not in programme_streams
        for row in rows
    )
    return _guide_coverage_payload(
        scope=scope,
        denominators=denominators,
        counts=counts,
        synthetic_classes=synthetic_classes,
        all_programme_streams_loaded=not missing_streams,
        server_1_external_panel_forbidden=server_1_panel_forbidden,
    )


def aggregate_guide_coverage(
    summaries: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Sum reconciled per-server coverage without losing denominator meaning."""

    denominator_keys = (
        "literalLoadedMappingRows",
        "channelRowsExcludingIgnoredNonChannels",
        "actionableNonQuarantinedRows",
    )
    count_keys = (
        "verifiedEpgShareReal",
        "nativePanelReal",
        "localSynthetic",
        "realGuide",
        "usefulGuide",
        "ignoredNonChannel",
        "uncovered",
        "quarantinedReview",
        "disabledReview",
        "otherUncovered",
        "actionableUncovered",
    )
    denominators = {
        key: sum(
            int(summary["denominators"][key]) for summary in summaries
        )
        for key in denominator_keys
    }
    counts = {
        key: sum(int(summary["counts"][key]) for summary in summaries)
        for key in count_keys
    }
    synthetic_classes = {
        key: sum(
            int(summary["localSyntheticClasses"][key]["count"])
            for summary in summaries
        )
        for key in _SYNTHETIC_PROGRAMME_CLASSES
    }
    return _guide_coverage_payload(
        scope="global",
        denominators=denominators,
        counts=counts,
        synthetic_classes=synthetic_classes,
        all_programme_streams_loaded=all(
            bool(summary["reconciliation"]["allProgrammeStreamsLoaded"])
            for summary in summaries
        ),
        server_1_external_panel_forbidden=all(
            bool(summary["reconciliation"]["server1ExternalPanelForbidden"])
            for summary in summaries
        ),
    )


def build_future_programme_coverage(
    rows: Sequence[MappingRow],
    schedule_stats: Mapping[tuple[str, str], ScheduleStats],
    *, now_epoch: int, minimum_future_seconds: int = 6 * 3600,
) -> dict[str, Any]:
    """Disclose future source rows separately from generated placeholders.

    A retained external row is schedule availability evidence, not an assertion
    of title or channel-match accuracy. The horizon is an endpoint measurement;
    it does not imply a continuous or gap-free schedule.
    """
    buckets: dict[str, dict[str, Any]] = {
        key: {"mappedStreams": 0, "streamsWithFutureProgrammes": 0,
              "streamsReachingMinimumHorizon": 0, "latestStop": None,
              "latestStopUtc": None}
        for key in ("epgshare", "nativePanel", "localSynthetic")
    }
    for row in rows:
        if not row.runtime_eligible or row.runtime_synthetic_reason == GROUP_HEADER_RUNTIME_REASON:
            continue
        source = ("localSynthetic" if row.uses_local_synthetic else
                  "nativePanel" if row.effective_source == "panel" else "epgshare")
        bucket = buckets[source]
        bucket["mappedStreams"] += 1
        stats = schedule_stats.get((row.source_key, row.schedule_channel_key))
        if not stats or not stats.future_rows or stats.latest_future_stop <= now_epoch:
            continue
        bucket["streamsWithFutureProgrammes"] += 1
        if stats.latest_future_stop >= now_epoch + minimum_future_seconds:
            bucket["streamsReachingMinimumHorizon"] += 1
        bucket["latestStop"] = max(bucket["latestStop"] or 0, stats.latest_future_stop)
        bucket["latestStopUtc"] = utc_iso(bucket["latestStop"])
    real_sources = [buckets["epgshare"], buckets["nativePanel"]]
    real_latest_stop = max((item["latestStop"] or 0 for item in real_sources), default=0)
    eligible = sum(item["mappedStreams"] for item in buckets.values())
    real_future = sum(item["streamsWithFutureProgrammes"] for item in real_sources)
    return {
        "schemaVersion": 1,
        "measuredAt": int(now_epoch),
        "measuredAtUtc": utc_iso(now_epoch),
        "countUnit": "mappingRowsWithUniqueServerStreamIds",
        "basis": "RETAINED_ROWS_WITH_STOP_AFTER_GENERATION_TIME",
        "horizonMeaning": "LATEST_STOP_ENDPOINT_NOT_CONTINUOUS_COVERAGE_OR_MATCH_ACCURACY",
        "minimumFutureSeconds": int(minimum_future_seconds),
        "eligibleStreams": eligible,
        "realStreamsWithFutureProgrammes": real_future,
        "realStreamsReachingMinimumHorizon": sum(
            item["streamsReachingMinimumHorizon"] for item in real_sources
        ),
        "realFutureCoveragePercent": _guide_coverage_percent(real_future, eligible),
        "realLatestStop": real_latest_stop or None,
        "realLatestStopUtc": utc_iso(real_latest_stop) if real_latest_stop else None,
        "sources": buckets,
    }


def read_inventory_availability(summary_path: Path | None) -> dict[str, Any]:
    """Publish availability enums/counts only; never copy provider diagnostics."""
    if summary_path is None:
        return {"status": "not_provided", "checkedServers": [], "unavailableServers": []}
    try:
        if summary_path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError("oversized summary")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        servers = summary["servers"]
        failures = summary["provider_failures"]
        if not isinstance(servers, dict) or not isinstance(failures, dict):
            raise ValueError("invalid availability fields")
        if set(servers) - set(DEFAULT_SERVERS) or set(failures) - set(DEFAULT_SERVERS):
            raise ValueError("unknown server identity")
        if not (servers or failures) or set(servers) & set(failures):
            raise ValueError("inconsistent availability fields")
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
        raise BuildError("Inventory summary has invalid availability data.") from exc
    return {
        "status": "partial" if failures else "ok",
        "checkedServers": sorted(servers),
        "unavailableServers": sorted(failures),
    }


def listings_anywhere(connection: sqlite3.Connection) -> Callable[[], sqlite3.Connection]:
    """The listings for work that runs side by side: each process opens their file once for itself, only to read."""
    connection.commit()
    path, here = connection.execute("PRAGMA database_list").fetchone()[2], os.getpid()

    @lru_cache(maxsize=None)
    def opened(_process: int) -> sqlite3.Connection:
        return sqlite3.connect(f"{Path(path).as_uri()}?mode=ro&immutable=1", uri=True)

    return lambda: connection if os.getpid() == here else opened(os.getpid())


def build_servers(
    server_ids: Sequence[str], *, rows: Sequence[MappingRow], connection: sqlite3.Connection, **details: Any,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Write the files of several servers, and return the manifests of each: TiviMate's and the app's.

    A large file takes half a minute and there are seven for every server. So they are written at the same time, by
    processes that open the listings themselves.
    """
    builds = [_build_server(server_id=server_id, rows=rows, connection=connection, **details) for server_id in server_ids]
    files = [file for same_kind in zip(*map(next, builds)) for file in same_kind]
    listings = listings_anywhere(connection)
    written = side_by_side(lambda file: file(listings()), files, worth_it=len(rows) >= MANY_CHANNELS)
    manifests = []
    for place, build in enumerate(builds):
        try:
            build.send(written[place::len(builds)])
        except StopIteration as finished:
            manifests.append(finished.value)
    return manifests


def _build_server(
    *,
    server_id: str,
    rows: Sequence[MappingRow],
    connection: sqlite3.Connection,
    schedule_stats: Mapping[tuple[str, str], ScheduleStats],
    staging_public: Path,
    generated_at: int,
    xml_window_start: int,
    app_window_start: int,
    app_window_end: int,
    icon_overrides: IconOverrides,
    source_provenance: Mapping[str, Any],
    minimum_coverage: float,
    provider_links: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
    names_read_at: Mapping[str, int] | None = None,
    listed_games: Sequence["live_sports_feed.Candidate"] | None = None,
) -> Generator[tuple[Callable[[sqlite3.Connection], Any], ...], Sequence[Any], tuple[dict[str, Any], dict[str, Any]]]:
    """Yields what writes the server's files, the slowest first, and is sent what each of them returned."""
    server_rows = [row for row in rows if row.server_id == server_id]
    if not server_rows:
        raise BuildError(f"No mapping rows found for {server_id}.")
    if server_id == "server_1" and any(
        row.effective_source == "panel" for row in server_rows
    ):
        raise BuildError("Internal policy violation: Server 1 resolved to panel EPG.")

    entries, streams_with_programmes, conflicts = build_xml_entries(
        rows=server_rows,
        connection=connection,
        schedule_stats=schedule_stats,
        icon_overrides=icon_overrides,
    )
    guide_coverage = build_guide_coverage(
        server_rows,
        streams_with_programmes,
        scope=server_id,
    )
    future_coverage = build_future_programme_coverage(
        server_rows, schedule_stats, now_epoch=generated_at
    )
    written_entries = tivimate_entries.one_entry_per_guide(
        entries, playlist_channels(server_rows, provider_links or {}))
    app_window_end = app_window_that_fits(
        server_rows, connection, window_start=app_window_start, window_end=app_window_end)
    mapping_sha = server_mapping_sha256(server_rows)
    xml_path = staging_public / "epg" / f"{server_id}_tivimate.xml.gz"
    app_path = staging_public / "EPG" / f"{server_id}_epg.json.gz"
    rich_app_path = staging_public / "EPG" / f"{server_id}_epg_v2.json.gz"
    metadata_path = staging_public / "EPG" / f"{server_id}_metadata.json.gz"
    report_dir = staging_public / "reports" / server_id

    def xmltv(listings: sqlite3.Connection) -> tuple[dict[str, int], dict[str, int]]:
        result = write_tivimate_xmltv(
            destination=xml_path,
            entries=written_entries,
            connection=listings,
            window_start=xml_window_start,
        )
        validation = validate_xmltv(xml_path)
        validate_gzip(xml_path)
        return result, validation

    def app_epg(path: Path, schema_version: int, listings: sqlite3.Connection) -> dict[str, Any]:
        result = write_app_epg(
            destination=path,
            rows=server_rows,
            connection=listings,
            generated_at=generated_at,
            window_start=app_window_start,
            window_end=app_window_end,
            icon_overrides=icon_overrides,
            schema_version=schema_version,
        )
        validate_gzip(path)
        return result

    def metadata(listings: sqlite3.Connection) -> dict[str, Any]:
        result = write_metadata_json(
            destination=metadata_path,
            rows=server_rows,
            connection=listings,
            generated_at=generated_at,
            mapping_sha256=mapping_sha,
            icon_overrides=icon_overrides,
            names_read_at=(names_read_at or {}).get(server_id),
        )
        validate_gzip(metadata_path)
        return result

    def live_sports(listings: sqlite3.Connection) -> dict[str, Any]:
        return write_live_sports_feed(
            destination=staging_public / "EPG" / f"{server_id}_live_sports.json",
            server_id=server_id,
            candidates=(
                collect_live_sports_candidates(rows=rows, connection=listings, generated_at=generated_at)
                if listed_games is None else listed_games
            ),
            generated_at=generated_at,
        )

    def links(_listings: sqlite3.Connection) -> dict[str, Any]:
        link_health, link_records = tivimate_guide_health.build_guide_link_health(
            rows=server_rows, entries=tivimate_entries.found_in(written_entries), schedule_stats=schedule_stats,
            generated_at=generated_at, provider_links=provider_links,
        )
        write_json(report_dir / f"{server_id}_guide_link_health.json", link_health)
        write_csv(
            report_dir / f"{server_id}_guide_link_health.csv",
            tivimate_guide_health.CSV_HEADERS, tivimate_guide_health.csv_rows(
                record for record in link_records if record["runtime_eligible"]
            ),
        )
        return link_health

    def reports(listings: sqlite3.Connection) -> dict[str, int]:
        return write_server_reports(
            report_dir=report_dir,
            rows=server_rows,
            connection=listings,
            schedule_stats=schedule_stats,
            conflicts=conflicts,
        )

    (
        (xml_result, xml_validation), rich_app_result, app_result, metadata_result, live_sports_result, link_health,
        report_counts,
    ) = yield (
        xmltv, partial(app_epg, rich_app_path, RICH_APP_SCHEMA_VERSION), partial(app_epg, app_path, APP_SCHEMA_VERSION),
        metadata, live_sports, links, reports,
    )
    if any(rich_app_result[key] != app_result[key] for key in app_result):
        raise BuildError("Rich and legacy app EPG coverage/counts do not agree.")

    if app_result["coveragePercent"] < float(minimum_coverage):
        raise BuildError(
            f"{server_id} coverage {app_result['coveragePercent']:.2f}% is below "
            f"the configured {float(minimum_coverage):.2f}% gate."
        )

    mapped_rows = [row for row in server_rows if row.runtime_eligible]
    coverage_rows = [row for row in mapped_rows
                     if row.runtime_synthetic_reason != GROUP_HEADER_RUNTIME_REASON]
    coverage_streams = sum(
        1 for row in coverage_rows if row.stream_id in streams_with_programmes
    )
    quarantined_server_1_panel_rows = sum(
        1
        for row in server_rows
        if row.source_policy_blocked
    )
    conflicting_slots = sum(
        schedule_stats.get((row.source_key, row.schedule_channel_key), ScheduleStats(0, 0, 0, 0, 0, 0)).conflicting_slots
        for row in {
            (item.source_key, item.schedule_channel_key): item for item in mapped_rows
        }.values()
    )
    overlapping_rows = sum(
        schedule_stats.get(
            (row.source_key, row.schedule_channel_key),
            ScheduleStats(0, 0, 0, 0, 0, 0),
        ).overlapping_rows
        for row in {
            (item.source_key, item.schedule_channel_key): item for item in mapped_rows
        }.values()
    )
    native_panel_used = any(
        row.effective_source == "panel" and not row.uses_local_synthetic
        for row in mapped_rows
    )
    dummy_guide_streams = sum(
        1 for row in mapped_rows if row.requested_source == "dummy"
    )
    panel_outage_synthetic_streams = sum(
        1
        for row in mapped_rows
        if row.runtime_synthetic_reason == "nativePanelUnavailable"
    )
    provider_event_synthetic_streams = sum(
        1
        for row in mapped_rows
        if row.runtime_synthetic_reason == PROVIDER_EVENT_RUNTIME_REASON
    )
    withheld_guide_streams = sum(
        1
        for row in mapped_rows
        if row.runtime_synthetic_reason in WITHHELD_GUIDE_REASONS
    )
    synthetic_guide_streams = (
        dummy_guide_streams
        + panel_outage_synthetic_streams
        + provider_event_synthetic_streams
        + withheld_guide_streams
    )
    source_policy = (
        (
            "EPGSHARE_ALL_PLUS_CHANNEL_DERIVED"
            if synthetic_guide_streams
            else "EPGSHARE_ALL_ONLY"
        )
        if server_id == "server_1"
        else (
            "MAPPING_SELECTED_PLUS_CHANNEL_DERIVED"
            if synthetic_guide_streams
            else "MAPPING_SELECTED"
        )
    )
    used_source_keys = {row.source_key for row in mapped_rows}
    server_source_provenance = {
        key: value
        for key, value in source_provenance.items()
        if key in used_source_keys
    }
    if "synthetic" in source_provenance and any(
        row.runtime_eligible and row.uses_local_synthetic
        for row in server_rows
    ):
        server_source_provenance["synthetic"] = source_provenance["synthetic"]
    if "tvmazeProgrammeDetails" in source_provenance:
        # Build-wide aggregate counts and the CC BY-SA attribution only.
        server_source_provenance["tvmazeProgrammeDetails"] = (
            source_provenance["tvmazeProgrammeDetails"]
        )
    unavailable_panel_key = f"panel:{server_id}"
    if (
        panel_outage_synthetic_streams
        and unavailable_panel_key in source_provenance
    ):
        server_source_provenance[unavailable_panel_key] = (
            source_provenance[unavailable_panel_key]
        )
    unique_schedule_keys = {
        (row.source_key, row.schedule_channel_key) for row in mapped_rows
    }
    downloaded_schedule_keys = {
        key for key in unique_schedule_keys if not key[0].startswith("synthetic:")
    }
    generated_schedule_keys = unique_schedule_keys - downloaded_schedule_keys
    schedules_with_programmes = sum(
        1
        for key in unique_schedule_keys
        if schedule_stats.get(key) is not None
        and schedule_stats[key].programme_rows > 0
    )
    epgshare_feed_labels = sorted(
        {
            row.epg_feed or "ALL_SOURCES1"
            for row in mapped_rows
            if row.source_key == "epgshare01"
            and not row.uses_local_synthetic
        },
        key=lambda value: (value.casefold(), value),
    )
    refresh_plan = {
        "recommendedRefreshAt": utc_iso(generated_at + 24 * 3600),
        "policy": "DAILY_WORKFLOW_SCHEDULE",
    }
    manifest = {
        "schemaVersion": 2,
        "format": "XMLTV",
        "targetApp": "TiviMate",
        "guideLinkHealth": {
            "summaryFile": f"{server_id}_guide_link_health.json",
            "channelsFile": f"{server_id}_guide_link_health.csv",
            "summary": link_health,
        },
        "builderVersion": PIPELINE_VERSION,
        "builderBuildId": PIPELINE_BUILD_ID,
        "serverId": server_id,
        "generatedAt": generated_at,
        "generatedAtIso": utc_iso(generated_at),
        "windowStart": xml_window_start,
        "windowStartIso": utc_iso(xml_window_start),
        "pastDaysRetained": round(
            (generated_at - xml_window_start) / 86400, 3
        ),
        "futurePolicy": "ALL_AVAILABLE_FROM_COMBINED_SOURCE",
        "windowEnd": None,
        "mappingSha256": mapping_sha,
        "sourcePolicy": source_policy,
        "nativePanelXmltvUsed": native_panel_used,
        "logoPolicy": LOGO_POLICY,
        "panelSourceIconsUsed": False,
        "combinedSourceDummyGuideStreams": dummy_guide_streams,
        "nativePanelUnavailableSyntheticStreams": (
            panel_outage_synthetic_streams
        ),
        "providerEventInventorySyntheticStreams": (
            provider_event_synthetic_streams
        ),
        "syntheticGuidePolicy": (
            server_source_provenance.get("synthetic", {}).get("titlePolicy", "")
        ),
        "syntheticGuideBlockHours": (
            server_source_provenance.get("synthetic", {}).get("blockHours")
        ),
        "syntheticEventWindowHours": (
            server_source_provenance.get("synthetic", {}).get("eventWindowHours")
        ),
        "server1LegacyPanelRowsQuarantined": quarantined_server_1_panel_rows,
        "dataFile": xml_path.name,
        "dataSha256": sha256_file(xml_path),
        "compressedBytes": xml_path.stat().st_size,
        "mappedStreams": len(mapped_rows),
        "mappedStreamsWithProgrammes": len(streams_with_programmes),
        "groupHeaderStreams": len(mapped_rows) - len(coverage_rows),
        "coverageEligibleStreams": len(coverage_rows),
        "coverageStreamsWithProgrammes": coverage_streams,
        "coverageBasis": "CHANNELS_EXCLUDING_GROUP_HEADERS",
        "mappingProgrammeCoveragePercent": round(
            coverage_streams * 100.0 / max(1, len(coverage_rows)), 2
        ),
        "guideCoverage": guide_coverage,
        "futureProgrammeCoverage": future_coverage,
        "xmltvChannels": xml_result["channels"],
        "channelNameEntries": xml_result["channelNameEntries"],
        "canonicalEpgIdEntries": xml_result["canonicalEpgChannels"],
        "programmeRows": xml_result["programmeRows"],
        "catalogStreams": len(server_rows),
        "downloadedUniqueSourceSchedulesRequested": len(downloaded_schedule_keys),
        "generatedSyntheticSchedules": len(generated_schedule_keys),
        "uniqueSourceSchedulesRequested": len(unique_schedule_keys),
        "uniqueSourceSchedulesWithProgrammes": schedules_with_programmes,
        "epgShareFeeds": epgshare_feed_labels,
        "effectiveEpgShareFeeds": epgshare_feed_labels,
        "refreshEpgShareFeeds": epgshare_feed_labels,
        "refreshPlan": refresh_plan,
        "trustedMappingUsed": True,
        "channelsWithIcons": sum(1 for entry in entries.values() if entry.icon_url),
        "iconCoveragePercent": round(
            sum(1 for entry in entries.values() if entry.icon_url)
            * 100.0
            / max(1, len(entries)),
            2,
        ),
        "sameSlotSourceConflicts": conflicting_slots,
        "overlappingProgrammeRows": overlapping_rows,
        "reportCounts": report_counts,
        "windowPolicy": {
            "tivimatePastDays": round((generated_at - xml_window_start) / 86400, 3),
            "tivimateFutureLimit": None,
            "appWindowStart": app_window_start,
            "appWindowEnd": app_window_end,
        },
        "sourceProvenance": server_source_provenance,
        "validation": xml_validation,
    }
    write_json(report_dir / f"{server_id}_tivimate_manifest.json", manifest)
    write_json(
        report_dir / f"{server_id}_validation.json",
        {
            "serverId": server_id,
            "xmltv": xml_validation,
            "app": app_result,
            "appV2": rich_app_result,
            "metadata": metadata_result,
            "reports": report_counts,
            "guideCoverage": guide_coverage,
            "server1PolicyEnforced": (
                server_id != "server_1" or not native_panel_used
            ),
        },
    )

    app_manifest = {
        "schemaVersion": APP_SCHEMA_VERSION,
        "serverId": server_id,
        "generatedAt": generated_at,
        "generatedAtIso": utc_iso(generated_at),
        "windowStart": app_window_start,
        "windowEnd": app_window_end,
        "dataFile": app_path.name,
        "dataSha256": sha256_file(app_path),
        "mappingSha256": mapping_sha,
        "compressedBytes": app_path.stat().st_size,
        "richSchemaVersion": RICH_APP_SCHEMA_VERSION,
        "richDataFile": rich_app_path.name,
        "richDataSha256": sha256_file(rich_app_path),
        "richCompressedBytes": rich_app_path.stat().st_size,
        "richManifestFile": f"{server_id}_epg_v2_manifest.json",
        "programmeDetailFieldCounts": rich_app_result["programmeFieldCounts"],
        **app_result,
        "metadataFile": metadata_path.name,
        "metadataSha256": sha256_file(metadata_path),
        **metadata_result,
        **live_sports_result,
        "sourcePolicy": source_policy,
        "nativePanelXmltvUsed": native_panel_used,
        "logoPolicy": LOGO_POLICY,
        "panelSourceIconsUsed": False,
        "combinedSourceDummyGuideStreams": dummy_guide_streams,
        "nativePanelUnavailableSyntheticStreams": (
            panel_outage_synthetic_streams
        ),
        "providerEventInventorySyntheticStreams": (
            provider_event_synthetic_streams
        ),
        "syntheticGuidePolicy": (
            server_source_provenance.get("synthetic", {}).get("titlePolicy", "")
        ),
        "syntheticGuideBlockHours": (
            server_source_provenance.get("synthetic", {}).get("blockHours")
        ),
        "syntheticEventWindowHours": (
            server_source_provenance.get("synthetic", {}).get("eventWindowHours")
        ),
        "guideCoverage": guide_coverage,
        "futureProgrammeCoverage": future_coverage,
    }
    write_json(
        staging_public / "EPG" / f"{server_id}_epg_manifest.json",
        app_manifest,
    )
    rich_manifest = {
        key: value for key, value in app_manifest.items()
        if not key.startswith("rich") and key != "programmeDetailFieldCounts"
    }
    rich_manifest.update({
        "schemaVersion": RICH_APP_SCHEMA_VERSION,
        "dataFile": rich_app_path.name,
        "dataSha256": sha256_file(rich_app_path),
        "compressedBytes": rich_app_path.stat().st_size,
        "legacyDataFile": app_path.name,
        "legacyManifestFile": f"{server_id}_epg_manifest.json",
        **rich_app_result,
    })
    write_json(staging_public / "EPG" / f"{server_id}_epg_v2_manifest.json", rich_manifest)
    write_json(
        staging_public / "EPG" / f"{server_id}_metadata_manifest.json",
        {
            "schemaVersion": METADATA_SCHEMA_VERSION,
            "serverId": server_id,
            "generatedAt": generated_at,
            "generatedAtIso": utc_iso(generated_at),
            "dataFile": metadata_path.name,
            "dataSha256": sha256_file(metadata_path),
            "compressedBytes": metadata_path.stat().st_size,
            "mappingSha256": mapping_sha,
            "logoPolicy": LOGO_POLICY,
            "panelSourceIconsUsed": False,
            **metadata_result,
        },
    )
    return manifest, app_manifest


def _sports_channel(row: MappingRow) -> "live_sports_feed.FeedChannel":
    return live_sports_feed.FeedChannel(
        stream_id=row.stream_id,
        name=row.channel_name,
        category=row.category_name,
        genre=row.metadata.genre,
        sports=tuple(row.metadata.sports),
        role=row.metadata.channel_role,
        schedule="" if row.uses_local_synthetic else f"{row.source_key}:{row.schedule_channel_key}",
        server_id=row.server_id,
    )


def _game_of(row: MappingRow, event: SyntheticEventTitle, *, start: int | None) -> "live_sports_feed.Candidate | None":
    return live_sports_feed.classify_provider_event(
        _sports_channel(row),
        name=event.name,
        start=start,
        explicit_stop=event.explicit_end_epoch,
    )


def _announced_game(row: MappingRow, *, generated_at: int) -> "live_sports_feed.Candidate | None":
    """The game or event that a provider's event channel announces with its start."""

    event = decode_synthetic_event_title(row, reference_epoch=int(generated_at))
    if event is None or event.timing_status != "scheduled":
        return None
    return _game_of(row, event, start=event.start_epoch)


def _open_game(row: MappingRow, *, now_epoch: int) -> "event_days.OpenGame | None":
    """What the name of an event channel says of a start that it doesn't give in full."""

    first, last = event_days.search_window(
        now=now_epoch, seen=row.name_seen_epoch, absent=row.name_absent_epoch)
    identity = provider_event_slots.event_slot_identity(row.channel_name, row.category_name)
    starts = provider_event_guide.possible_starts(
        row.channel_name, first=first, last=last, family=identity[0] if identity else "",
        category=row.category_name, clocks=event_days.clocks(now_epoch),
    )
    if not starts:
        return None
    name = event_name_clock.series_of(row.channel_name)
    return event_days.OpenGame(
        teams=frozenset(), starts=starts,
        series=(row.server_id, row.category_name, name) if name else None,
        has_a_certain_day=event_name_clock.gives_a_year(row.channel_name)
        or row.name_absent_epoch is not None and event_name_clock.gives_a_date(row.channel_name),
    )


def mark_event_games(
    rows: Sequence[MappingRow], connection: sqlite3.Connection, *, now_epoch: int,
) -> dict[str, Any]:
    """Ask the guides of other channels about the games in the names of event channels.

    They know when a game is played whose name leaves the day or the time zone open
    (``event_days``) and which game was played before (``event_replays``). Runs before
    the guides of the event channels are made. "Live" stays out of the guide of a
    replay, and the live sports feed leaves its channel out.
    """
    games: list[tuple[MappingRow, live_sports_feed.Candidate, event_days.OpenGame | None]] = []
    for row in rows:
        if not row.runtime_eligible or not row.uses_local_synthetic:
            continue
        event = decode_synthetic_event_title(row, reference_epoch=now_epoch)
        if event is None or event.timing_status not in {"scheduled", "unscheduled"}:
            continue
        open_game, start = None, event.start_epoch
        if event.timing_status == "unscheduled":
            open_game = _open_game(row, now_epoch=now_epoch)
            if open_game is None:
                continue
            start = min(moment for moments in open_game.starts.values() for moment in moments)
        game = _game_of(row, event, start=start)
        if game is not None and game.has_teams:
            if open_game is not None:
                open_game = replace(open_game, teams=frozenset({game.home, game.away}))
            games.append((row, game, open_game))
    moments = [game.start for _, game, _ in games] + [
        moment for *_, open_game in games if open_game for found in open_game.starts.values() for moment in found]
    listings = event_replays.listings_of(
        connection, [game for _, game, _ in games],
        first=min(moments, default=now_epoch) - event_replays.WEEKLY_SECONDS,
        last=max(moments, default=now_epoch) + live_sports_feed.BUILD_UP_SECONDS,
    )
    undecided = [(open_game, listed) for (*_, open_game), listed in zip(games, listings) if open_game]
    clock_of_series = event_days.proven_clocks(
        [open_game for open_game, _ in undecided], [listed for _, listed in undecided], now=now_epoch)
    for (row, game, open_game), listed in zip(games, listings):
        if open_game is not None:
            row.proven_start_epoch = event_days.start_of(open_game, listed, clock_of_series, now=now_epoch)
            if row.proven_start_epoch is None:
                continue
            game = replace(game, start=row.proven_start_epoch)
        row.shows_replay = event_replays.is_replay(game, listed)
    return {
        "announcedGames": len(games) - len(undecided),
        "replays": sorted({f"{row.server_id}: {game.title}" for row, game, _ in games if row.shows_replay}),
        "openGames": len(undecided),
        "startsFound": sum(row.proven_start_epoch is not None for row, *_ in games),
        "clocksFound": {" / ".join(series): clock for series, clock in sorted(clock_of_series.items())},
    }


def collect_live_sports_candidates(
    *,
    rows: Sequence[MappingRow],
    connection: sqlite3.Connection,
    generated_at: int,
) -> list["live_sports_feed.Candidate"]:
    """Classify the guide rows of all servers for their live sports feeds.

    Real guide schedules are read once per schedule over the feed window plus
    the day before it, which shows what is repeated.  Provider event channels
    contribute their decoded, dated announcements; undated slots never become
    events.
    """

    window_start = int(generated_at) - live_sports_feed.PAST_WINDOW_SECONDS
    window_end = int(generated_at) + live_sports_feed.FUTURE_WINDOW_SECONDS
    shown = [row for row in rows if not (
        not row.runtime_eligible
        or row.runtime_synthetic_reason == GROUP_HEADER_RUNTIME_REASON
        or row.metadata.genre == "adult"
        or row.metadata.content_rating == "adult"
    )]
    first_names: dict[tuple[str, str], str] = {}
    for row in shown:
        if not row.uses_local_synthetic:
            first_names.setdefault((row.source_key, row.schedule_channel_key), row.channel_name)
    listings = listings_anywhere(connection)

    @lru_cache(maxsize=None)
    def sports_programmes(source_key: str, channel_key: str) -> tuple[list[dict[str, Any]], set[int]]:
        programmes: list[dict[str, Any]] = []
        for item in iter_schedule_rows(
            listings(), source_key, channel_key,
            window_start=window_start - live_sports_feed.REPEAT_LOOKBACK_SECONDS,
            window_end=window_end, include_details=True,
        ):
            title = shown_programme_title(item, first_names[source_key, channel_key])
            if live_sports_feed.may_be_sports_programme(title, str(item[3])):
                programmes.append(rich_programme_payload(item, title=title, source_key=source_key))
        return programmes, live_sports_feed.repeated_airings(programmes)

    def games(row: MappingRow) -> list[live_sports_feed.Candidate]:
        if row.uses_local_synthetic:
            announced = _announced_game(row, generated_at=int(generated_at))
            return [] if announced is None else [announced]
        channel = _sports_channel(row)
        programmes, repeated = sports_programmes(row.source_key, row.schedule_channel_key)
        return [candidate for index, programme in enumerate(programmes) if (
            candidate := live_sports_feed.classify_guide_programme(
                programme, channel, reference_epoch=int(generated_at), repeated=index in repeated)) is not None]

    return [game for found in for_each(games, shown) for game in found]


def write_live_sports_feed(
    *,
    destination: Path,
    server_id: str,
    candidates: Sequence["live_sports_feed.Candidate"],
    generated_at: int,
) -> dict[str, Any]:
    feed = live_sports_feed.build_feed(
        server_id=server_id, generated_at=int(generated_at), candidates=candidates,
    )
    try:
        return live_sports_feed.write_feed(destination, feed)
    except ValueError as exc:
        raise BuildError(f"{server_id} live sports feed failed validation.") from exc


def taxonomy_payload() -> dict[str, Any]:
    return {
        "schemaVersion": METADATA_SCHEMA_VERSION,
        "filterSemantics": {
            "dimensions": "AND",
            "valuesWithinDimension": "OR",
            "unknownMatchesSpecific": False,
            "parentalExclusionRunsFirst": True,
            "minimumRecommendedConfidence": 0.70,
            "requiredDimensionsMustBeEligible": True,
            "notes": (
                "Language never implies religion. multi_sport does not satisfy "
                "a specific cricket filter."
            ),
        },
        "eligibleDimensionFields": [
            "region",
            "countries",
            "languages",
            "genre",
            "subgenres",
            "sports",
            "religions",
            "audiences",
            "channelRole",
            "tags",
        ],
        "policyFields": ["contentRating"],
        "controlledValues": {
            "regions": sorted(REGIONS),
            "genres": sorted(GENRES),
            "sports": sorted(SPORTS),
            "religions": sorted(RELIGIONS),
            "audiences": sorted(AUDIENCES),
            "contentRatings": sorted(CONTENT_RATINGS),
            "channelRoles": sorted(CHANNEL_ROLES),
        },
        "exampleRecipes": {
            "punjabi_religious": {
                "languages": ["pa"],
                "genre": ["religion"],
            },
            "punjabi_sikh": {
                "languages": ["pa"],
                "genre": ["religion"],
                "religions": ["sikhism"],
            },
            "cricket_channels": {
                "genre": ["sports"],
                "sports": ["cricket"],
            },
        },
    }


def lexical_absolute_path(path: Path) -> Path:
    """Return an absolute normalized path without following symbolic links."""
    return Path(os.path.abspath(os.fspath(path)))


def reject_symlink_components(path: Path, *, label: str) -> None:
    """Fail closed if an existing component could redirect a destructive path."""
    candidate = lexical_absolute_path(path)
    current = Path(candidate.anchor)
    for part in candidate.parts[1:]:
        current /= part
        if current.is_symlink():
            raise BuildError(f"The {label} contains a symbolic link: {current}")


def safe_reset_directory(path: Path, *, repository_root: Path) -> None:
    reject_symlink_components(path, label="directory selected for cleanup")
    resolved = lexical_absolute_path(path).resolve()
    forbidden = {Path("/").resolve(), Path.home().resolve(), repository_root.resolve()}
    if resolved in forbidden or len(resolved.parts) < 4:
        raise BuildError(f"Refusing to clear unsafe directory: {resolved}")
    if resolved.exists():
        shutil.rmtree(resolved)
    resolved.mkdir(parents=True, exist_ok=True)


def validate_build_paths(
    *, work_dir: Path, public_dir: Path, repository_root: Path
) -> None:
    """Reject output paths that could erase repository source or each other."""
    repository_root = repository_root.resolve()
    lexical_work = lexical_absolute_path(work_dir)
    lexical_public = lexical_absolute_path(public_dir)
    lexical_staging = lexical_public.with_name(lexical_public.name + ".staging")
    for candidate, label in (
        (lexical_work, "work directory"),
        (lexical_public, "public directory"),
        (lexical_staging, "staging directory"),
    ):
        reject_symlink_components(candidate, label=label)

    work_dir = lexical_work.resolve()
    public_dir = lexical_public.resolve()
    staging = lexical_staging.resolve()

    if work_dir.is_relative_to(repository_root):
        allowed_work = repository_root / ".build" / "work"
        if work_dir != allowed_work and not work_dir.is_relative_to(allowed_work):
            raise BuildError(
                "A work directory inside the repository must be .build/work "
                "or one of its descendants."
            )
    if public_dir.is_relative_to(repository_root):
        if public_dir != repository_root / "public":
            raise BuildError(
                "A public directory inside the repository must be exactly public."
            )
    for candidate, label in (
        (work_dir, "work directory"),
        (public_dir, "public directory"),
        (staging, "staging directory"),
    ):
        if candidate == repository_root or repository_root.is_relative_to(candidate):
            raise BuildError(f"The {label} cannot be the repository or its ancestor.")

    candidates = (work_dir, public_dir, staging)
    for index, left in enumerate(candidates):
        for right in candidates[index + 1 :]:
            if (
                left == right
                or left.is_relative_to(right)
                or right.is_relative_to(left)
            ):
                raise BuildError("Work, public, and staging directories must not overlap.")


def atomic_publish(
    staging: Path, destination: Path, *, repository_root: Path
) -> None:
    reject_symlink_components(staging, label="validated staging directory")
    reject_symlink_components(destination, label="public destination")
    staging = lexical_absolute_path(staging).resolve()
    destination = lexical_absolute_path(destination).resolve()
    repository_root = repository_root.resolve()
    backup = destination.with_name(destination.name + ".previous")
    reject_symlink_components(backup, label="public backup directory")
    if not staging.is_dir():
        raise BuildError("Validated staging directory is missing.")
    if destination in {Path("/").resolve(), Path.home().resolve()}:
        raise BuildError("Refusing to replace an unsafe public directory.")
    if destination.is_relative_to(repository_root):
        if destination != repository_root / "public":
            raise BuildError("Refusing to publish over repository source files.")
    if destination == repository_root or repository_root.is_relative_to(destination):
        raise BuildError("Refusing to publish over the repository or its ancestor.")
    if backup.exists():
        shutil.rmtree(backup)
    moved_old = False
    try:
        if destination.exists():
            os.replace(destination, backup)
            moved_old = True
        os.replace(staging, destination)
    except Exception:
        if moved_old and not destination.exists() and backup.exists():
            os.replace(backup, destination)
        raise
    if backup.exists():
        shutil.rmtree(backup)


def parse_panel_files(values: Sequence[str]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for value in values:
        if "=" not in value:
            raise BuildError("--panel-file must use server_2=/path/to/file form.")
        server_text, path_text = value.split("=", 1)
        server_id = normalize_server_id(server_text)
        if server_id == "server_1":
            raise BuildError("Server 1 panel XMLTV is forbidden by source policy.")
        path = Path(path_text).resolve()
        if not path.is_file():
            raise BuildError(f"Panel XMLTV fixture does not exist for {server_id}.")
        result[server_id] = path
    return result


def parse_server_minimums(values: Sequence[str]) -> dict[str, int]:
    result: dict[str, int] = {}
    for value in values:
        if "=" not in value:
            raise BuildError(
                "--minimum-server-rows must use server_1=4000 form."
            )
        server_text, minimum_text = value.split("=", 1)
        server_id = normalize_server_id(server_text)
        try:
            minimum = int(minimum_text)
        except ValueError as exc:
            raise BuildError(
                f"Minimum row count for {server_id} must be an integer."
            ) from exc
        if minimum < 1 or minimum > MAX_MAPPING_ROWS:
            raise BuildError(
                f"Minimum row count for {server_id} must be 1..{MAX_MAPPING_ROWS}."
            )
        if server_id in result:
            raise BuildError(f"Duplicate minimum row count for {server_id}.")
        result[server_id] = minimum
    return result


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    mapping = parser.add_mutually_exclusive_group()
    mapping.add_argument("--mapping-url", default="")
    mapping.add_argument("--mapping-file", type=Path)
    parser.add_argument(
        "--mapping-authoritative-file",
        type=Path,
        help=(
            "Final authoritative private Sheet snapshot before safety "
            "quarantine. Required with row floors in production."
        ),
    )
    parser.add_argument(
        "--mapping-snapshot-manifest",
        type=Path,
        help="Hash-bound manifest for the authoritative/effective snapshot pair.",
    )
    parser.add_argument(
        "--inventory-summary-file",
        type=Path,
        help="Current sync summary; only fixed server IDs and availability counts are published.",
    )
    parser.add_argument(
        "--provider-inventory-file",
        type=Path,
        help=(
            "Current private inventory.csv from the same workflow run. Only "
            "the rotating payload of an exact numbered event slot may overlay "
            "its guide title; mapping targets remain snapshot-bound."
        ),
    )
    parser.add_argument(
        "--event-name-history",
        type=Path,
        help=(
            "The last published EPG/event_names.json: since when each event "
            "channel has carried its name. A missing file leaves that open."
        ),
    )
    parser.add_argument(
        "--kept-listings",
        type=Path,
        help=(
            "The last published EPG/kept_listings.json.gz: what channels show in "
            "hours that a renewed listing leaves out. A missing file leaves them open."
        ),
    )
    parser.add_argument(
        "--second-guide-dir",
        type=Path,
        help=(
            "What second_guide_source.py kept of the second guide source, for "
            "channels that stay without a guide. Missing files leave them so."
        ),
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--all-source-url", default=DEFAULT_ALL_SOURCE_URL)
    source.add_argument("--all-source-file", type=Path)
    source.add_argument(
        "--guide-store",
        type=Path,
        help="All of EPGShare's listings, read and corrected beforehand by guide_store.py.",
    )
    parser.add_argument(
        "--all-source-catalog-file",
        type=Path,
        help=(
            "Official ALL_SOURCES1 text catalog that inventory matching used. "
            "Lets the builder learn each provider list's own labels."
        ),
    )
    parser.add_argument(
        "--all-source-file-origin-url",
        default="",
        help=(
            "Caller-declared download origin for --all-source-file. The "
            "builder records this as declared, not as a host it observed."
        ),
    )
    parser.add_argument(
        "--epgshare-spool-file",
        type=Path,
        help=(
            "Reuse a sealed one-pass EPGShare selection spool. This requires "
            "--all-source-file so the source SHA-256 can be verified."
        ),
    )
    parser.add_argument("--public-dir", type=Path, default=Path("public"))
    parser.add_argument("--work-dir", type=Path, default=Path(".build/work"))
    parser.add_argument("--servers", nargs="+", default=list(DEFAULT_SERVERS))
    parser.add_argument(
        "--server-1-policy",
        choices=("epgshare-only",),
        default="epgshare-only",
    )
    parser.add_argument("--icon-config", type=Path, default=Path("config/channel_icons.csv"))
    parser.add_argument("--brand-catalog", type=Path, help="The networks' logos (config/brand_logos.csv).")
    parser.add_argument("--channel-registry-dir", type=Path)
    parser.add_argument("--logo-verification-cache", type=Path)
    parser.add_argument("--logo-copies", type=Path, help="Folder that keeps the copies of logos at Wikimedia Commons.")
    parser.add_argument("--public-base-url", default=os.environ.get("EPG_PUBLIC_BASE_URL", ""))
    parser.add_argument("--panel-file", action="append", default=[])
    parser.add_argument(
        "--minimum-server-rows",
        action="append",
        default=[],
        metavar="SERVER=COUNT",
        help="Fail if the private mapping snapshot unexpectedly loses runnable server rows.",
    )
    parser.add_argument("--past-days", type=int, default=3)
    parser.add_argument("--app-past-hours", type=int, default=6)
    parser.add_argument("--app-future-hours", type=int, default=72)
    parser.add_argument(
        "--synthetic-block-hours",
        type=int,
        default=DEFAULT_SYNTHETIC_BLOCK_HOURS,
        help=(
            "Duration of channel-derived placeholder guide blocks (4..24, "
            "subject to the bounded programme-row cap; "
            f"default: {DEFAULT_SYNTHETIC_BLOCK_HOURS})."
        ),
    )
    parser.add_argument(
        "--synthetic-future-days",
        type=int,
        default=DEFAULT_SYNTHETIC_FUTURE_DAYS,
        help=(
            "Future coverage for channel-derived placeholder guides (1..14; "
            f"default: {DEFAULT_SYNTHETIC_FUTURE_DAYS})."
        ),
    )
    parser.add_argument(
        "--synthetic-event-window-hours",
        type=int,
        default=DEFAULT_SYNTHETIC_EVENT_WINDOW_HOURS,
        help=(
            "Bounded presentation window around an exact-time synthetic event "
            f"(1..24; default: {DEFAULT_SYNTHETIC_EVENT_WINDOW_HOURS})."
        ),
    )
    parser.add_argument("--minimum-coverage", type=float, default=0.0)
    parser.add_argument(
        "--tvmaze-schedule-dir",
        type=Path,
        help=(
            "Verified public TVmaze schedule cache from tvmaze_programme_fill.py "
            "fetch. Fills only empty programme details; absent or invalid "
            "caches are disclosed and skipped."
        ),
    )
    parser.add_argument("--now-epoch", type=int, default=0, help=argparse.SUPPRESS)
    parser.add_argument(
        "--max-expanded-bytes",
        type=int,
        default=MAX_SOURCE_EXPANDED_BYTES,
        help=argparse.SUPPRESS,
    )
    return parser.parse_args(argv)


def inferred_github_pages_base_url() -> str:
    repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    match = re.fullmatch(
        r"([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
        r"([A-Za-z0-9._-]{1,100})",
        repository,
    )
    if match is None:
        return ""
    owner, name = match.groups()
    origin = f"https://{owner}.github.io"
    if name.casefold() == f"{owner}.github.io".casefold():
        return origin
    return f"{origin}/{name}"


@dataclass
class GuideSource:
    """EPGShare's listings in the build's database, and what the later steps need of it."""

    connection: sqlite3.Connection
    rows: list[MappingRow]
    catalog_ids: tuple[str, ...]  # all of EPGShare's IDs; empty when a build goes without them
    path: Path | None             # its file, None when the database holds all of its listings
    modified_at: int              # when EPGShare wrote it
    kept: Mapping[str, Mapping[str, Sequence[kept_listings.Programme]]] = field(default_factory=dict)
    kept_hours: dict[str, Mapping[str, int]] = field(default_factory=dict)
    repeated_ids: frozenset[str] = frozenset()  # IDs that two websites use, when the database holds everything
    second: second_guide_source.Kept | None = None


def read_guide_source(
    args: argparse.Namespace, rows: list[MappingRow], connection: sqlite3.Connection, *, database_path: Path, work_dir: Path,
    generated_at: int, xml_window_start: int, source_provenance: dict[str, Any], source_stats: dict[str, SourceStats],
) -> GuideSource:
    """Put the listings that the rows need into the database, and correct those that are wrong."""
    wanted_epgshare = {
        row.epg_id
        for row in rows
        if row.runtime_eligible and row.source_key == "epgshare01"
    }
    # Server 1 reserves every reviewed connection; other servers reserve
    # per-team league guides. The spool builder reserves the same set; it
    # does not know the current names of channels that started again.
    wanted_epgshare.update(verified_guide_connections.selection_connection_ids(
        (row for row in rows if row.reason != RENAMED_CHANNEL_REASON), allow_review=True,
    ))
    if args.all_source_file:
        all_source_path = Path(args.all_source_file).resolve()
        if not all_source_path.is_file():
            raise BuildError("--all-source-file does not exist.")
        declared_origin_url = ""
        declared_origin_host = ""
        if args.all_source_file_origin_url:
            declared_origin_url, declared_origin_host = (
                declared_epgshare_file_origin(
                    args.all_source_file_origin_url
                )
            )
        source_url = declared_origin_url
        # A declared origin is provenance only.  Do not let an unobserved
        # URL change how relative data inside the provided file is used.
        source_icon_base_url = ""
        source_details = {
            "sha256": sha256_file(all_source_path),
            "bytes": all_source_path.stat().st_size,
            "etag": "",
            "lastModified": "",
            # This builder did not perform the HTTP exchange, so it cannot
            # truthfully name a final redirect host.  The source bytes are
            # still bound to the spool by the SHA-256 above.
            "finalHost": "",
            "finalHostObservedByBuilder": False,
            "inputMode": (
                "pre-downloaded-file"
                if declared_origin_url
                else "local-fixture"
            ),
            "originEvidence": (
                "caller-declared"
                if declared_origin_url
                else "none"
            ),
            "declaredOriginHost": declared_origin_host,
        }
    else:
        source_url = str(args.all_source_url or DEFAULT_ALL_SOURCE_URL).strip()
        source_icon_base_url = urljoin(source_url, ".")
        all_source_path, source_details = safe_download(
            source_url,
            work_dir / "downloads" / "epg_ripper_ALL_SOURCES1.xml.gz",
            maximum_bytes=MAX_SOURCE_COMPRESSED_BYTES,
            expected_gzip=True,
            allowed_host_suffixes=("epgshare01.online",),
        )
        source_details.update(
            {
                "finalHostObservedByBuilder": True,
                "inputMode": "builder-download",
                "originEvidence": "builder-observed",
                "declaredOriginHost": "",
            }
        )
    spool_manifest: Mapping[str, str] = {}
    repeated_listings: Mapping[str, Sequence[Sequence[str]]] = {}
    if args.epgshare_spool_file:
        print(
            "Validating and reusing the one-pass ALL_SOURCES1 selection spool "
            f"for {len(wanted_epgshare):,} unique IDs.",
            flush=True,
        )
        connection.close()
        try:
            verified_spool = copy_and_open_verified_spool(
                source=Path(args.epgshare_spool_file).resolve(),
                destination=database_path,
                expected_source_sha256=str(source_details["sha256"]),
                expected_source_bytes=int(source_details["bytes"]),
                required_ids=wanted_epgshare,
                required_window_start=xml_window_start,
                maximum_expanded_bytes=args.max_expanded_bytes,
                consumer_epoch=generated_at,
            )
        except SpoolError as exc:
            raise BuildError(str(exc)) from exc
        connection = verified_spool.connection
        spool_manifest = verified_spool.manifest
        spool_stats = verified_spool.stats
        repeated_listings = verified_spool.repeated_listings
        rows = apply_verified_epgshare_aliases(rows, verified_spool.requested_id_aliases)
        source_details["selectionSpoolRequestedIdAliasCount"] = len(verified_spool.requested_id_aliases)
        source_details["runtimeCanonicalizedMappingRows"] = sum(bool(row.runtime_epg_id) for row in rows)
        selected_programmes = int(spool_stats.get("selected_programmes", 0))
        stored_programmes = int(spool_stats.get("stored_programmes", 0))
        all_stats = SourceStats(
            source_key="epgshare01",
            compressed_bytes=int(source_details["bytes"]),
            expanded_bytes=int(spool_stats.get("expanded_bytes", 0)),
            total_elements=int(spool_stats.get("total_elements", 0)),
            channel_elements=int(spool_stats.get("channel_elements", 0)),
            unique_channel_ids=int(spool_stats.get("unique_channel_ids", 0)),
            duplicate_channel_ids=int(spool_stats.get("duplicate_channel_ids", 0)),
            programme_elements=int(spool_stats.get("programme_elements", 0)),
            selected_channels=int(spool_stats.get("stored_channels", 0)),
            selected_programmes=selected_programmes,
            duplicate_programmes=max(0, selected_programmes - stored_programmes),
            invalid_start=int(spool_stats.get("invalid_start", 0)),
            synthesized_stop=int(spool_stats.get("synthesized_stop", 0)),
            blank_title=int(spool_stats.get("blank_title", 0)),
            outside_window=int(spool_stats.get("outside_window", 0)),
        )
    else:
        print(
            f"Parsing ALL_SOURCES1 once for {len(wanted_epgshare):,} unique IDs.",
            flush=True,
        )
        all_stats = ingest_xmltv_source(
            connection=connection,
            path=all_source_path,
            source_key="epgshare01",
            wanted_ids=wanted_epgshare,
            window_start=xml_window_start,
            source_base_url=source_icon_base_url,
            maximum_expanded_bytes=args.max_expanded_bytes,
        )
    source_stats["epgshare01"] = all_stats
    source_provenance["epgshare01"] = {
        **source_details,
        **all_stats.public_dict(),
        "url": public_url_without_query(source_url) or "local-fixture",
        "selectionSpoolReused": bool(args.epgshare_spool_file),
        **(
            {
                "selectionSpoolSchemaVersion": spool_manifest[
                    "schema_version"
                ],
                "selectionSpoolCatalogSha256": spool_manifest[
                    "catalog_sha256"
                ],
                "selectionSpoolLogicalSha256": spool_manifest[
                    "logical_sha256"
                ],
            }
            if spool_manifest
            else {}
        ),
    }

    as_sent = listing_marks(connection)
    catalog_ids = read_guide_catalog_ids(args.all_source_catalog_file) if args.all_source_catalog_file else ()
    if catalog_ids:
        listing_errors = correct_listing_clocks(
            connection, catalog_ids,
            second_guide_source.read_wrong_hours(args.second_guide_dir, generated_at) if args.second_guide_dir else {})
        source_provenance["listingClocks"] = listing_errors
        print("Checked guide listings with a wrong hour: " + json_compact(listing_errors), flush=True)
        repeated_days = close_repeated_days(connection, catalog_ids)
        source_provenance["repeatedDays"] = repeated_days
        print("Checked guide listings that print an evening twice: " + json_compact(repeated_days), flush=True)
        late_parts = correct_late_parts(connection)
        source_provenance["lateListings"] = late_parts
        print("Checked guide listings for channels that are a day late: " + json_compact(late_parts), flush=True)
    kept = kept_listings.read(args.kept_listings)
    kept_epgshare = kept.get(kept_listings.EPGSHARE, {})
    source_clocks = apply_source_clock_corrections(rows, connection, kept=kept_epgshare, now_epoch=generated_at)
    source_provenance["sourceClocks"] = source_clocks
    print("Checked guide source clocks: " + json_compact(source_clocks), flush=True)
    borrowed = drop_borrowed_listings(
        rows, connection, repeated=repeated_listings, now_epoch=generated_at)
    source_provenance["borrowedListings"] = borrowed
    print("Dropped listings with another channel's programmes: " + json_compact(borrowed), flush=True)
    # What the last guide says of a listing that this build corrects may be the fault itself.
    corrected = as_sent.items() - listing_marks(connection).items()
    kept_hours = {kept_listings.EPGSHARE: kept_listings.bridge(
        connection, kept_epgshare, kept_epgshare.keys() - dict(corrected).keys(), now=generated_at)}
    return GuideSource(
        connection, rows, catalog_ids, all_source_path, int(all_source_path.stat().st_mtime), kept, kept_hours,
        second=second_guide_source.read_kept(args.second_guide_dir) if args.second_guide_dir else None)


def take_guide_store(
    args: argparse.Namespace, rows: list[MappingRow], connection: sqlite3.Connection, *, database_path: Path, work_dir: Path,
    generated_at: int, xml_window_start: int, source_provenance: dict[str, Any], source_stats: dict[str, SourceStats],
) -> GuideSource:
    """Start from all of EPGShare's listings, which ``guide_store.py`` has read and corrected."""
    from guide_store import open_copy
    connection.close()
    try:
        store = open_copy(args.guide_store, database_path)
    except (OSError, ValueError) as exc:
        raise BuildError("The guide store could not be read.") from exc
    connection, about = store.connection, store.about
    if about["windowStart"] > xml_window_start:
        raise BuildError("The guide store doesn't reach back as far as this guide.")
    rows = apply_verified_epgshare_aliases(rows, other_spellings(rows, connection))
    read = about["read"]
    source_stats["epgshare01"] = SourceStats(
        source_key="epgshare01", compressed_bytes=about["sourceBytes"],
        total_elements=read["channel_elements"] + read["programme_elements"],
        selected_channels=read["unique_channel_ids"],
        **{key: read.get(key, 0) for key in (
            "expanded_bytes", "channel_elements", "unique_channel_ids", "programme_elements", "selected_programmes",
            "invalid_start", "synthesized_stop", "blank_title", "outside_window")})
    source_provenance["epgshare01"] = {
        "sha256": about["sourceSha256"], "bytes": about["sourceBytes"], "inputMode": "guide-store",
        "storeCreatedAt": about["createdAt"], **source_stats["epgshare01"].public_dict(),
        "url": public_url_without_query(DEFAULT_ALL_SOURCE_URL)}
    for name in ("listingClocks", "repeatedDays", "lateListings", "sourceClocks", "borrowedListings"):
        source_provenance[name] = about[name]
    kept = kept_listings.read(args.kept_listings)
    kept_epgshare = kept.get(kept_listings.EPGSHARE, {})
    bridged = kept_listings.bridge(connection, kept_epgshare, kept_epgshare.keys() - about["changedListings"], now=generated_at)
    # The listings of a source whose clock nothing proves today still have what was proven before.
    bridged |= kept_listings.bridge(connection, kept_epgshare, {
        channel for channel in kept_epgshare if source_clock.source_of(channel) in source_clock.WATCHED_SOURCES}, now=generated_at)
    emptied = set(about["emptiedListings"]) - bridged.keys()
    for row in rows:
        if row.runtime_eligible and row.source_key == "epgshare01" and row.schedule_channel_key in emptied:
            row.runtime_synthetic_reason = (
                SOURCE_CLOCK_RUNTIME_REASON if source_clock.source_of(row.schedule_channel_key) in source_clock.WATCHED_SOURCES
                else BORROWED_LISTING_RUNTIME_REASON)
    return GuideSource(
        connection, rows, tuple(about["catalogIds"]), None, about["sourceModifiedAt"], kept,
        {kept_listings.EPGSHARE: bridged}, frozenset(about["repeatedIds"]),
        second_guide_source.Kept(about["secondListings"]))


def other_spellings(rows: Iterable[MappingRow], connection: sqlite3.Connection) -> dict[str, str]:
    """{ID of a row that EPGShare writes with other capitals: how EPGShare writes it}, where only one is meant."""
    listed = {channel for (channel,) in connection.execute("SELECT channel_key FROM channels WHERE source_key='epgshare01'")}
    written: dict[str, list[str]] = defaultdict(list)
    for channel in listed:
        written[channel.casefold()].append(channel)
    return {
        row.epg_id: spellings[0] for row in rows
        if row.runtime_eligible and row.source_key == "epgshare01" and row.epg_id not in listed
        and len(spellings := written.get(row.epg_id.casefold(), [])) == 1}


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    repository_root = Path(__file__).resolve().parents[1]
    selected_servers = {normalize_server_id(value) for value in args.servers}
    if not selected_servers:
        raise BuildError("At least one server is required.")
    if args.past_days < 0 or args.app_past_hours < 0 or args.app_future_hours <= 0:
        raise BuildError("Guide windows must be non-negative and future hours positive.")
    if not 4 <= args.synthetic_block_hours <= 24:
        raise BuildError("--synthetic-block-hours must be between 4 and 24.")
    if not 1 <= args.synthetic_future_days <= 14:
        raise BuildError("--synthetic-future-days must be between 1 and 14.")
    if not 1 <= args.synthetic_event_window_hours <= 24:
        raise BuildError("--synthetic-event-window-hours must be between 1 and 24.")
    if not 0.0 <= args.minimum_coverage <= 100.0:
        raise BuildError("--minimum-coverage must be between 0 and 100.")
    if args.epgshare_spool_file and not args.all_source_file:
        raise BuildError(
            "--epgshare-spool-file requires --all-source-file for provenance "
            "verification."
        )
    if args.all_source_file_origin_url and not args.all_source_file:
        raise BuildError(
            "--all-source-file-origin-url requires --all-source-file."
        )

    validate_build_paths(
        work_dir=args.work_dir,
        public_dir=args.public_dir,
        repository_root=repository_root,
    )
    work_dir = lexical_absolute_path(args.work_dir).resolve()
    public_dir = lexical_absolute_path(args.public_dir).resolve()
    staging_public = public_dir.with_name(public_dir.name + ".staging")
    native_cache_dir = panel_cache_directory(work_dir, public_dir)
    safe_reset_directory(work_dir, repository_root=repository_root)
    safe_reset_directory(staging_public, repository_root=repository_root)
    (staging_public / "epg").mkdir(parents=True, exist_ok=True)
    (staging_public / "EPG").mkdir(parents=True, exist_ok=True)
    (staging_public / "reports").mkdir(parents=True, exist_ok=True)
    (staging_public / ".nojekyll").write_text("", encoding="utf-8")

    generated_at = int(args.now_epoch or datetime.now(timezone.utc).timestamp())
    inventory_availability = read_inventory_availability(args.inventory_summary_file)
    xml_window_start = generated_at - int(args.past_days) * 86400
    app_window_start = generated_at - int(args.app_past_hours) * 3600
    app_window_end = generated_at + int(args.app_future_hours) * 3600

    mapping_content = mapping_bytes_from_args(args, work_dir)
    channel_registry = None
    if args.channel_registry_dir is not None:
        try:
            channel_registry = ChannelRegistry.from_directory(args.channel_registry_dir)
        except (OSError, ValueError) as exc:
            raise BuildError("Channel metadata registry failed validation.") from exc
    rows = parse_mapping_csv(mapping_content, selected_servers, channel_registry=channel_registry)
    if channel_registry is not None:
        facet_counts = Counter(
            facet for row in rows for facet in row.metadata_evidence.get("facets", {})
        )
        print("Channel metadata enrichment: " + json_compact(dict(facet_counts)), flush=True)
    minimum_rows = parse_server_minimums(args.minimum_server_rows)
    unknown_minimums = sorted(set(minimum_rows) - selected_servers)
    if unknown_minimums:
        raise BuildError(
            "Row-count gates were provided for unselected servers: "
            + ", ".join(unknown_minimums)
        )
    pair_arguments = (
        args.mapping_authoritative_file is not None,
        args.mapping_snapshot_manifest is not None,
    )
    if any(pair_arguments) and not all(pair_arguments):
        raise BuildError(
            "Use --mapping-authoritative-file and --mapping-snapshot-manifest together."
        )
    if all(pair_arguments) and args.mapping_file is None:
        raise BuildError(
            "Private snapshot-pair validation requires --mapping-file."
        )
    if minimum_rows and not all(pair_arguments):
        raise BuildError(
            "--minimum-server-rows requires the authoritative private snapshot "
            "and its snapshot manifest."
        )

    snapshot_validation: dict[str, Any] | None = None
    if all(pair_arguments):
        authoritative_content = bounded_private_file_bytes(
            args.mapping_authoritative_file,
            label="Authoritative private mapping snapshot",
            maximum_bytes=MAX_MAPPING_BYTES,
        )
        snapshot_validation = validate_private_mapping_snapshots(
            authoritative_content,
            mapping_content,
            selected_servers,
        )
        manifest_content = bounded_private_file_bytes(
            args.mapping_snapshot_manifest,
            label="Private mapping snapshot manifest",
            maximum_bytes=MAX_MAPPING_SNAPSHOT_MANIFEST_BYTES,
        )
        parse_and_validate_mapping_snapshot_manifest(
            manifest_content,
            snapshot_validation,
        )
        for server_id in sorted(selected_servers):
            stats = snapshot_validation["servers"][server_id]
            print(
                f"Snapshot guard {server_id}: "
                f"{stats['effective_runnable_rows']:,} output-eligible; "
                f"{stats['quarantined_authoritative_runnable_rows']:,} safely "
                "excluded by safety quarantine; "
                f"{stats['authoritative_runnable_rows']:,} integrity rows.",
                flush=True,
            )
        server_row_counts = Counter(
            {
                server_id: stats["authoritative_runnable_rows"]
                for server_id, stats in snapshot_validation["servers"].items()
            }
        )
    else:
        server_row_counts = Counter(
            row.server_id for row in rows if row.runtime_eligible
        )
    below_minimum = [
        f"{server_id}={server_row_counts.get(server_id, 0):,} "
        f"(minimum {minimum:,})"
        for server_id, minimum in sorted(minimum_rows.items())
        if server_row_counts.get(server_id, 0) < minimum
    ]
    if below_minimum:
        raise BuildError(
            "Private authoritative mapping snapshot failed the runnable-row "
            "truncation guard: "
            + "; ".join(below_minimum)
        )
    mapping_sha = canonical_mapping_sha256(rows)
    print(
        f"Loaded {len(rows):,} mapping rows for {len(selected_servers)} server(s); "
        f"canonical SHA-256 {mapping_sha}.",
        flush=True,
    )
    provider_event_title_overlays: dict[str, Any] = {
        "inventoryRows": 0,
        "inventoryServers": [],
        "appliedRows": 0,
        "families": {},
        "runtimeSyntheticRows": 0,
        "runtimeSyntheticFamilies": {},
        "groupHeaderRows": 0,
        "playlistAliasRows": 0,
        "renamedRows": {},
        "eventNameRows": 0,
        "sha256": "",
    }
    event_names: dict[str, Any] | None = None
    provider_links: dict[tuple[str, str], dict[str, Any]] = {}
    playlist_link_summary: dict[str, int] = {}
    provider_stream_logos: dict[tuple[str, str], str] = {}
    provider_logo_counts: dict[str, int] = {"accepted": 0, "refused": 0}
    if args.provider_inventory_file is not None:
        inventory_content = bounded_private_file_bytes(
            args.provider_inventory_file,
            label="Provider inventory title overlay",
            maximum_bytes=MAX_PROVIDER_INVENTORY_BYTES,
        )
        try:
            # Defence in depth: the inventory step already refused icons on
            # every configured panel host; refuse the hosts visible here too.
            provider_stream_logos, provider_logo_counts = (
                provider_logo_policy.provider_logos_from_inventory(
                    inventory_content, selected_servers,
                    private_hosts=provider_logo_policy.private_host_set(
                        os.environ.get(f"SERVER_{number}_BASE_URL", "")
                        for number in (1, 2, 3)
                    ),
                )
            )
        except (ValueError, UnicodeError) as exc:
            raise BuildError("Provider logo evidence failed validation.") from exc
        rows, provider_event_title_overlays = apply_provider_event_title_overrides(
            rows,
            inventory_content,
            selected_servers,
            withheld_keys=(snapshot_validation or {}).get("withheld_keys", ()),
            channel_registry=channel_registry,
        )
        rows, event_names = event_name_history.date_names(
            rows,
            event_name_history.read_history(args.event_name_history, now=generated_at),
            now=generated_at,
            read_servers=provider_event_title_overlays["inventoryServers"],
        )
        places_without_a_game = mark_places_without_a_game(rows)
        print("Found numbered event channels without a game: " + json_compact(places_without_a_game), flush=True)
        try:
            rows, provider_links, playlist_link_summary = provider_guide_links.apply_provider_playlist_aliases(
                rows, inventory_content, selected_servers,
                quarantine_reason=EFFECTIVE_QUARANTINE_REASON,
            )
        except (ValueError, UnicodeError) as exc:
            raise BuildError("Provider playlist identity evidence failed validation.") from exc
        print(
            "Applied current provider event titles to "
            f"{provider_event_title_overlays['appliedRows']:,} exact numbered "
            "slot(s); activated per-stream local guides for "
            f"{provider_event_title_overlays['runtimeSyntheticRows']:,} "
            "unresolved event channel(s); verified "
            f"{provider_event_title_overlays['playlistAliasRows']:,} "
            "provider playlist alias set(s); added "
            f"{provider_event_title_overlays['groupHeaderRows']:,} group-header welcome guide(s); "
            "started renamed channel(s) again under their current names: "
            f"{json_compact(provider_event_title_overlays['renamedRows'])}; took ordinary guides off "
            f"{provider_event_title_overlays['eventNameRows']:,} event name(s).",
            flush=True,
        )
    if any(
        row.server_id == "server_1" and row.effective_source == "panel"
        for row in rows
    ):
        raise BuildError("Server 1 panel policy assertion failed.")

    database_path = work_dir / "spool" / "selected_epg.sqlite3"
    connection = create_database(database_path)
    source_provenance: dict[str, Any] = {}
    source_stats: dict[str, SourceStats] = {}
    try:
        if args.provider_inventory_file is not None:
            source_provenance["providerPlaylistLinks"] = {
                "inputMode": "same-run-private-inventory", **playlist_link_summary,
            }
            source_provenance["providerEventTitles"] = {
                "inputMode": "same-run-private-inventory",
                **provider_event_title_overlays,
            }
        source = (take_guide_store if args.guide_store else read_guide_source)(
            args, rows, connection, database_path=database_path, work_dir=work_dir, generated_at=generated_at,
            xml_window_start=xml_window_start, source_provenance=source_provenance, source_stats=source_stats)
        rows, connection, catalog_ids = source.rows, source.connection, source.catalog_ids
        kept, kept_hours = source.kept, source.kept_hours
        rows, reviewed_connections = apply_reviewed_guide_connections(
            rows, connection, now_epoch=generated_at, provider_links=provider_links,
        )
        rows, shared_link_rows = provider_guide_links.apply_shared_playlist_aliases(rows, provider_links)
        if catalog_ids:
            todays_names = register_names.read(args.channel_registry_dir)
            rows, learned = apply_learned_guide_connections(
                rows, connection, catalog_ids=catalog_ids,
                now_epoch=generated_at, names=todays_names,
            )
            source_provenance["learnedGuideConnections"] = learned
            print(
                "Connected channels by their provider list's own labels: " + json_compact(learned),
                flush=True,
            )
        rows, same_name_reuse = apply_same_name_guide_reuse(rows, connection, now_epoch=generated_at)
        source_provenance["sameNameGuideReuse"] = same_name_reuse
        print(
            "Reused same-name real schedules for "
            f"{same_name_reuse['connectedRows']:,} placeholder channel(s); "
            f"{same_name_reuse['ambiguousRows']:,} ambiguous and "
            f"{same_name_reuse['noCurrentScheduleRows']:,} without a current schedule were left as placeholders.",
            flush=True,
        )
        rows, market_name = apply_market_name_guide_connections(rows, connection, now_epoch=generated_at)
        source_provenance["marketNameGuideConnections"] = market_name
        print(
            "Connected placeholder channels to same-market, same-name schedules: "
            + json_compact(market_name),
            flush=True,
        )
        rows, adults = adult_channels.carried_by_operator(rows)
        print(f"Marked {adults} channel(s) of an operator's list as adult by the name of a channel for adults.", flush=True)
        rows, sure_adults = adult_channels.with_certainty(rows)
        print(f"Raised the certainty of {sure_adults} channel(s) for adults to what the app hides.", flush=True)
        rows, genre_evidence = apply_live_genre_evidence(rows, connection, now_epoch=generated_at)
        source_provenance["genreEvidence"] = genre_evidence
        print("Filled unknown channel genres from agreeing evidence: " + json_compact(genre_evidence), flush=True)
        if catalog_ids:
            rows, foreign_guides = withhold_foreign_provider_guides(
                rows, catalog_ids=catalog_ids)
            source_provenance["foreignProviderGuides"] = foreign_guides
            print("Withheld provider guides that belong to another channel: "
                  + json_compact(foreign_guides), flush=True)
            rows, channel_group_stats = apply_channel_groups(
                rows, connection, catalog_ids=catalog_ids,
                now_epoch=generated_at,
            )
            source_provenance["channelGroups"] = channel_group_stats
            print("Joined repeated channels: " + json_compact(channel_group_stats), flush=True)
        rows, faith_stats = faith_channels.complete(rows, channel_registry, kind_of=lambda name: infer_genre(name)[0])
        source_provenance["faithChannels"] = faith_stats
        print("Completed the religious channels and their faiths: " + json_compact(faith_stats), flush=True)
        if "providerPlaylistLinks" in source_provenance:
            source_provenance["providerPlaylistLinks"]["sharedIdRowsBoundToSameSchedule"] = shared_link_rows
        source_provenance["reviewedGuideConnections"] = {
            "scope": "server_1", "connectedRows": sum(
                item["outcome"] == "connected" for item in reviewed_connections
            ), "unavailableRows": sum(
                item["outcome"] == "no_current_or_upcoming_schedule"
                for item in reviewed_connections
            ), "rows": [item for item in reviewed_connections if item["outcome"] == "connected"],
        }

        panel_files = parse_panel_files(args.panel_file)
        for server_id in sorted(selected_servers):
            if server_id == "server_1":
                continue
            wanted_panel = {
                row.epg_id
                for row in rows
                if row.server_id == server_id
                and row.runtime_eligible
                and row.effective_source == "panel"
            }
            if not wanted_panel:
                continue
            panel_key = f"panel:{server_id}"
            panel_stats, panel_provenance = ingest_native_panel_with_cache(
                connection=connection, rows=rows, server_id=server_id,
                wanted_ids=wanted_panel,
                destination=work_dir / "downloads" / f"{server_id}_panel.xmltv",
                window_start=xml_window_start, now_epoch=generated_at,
                maximum_expanded_bytes=args.max_expanded_bytes,
                cache_dir=native_cache_dir, panel_file=panel_files.get(server_id),
            )
            if panel_stats is not None:
                source_stats[panel_key] = panel_stats
                kept_hours[panel_key] = kept_listings.bridge(
                    connection, kept.get(panel_key, {}), wanted_panel, now=generated_at, source_key=panel_key)
            source_provenance[panel_key] = panel_provenance
        source_provenance["keptListings"] = {
            source_key: {"channels": len(added), "programmes": sum(added.values())}
            for source_key, added in kept_hours.items()}
        print("Kept what the last guide said of hours without a programme: "
              + json_compact(source_provenance["keptListings"]), flush=True)
        told: dict[tuple[str, str], str] = {}
        watched: set[tuple[str, str]] = set()
        if not args.guide_store:
            watched = {(kept_listings.EPGSHARE, channel) for channel in watched_source_channels(connection)}
            told = kept_listings.remember(connection, now=generated_at, whole=watched, needs_summary=summary_tells_a_game)

        if catalog_ids:
            finders = guide_finders(rows, catalog_ids, todays_names)
            rows, repaired = apply_guide_repairs(rows, connection, finders=finders, now_epoch=generated_at)
            source_provenance["guideRepairs"] = repaired
            print("Replaced empty or misplaced guides: " + json_compact(repaired), flush=True)
            lengthened = lengthen_short_guides(rows, connection, finders=finders, now_epoch=generated_at)
            source_provenance["lengthenedGuides"] = lengthened
            print("Made short guides longer: " + json_compact(lengthened), flush=True)
            rows, by_programmes = connect_by_programmes(
                rows, connection, finders=finders, source_path=source.path,
                listings_path=work_dir / "downloads" / "same_programmes.xml",
                catalog_ids=catalog_ids,
                window_start=xml_window_start, now_epoch=generated_at,
                maximum_expanded_bytes=args.max_expanded_bytes, repeated_ids=source.repeated_ids,
            )
            source_provenance["guidesByProgrammes"] = by_programmes
            print("Found by its programmes whose guide it is: " + json_compact(by_programmes), flush=True)
            rows, west = connect_west_feeds(rows, connection, finders=finders, now_epoch=generated_at)
            source_provenance["westFeeds"] = west
            print("Gave American West feeds the guide of their hours: " + json_compact(west), flush=True)
            if source.second:
                rows, second = take_second_source(
                    rows, connection, second=source.second, catalog_ids=catalog_ids, window_start=xml_window_start,
                    now_epoch=generated_at, maximum_expanded_bytes=args.max_expanded_bytes, names=todays_names)
                source_provenance["secondGuideSource"] = second
                print("Took from the second guide source: " + json_compact(second), flush=True)
            rows, shared_link_rows = provider_guide_links.apply_shared_playlist_aliases(rows, provider_links)
            if "providerPlaylistLinks" in source_provenance:
                source_provenance["providerPlaylistLinks"]["sharedIdRowsBoundToSameSchedule"] += shared_link_rows
            # With the hours that were added above: the next build can't find them for a listing that is over.
            told.update(kept_listings.remember(
                connection, now=generated_at, whole=(), needs_summary=summary_tells_a_game,
                sources=[source_key for source_key in source_stats if source_key.startswith("panel:")]))
        doubled = drop_doubled_programmes(rows, connection)
        source_provenance["doubledProgrammes"] = doubled
        print("Dropped programmes listed twice: " + json_compact(doubled), flush=True)
        event_games = mark_event_games(rows, connection, now_epoch=generated_at)
        source_provenance["eventGames"] = event_games
        print("Asked the guides about the games of event channels: " + json_compact(event_games), flush=True)

        synthetic_stats = insert_synthetic_guides(
            connection=connection,
            rows=rows,
            window_start=xml_window_start,
            window_end=max(
                app_window_end,
                generated_at + int(args.synthetic_future_days) * 86400,
            ),
            block_hours=args.synthetic_block_hours,
            event_window_hours=args.synthetic_event_window_hours,
            reference_epoch=generated_at,
        )
        if synthetic_stats.schedules:
            unavailable_native_servers = sorted(
                {
                    row.server_id
                    for row in rows
                    if row.runtime_synthetic_reason
                    == "nativePanelUnavailable"
                }
            )
            print(
                "Generated channel-derived placeholder guides for "
                f"{synthetic_stats.schedules:,} streams in "
                f"{synthetic_stats.programme_rows:,} "
                f"{synthetic_stats.block_hours}-hour blocks.",
                flush=True,
            )
            source_provenance["synthetic"] = {
                "inputMode": "generated",
                "titlePolicy": "CHANNEL_DERIVED_NO_INVENTED_PROGRAMME_DETAILS",
                "genericTitlePolicy": "CLEANED_CHANNEL_NAME",
                "blockHours": synthetic_stats.block_hours,
                "eventWindowHours": synthetic_stats.event_window_hours,
                "futureDays": int(args.synthetic_future_days),
                "windowStart": synthetic_stats.window_start,
                "windowEnd": synthetic_stats.window_end,
                "nativePanelUnavailableServers": (
                    unavailable_native_servers
                ),
                "providerEventInventoryStreams": sum(
                    1
                    for row in rows
                    if row.runtime_synthetic_reason
                    == PROVIDER_EVENT_RUNTIME_REASON
                ),
            }

        if args.guide_store:
            keep_used_listings(connection, rows)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS programme_emit_idx ON programmes "
            "(source_key, channel_key, start_epoch, stop_epoch)"
        )
        connection.commit()
        tvmaze_episodes, tvmaze_status = tvmaze_programme_fill.load_schedules(
            args.tvmaze_schedule_dir
        )
        if tvmaze_episodes:
            tvmaze_status.update(tvmaze_programme_fill.fill_programmes(
                connection, rows, tvmaze_episodes,
            ))
            print(
                f"TVmaze filled empty details for {tvmaze_status['filledProgrammes']:,} "
                f"programme(s) on {tvmaze_status['matchedChannels']:,} matched channel(s).",
                flush=True,
            )
        elif tvmaze_status["status"] != "disabled":
            print(
                f"WARNING: TVmaze programme details skipped ({tvmaze_status.get('reason', 'no episodes')}).",
                flush=True,
            )
        source_provenance["tvmazeProgrammeDetails"] = tvmaze_status
        schedule_stats = load_schedule_stats(connection, generated_at)

        requested_public_base = str(args.public_base_url or "").strip()
        public_base_url = valid_http_url(requested_public_base)
        if requested_public_base and not public_base_url:
            raise BuildError(
                "--public-base-url must be an HTTP(S) URL without credentials, "
                "a query, or a fragment."
            )
        public_base_url = public_base_url or inferred_github_pages_base_url()
        icon_overrides = load_icon_overrides(
            args.icon_config.resolve() if args.icon_config else None,
            repository_root=repository_root,
            staging_public=staging_public,
            public_base_url=public_base_url,
        )
        if args.logo_verification_cache is not None:
            try:
                icon_overrides.verification = load_logo_verification(args.logo_verification_cache)
            except (OSError, ValueError) as exc:
                raise BuildError("Logo verification cache failed validation.") from exc
        icon_overrides.provider_logos = provider_stream_logos
        icon_overrides.shared_mapping_logos = build_shared_mapping_logos(
            rows, connection, icon_overrides
        )
        print(
            "Channel logo fallbacks: "
            f"{len(icon_overrides.shared_mapping_logos):,} identical cross-server "
            f"mapping logo(s); {provider_logo_counts['accepted']:,} provider stream "
            f"icon(s) accepted, {provider_logo_counts['refused']:,} refused.",
            flush=True,
        )
        if args.brand_catalog is not None:
            icon_overrides.network_logos = find_network_logos(
                rows, connection, icon_overrides, brand_logos.brand_logo_index(args.brand_catalog))
            print(f"Logos of their network, for want of another: {len(icon_overrides.network_logos):,}", flush=True)
        if channel_registry is not None:
            icon_overrides.listed_logos = find_listed_logos(
                rows, connection, icon_overrides, RegistryLogoIndex.read(args.channel_registry_dir, channel_registry))
            print(f"Logos from the public channel list, for want of another: {len(icon_overrides.listed_logos):,}", flush=True)
        if args.logo_copies is not None:
            print("Logos at Wikimedia Commons: " + json_compact(copy_commons_logos(
                rows, connection, icon_overrides, args.logo_copies,
                staging_public=staging_public, public_base_url=public_base_url)), flush=True)
        for row in rows:  # everything is read; a player looks for the name in its list
            row.channel_name = row.listed_name or row.channel_name
        # What a game is shows in the guides of all servers together.
        listed_games = collect_live_sports_candidates(rows=rows, connection=connection, generated_at=generated_at)
        tivimate_builds: list[dict[str, Any]] = []
        app_builds: list[dict[str, Any]] = []
        server_ids = sorted(selected_servers)
        print(f"Writing and validating the outputs of {', '.join(server_ids)}.", flush=True)
        for server_id, (manifest, app_manifest) in zip(server_ids, build_servers(
            server_ids,
            rows=rows,
            connection=connection,
            schedule_stats=schedule_stats,
            staging_public=staging_public,
            generated_at=generated_at,
            xml_window_start=xml_window_start,
            app_window_start=app_window_start,
            app_window_end=app_window_end,
            icon_overrides=icon_overrides,
            source_provenance=source_provenance,
            minimum_coverage=args.minimum_coverage,
            provider_links=provider_links,
            names_read_at=dict.fromkeys(provider_event_title_overlays["inventoryServers"], generated_at),
            listed_games=listed_games,
        )):
            tivimate_builds.append(
                {
                    "serverId": server_id,
                    # Legacy index fields remain stable for existing clients.
                    "file": f"epg/{server_id}_tivimate.xml.gz",
                    "sha256": manifest["dataSha256"],
                    "compressedBytes": manifest["compressedBytes"],
                    "dataFile": f"{server_id}_tivimate.xml.gz",
                    "manifestFile": f"../reports/{server_id}/{server_id}_tivimate_manifest.json",
                    "generatedAtIso": manifest["generatedAtIso"],
                    "mappedStreams": manifest["mappedStreams"],
                    "mappedStreamsWithProgrammes": manifest[
                        "mappedStreamsWithProgrammes"
                    ],
                    "coveragePercent": manifest[
                        "mappingProgrammeCoveragePercent"
                    ],
                    **{key: manifest[key] for key in (
                        "groupHeaderStreams", "coverageEligibleStreams",
                        "coverageStreamsWithProgrammes", "coverageBasis",
                    )},
                    "programmeRows": manifest["programmeRows"],
                    "recommendedRefreshAt": manifest["refreshPlan"].get(
                        "recommendedRefreshAt"
                    ),
                    "builderVersion": manifest["builderVersion"],
                    "builderBuildId": manifest["builderBuildId"],
                    "channelsWithIcons": manifest["channelsWithIcons"],
                    "iconCoveragePercent": manifest["iconCoveragePercent"],
                    "sourcePolicy": manifest["sourcePolicy"],
                    "nativePanelXmltvUsed": manifest["nativePanelXmltvUsed"],
                    "guideCoverage": manifest["guideCoverage"],
                    "futureProgrammeCoverage": manifest["futureProgrammeCoverage"],
                }
            )
            app_builds.append(
                {
                    "serverId": server_id,
                    "dataFile": f"EPG/{app_manifest['dataFile']}",
                    "manifestFile": f"EPG/{server_id}_epg_manifest.json",
                    "richSchemaVersion": RICH_APP_SCHEMA_VERSION,
                    "richDataFile": f"EPG/{app_manifest['richDataFile']}",
                    "richManifestFile": f"EPG/{app_manifest['richManifestFile']}",
                    "richDataSha256": app_manifest["richDataSha256"],
                    "richCompressedBytes": app_manifest["richCompressedBytes"],
                    "metadataFile": f"EPG/{app_manifest['metadataFile']}",
                    "liveSportsSchemaVersion": app_manifest["liveSportsSchemaVersion"],
                    "liveSportsFile": f"EPG/{app_manifest['liveSportsFile']}",
                    "liveSportsSha256": app_manifest["liveSportsSha256"],
                    "liveSportsEvents": app_manifest["liveSportsEvents"],
                    "generatedAtIso": app_manifest["generatedAtIso"],
                    "mappedStreams": app_manifest["mappedStreams"],
                    "streamsWithProgrammes": app_manifest[
                        "streamsWithProgrammes"
                    ],
                    "coveragePercent": app_manifest["coveragePercent"],
                    **{key: app_manifest[key] for key in (
                        "groupHeaderStreams", "coverageEligibleStreams",
                        "coverageStreamsWithProgrammes", "coverageBasis",
                    )},
                    "programmeRows": app_manifest["programmeRows"],
                    "guideCoverage": app_manifest["guideCoverage"],
                    "futureProgrammeCoverage": app_manifest["futureProgrammeCoverage"],
                }
            )

        global_guide_coverage = aggregate_guide_coverage(
            [build["guideCoverage"] for build in tivimate_builds]
        )
        unavailable_panel_servers = sorted(
            key.split(":", 1)[1] for key, value in source_provenance.items()
            if key.startswith("panel:") and value.get("status") in {"unavailable", "cache_reused"}
        )
        degraded = bool(
            inventory_availability["unavailableServers"] or unavailable_panel_servers
        )
        write_json(staging_public / "EPG" / "taxonomy.json", taxonomy_payload())
        if event_names is not None:
            (staging_public / "EPG" / event_name_history.FILE_NAME).write_bytes(
                event_name_history.history_bytes(event_names)
            )
        (staging_public / "EPG" / kept_listings.FILE_NAME).write_bytes(kept_listings.file_bytes(told, {
            *((row.source_key, row.schedule_channel_key) for row in rows if row.runtime_eligible), *watched}))
        write_json(
            staging_public / "epg" / "index.json",
            {
                "schemaVersion": 1,
                "pipelineVersion": PIPELINE_VERSION,
                "generatedAt": generated_at,
                "generatedAtIso": utc_iso(generated_at),
                "generatedAtUtc": utc_iso(generated_at),
                "freshnessValidUntilUtc": utc_iso(generated_at + 36 * 3600),
                "recommendedRefreshAt": utc_iso(generated_at + 24 * 3600),
                "targetApp": "TVMeta / TiviMate",
                "matcherPolicy": "APPROVED_MAPPINGS_ONLY_NO_AUTOMATIC_REMATCH",
                "mappingSource": "PRIVATE_GOOGLE_SHEET_EPHEMERAL_SNAPSHOT",
                "mappingSha256": mapping_sha,
                "guideCoverage": global_guide_coverage,
                "builds": tivimate_builds,
            },
        )
        write_json(
            staging_public / "EPG" / "index.json",
            {
                "schemaVersion": 1,
                "pipelineVersion": PIPELINE_VERSION,
                "generatedAt": generated_at,
                "generatedAtIso": utc_iso(generated_at),
                "mappingPolicy": "APPROVED_MAPPING_ROWS_ONLY_NO_AUTOMATIC_REMATCH",
                "mappingSource": "PRIVATE_GOOGLE_SHEET_EPHEMERAL_SNAPSHOT",
                "mappingSha256": mapping_sha,
                "taxonomyFile": "EPG/taxonomy.json",
                "guideCoverage": global_guide_coverage,
                "builds": app_builds,
            },
        )
        write_json(
            staging_public / "health.json",
            {
                "status": "degraded" if degraded else "ok",
                "pipelineVersion": PIPELINE_VERSION,
                "generatedAt": generated_at,
                "generatedAtIso": utc_iso(generated_at),
                "generatedAtUtc": utc_iso(generated_at),
                "freshnessValidUntilUtc": utc_iso(generated_at + 36 * 3600),
                "recommendedRefreshAt": utc_iso(generated_at + 24 * 3600),
                # Tells recover_native_epg.py whether the source has a newer file.
                "guideSourceModifiedAt": source.modified_at,
                "statusBasis": "PROVIDER_AVAILABILITY_AT_GENERATION_RECHECK_AGE_AND_FUTURE_HORIZON",
                "inventoryAvailability": inventory_availability,
                "unavailableNativePanelServers": unavailable_panel_servers,
                "serverCount": len(selected_servers),
                "servers": len(selected_servers),
                "mappingSha256": mapping_sha,
            },
        )
        landing = (
            "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\">"
            "<title>SKY TV EPG</title><h1>SKY TV EPG</h1>"
            f"<p>Streaming pipeline {PIPELINE_VERSION}; generated "
            f"{html.escape(str(utc_iso(generated_at)))}</p>"
            '<p><a href="epg/index.json">TiviMate index</a> · '
            '<a href="EPG/index.json">App index</a></p></html>\n'
        )
        (staging_public / "index.html").write_text(landing, encoding="utf-8")

        private_reports = work_dir.parent / "reports"
        private_reports.mkdir(parents=True, exist_ok=True)
        write_json(
            private_reports / "source-provenance.json",
            {
                "generatedAtIso": utc_iso(generated_at),
                "mappingSha256": mapping_sha,
                "sources": source_provenance,
            },
        )
        write_csv(
            private_reports / "combined-source-conflicts.csv",
            (
                "source_key", "epg_id", "programme_slots", "future_slots",
                "latest_stop_utc", "same_start_stop_different_title_slots",
                "overlapping_programme_rows",
            ),
            (
                (
                    source_key,
                    channel_key,
                    stats.programme_rows,
                    stats.future_rows,
                    utc_iso(stats.latest_stop),
                    stats.conflicting_slots,
                    stats.overlapping_rows,
                )
                for (source_key, channel_key), stats in sorted(schedule_stats.items())
                if stats.conflicting_slots or stats.overlapping_rows
            ),
        )
    finally:
        connection.close()

    atomic_publish(
        staging_public,
        public_dir,
        repository_root=repository_root,
    )
    print(
        f"Published {len(selected_servers)} validated server build(s) to {public_dir}.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BuildError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
