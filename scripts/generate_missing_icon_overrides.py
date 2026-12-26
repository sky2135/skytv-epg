#!/usr/bin/env python3
"""Create exact, production-accurate fallback icon overrides.

Only enabled mapping rows that would otherwise have no usable icon receive an
exact source-catalog or reviewed brand logo. Generated category artwork is
limited to explicit non-linear synthetic roles; an ``AUTO_DUMMY`` schedule
decision alone never lets generic artwork replace a real linear channel's
identity. The production builder can use source XMLTV icons for EPGShare rows,
but it intentionally does not publish native panel icons, so real panel rows
use a unique exact display-name catalog match or are left untouched.

The exact rows contain private provider identities. They are written only to a
required ephemeral output path for the current workflow run. The small public
base config is read but never overwritten. Public subject-only catalogs select
reviewed portraits with no fuzzy person matching. A named person without a
reviewed portrait receives a reusable transparent music or movie symbol.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable, Mapping
from urllib.parse import urljoin, urlparse

from lxml import etree

from build_epg_streaming import infer_role
from channel_logos import ListedName, in_many_countries, read_names
from logo_enrichment import normalize_logo_url, RegistryLogoIndex

from epg_catalog_stream import (
    ICON_CATALOG_MAX_BYTES, ICON_CATALOG_MAX_TEXT_BYTES,
    ICON_CATALOG_MAX_RECORDS, ICON_CATALOG_MAX_NAMES_PER_RECORD,
    ICON_CATALOG_MAX_TOTAL_NAMES, ICON_CATALOG_MAX_NAME_TEXT_BYTES,
    ICON_CATALOG_SCHEMA_VERSION, parse_all_sources_text,
)

from named_person_subjects import (
    canonical_name,
    classify_person_subject,
    normalized_key,
)
from icon_variant_rules import (
    allocate_movie_variants,
    icon_variant_scope,
    select_icon_variant,
    series_pattern_key,
)


CONFIG_COLUMNS = (
    "enabled",
    "server_id",
    "stream_id",
    "epg_id",
    "channel_name",
    "icon_url",
    "local_file",
    "priority",
    "notes",
)
SUPPORTED_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"})
CATEGORY_NAMES = frozenset(
    {
        "adult",
        "documentary",
        "education",
        "entertainment",
        "events",
        "general",
        "kids",
        "lifestyle",
        "movies",
        "music",
        "news",
        "radio",
        "religion",
        "shopping",
        "sports",
    }
)
GENERATED_NOTE_PREFIX = "AUTO-GENERATED category fallback:"
NAMED_FALLBACK_NOTE_PREFIX = "NAMED_FALLBACK:"
NAMED_PORTRAIT_NOTE_PREFIX = "NAMED_PORTRAIT:"
NAMED_SYMBOL_NOTE_PREFIX = "NAMED_SYMBOL:"
BRAND_LOGO_NOTE_PREFIX = "BRAND_LOGO:"
SOURCE_NAME_LOGO_NOTE_PREFIX = "SOURCE_NAME_LOGO:"
REGISTRY_LOGO_NOTE_PREFIX = "REGISTRY_LOGO:"
OWN_NAME_LOGO_NOTE_PREFIX = "OWN_NAME_LOGO:"  # used last, where no nearer source has a logo
EPHEMERAL_NOTE_PREFIXES = (
    GENERATED_NOTE_PREFIX,
    NAMED_FALLBACK_NOTE_PREFIX,
    NAMED_PORTRAIT_NOTE_PREFIX,
    NAMED_SYMBOL_NOTE_PREFIX,
    BRAND_LOGO_NOTE_PREFIX,
    SOURCE_NAME_LOGO_NOTE_PREFIX,
    REGISTRY_LOGO_NOTE_PREFIX,
)
TRUE_VALUES = frozenset({"1", "true", "yes", "y", "on", "enabled"})
FALSE_VALUES = frozenset({"0", "false", "no", "n", "off", "disabled"})
BRAND_CATALOG_COLUMNS = (
    "brand_id",
    "icon_url",
    "source_page_url",
    "rights_notes",
)
SUPPORTED_BRAND_IDS = frozenset(
    {
        "abc",
        "cbs",
        "cw",
        "espn",
        "flosports",
        "fox",
        "mynetworktv",
        "nbc",
        "nfl",
        "pbs",
        "tsn",
        "wgn",
    }
)
GENERATED_FALLBACK_ROLES = frozenset({"event", "ppv", "radio", "virtual"})


def normalized(value: object) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def identifier(value: object) -> str:
    """Normalize XML attribute whitespace without collapsing normal spaces."""
    return (
        str(value or "")
        .replace("\t", " ")
        .replace("\r", " ")
        .replace("\n", " ")
        .strip()
    )


def folded_identifier(value: object) -> str:
    return identifier(value).casefold()


_MARKET_PREFIX_RE = re.compile(
    r"^(?:US|USA|UK|CA|CAN|SP|LAT|BR|AU|NZ|IE|FR|DE|ES|IT|PT|NL|BE|"
    r"SE|NO|DK|FI|IN|ZA|AF|AR|MX|PK|BD|LK|NP|PH|TH|VN|MY|ID|SG|"
    r"KR|JP|CN|HK|TW|TR|GR|CY|PL|CZ|SK|HU|RO|BG|HR|RS|BA|AL|"
    r"MK|SI|UA|RU|IL|AE|SA|QA|KW|BH|OM|JO|LB|EG|MA|DZ|TN|NG|KE)\s*[-:|]\s*",
    re.IGNORECASE,
)
_QUALITY_PREFIX_RE = re.compile(
    r"^(?:SD|HD|FHD|UHD|4K|8K|HEVC|H\.?(?:264|265)|1080P|720P)\s*[:|]\s*",
    re.IGNORECASE,
)
_QUALITY_SUFFIX_RE = re.compile(
    r"(?:\s+|\s*[-:|]\s*)(?:SD|HD|FHD|UHD|4K|8K|HEVC|H\.?(?:264|265)|"
    r"1080P|720P)\s*$",
    re.IGNORECASE,
)


def exact_logo_name_key(value: object) -> str:
    """Return a conservative provider/display-name equality key.

    This is not fuzzy matching: the same deterministic cleanup is applied to
    both names, and a catalog key is usable only when every matching channel
    agrees on one icon URL. Provider market wrappers and display-quality
    suffixes are presentation metadata rather than channel identity.
    """

    text = unicodedata.normalize("NFKC", str(value or ""))
    text = re.sub(r"^[#*_\s]+|[#*_\s]+$", "", text)
    text = re.sub(r"^\[\s*[A-Z]{2,3}\s*\]\s*", "", text, flags=re.IGNORECASE)
    previous = ""
    while text != previous:
        previous = text
        text = _MARKET_PREFIX_RE.sub("", text.strip())
        text = _QUALITY_PREFIX_RE.sub("", text.strip())
        text = _QUALITY_SUFFIX_RE.sub("", text).strip()
    return " ".join(text.casefold().split())


def is_enabled(value: object) -> bool:
    text = normalized(value)
    if not text or text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    raise ValueError(f"Invalid enabled value: {value!r}")


def safe_http_url(value: object, *, base_url: str = "") -> str:
    """Use the icon-specific public URL policy, including known resize repair."""
    return normalize_logo_url(value, base_url=base_url)


def requested_source(row: Mapping[str, str]) -> str:
    source = normalized(row.get("source", ""))
    aliases = {"epgshare": "epgshare01", "epgshare01": "epgshare01"}
    if source:
        return aliases.get(source, source)
    feed = normalized(row.get("epg_feed", ""))
    if feed in {"panel", "server xmltv.php"}:
        return "panel"
    if feed == "dummy_channels":
        return "dummy"
    return "epgshare01"


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = list(reader.fieldnames or ())
        return headers, [dict(row) for row in reader]


def usable_local_file(value: object, logo_root: Path) -> str:
    raw = str(value or "").strip()
    if not raw or "\\" in raw:
        return ""
    relative = Path(raw)
    if relative.is_absolute() or ".." in relative.parts:
        return ""
    if relative.suffix.casefold() not in SUPPORTED_EXTENSIONS:
        return ""
    source = (logo_root / relative).resolve()
    root = logo_root.resolve()
    return raw if root in source.parents and source.is_file() else ""


def local_override_is_usable(row: Mapping[str, str], logo_root: Path) -> bool:
    if safe_http_url(row.get("icon_url", "")):
        return True
    return bool(usable_local_file(row.get("local_file", ""), logo_root))


def portrait_asset_index(
    *,
    asset_catalog: Path,
    logo_root: Path,
) -> dict[str, dict[str, str]]:
    """Load only approved, exact-subject portrait assets.

    Name-and-text fallback cards were retired in favor of reusable transparent
    movie and music symbols.  A named channel therefore receives a real,
    reviewed portrait or a content symbol; it never receives an invented
    likeness or an opaque name card.
    """
    _real_headers, real_rows = read_csv(asset_catalog)
    portraits: dict[str, dict[str, str]] = {}

    for row in real_rows:
        if normalized(row.get("subject_type", "")) != "person":
            continue
        if normalized(row.get("asset_kind", "")) != "person_photo":
            continue
        if normalized(row.get("review_status", "")) != "approved":
            continue
        if normalized(row.get("license_id", "")) in {"", "unknown", "unrecorded"}:
            continue
        local_file = usable_local_file(row.get("local_file", ""), logo_root)
        subject_key = normalized_key(str(row.get("subject_name", "") or ""))
        if not local_file or not subject_key:
            continue
        item = dict(row)
        item["local_file"] = local_file
        previous = portraits.setdefault(subject_key, item)
        if previous.get("asset_id") != item.get("asset_id"):
            raise ValueError(
                "More than one approved portrait exists for exact subject key "
                f"{subject_key!r}."
            )

    return portraits


def brand_logo_index(path: Path) -> dict[str, dict[str, str]]:
    """Load the small reviewed public brand catalog."""

    headers, rows = read_csv(path)
    if tuple(headers) != BRAND_CATALOG_COLUMNS:
        raise ValueError("Brand-logo catalog has an unsupported schema.")
    result: dict[str, dict[str, str]] = {}
    for row in rows:
        brand_id = normalized(row.get("brand_id", ""))
        icon_url = safe_http_url(row.get("icon_url", ""))
        source_page_url = safe_http_url(row.get("source_page_url", ""))
        if brand_id not in SUPPORTED_BRAND_IDS:
            raise ValueError(f"Brand-logo catalog has unknown ID: {brand_id!r}.")
        if not icon_url or not source_page_url or not row.get("rights_notes", "").strip():
            raise ValueError(f"Brand-logo catalog row {brand_id!r} is incomplete.")
        if brand_id in result:
            raise ValueError(f"Brand-logo catalog has duplicate ID: {brand_id!r}.")
        result[brand_id] = {
            "brand_id": brand_id,
            "icon_url": icon_url,
            "source_page_url": source_page_url,
            "rights_notes": str(row.get("rights_notes", "")).strip(),
        }
    return result


def exact_brand_id(row: Mapping[str, str]) -> str:
    """Return one reviewed brand only for an anchored provider-name grammar."""

    raw_name = str(row.get("channel_name", "") or "")
    if re.search(r"[#*_]{2,}", raw_name):
        return ""
    name = " ".join(unicodedata.normalize("NFKC", raw_name).upper().split())
    category = " ".join(
        unicodedata.normalize(
            "NFKC", str(row.get("category_name", "") or "")
        ).upper().split()
    )

    # These are complete channel identities after presentation wrappers are
    # removed. Do not use substring matches (e.g. CBS Justice is not US CBS).
    exact_name = exact_logo_name_key(raw_name)
    if re.fullmatch(r"tsn\s*[1-5]", exact_name):
        return "tsn"
    if re.fullmatch(r"espn(?:\s*[1-8])?(?:\s+(?:deportes|news|classic|university|u|extra))?", exact_name):
        return "espn"
    if exact_name in {"nfl network", "nfl redzone", "nfl red zone"}:
        return "nfl"
    if exact_name in {"flosports", "flo sports"}:
        return "flosports"

    if re.fullmatch(
        r"(?:SP|CA)\s*-\s*(?:VIP\s+)?TSN\s+[1-5]"
        r"(?:\s+(?:4K|UHD|FHD|HD|SD))?",
        name,
    ):
        return "tsn"
    if (
        re.match(r"^US\s*\(\s*ESPN\+?\s*[0-9]{3}\s*\)\s*\|", name)
        or re.match(r"^(?:SP|USA|US|LAT|BR)\s*[-:]\s*ESPN(?:\s|$)", name)
        or re.match(r"^USA\s*-\s*ESPN\s+PLAY\s+EVENTS?\s+[0-9]+", name)
    ):
        return "espn"
    if (
        re.match(r"^NFL\s*\|\s*[0-9]{2,3}\s*-", name)
        or re.match(r"^(?:SP|USA|US|NFL)\s*-\s*NFL(?:\s|$)", name)
        or ("USA NFL" in category and re.match(r"^NFL\s+(?:CBS|FOX|NBC)\b", name))
    ):
        return "nfl"
    if (
        re.match(r"^\(\s*FLSP\s+[0-9]{1,4}\s*\)\s*\|", name)
        or re.match(r"^US\s*\(\s*FLO\s+[0-9]{1,4}\s*\)\s*\|", name)
        or re.match(r"^USA\s*-\s*FLO\s+[0-9]{1,4}\s*:", name)
    ):
        return "flosports"

    # Network-family fallbacks are limited to the explicit North-American
    # provider namespace. An exact station/manual/source icon still wins.
    if not re.search(r"\bUSA\b", category):
        return ""
    if re.match(r"^USA\s*-\s*WGN\s*9?\b", name):
        return "wgn"
    for token, brand_id in (
        ("MY", "mynetworktv"),
        ("ABC", "abc"),
        ("CBS", "cbs"),
        ("CW", "cw"),
        ("FOX", "fox"),
        ("NBC", "nbc"),
        ("PBS", "pbs"),
    ):
        if re.match(rf"^USA\s*-\s*{token}(?:\s|$)", name):
            return brand_id
    return ""


def override_matches(row: Mapping[str, str], override: Mapping[str, str]) -> bool:
    if not is_enabled(override.get("enabled", "")):
        return False
    scope = normalized(override.get("server_id", "")) or "*"
    if scope not in {"*", normalized(row.get("server_id", ""))}:
        return False
    stream_id = identifier(override.get("stream_id", ""))
    epg_id = folded_identifier(override.get("epg_id", ""))
    channel_name = folded_identifier(override.get("channel_name", ""))
    if not any((stream_id, epg_id, channel_name)):
        return False
    return (
        (not stream_id or stream_id == identifier(row.get("stream_id", "")))
        and (not epg_id or epg_id == folded_identifier(row.get("epg_id", "")))
        and (
            not channel_name
            or channel_name == folded_identifier(row.get("channel_name", ""))
        )
    )


def open_maybe_gzip(path: Path):
    with path.open("rb") as probe:
        compressed = probe.read(2) == b"\x1f\x8b"
    return gzip.open(path, "rb") if compressed else path.open("rb")


def local_name(tag: object) -> str:
    text = str(tag)
    return text.rsplit("}", 1)[-1] if "}" in text else text


def extract_source_icon_catalog(
    path: Path,
    wanted_ids: Iterable[str],
    wanted_names: Iterable[str],
    *,
    base_url: str = "",
) -> tuple[dict[str, str], dict[str, set[str]], dict[str, str]]:
    """Read exact channel icons without retaining the large schedule in RAM.

    Some aggregate XMLTV catalogs interleave each upstream feed's channels and
    programmes, so later channel records can appear after the first programme.
    The full document must be streamed to avoid silently missing those icons.
    """
    wanted_folds = {
        folded_identifier(value) for value in wanted_ids if folded_identifier(value)
    }
    wanted_name_keys = {
        exact_logo_name_key(value)
        for value in wanted_names
        if exact_logo_name_key(value)
    }
    icons: dict[str, str] = {}
    variants_by_fold: dict[str, set[str]] = defaultdict(set)
    icon_candidates_by_name: dict[str, set[str]] = defaultdict(set)
    if not wanted_folds and not wanted_name_keys:
        return icons, variants_by_fold, {}

    with open_maybe_gzip(path) as source:
        context = etree.iterparse(
            source,
            events=("end",),
            recover=False,
            huge_tree=True,
            load_dtd=False,
            no_network=True,
            resolve_entities=False,
            remove_comments=True,
            remove_pis=True,
        )
        try:
            for _event, element in context:
                name = local_name(element.tag)
                if name not in {"channel", "programme"}:
                    continue
                if name == "channel":
                    source_id = identifier(element.get("id") or "")
                    folded = folded_identifier(source_id)
                    source_icon = ""
                    display_names: list[str] = []
                    for child in element:
                        child_name = local_name(child.tag)
                        if child_name == "display-name" and child.text:
                            display_names.append(str(child.text))
                        elif child_name == "icon" and not source_icon:
                            source_icon = safe_http_url(
                                child.get("src") or "", base_url=base_url
                            )
                    if source_id and folded in wanted_folds:
                        variants_by_fold[folded].add(source_id)
                        if source_icon:
                            icons.setdefault(source_id, source_icon)
                    if source_icon:
                        for display_name in display_names:
                            key = exact_logo_name_key(display_name)
                            if key and key in wanted_name_keys:
                                icon_candidates_by_name[key].add(source_icon)
                element.clear()
                parent = element.getparent()
                while parent is not None and element.getprevious() is not None:
                    del parent[0]
        finally:
            del context
    unique_name_icons = {
        key: next(iter(values))
        for key, values in icon_candidates_by_name.items()
        if len(values) == 1
    }
    return icons, variants_by_fold, unique_name_icons


def read_source_icon_catalog(
    catalog_path: Path, source_path: Path, wanted_ids: Iterable[str],
    wanted_names: Iterable[str], *, base_url: str = "",
) -> tuple[dict[str, str], dict[str, set[str]], dict[str, str]]:
    """Reuse the complete first-pass catalog only for its hash-bound XML input."""
    with catalog_path.open("rb") as handle:
        raw = handle.read(ICON_CATALOG_MAX_BYTES + 1)
    if len(raw) > ICON_CATALOG_MAX_BYTES:
        raise ValueError("Source icon catalog exceeds its size limit.")
    data = json.loads(raw)
    required_fields = {"schema_version", "source_sha256", "source_bytes", "source_base_url", "channel_records", "logical_sha256"}
    if (not isinstance(data, dict) or set(data) != required_fields
            or type(data.get("schema_version")) is not int or data["schema_version"] != ICON_CATALOG_SCHEMA_VERSION
            or type(data.get("source_bytes")) is not int or data["source_bytes"] <= 0
            or not isinstance(data.get("source_base_url"), str)
            or any(not isinstance(data.get(key), str) or re.fullmatch(r"[0-9a-f]{64}", data[key]) is None
                   for key in ("source_sha256", "logical_sha256"))):
        raise ValueError("Source icon catalog has an invalid schema.")
    logical_payload = {key: value for key, value in data.items() if key != "logical_sha256"}
    logical_sha = hashlib.sha256(json.dumps(
        logical_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()
    if data["logical_sha256"] != logical_sha:
        raise ValueError("Source icon catalog logical SHA-256 does not match its payload.")
    digest = hashlib.sha256()
    source_bytes = 0
    with source_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            source_bytes += len(chunk)
    if (
        data["source_sha256"] != digest.hexdigest()
        or data["source_bytes"] != source_bytes
        or data["source_base_url"] != base_url
    ):
        raise ValueError("Source icon catalog does not match the XMLTV source and origin.")
    records = data.get("channel_records")
    if not isinstance(records, list) or len(records) > ICON_CATALOG_MAX_RECORDS:
        raise ValueError("Source icon catalog has an invalid channel-record list.")
    wanted_folds = {folded_identifier(value) for value in wanted_ids if folded_identifier(value)}
    wanted_name_keys = {exact_logo_name_key(value) for value in wanted_names if exact_logo_name_key(value)}
    icons: dict[str, str] = {}
    variants: dict[str, set[str]] = defaultdict(set)
    by_name: dict[str, set[str]] = defaultdict(set)
    total_text_bytes = 0
    total_names = 0
    for record in records:
        if not isinstance(record, dict) or set(record) != {"epg_id", "display_names", "icon_url"}:
            raise ValueError("Source icon catalog contains an invalid record.")
        source_id = record.get("epg_id")
        display_names = record.get("display_names")
        source_icon = record.get("icon_url")
        if (
            not isinstance(source_id, str) or len(source_id) > 300 or identifier(source_id) != source_id
            or not isinstance(display_names, list) or len(display_names) > ICON_CATALOG_MAX_NAMES_PER_RECORD
            or any(not isinstance(value, str) for value in display_names)
            or sum(len(value.encode("utf-8")) for value in display_names) > ICON_CATALOG_MAX_NAME_TEXT_BYTES
            or not isinstance(source_icon, str) or len(source_icon) > 2_000
            or (source_icon and safe_http_url(source_icon) != source_icon)
        ):
            raise ValueError("Source icon catalog contains an unsafe channel record.")
        total_text_bytes += sum(len(value.encode("utf-8")) for value in (source_id, source_icon, *display_names))
        total_names += len(display_names)
        if total_text_bytes > ICON_CATALOG_MAX_TEXT_BYTES or total_names > ICON_CATALOG_MAX_TOTAL_NAMES:
            raise ValueError("Source icon catalog exceeds its text limit.")
        folded = folded_identifier(source_id)
        if source_id and folded in wanted_folds:
            variants[folded].add(source_id)
            if source_icon:
                icons.setdefault(source_id, source_icon)
        if source_icon:
            for display_name in display_names:
                key = exact_logo_name_key(display_name)
                if key in wanted_name_keys:
                    by_name[key].add(source_icon)
    return icons, variants, {
        key: next(iter(values)) for key, values in by_name.items() if len(values) == 1
    }


def extract_source_icons(
    path: Path, wanted_ids: Iterable[str], *, base_url: str = ""
) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Compatibility wrapper for exact-ID callers."""

    icons, variants, _name_icons = extract_source_icon_catalog(
        path, wanted_ids, (), base_url=base_url
    )
    return icons, variants


