"""Bounded application lane for country-aware exact channel identity.

The frozen v8 matcher routes only a few markets.  ``skytv_epg_country_identity``
proposes one same-country EPGShare family for rows such as ``RO: HBO 2``.  This
module decides, without network or Sheet access, which proposals may enter the
same fail-closed finalization path as the matcher's safe structural methods:

* only rows where v8 produced no approvable real match: either no safe
  structural match at all (and no placeholder/heading classification or
  native-panel preference), or a safe structural match withheld solely
  because its runner-up / coarse-family competitors exist, when every one of
  those competitors is a variant inside the same country family;
* only newly discovered rows, or active ``coverage-fallback-v1`` placeholders
  for ordinary linear channels (never adult, event, music/radio, heading,
  manual or quarantined rows);
* only the provider's own (primary) market; neighbouring-market feeds and any
  second same-key catalog identity in those markets or in the unrouted
  ``ALL`` space are refused;
* every candidate ID must be an exact, corroborated real catalog ID of that
  market, and the chosen ID must pass the same programme gate as every other
  automatic EPGShare mapping;
* when several family IDs pass the gate, their near-term schedules must be
  identical; the plainest passing ID is then chosen deterministically;
* a per-server cap bounds every run.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Mapping

import build_epg_streaming as streaming
import skytv_epg_country_identity as ci
from skytv_epg_auto_match_v1 import (
    DUMMY_REVIEW_METHODS,
    SAFE_REAL_METHODS,
    CatalogSnapshot,
    MatchProposal,
    ScheduleEvidence,
    _has_adult_evidence,
    _is_generic_numbered_or_blank,
    _market_code,
)
from skytv_epg_contextual_v8 import _is_decorative_heading_v84


METHOD = ci.METHOD
LANE_NEW = "new"
LANE_PLACEHOLDER = "placeholder"
COUNTRY_IDENTITY_LIMITS = (0, 100, 500, 2500)
MAX_COUNTRY_IDENTITY_LIMIT = max(COUNTRY_IDENTITY_LIMITS)
MAX_FAMILY_IDS = 4
SCHEDULE_COMPARISON_SECONDS = 24 * 60 * 60
MAX_SCHEDULE_SIGNATURES_PER_ID = 1_000
# Coverage-fallback markers whose rows are never upgraded by this lane.
EXCLUDED_PLACEHOLDER_FAMILIES = frozenset({"Adult", "Event", "Music"})
_PLACEHOLDER_MARKER_RE = re.compile(r"\ASynthetic\.([A-Za-z0-9_-]{1,40})\.local\Z")
_ROUTE_SUFFIX_RE = re.compile(r"\.(?:[A-Za-z]{2,3}(?:_[A-Za-z]+)?\d*|bein)\Z")
_DUMMY_ID_RE = re.compile(r"(?:^|[._/\\-])dummy(?:[._/\\-]|$)", re.IGNORECASE)

# The exact reasons for which a v8 structural match is withheld only because a
# second catalog identity competes with it: the matcher's own runner-up
# (``second_epg_id``) or auto_match_inventory's same-market coarse-family veto.
SAME_MARKET_FAMILY_VETO_REASON = (
    "A second same-market EPG identity belongs to the same coarse station family"
)
SECOND_EPG_ID_REASON = "A second EPG ID makes the match ambiguous"

STAT_FIELDS = (
    "limit",
    "eligible_rows",
    "excluded_special_rows",
    "skipped_matcher_decided_rows",
    "unmatched_rows",
    "ambiguous_rows",
    "refused_secondary_market_rows",
    "refused_catalog_rows",
    "proposed_rows",
    "deferred_by_limit_rows",
    "probed_rows",
    "rejected_programme_gate_rows",
    "rejected_schedule_conflict_rows",
    "applied_rows",
    "new_applied_rows",
    "placeholder_applied_rows",
)


def empty_stats(limit: int = 0) -> dict[str, int]:
    stats = {name: 0 for name in STAT_FIELDS}
    stats["limit"] = int(limit)
    return stats


def validate_limit(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value not in COUNTRY_IDENTITY_LIMITS:
        raise ValueError(
            "Country identity limit must be one of: "
            + ", ".join(str(choice) for choice in COUNTRY_IDENTITY_LIMITS) + "."
        )
    return value


@dataclass(frozen=True)
class CountryCandidate:
    key: tuple[str, str]
    lane: str
    market: str  # upper-case catalog region, e.g. "RO"
    identity_key: str
    candidate_ids: tuple[str, ...]  # approvable IDs in preferred order


def placeholder_family(row: Mapping[str, Any]) -> str:
    match = _PLACEHOLDER_MARKER_RE.match(streaming.clean_identifier(row.get("epg_id", ""), 300))
    return match.group(1) if match else ""


def channel_role(row: Mapping[str, Any]) -> str:
    role = streaming.clean_text(row.get("channel_role", ""), 40).casefold()
    if role:
        return role
    evidence = "\n".join(
        streaming.clean_text(row.get(name, ""), 300)
        for name in ("category_name", "channel_name", "canonical_name")
    )
    return streaming.infer_role(evidence)


def row_exclusion_reason(row: Mapping[str, Any], *, lane: str) -> str:
    """Return why a row may never use this lane, or ``""`` when it may."""

    channel_name = streaming.clean_identifier(row.get("channel_name", ""), 300)
    category_name = streaming.clean_text(row.get("category_name", ""), 200)
    if lane == LANE_PLACEHOLDER:
        family = placeholder_family(row)
        if not family:
            return "placeholder is not a bound local synthetic guide"
        if family in EXCLUDED_PLACEHOLDER_FAMILIES:
            return f"{family} placeholders are never upgraded"
    elif lane != LANE_NEW:
        return "row is outside the new and placeholder lanes"
    if not channel_name or _is_decorative_heading_v84(channel_name):
        return "blank or heading row"
    if channel_role(row) != "linear":
        return "channel role is not linear"
    if _has_adult_evidence(channel_name, category_name):
        return "adult evidence"
    if _is_generic_numbered_or_blank(channel_name):
        return "generic numbered identity"
    return ""


def matcher_vetoed_variant_family(proposal: MatchProposal) -> bool:
    """True when a v8 structural match was withheld only for a competitor.

    Typically the HD/SD variants of one catalog channel (``HBO.2.ro`` and
    ``HBO.2.HD.ro``).  The caller must still prove that every competitor is a
    member of the country family and that the variants carry one schedule.
    """

    reason = proposal.decision_reason
    return bool(
        not proposal.eligible_for_finalization
        and proposal.matcher_action == "AUTO_EPGSHARE"
        and str(proposal.match_method or "").casefold() in SAFE_REAL_METHODS
        and proposal.target_source == "epgshare01"
        and proposal.target_epg_id
        and (
            (reason == SAME_MARKET_FAMILY_VETO_REASON and not proposal.second_epg_id)
            or (reason == SECOND_EPG_ID_REASON and proposal.second_epg_id)
        )
    )


def matcher_left_row_unmatched(proposal: MatchProposal) -> bool:
    """True only when v8 found no real match and made no classification."""

    method = str(proposal.match_method or "").casefold()
    return bool(
        not proposal.eligible_for_finalization
        and proposal.matcher_action in {"REVIEW", "AUTO_EPGSHARE"}
        and method not in SAFE_REAL_METHODS
        and method not in DUMMY_REVIEW_METHODS
        and method != "panel"
        and not str(proposal.decision_reason or "").startswith("Matcher failed closed")
    )


def _strip_route_suffix(epg_id: str, region: str) -> str:
    return epg_id if region == "ALL" else _ROUTE_SUFFIX_RE.sub("", epg_id)


@dataclass
class CompetitorIndex:
    """Every catalog identity by (route region, identity key)."""

    by_region_key: dict[tuple[str, str], set[str]] = field(default_factory=dict)

    @classmethod
    def from_routes(cls, routes: Iterable[tuple[str, str]]) -> "CompetitorIndex":
        index = cls()
        for epg_id, raw_region in routes:
            region = _market_code(raw_region) or "ALL"
            key = ci.catalog_name_key(_strip_route_suffix(str(epg_id), region))
            if key:
                index.by_region_key.setdefault((region, key), set()).add(str(epg_id))
        return index

    def competitors(self, markets: Iterable[str], key: str) -> frozenset[str]:
        found: set[str] = set()
        for region in {*(_market_code(value) for value in markets), "ALL"}:
            found.update(self.by_region_key.get((region, key), ()))
        return frozenset(found)


def evaluate_row(
    *,
    key: tuple[str, str],
    lane: str,
    row: Mapping[str, Any],
    base: MatchProposal,
    country_catalog: ci.CountryCatalog,
    competitors: CompetitorIndex,
    matcher_catalog: CatalogSnapshot,
    same_market_groups: Mapping[str, frozenset[str]] | None = None,
) -> tuple[str, CountryCandidate | None]:
    """Return (stat name, candidate) for one row whose v8 result is final."""

    if row_exclusion_reason(row, lane=lane):
        return "excluded_special_rows", None
    vetoed_family = matcher_vetoed_variant_family(base)
    if not vetoed_family and not matcher_left_row_unmatched(base):
        return "skipped_matcher_decided_rows", None
    channel_name = streaming.clean_identifier(row.get("channel_name", ""), 300)
    category_name = streaming.clean_text(row.get("category_name", ""), 200)
    proposal = ci.propose(channel_name, category_name, country_catalog)
    if proposal.status == "ambiguous":
        return "ambiguous_rows", None
    if proposal.status != "match":
        return "unmatched_rows", None
    primary = ci.provider_markets(channel_name, category_name)
    if proposal.market not in primary:
        return "refused_secondary_market_rows", None
    market = _market_code(proposal.market)
    family = frozenset(proposal.guide_ids)
    # A same-key identity in any primary market, a differently spelled suffix
    # (".ro2", upper case), or the unrouted ALL space could be the real station.
    if not competitors.competitors(primary, proposal.key).issubset(family):
        return "ambiguous_rows", None
    if len(family) > MAX_FAMILY_IDS:
        return "ambiguous_rows", None
    # v8 also names regional groups (LATAM, MENA, EXYU); only a different
    # explicit two-letter country is a contradiction.
    base_market = _market_code(base.explicit_market)
    if base.route_explicit and re.fullmatch(r"[A-Z]{2}", base_market) and base_market != market:
        return "ambiguous_rows", None
    if base.target_epg_id and base.target_epg_id not in family and (
        matcher_catalog.target_regions(base.target_epg_id) == frozenset({market})
    ):
        return "ambiguous_rows", None
    if vetoed_family:
        # v8's target, its runner-up and every member of its coarse family
        # must all be variants inside the country family.
        group = (same_market_groups or {}).get(base.target_epg_id, frozenset())
        competing = {base.target_epg_id, *group}
        if base.second_epg_id:
            competing.add(base.second_epg_id)
        if base.decision_reason == SAME_MARKET_FAMILY_VETO_REASON and not group:
            return "ambiguous_rows", None
        if not competing.issubset(family):
            return "ambiguous_rows", None
    ordered = sorted(family, key=lambda value: (len(value), value))
    candidate_ids = tuple(
        epg_id
        for epg_id in ordered
        if matcher_catalog.contains_unambiguous_exact(epg_id)
        and matcher_catalog.target_kinds(epg_id) == frozenset({"real"})
        and frozenset(_market_code(value) for value in matcher_catalog.target_regions(epg_id))
        == frozenset({market})
        and not _DUMMY_ID_RE.search(epg_id)
    )
    if not candidate_ids:
        return "refused_catalog_rows", None
    return "proposed_rows", CountryCandidate(key, lane, market, proposal.key, candidate_ids)


def select_within_limit(
    candidates: Iterable[CountryCandidate], *, limit: int, rotation: int
) -> tuple[tuple[CountryCandidate, ...], tuple[CountryCandidate, ...]]:
    """New rows first, then placeholders rotated daily; ``limit`` per server."""

    by_server: dict[str, list[CountryCandidate]] = {}
    for candidate in candidates:
        by_server.setdefault(candidate.key[0], []).append(candidate)
    selected: list[CountryCandidate] = []
    deferred: list[CountryCandidate] = []
    for server_id in sorted(by_server):
        items = by_server[server_id]
        new = sorted((c for c in items if c.lane == LANE_NEW),
                     key=lambda c: streaming.stream_sort_key(c.key[1]))
        placeholders = sorted((c for c in items if c.lane != LANE_NEW),
                              key=lambda c: streaming.stream_sort_key(c.key[1]))
        if placeholders and limit:
            offset = (int(rotation) * int(limit)) % len(placeholders)
            placeholders = placeholders[offset:] + placeholders[:offset]
        ordered = new + placeholders
        selected.extend(ordered[:limit])
        deferred.extend(ordered[limit:])
    return tuple(selected), tuple(deferred)


def provisional_proposal(base: MatchProposal, candidate: CountryCandidate) -> MatchProposal:
    """An eligible proposal that still requires the exact programme gate."""

    return replace(
        base,
        matcher_action="AUTO_EPGSHARE",
        target_source="epgshare01",
        target_feed="ALL_SOURCES1",
        target_epg_id=candidate.candidate_ids[0],
        match_method=METHOD,
        matcher_reason=(
            f"Country exact identity: key={candidate.identity_key}; market={candidate.market}; "
            f"family={len(candidate.candidate_ids)}; policy={ci.POLICY_VERSION}"
        )[:500],
        second_epg_id="",
        route_explicit=True,
        explicit_market=candidate.market,
        route_plan=(candidate.market,),
        eligible_for_finalization=True,
        decision_reason="Country exact identity requires XMLTV verification",
    )


def _title_key(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return re.sub(r"[^0-9a-z]+", "", text) or re.sub(r"\s+", "", text)


class ScheduleObserver:
    """Near-term programme signatures for multi-ID country families."""

    def __init__(self, *, now_epoch: int) -> None:
        self.now_epoch = int(now_epoch)
        self.wanted: set[str] = set()
        self.signatures: dict[str, set[tuple[int, int, str]]] = {}
        self.overflow: set[str] = set()

    def want(self, epg_ids: Iterable[str]) -> None:
        self.wanted.update(epg_ids)

    def observe(self, record: Any) -> None:
        epg_id = str(getattr(record, "channel_key", "") or "")
        if epg_id not in self.wanted:
            return
        start, stop = int(record.start_epoch), int(record.stop_epoch)
        if stop <= self.now_epoch or start >= self.now_epoch + SCHEDULE_COMPARISON_SECONDS:
            return
        values = self.signatures.setdefault(epg_id, set())
        if len(values) >= MAX_SCHEDULE_SIGNATURES_PER_ID:
            self.overflow.add(epg_id)
            return
        values.add((start, stop, _title_key(record.title)))

    def same_schedule(self, first: str, second: str) -> bool:
        if first in self.overflow or second in self.overflow:
            return False
        a, b = self.signatures.get(first, set()), self.signatures.get(second, set())
        if not a or not b:
            return False
        cutoff = min(max(item[1] for item in a), max(item[1] for item in b),
                     self.now_epoch + SCHEDULE_COMPARISON_SECONDS)
        left = {item for item in a if item[0] < cutoff}
        right = {item for item in b if item[0] < cutoff}
        return bool(left) and left == right


def resolve_after_gates(
    proposal: MatchProposal,
    candidate: CountryCandidate,
    evidence: ScheduleEvidence,
    observer: ScheduleObserver,
) -> tuple[MatchProposal, str]:
    """Pick the gate-passing family ID, or refuse; returns (proposal, outcome)."""

    passing = [epg_id for epg_id in candidate.candidate_ids if evidence.verifies(epg_id)]
    if not passing:
        # Leave the preferred target in place: finalization reports the exact
        # programme-gate failure and the row stays REVIEW/placeholder.
        return proposal, "rejected_programme_gate_rows"
    if any(not observer.same_schedule(passing[0], other) for other in passing[1:]):
        return replace(
            proposal,
            target_epg_id=passing[0],
            eligible_for_finalization=False,
            decision_reason="Country identity family IDs carry different schedules",
        ), "rejected_schedule_conflict_rows"
    return replace(proposal, target_epg_id=passing[0]), ""


__all__ = [
    "COUNTRY_IDENTITY_LIMITS",
    "CompetitorIndex",
    "CountryCandidate",
    "EXCLUDED_PLACEHOLDER_FAMILIES",
    "LANE_NEW",
    "LANE_PLACEHOLDER",
    "MAX_COUNTRY_IDENTITY_LIMIT",
    "METHOD",
    "SAME_MARKET_FAMILY_VETO_REASON",
    "SECOND_EPG_ID_REASON",
    "STAT_FIELDS",
    "ScheduleObserver",
    "empty_stats",
    "evaluate_row",
    "matcher_left_row_unmatched",
    "matcher_vetoed_variant_family",
    "provisional_proposal",
    "resolve_after_gates",
    "row_exclusion_reason",
    "select_within_limit",
    "validate_limit",
]
