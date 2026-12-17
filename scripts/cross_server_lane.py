"""Bounded automatic lane for mappings already approved on another server.

``learn_from_approved_report`` lists REVIEW rows whose channel identity
(``skytv_epg_country_identity.channel_key``) and market already carry an
approved EPGShare mapping on a different provider server.  This module turns
the unanimous cases into automatic proposals, without network or Sheet access,
that still enter the same fail-closed finalization path as every other
automatic EPGShare mapping:

* only existing disabled REVIEW rows (the sync layer's REVIEW recheck
  allowlist) and newly discovered rows, and only when v8 produced no
  approvable real match: no structural match at all, or a structural match
  withheld only by competition whose target is the very ID approved elsewhere;
* never adult, event, music, radio, PPV, virtual or timeshift rows, headings,
  generic numbered names, quarantined/open-alert rows, manual provisional
  choices (excluded by the sync layer) or rows that keep a provider-native
  guide on Server 2/3;
* the support must be unanimous: every approved, enabled, non-synthetic
  EPGShare row with the same channel key in the provider's market(s) names one
  exact ID.  At least one supporting row must live on another server, still
  carry the same provider label (not quarantined), and have human
  (``MANUAL``/``APPROVED``) or row-bound machine provenance (``auto-map-v2`` /
  ``ai-verified-v2``).  Unbound legacy rows can only veto, never support;
* rows produced by this lane are never evidence (no chaining) and, because
  ``cross_server_approved`` is not a safe structural method, never become
  learned alias knowledge;
* the ID must be an exact, corroborated, real catalog ID of that one market,
  and must pass the same programme gate (``ScheduleEvidence.verifies`` /
  ``finalize_proposal``);
* when HD/SD (or other same-name) variants compete in the catalog, the
  provider row's picture-quality label must equal that of every supporting
  row; otherwise the variant choice is ambiguous and the row is left alone;
* a per-server cap bounds every run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Mapping

import build_epg_streaming as streaming
import country_identity_lane as country_lane
import match_confidence as confidence
import skytv_epg_country_identity as ci
from skytv_epg_auto_match_v1 import (
    SAFE_REAL_METHODS,
    CatalogSnapshot,
    MatchProposal,
    ScheduleEvidence,
    _bounded,
    _market_code,
    automatic_mapping_binding_sha256,
)


METHOD = confidence.CROSS_SERVER_METHOD
NOTE_MARKER = "cross-server-v1"
POLICY_VERSION = 1
LANE_NEW = country_lane.LANE_NEW
LANE_REVIEW = "review"
CROSS_SERVER_LIMITS = (0, 100, 500, 2500)
MAX_CROSS_SERVER_LIMIT = max(CROSS_SERVER_LIMITS)

TIER_HUMAN = "human"
TIER_BOUND = "bound"
TIER_LEGACY = "legacy"
STRONG_TIERS = frozenset({TIER_HUMAN, TIER_BOUND})

HUMAN_ACTIONS = frozenset({"MANUAL", "APPROVED"})
APPROVED_ACTIONS = HUMAN_ACTIONS.union({"AUTO_EPGSHARE"})
EPGSHARE_SOURCES = frozenset({"epgshare", "epgshare01"})
NATIVE_GUIDE_SERVERS = frozenset({"server_2", "server_3"})

_QUALITY_TOKENS = frozenset(
    {"sd", "hd", "fhd", "uhd", "4k", "8k", "hdr", "hevc", "h265", "h264",
     "480p", "576p", "720p", "1080p", "2160p", "50fps", "60fps"}
)
_MUSIC_RE = re.compile(r"\b(?:music|musique|musica|musik|songs?|karaoke|concerts?)\b")
# ``infer_role`` misses a spaced "+1" ("HBO +1"); timeshift feeds never share
# the main channel's schedule, so match them here as well.
_TIMESHIFT_RE = re.compile(
    r"(?<!\+)\+\d{1,2}(?![\d.,:])|(?<![\w+])\+\s\d{1,2}(?![\d.,:])"
    r"|\bplus\s+(?:one|1)\b|\btime\s?shift\b"
)
_SYNTHETIC_ID_RE = re.compile(
    r"(?:\ASynthetic\.|(?:^|[._/\\-])dummy(?:[._/\\-]|$))", re.IGNORECASE
)
_LANE_NOTE_RE = re.compile(
    rf"method={METHOD}\b|{re.escape(NOTE_MARKER)}", re.IGNORECASE
)
_AUTO_MAP_V2_RE = re.compile(
    r"(?:\A| \| )auto-map-v2 "
    r"method=(?P<method>[a-z0-9_]+); "
    r"market=(?P<market>[A-Z0-9_]+); "
    r"source_sha256=(?P<source_sha256>[0-9a-f]{64}); "
    r"binding_sha256=(?P<binding_sha256>[0-9a-f]{64})(?= \| |\Z)"
)
_OWN_PROVENANCE_RE = re.compile(
    rf"\Aauto-map-v2 method={METHOD}; market=[A-Z0-9_]+; "
    r"source_sha256=[0-9a-f]{64}; binding_sha256=[0-9a-f]{64}(?= \| |\Z)"
)

STAT_FIELDS = (
    "limit",
    "eligible_rows",
    "excluded_special_rows",
    "skipped_matcher_decided_rows",
    "no_market_rows",
    "no_support_rows",
    "conflict_rows",
    "refused_weak_support_rows",
    "refused_market_rows",
    "refused_matcher_conflict_rows",
    "refused_catalog_rows",
    "refused_variant_rows",
    "proposed_rows",
    "human_support_rows",
    "bound_support_rows",
    "deferred_by_limit_rows",
    "probed_rows",
    "rejected_programme_gate_rows",
    "applied_rows",
    "new_applied_rows",
    "review_applied_rows",
    # Diagnostic only (match_confidence.py); never gates anything.
    "confidence_scored_rows",
    "confidence_mean",
    "confidence_min",
    "confidence_low_rows",
)


def empty_stats(limit: int = 0) -> dict[str, int]:
    stats = {name: 0 for name in STAT_FIELDS}
    stats["limit"] = int(limit)
    return stats


def validate_limit(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value not in CROSS_SERVER_LIMITS:
        raise ValueError(
            "Cross-server limit must be one of: "
            + ", ".join(str(choice) for choice in CROSS_SERVER_LIMITS) + "."
        )
    return value


def _text(value: object) -> str:
    return str(value if value is not None else "").strip()


def quality_tag(channel_name: object) -> frozenset[str]:
    """Picture-quality words of a provider label (``HD``, ``FHD``, ``4K`` ...)."""

    words = re.findall(r"[a-z0-9]+", ci._ascii(channel_name).casefold())
    return frozenset(word for word in words if word in _QUALITY_TOKENS)


def is_lane_produced(row: Mapping[str, Any]) -> bool:
    return bool(_LANE_NOTE_RE.search(_text(row.get("notes"))))


def _enabled(row: Mapping[str, Any]) -> bool:
    try:
        return streaming.parse_bool(row.get("enabled", ""), default=False, field_name="enabled")
    except streaming.BuildError:
        return False


def bound_auto_map_method(row: Mapping[str, Any], market: str) -> str:
    """Method of a verified row-bound ``auto-map-v2`` record, else ``""``.

    The binding covers server, stream, label, category, target, method, market
    and source digest, so a copied or edited record does not verify.
    """

    notes = streaming.clean_text(row.get("notes", ""), 2000)
    matches = tuple(_AUTO_MAP_V2_RE.finditer(notes))
    if notes.count("auto-map-v2") != 1 or len(matches) != 1:
        return ""
    fields = matches[0].groupdict()
    if _market_code(fields["market"]) != _market_code(market):
        return ""
    try:
        expected = automatic_mapping_binding_sha256(
            server_id=row.get("server_id", ""),
            stream_id=row.get("stream_id", ""),
            channel_name=streaming.clean_identifier(row.get("channel_name", ""), 300),
            category_name=streaming.clean_text(row.get("category_name", ""), 200),
            epg_id=streaming.clean_identifier(row.get("epg_id", ""), 300),
            match_method=fields["method"],
            market=fields["market"],
            source_sha256=fields["source_sha256"],
        )
    except (streaming.BuildError, ValueError):
        return ""
    return fields["method"] if fields["binding_sha256"] == expected else ""


@dataclass(frozen=True)
class SupportEntry:
    server_id: str
    stream_id: str
    epg_id: str
    market: str  # lower-case guide market, e.g. "ro"
    tier: str
    quality: frozenset[str]
    current: bool  # same provider label as the Sheet and not quarantined


@dataclass
class ApprovedSupportIndex:
    """Approved real mappings by (channel_key, market); lane rows excluded."""

    by_key_market: dict[tuple[str, str], list[SupportEntry]] = field(default_factory=dict)

    @classmethod
    def from_rows(
        cls,
        rows: Iterable[Mapping[str, Any]],
        *,
        current_keys: Iterable[tuple[str, str]],
        quarantined_keys: Iterable[tuple[str, str]] = (),
        extra_bound: Callable[[Mapping[str, Any], str], bool] | None = None,
    ) -> "ApprovedSupportIndex":
        current = frozenset(current_keys)
        quarantined = frozenset(quarantined_keys)
        index = cls()
        for row in rows:
            action = _text(row.get("action")).upper()
            source = _text(row.get("source")).casefold()
            epg_id = streaming.clean_identifier(row.get("epg_id", ""), 300)
            if (
                action not in APPROVED_ACTIONS
                or source not in EPGSHARE_SOURCES
                or not _enabled(row)
                or not epg_id
                or _SYNTHETIC_ID_RE.search(epg_id)
                or "coverage-fallback-v1" in _text(row.get("notes"))
                or is_lane_produced(row)
            ):
                continue
            market = confidence.guide_market(epg_id)
            channel_key = ci.channel_key(row.get("channel_name", ""))
            if not market or len(channel_key) < 2:
                continue
            own_markets = ci.provider_markets(row.get("channel_name", ""), row.get("category_name", ""))
            if own_markets and market not in own_markets:
                continue  # the label names another country: not evidence here
            if action in HUMAN_ACTIONS:
                tier = TIER_HUMAN
            else:
                method = bound_auto_map_method(row, market)
                if (method and method != METHOD) or (
                    extra_bound is not None and extra_bound(row, market.upper())
                ):
                    tier = TIER_BOUND
                else:
                    tier = TIER_LEGACY
            key = (
                streaming.normalize_server_id(row.get("server_id", "")),
                streaming.clean_identifier(row.get("stream_id", ""), 120),
            )
            index.by_key_market.setdefault((channel_key, market), []).append(
                SupportEntry(
                    server_id=key[0],
                    stream_id=key[1],
                    epg_id=epg_id,
                    market=market,
                    tier=tier,
                    quality=quality_tag(row.get("channel_name", "")),
                    current=key in current and key not in quarantined,
                )
            )
        return index

    def __len__(self) -> int:
        return sum(len(items) for items in self.by_key_market.values())

    def lookup(
        self, channel_key: str, markets: Iterable[str], *, exclude: tuple[str, str]
    ) -> tuple[SupportEntry, ...]:
        found: list[SupportEntry] = []
        for market in dict.fromkeys(_text(value).casefold() for value in markets):
            for entry in self.by_key_market.get((channel_key, market), ()):
                if (entry.server_id, entry.stream_id) != tuple(exclude):
                    found.append(entry)
        return tuple(found)


@dataclass(frozen=True)
class CrossServerCandidate:
    key: tuple[str, str]
    lane: str
    market: str  # upper-case catalog region, e.g. "RO"
    epg_id: str
    source_server: str
    tier: str  # strongest supporting tier
    support_servers: int

    @property
    def candidate_ids(self) -> tuple[str, ...]:
        return (self.epg_id,)


def row_exclusion_reason(row: Mapping[str, Any], *, lane: str) -> str:
    """Return why a row may never use this lane, or ``""`` when it may."""

    if lane not in {LANE_NEW, LANE_REVIEW}:
        return "row is outside the new and REVIEW lanes"
    # Heading, role (radio/event/ppv/virtual/timeshift), adult and generic
    # numbered checks are shared with the country lane.
    reason = country_lane.row_exclusion_reason(row, lane=country_lane.LANE_NEW)
    if reason:
        return reason
    evidence = "\n".join(
        _text(row.get(name)) for name in ("channel_name", "category_name")
    ).casefold()
    if _text(row.get("genre")).casefold() == "music" or _MUSIC_RE.search(evidence):
        return "music channel"
    if _TIMESHIFT_RE.search(_text(row.get("channel_name")).casefold()):
        return "timeshift channel"
    if lane == LANE_REVIEW:
        if _text(row.get("action")).upper() != "REVIEW" or _enabled(row):
            return "row is not a disabled REVIEW row"
    server_id = streaming.normalize_server_id(row.get("server_id", ""))
    if (
        server_id in NATIVE_GUIDE_SERVERS
        and _text(row.get("source")).casefold() == "panel"
        and _text(row.get("epg_id"))
    ):
        return "provider-native guide is preferred"
    return ""


def _withheld_real_target(proposal: MatchProposal) -> str:
    """v8's safe structural target when only finalization rules withheld it."""

    if (
        not proposal.eligible_for_finalization
        and proposal.matcher_action == "AUTO_EPGSHARE"
        and str(proposal.match_method or "").casefold() in SAFE_REAL_METHODS
        and proposal.target_source == "epgshare01"
        and proposal.target_epg_id
        and not str(proposal.decision_reason or "").startswith("Matcher failed closed")
    ):
        return str(proposal.target_epg_id)
    return ""