def usable_source_icon(
    epg_id: str,
    icons: Mapping[str, str],
    variants_by_fold: Mapping[str, set[str]],
) -> str:
    if epg_id in icons:
        return icons[epg_id]
    variants = variants_by_fold.get(folded_identifier(epg_id), set())
    if len(variants) != 1:
        return ""
    return icons.get(next(iter(variants)), "")


def usable_exact_name_icon(
    row: Mapping[str, str], name_icons: Mapping[str, str], *,
    allow_canonical: bool = True, excluded_urls: Iterable[str] = (),
) -> str:
    names = (row.get("channel_name", ""),)
    if allow_canonical:
        names += (row.get("canonical_name", ""),)
    excluded = set(excluded_urls)
    candidates = {
        name_icons[key]
        for value in names
        if (key := exact_logo_name_key(value)) and key in name_icons
    } - excluded
    return next(iter(candidates)) if len(candidates) == 1 else ""


def own_name_logo(
    own: ListedName, icons: Mapping[str, str], variants_by_fold: Mapping[str, set[str]],
    registry: RegistryLogoIndex | None, countries: int = 0,
) -> tuple[str, str] | None:
    """(where it is from, the logo) of the channel with this name in this country.

    ``countries`` says how many have a channel of this name, if they are many.
    """
    for listing in own.listings:
        if icon := usable_source_icon(listing, icons, variants_by_fold):
            return "epgshare: the listing of its own name and country", icon
    if registry is None:
        return None
    source = "https://iptv-org.github.io/api/logos.json"
    if found := registry.named(own.name, own.countries):
        return f"iptv-org: {found[0]}, its own name in its country; {source}", found[1]
    if countries and (found := registry.brand(own.name, countries, own.countries)):
        return f"iptv-org: {found[0]}, the same name in {countries} countries; {source}", found[1]
    return None


