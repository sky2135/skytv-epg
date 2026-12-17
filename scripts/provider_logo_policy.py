#!/usr/bin/env python3
"""Decide when a provider's own ``stream_icon`` may become a public logo.

A provider icon is evidence for exactly one stream: the stream the provider
returned it with. It is never matched by name and never moved to another
stream. Before it can leave the private inventory it must be a plain public
http(s) image URL (no query, credentials, port or fragment), it must not be
hosted on an IP address or on any configured provider panel host (or a host
under the same registered domain), and it must not contain any configured
provider credential in any spelling. The inventory step applies the full
credential-reflection policy of every configured server on top of these
structural rules; the build applies them again before publication.
"""
from __future__ import annotations

import csv
import io
import ipaddress
from typing import Any, Iterable, Mapping
from urllib.parse import unquote, urlsplit

try:
    from .logo_enrichment import normalize_logo_url
except ImportError:  # pragma: no cover - script execution path
    from logo_enrichment import normalize_logo_url


IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg")
STREAM_ID_KEYS = ("stream_id", "streamId", "channel_id", "channelId", "live_id", "liveId")
ICON_KEY = "stream_icon"
INVENTORY_COLUMN = "provider_logo_url"
MAX_ICON_CHARS = 2_000
MAX_INVENTORY_BYTES = 256 * 1024 * 1024
MAX_INVENTORY_ROWS = 750_000
# Second-level labels under which registrations happen one level deeper
# (for example ``example.co.uk``). Over-grouping only refuses more icons.
_SHARED_SECOND_LEVEL = frozenset({
    "ac", "co", "com", "edu", "gov", "ltd", "me", "ne", "net", "or", "org", "plc", "sch",
})


def registered_domain(host: str) -> str:
    labels = [label for label in str(host or "").casefold().strip(".").split(".") if label]
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SHARED_SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def private_host_set(base_urls: Iterable[str]) -> frozenset[str]:
    """Hostnames of configured provider panels (never published)."""
    hosts = set()
    for value in base_urls:
        text = str(value or "").strip()
        if not text:
            continue
        try:
            host = urlsplit(text if "://" in text else "http://" + text).hostname or ""
        except ValueError:
            continue
        if host:
            hosts.add(host.casefold().strip("."))
    return frozenset(hosts)


def vet_provider_logo_url(
    raw: object,
    *,
    private_hosts: Iterable[str] = (),
    credentials: Iterable[str] = (),
) -> tuple[str, str]:
    """Return ``(public_url, "")`` or ``("", refusal_reason)``.

    ``credentials`` are configured usernames/passwords. Any of them inside the
    URL (raw or decoded, any case) refuses the icon; values shorter than four
    characters are refused only as a whole path segment so that ordinary
    words do not block every logo.
    """
    if not isinstance(raw, str) or not raw.strip():
        return "", "missing"
    text = raw.strip()
    if len(text) > MAX_ICON_CHARS:
        return "", "invalid_url"
    url = normalize_logo_url(text)
    if not url:
        return "", "invalid_url"
    parts = urlsplit(url)
    host = (parts.hostname or "").casefold()
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        return "", "ip_host"
    hosts = {value.casefold().strip(".") for value in private_hosts if value}
    domains = {registered_domain(value) for value in hosts}
    folded_forms = {text.casefold(), url.casefold(), unquote(text).casefold(), unquote(url).casefold()}
    if (host in hosts or any(host.endswith("." + value) for value in hosts)
            or registered_domain(host) in domains
            or any(value in form for value in hosts for form in folded_forms)):
        return "", "provider_host"
    segments = {segment.casefold() for segment in unquote(parts.path).split("/") if segment}
    for secret in credentials:
        secret = str(secret or "").strip().casefold()
        if not secret:
            continue
        if secret in segments or (len(secret) >= 4 and any(secret in form for form in folded_forms)):
            return "", "credential"
    # A URL without an image file suffix is kept here but is published only
    # after a successful image check (see provider_logo_publishable).
    return url, ""