def row_markets(row: Mapping[str, Any], base: MatchProposal) -> tuple[str, ...]:
    markets = ci.provider_markets(row.get("channel_name", ""), row.get("category_name", ""))
    if markets:
        return tuple(markets)
    explicit = _market_code(base.explicit_market)
    if base.route_explicit and re.fullmatch(r"[A-Z]{2}", explicit):
        return (explicit.casefold(),)
    return ()


def evaluate_row(
    *,
    key: tuple[str, str],
    lane: str,
    row: Mapping[str, Any],
    base: MatchProposal,
    support: ApprovedSupportIndex,
    competitors: country_lane.CompetitorIndex,
    matcher_catalog: CatalogSnapshot,
) -> tuple[str, CrossServerCandidate | None]:
    """Return (stat name, candidate) for one row whose v8 result is final."""

    if row_exclusion_reason(row, lane=lane):
        return "excluded_special_rows", None
    withheld = _withheld_real_target(base)
    if not withheld and not country_lane.matcher_left_row_unmatched(base):
        return "skipped_matcher_decided_rows", None
    markets = row_markets(row, base)
    if not markets:
        return "no_market_rows", None
    channel_key = ci.channel_key(row.get("channel_name", ""))
    if len(channel_key) < 2:
        return "no_support_rows", None
    entries = support.lookup(channel_key, markets, exclude=key)
    if not entries:
        return "no_support_rows", None
    target_ids = {entry.epg_id for entry in entries}
    if len(target_ids) != 1:
        return "conflict_rows", None
    epg_id = next(iter(target_ids))
    strong = [
        entry for entry in entries
        if entry.server_id != key[0] and entry.current and entry.tier in STRONG_TIERS
    ]
    if not strong:
        return "refused_weak_support_rows", None
    market = _market_code(entries[0].market)
    base_market = _market_code(base.explicit_market)
    if base.route_explicit and re.fullmatch(r"[A-Z]{2}", base_market) and base_market != market:
        return "refused_market_rows", None
    if withheld and withheld != epg_id:
        return "refused_matcher_conflict_rows", None
    if (
        not withheld
        and base.target_epg_id
        and base.target_epg_id != epg_id
        and frozenset(_market_code(v) for v in matcher_catalog.target_regions(base.target_epg_id))
        == frozenset({market})
    ):
        return "refused_matcher_conflict_rows", None
    if not (
        matcher_catalog.contains_unambiguous_exact(epg_id)
        and matcher_catalog.target_kinds(epg_id) == frozenset({"real"})
        and frozenset(_market_code(v) for v in matcher_catalog.target_regions(epg_id))
        == frozenset({market})
        and not _SYNTHETIC_ID_RE.search(epg_id)
    ):
        return "refused_catalog_rows", None
    parsed = ci.guide_key(epg_id)
    rivals = set(competitors.competitors((market,), channel_key))
    if parsed:
        rivals.update(competitors.competitors((market,), parsed[0]))
    if base.second_epg_id:
        rivals.add(str(base.second_epg_id))
    rivals.discard(epg_id)
    if rivals:
        own_quality = quality_tag(row.get("channel_name", ""))
        if any(entry.quality != own_quality for entry in entries):
            return "refused_variant_rows", None
    best = min(
        strong,
        key=lambda entry: (entry.tier != TIER_HUMAN, entry.server_id,
                           streaming.stream_sort_key(entry.stream_id)),
    )
    return "proposed_rows", CrossServerCandidate(
        key=key,
        lane=lane,
        market=market,
        epg_id=epg_id,
        source_server=best.server_id,
        tier=best.tier,
        support_servers=len({entry.server_id for entry in strong}),
    )