def role_for(row: Mapping[str, str]) -> str:
    """The channel's role, unless it is a radio only by a guess that the row's own words deny.

    Discovery once took "|AM| CANADA" and "9:00 AM" for AM radio. The guide corrects that
    (``build_epg_streaming.build_metadata``), so AMC must not show the picture of a radio either.
    """
    role = normalized(row.get("channel_role", ""))
    if role == "radio" and normalized(row.get("metadata_locked", "")) not in TRUE_VALUES:
        return infer_role("\n".join(
            str(row.get(name) or "") for name in ("category_name", "channel_name", "canonical_name")))
    return role


def category_for(row: Mapping[str, str]) -> str:
    if role_for(row) == "radio":
        return "radio"
    genre = normalized(row.get("genre", ""))
    return genre if genre in CATEGORY_NAMES else "general"


def generated_category_fallback_allowed(row: Mapping[str, str]) -> bool:
    """Whether generic artwork truthfully describes a non-linear stream.

    ``AUTO_DUMMY`` describes the schedule source, not the channel's identity.
    Many ordinary linear broadcasters legitimately use a local channel-name
    guide while awaiting an exact schedule match, so that action must never be
    treated as permission to label them with a generic television/category
    symbol.
    """

    return role_for(row) in GENERATED_FALLBACK_ROLES