def has_image_suffix(url: str) -> bool:
    try:
        return unquote(urlsplit(url).path).casefold().endswith(IMAGE_SUFFIXES)
    except ValueError:
        return False


def provider_logo_publishable(url: str, verification: Mapping[str, Mapping[str, Any]] | None) -> bool:
    """A provider icon needs an image path or a successful image check."""
    status = (verification or {}).get(url, {}).get("status", "unchecked")
    if status in {"http_error", "invalid_image"}:
        return False
    return status == "valid_image" or has_image_suffix(url)


def _stream_id(row: Mapping[str, Any], *, allow_generic_id: bool) -> str:
    for key in STREAM_ID_KEYS + (("id",) if allow_generic_id else ()):
        value = row.get(key)
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def provider_icon_candidates(payload: Any) -> dict[str, str]:
    """Map stream ID to its raw ``stream_icon`` from a get_live_streams payload.

    The collection shapes mirror the inventory parser. A stream that appears
    twice with different icons gets none.
    """
    collections: list[tuple[list[Any], bool]] = []
    if isinstance(payload, list):
        collections.append((payload, True))
    elif isinstance(payload, dict):
        for key in ("streams", "live_streams", "liveStreams", "channels", "data", "results", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                collections.append((value, True))
            elif isinstance(value, dict):
                nested = list(value.values())
                if nested and all(isinstance(row, dict) for row in nested):
                    collections.append((nested, True))
        collections.append(([payload], False))
        if payload and all(isinstance(value, dict) for value in payload.values()):
            collections.append((list(payload.values()), True))
    icons: dict[str, str] = {}
    conflicted: set[str] = set()
    for collection, allow_generic_id in collections:
        for row in collection:
            if not isinstance(row, Mapping):
                continue
            stream_id = _stream_id(row, allow_generic_id=allow_generic_id)
            icon = row.get(ICON_KEY)
            if not stream_id or not isinstance(icon, str) or not icon.strip():
                continue
            previous = icons.get(stream_id)
            if previous is not None and previous != icon:
                conflicted.add(stream_id)
            icons[stream_id] = icon
    for stream_id in conflicted:
        icons.pop(stream_id, None)
    return icons


def provider_logos_from_inventory(
    content: bytes,
    selected_servers: Iterable[str],
    *,
    private_hosts: Iterable[str] = (),
) -> tuple[dict[tuple[str, str], str], dict[str, int]]:
    """Read vetted provider logos from the same run's private inventory.csv.

    Each value is checked again; anything that is not already in the exact
    public form is dropped rather than repaired.
    """
    counts = {"accepted": 0, "refused": 0}
    if len(content) > MAX_INVENTORY_BYTES:
        raise ValueError("Provider inventory exceeds its size limit.")
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    if INVENTORY_COLUMN not in (reader.fieldnames or ()):
        return {}, counts
    selected = set(selected_servers)
    hosts = tuple(private_hosts)
    logos: dict[tuple[str, str], str] = {}
    duplicates: set[tuple[str, str]] = set()
    for number, row in enumerate(reader, start=1):
        if number > MAX_INVENTORY_ROWS:
            raise ValueError("Provider inventory has too many rows.")
        raw = row.get(INVENTORY_COLUMN) or ""
        if not raw:
            continue
        key = (str(row.get("server_id") or "").strip(), str(row.get("stream_id") or "").strip())
        url, reason = vet_provider_logo_url(raw, private_hosts=hosts)
        if key[0] not in selected or not key[1] or reason or url != raw:
            counts["refused"] += 1
            continue
        if key in logos:
            duplicates.add(key)
        logos[key] = url
    for key in duplicates:
        logos.pop(key, None)
        counts["refused"] += 1
    counts["accepted"] = len(logos)
    return logos, counts