def select_within_limit(
    candidates: Iterable[CrossServerCandidate], *, limit: int, rotation: int
) -> tuple[tuple[CrossServerCandidate, ...], tuple[CrossServerCandidate, ...]]:
    """New rows first, then REVIEW rows rotated daily; ``limit`` per server."""

    return country_lane.select_within_limit(candidates, limit=limit, rotation=rotation)  # type: ignore[arg-type]


def provisional_proposal(base: MatchProposal, candidate: CrossServerCandidate) -> MatchProposal:
    """An eligible proposal that still requires the exact programme gate."""

    return replace(
        base,
        matcher_action="AUTO_EPGSHARE",
        target_source="epgshare01",
        target_feed="ALL_SOURCES1",
        target_epg_id=candidate.epg_id,
        match_method=METHOD,
        matcher_reason=(
            f"Cross-server approved mapping: market={candidate.market}; "
            f"source_server={candidate.source_server}; tier={candidate.tier}; "
            f"support_servers={candidate.support_servers}; policy={POLICY_VERSION}"
        )[:500],
        second_epg_id="",
        route_explicit=True,
        explicit_market=candidate.market,
        route_plan=(candidate.market,),
        eligible_for_finalization=True,
        decision_reason="Cross-server approved mapping requires XMLTV verification",
    )