def generated_asset_for(
    row: Mapping[str, str],
    *,
    person_role: str = "",
    named_person: bool = False,
    extension: str = "png",
    movie_variant: str = "",
) -> tuple[str, str]:
    """Return ``(asset_name, local_file)`` for one generated fallback.

    Movie and music artwork comes from small transparent icon families.  The
    pattern selector strips display-quality labels and normalizes numbered
    series, so ``Movie 1`` and ``Movie 2`` share an image while a different
    channel-name pattern selects another stable variant.
    """
    category_name = row.get("category_name", "")
    channel_name = row.get("channel_name", "")
    role = normalized(person_role)
    category = category_for(row)
    if role == "singer":
        asset_name = select_icon_variant(
            "music",
            category_name,
            channel_name,
            named_singer=named_person,
        )
    elif role == "actor":
        asset_name = movie_variant or select_icon_variant(
            "movies", category_name, channel_name
        )
    elif category == "movies":
        asset_name = movie_variant or select_icon_variant(
            "movies", category_name, channel_name
        )
    elif category == "music":
        asset_name = select_icon_variant("music", category_name, channel_name)
    else:
        asset_name = category
    return asset_name, f"generated/category-{asset_name}-v3.{extension}"


def movie_scope(row: Mapping[str, str]) -> str:
    """Return an internal-only scope for adjacent provider name patterns."""
    return icon_variant_scope(
        row.get("server_id", ""), row.get("category_name", "")
    )


def movie_variant_key(row: Mapping[str, str]) -> tuple[str, str]:
    return (
        movie_scope(row),
        series_pattern_key(
            row.get("category_name", ""), row.get("channel_name", "")
        ),
    )


def stream_sort_key(value: str) -> tuple[int, int | str, str]:
    text = str(value or "").strip()
    if text.isdigit():
        return (0, int(text), text)
    return (1, text.casefold(), text)


def write_config(path: Path, rows: Iterable[Mapping[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=CONFIG_COLUMNS,
            extrasaction="ignore",
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in CONFIG_COLUMNS})
    temporary.replace(path)


def generate(
    *,
    mapping_csv: Path,
    source_xmltv: Path,
    base_config: Path,
    output_config: Path,
    logo_root: Path,
    asset_catalog: Path,
    brand_catalog: Path | None = None,
    source_base_url: str = "",
    source_icon_catalog: Path | None = None,
    channel_registry_dir: Path | None = None,
    guide_catalog: Path | None = None,
    category_extension: str = "png",
) -> dict[str, object]:
    if base_config.resolve() == output_config.resolve():
        raise ValueError(
            "The private generated output must not overwrite the checked-in "
            "base icon config."
        )
    repository_root = Path(__file__).resolve().parents[1]
    try:
        repository_relative = output_config.resolve().relative_to(repository_root)
    except ValueError:
        repository_relative = None
    if repository_relative is not None and (
        not repository_relative.parts or repository_relative.parts[0] != ".build"
    ):
        raise ValueError(
            "A private generated output inside the repository must be under "
            "the ignored .build directory."
        )
    mapping_headers, mapping_rows = read_csv(mapping_csv)
    required = {"server_id", "stream_id", "enabled", "channel_name", "epg_id"}
    missing = sorted(required - set(mapping_headers))
    if missing:
        raise ValueError("Mapping CSV is missing: " + ", ".join(missing))

    enabled_rows = [row for row in mapping_rows if is_enabled(row.get("enabled", ""))]
    config_headers, base_rows = read_csv(base_config)
    if config_headers and tuple(config_headers) != CONFIG_COLUMNS:
        missing_config = sorted(set(CONFIG_COLUMNS) - set(config_headers))
        if missing_config:
            raise ValueError("Icon config is missing: " + ", ".join(missing_config))
    if any(
        str(row.get("notes", "") or "").startswith(EPHEMERAL_NOTE_PREFIXES)
        for row in base_rows
    ):
        raise ValueError(
            "The checked-in base icon config contains private generated rows."
        )
    portraits = portrait_asset_index(
        asset_catalog=asset_catalog,
        logo_root=logo_root,
    )
    brands = brand_logo_index(
        brand_catalog or Path("config/brand_logos.csv")
    )
    registry_logos = RegistryLogoIndex.from_directory(channel_registry_dir) if channel_registry_dir else None
    own_names = read_names(enabled_rows, (
        entry.epg_id for entry in parse_all_sources_text(guide_catalog.read_bytes()).entries)) if guide_catalog else {}
    many = in_many_countries(own_names.values())

    wanted_source_ids = {
        identifier(row.get("epg_id", ""))
        for row in enabled_rows
        if requested_source(row) == "epgshare01"
        and identifier(row.get("epg_id", ""))
    }.union(*(own.listings for own in own_names.values()))
    wanted_source_names = {
        value
        for row in enabled_rows
        for value in (row.get("channel_name", ""), row.get("canonical_name", ""))
        if exact_logo_name_key(value)
    }
    if source_icon_catalog is not None:
        source_icons, source_variants, source_name_icons = read_source_icon_catalog(
            source_icon_catalog, source_xmltv, wanted_source_ids,
            wanted_source_names, base_url=source_base_url,
        )
    else:
        source_icons, source_variants, source_name_icons = extract_source_icon_catalog(
            source_xmltv, wanted_source_ids, wanted_source_names,
            base_url=source_base_url,
        )

    manual_matches: set[tuple[str, str]] = set()
    for row in enabled_rows:
        identity = (
            str(row.get("server_id", "") or "").strip(),
            identifier(row.get("stream_id", "")),
        )
        if any(
            override_matches(row, override)
            and local_override_is_usable(override, logo_root)
            for override in base_rows
        ):
            manual_matches.add(identity)

    ephemeral_rows: list[dict[str, str]] = []
    covered_by = Counter()
    category_counts = Counter()
    named_counts = Counter()
    ordered_movie_rows = []
    for candidate in sorted(
        enabled_rows,
        key=lambda item: (
            str(item.get("server_id", "") or "").strip(),
            stream_sort_key(identifier(item.get("stream_id", ""))),
        ),
    ):
        candidate_role, _candidate_subject = classify_person_subject(
            candidate.get("category_name", ""), candidate.get("channel_name", "")
        )
        if candidate_role == "actor" or (
            candidate_role != "singer" and category_for(candidate) == "movies"
        ):
            ordered_movie_rows.append(
                (
                    movie_scope(candidate),
                    candidate.get("category_name", ""),
                    candidate.get("channel_name", ""),
                )
            )
    movie_variants = allocate_movie_variants(ordered_movie_rows)

    for row in enabled_rows:
        server_id = str(row.get("server_id", "") or "").strip()
        stream_id = identifier(row.get("stream_id", ""))
        identity = (server_id, stream_id)
        if safe_http_url(row.get("logo_url", "")):
            covered_by["mapping_logo"] += 1
            continue
        if identity in manual_matches:
            covered_by["manual_override"] += 1
            continue

        # Exact broadcaster identity takes priority over inferred content or
        # person artwork, even when the schedule itself is locally generated.
        source = requested_source(row)
        epg_id = identifier(row.get("epg_id", ""))
        identity_conflict = (
            registry_logos.selected_id_identity_conflict(row)
            if registry_logos else False
        )
        selected_source_icon = usable_source_icon(epg_id, source_icons, source_variants)
        if source == "epgshare01" and not identity_conflict and selected_source_icon:
            covered_by["source_xmltv"] += 1
            continue

        source_name_icon = usable_exact_name_icon(
            row, source_name_icons, allow_canonical=not identity_conflict,
            excluded_urls=(selected_source_icon,) if identity_conflict else (),
        )
        if source_name_icon:
            ephemeral_rows.append(
                {
                    "enabled": "true",
                    "server_id": server_id,
                    "stream_id": stream_id,
                    "epg_id": "",
                    "channel_name": identifier(row.get("channel_name", "")),
                    "icon_url": source_name_icon,
                    "local_file": "",
                    "priority": "350",
                    "notes": (
                        f"{SOURCE_NAME_LOGO_NOTE_PREFIX} unique exact "
                        "EPGShare display-name match"
                    ),
                }
            )
            covered_by["source_name_xmltv"] += 1
            continue

        registry_logo = registry_logos.lookup(row) if registry_logos else None
        if registry_logo:
            registry_channel, registry_url = registry_logo
            ephemeral_rows.append({
                "enabled": "true", "server_id": server_id, "stream_id": stream_id,
                "epg_id": "", "channel_name": identifier(row.get("channel_name", "")),
                "icon_url": registry_url, "local_file": "", "priority": "325",
                "notes": (f"{REGISTRY_LOGO_NOTE_PREFIX} {registry_channel}; "
                          "unique exact current channel; https://iptv-org.github.io/api/logos.json"),
            })
            covered_by["registry_logo"] += 1
            continue

        brand_id = exact_brand_id(row)
        brand = brands.get(brand_id)
        if brand is not None:
            ephemeral_rows.append(
                {
                    "enabled": "true",
                    "server_id": server_id,
                    "stream_id": stream_id,
                    "epg_id": "",
                    "channel_name": identifier(row.get("channel_name", "")),
                    "icon_url": brand["icon_url"],
                    "local_file": "",
                    "priority": "300",
                    "notes": (
                        f"{BRAND_LOGO_NOTE_PREFIX} {brand_id}; exact anchored "
                        f"brand family; source {brand['source_page_url']}"
                    ),
                }
            )
            covered_by["brand_logo"] += 1
            continue

        role, raw_subject = classify_person_subject(
            row.get("category_name", ""), row.get("channel_name", "")
        )
        if raw_subject:
            subject = canonical_name(raw_subject)
            subject_key = normalized_key(subject)
            asset = portraits.get(subject_key)
            if asset is not None:
                ephemeral_rows.append(
                    {
                        "enabled": "true",
                        "server_id": server_id,
                        "stream_id": stream_id,
                        "epg_id": "",
                        "channel_name": identifier(row.get("channel_name", "")),
                        "icon_url": "",
                        "local_file": str(asset["local_file"]),
                        "priority": "400",
                        "notes": (
                            f"{NAMED_PORTRAIT_NOTE_PREFIX} {subject}; "
                            "exact public subject asset "
                            f"{asset.get('asset_id', '')}"
                        ),
                    }
                )
                covered_by["named_portrait"] += 1
                named_counts[f"{role}_portrait"] += 1
                continue

            asset_name, local_file = generated_asset_for(
                row,
                person_role=role,
                named_person=True,
                extension=category_extension,
                movie_variant=movie_variants.get(movie_variant_key(row), ""),
            )
            if not (logo_root / local_file).is_file():
                raise FileNotFoundError(f"Missing generated icon: {logo_root / local_file}")
            ephemeral_rows.append(
                {
                    "enabled": "true",
                    "server_id": server_id,
                    "stream_id": stream_id,
                    "epg_id": "",
                    "channel_name": identifier(row.get("channel_name", "")),
                    "icon_url": "",
                    "local_file": local_file,
                    "priority": "200",
                    "notes": (
                        f"{NAMED_SYMBOL_NOTE_PREFIX} {role} {subject}; "
                        f"transparent {asset_name} fallback; replace with a "
                        "reviewed exact portrait when available"
                    ),
                }
            )
            covered_by["named_symbol"] += 1
            named_counts[f"{role}_symbol"] += 1
            category_counts[asset_name] += 1
            continue

        if (
            requested_source(row) != "dummy"
            and normalized(row.get("action", "")) != "auto_dummy"
        ) or not generated_category_fallback_allowed(row):
            own = own_names.get(identity)
            own_logo = own and own_name_logo(
                own, source_icons, source_variants, registry_logos, many.get(own.name, 0))
            if own_logo:
                note, icon_url = own_logo
                ephemeral_rows.append({
                    "enabled": "true", "server_id": server_id, "stream_id": stream_id,
                    "epg_id": "", "channel_name": identifier(row.get("channel_name", "")),
                    "icon_url": icon_url, "local_file": "", "priority": "5",
                    "notes": f"{OWN_NAME_LOGO_NOTE_PREFIX} {note}",
                })
                covered_by["own_name_and_country"] += 1
                continue
            # A blank icon is preferable to falsely labelling a real channel
            # with a generic news/sports/television symbol.  The provider icon
            # remains available through ``logo_url`` when one exists, and a
            # future exact catalog or reviewed brand match can fill the gap.
            covered_by["real_channel_no_override"] += 1
            continue

        asset_name, local_file = generated_asset_for(
            row,
            person_role=role,
            extension=category_extension,
            movie_variant=movie_variants.get(movie_variant_key(row), ""),
        )
        if not (logo_root / local_file).is_file():
            raise FileNotFoundError(f"Missing generated icon: {logo_root / local_file}")
        ephemeral_rows.append(
            {
                "enabled": "true",
                "server_id": server_id,
                "stream_id": stream_id,
                "epg_id": "",
                "channel_name": identifier(row.get("channel_name", "")),
                "icon_url": "",
                "local_file": local_file,
                "priority": "10",
                "notes": (
                    f"{GENERATED_NOTE_PREFIX} {asset_name}; replace with reviewed "
                    "exact artwork when available"
                ),
            }
        )
        category_counts[asset_name] += 1
        covered_by["generated_fallback"] += 1

    ephemeral_rows.sort(
        key=lambda row: (
            row["server_id"],
            stream_sort_key(row["stream_id"]),
            row["channel_name"].casefold(),
            row["channel_name"],
        )
    )
    exact_keys = [(row["server_id"], row["stream_id"]) for row in ephemeral_rows]
    if len(exact_keys) != len(set(exact_keys)):
        raise ValueError("Generated icon rows contain duplicate server/stream keys.")

    if sum(covered_by.values()) != len(enabled_rows):
        raise AssertionError("Icon coverage accounting does not match enabled rows.")
    write_config(output_config, [*base_rows, *ephemeral_rows])
    return {
        "enabled_mapping_rows": len(enabled_rows),
        "preserved_base_config_rows": len(base_rows),
        "generated_fallback_rows": covered_by["generated_fallback"],
        "named_portrait_rows": covered_by["named_portrait"],
        "named_symbol_rows": covered_by["named_symbol"],
        "brand_logo_rows": covered_by["brand_logo"],
        "registry_logo_rows": covered_by["registry_logo"],
        "own_name_logo_rows": covered_by["own_name_and_country"],
        "named_fallback_rows": 0,
        "final_private_config_rows": len(base_rows) + len(ephemeral_rows),
        "coverage": dict(sorted(covered_by.items())),
        "generated_categories": dict(sorted(category_counts.items())),
        "named_assets": dict(sorted(named_counts.items())),
        "source_catalog_ids_with_icons": len(source_icons),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mapping-csv", type=Path, required=True)
    parser.add_argument("--source-xmltv", type=Path, required=True)
    parser.add_argument("--source-base-url", default="")
    parser.add_argument("--source-icon-catalog", type=Path)
    parser.add_argument("--channel-registry-dir", type=Path)
    parser.add_argument("--guide-catalog", type=Path, help="EPGShare's text list of guide IDs")
    parser.add_argument(
        "--base-config", type=Path, default=Path("config/channel_icons.csv")
    )
    parser.add_argument("--output-config", type=Path, required=True)
    parser.add_argument("--logo-root", type=Path, default=Path("assets/logos"))
    parser.add_argument(
        "--asset-catalog",
        type=Path,
        default=Path("assets/logos/icon_catalog.csv"),
    )
    parser.add_argument(
        "--brand-catalog",
        type=Path,
        default=Path("config/brand_logos.csv"),
    )
    parser.add_argument(
        "--category-extension", choices=("png", "svg"), default="png"
    )
    args = parser.parse_args()
    summary = generate(
        mapping_csv=args.mapping_csv,
        source_xmltv=args.source_xmltv,
        base_config=args.base_config,
        output_config=args.output_config,
        logo_root=args.logo_root,
        asset_catalog=args.asset_catalog,
        brand_catalog=args.brand_catalog,
        source_base_url=args.source_base_url,
        source_icon_catalog=args.source_icon_catalog,
        channel_registry_dir=args.channel_registry_dir,
        guide_catalog=args.guide_catalog,
        category_extension=args.category_extension,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