def gate_outcome(proposal: MatchProposal, evidence: ScheduleEvidence) -> str:
    """``""`` when the exact ID passes the programme gate, else the stat name."""

    return "" if evidence.verifies(proposal.target_epg_id) else "rejected_programme_gate_rows"


def annotate_notes(notes: object, candidate: CrossServerCandidate) -> str | None:
    """Add the supporting server right after the bound ``auto-map-v2`` record.

    Returns ``None`` when the notes do not start with this lane's bound record
    (the caller must then fail closed).
    """

    text = _text(notes)
    match = _OWN_PROVENANCE_RE.match(text)
    if match is None:
        return None
    segment = (
        f"{NOTE_MARKER} source_server={candidate.source_server}; "
        f"tier={candidate.tier}; support_servers={candidate.support_servers}"
    )
    return _bounded(f"{text[:match.end()]} | {segment}{text[match.end():]}")


def confidence_stats(scores: Iterable[int]) -> dict[str, int]:
    values = [int(value) for value in scores]
    if not values:
        return {"confidence_scored_rows": 0, "confidence_mean": 0,
                "confidence_min": 0, "confidence_low_rows": 0}
    return {
        "confidence_scored_rows": len(values),
        "confidence_mean": round(sum(values) / len(values)),
        "confidence_min": min(values),
        "confidence_low_rows": sum(confidence.band(value) == "low" for value in values),
    }


__all__ = [
    "ApprovedSupportIndex",
    "CROSS_SERVER_LIMITS",
    "CrossServerCandidate",
    "LANE_NEW",
    "LANE_REVIEW",
    "MAX_CROSS_SERVER_LIMIT",
    "METHOD",
    "NOTE_MARKER",
    "STAT_FIELDS",
    "SupportEntry",
    "annotate_notes",
    "bound_auto_map_method",
    "confidence_stats",
    "empty_stats",
    "evaluate_row",
    "gate_outcome",
    "is_lane_produced",
    "provisional_proposal",
    "quality_tag",
    "row_exclusion_reason",
    "row_markets",
    "select_within_limit",
    "validate_limit",
]
