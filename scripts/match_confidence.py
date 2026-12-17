"""Diagnostic confidence score (0-100) for automatic EPG channel proposals.

Report only.  The score never gates, approves or rejects anything: every
existing safety rule (exact corroborated catalog ID, single market, ambiguity
vetoes, programme gate, blast-radius caps) still decides alone.  The score only
summarises, from evidence the pipeline already holds, how much independent
support a proposal has, so low-support approvals can be found and reviewed.

Weights (they add up to 100)
============================

``method`` (max 40) - how the target ID was found:

* 40  exact identity: ``strict``, ``canonical_identity``,
  ``verified_station_identity``
* 36  approved alias knowledge: ``approved_knowledge``,
  ``approved_storage_knowledge`` (human or cross-server memory, one level of
  indirection through an alias)
* 28  normalised structural identity: ``edition_aware``, ``descriptor_relaxed``,
  ``spacing_compact``, ``token_multiset``, ``category_language_default``
* 32  ``cross_server_approved`` (cross-server lane: the same channel identity
  is unanimously approved on another server with human or row-bound provenance)
* 26  ``country_exact_identity`` (country lane: exact key, one family)
* 0   anything else (fuzzy/containment/legacy methods are never automatic)

``programme`` (max 25) - informative future programmes in the exact source:

* 0 when the strong programme gate does not pass
* 10 at the gate minimum (2), 15 from 6, 20 from 12, 25 from 24 programmes

``market`` (max 15) - target catalog market against the provider's route:

* 15 ``explicit``: the provider label names exactly that market
* 10 ``routed``: the market is in the matcher's route plan
* 5  ``unrouted``: no route information either way
* 0  ``conflict`` (a different explicit country) or ``unknown`` target market

``competitors`` (max 10) - other catalog IDs that compete for the row (the
matcher's runner-up, same-market coarse-family members, country family
variants):

* 10 none, 6 one, 3 two or three, 0 four or more

``prior`` (max 10) - the same channel identity (``channel_key``) is already
mapped to the identical ID by an approved, non-synthetic row elsewhere:

* 10 ``agree``; 0 ``none``; 0 ``differs`` (approved elsewhere, but only to a
  different ID - reported separately as a warning, never a penalty that could
  flip anything)

Bands: ``high`` >= 80, ``medium`` 50-79, ``low`` < 50.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

_SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import skytv_epg_country_identity as ci  # noqa: E402


CONFIDENCE_VERSION = 1

EXACT_ID_METHODS = frozenset(
    {"strict", "canonical_identity", "verified_station_identity"}
)
ALIAS_METHODS = frozenset({"approved_knowledge", "approved_storage_knowledge"})
NORMALISED_METHODS = frozenset(
    {
        "edition_aware",
        "descriptor_relaxed",
        "spacing_compact",
        "token_multiset",
        "category_language_default",
    }
)
COUNTRY_METHOD = ci.METHOD
# Method name of the cross-server approved lane (cross_server_lane.METHOD).
CROSS_SERVER_METHOD = "cross_server_approved"

METHOD_POINTS = (
    (EXACT_ID_METHODS, 40),
    (ALIAS_METHODS, 36),
    (frozenset({CROSS_SERVER_METHOD}), 32),
    (NORMALISED_METHODS, 28),
    (frozenset({COUNTRY_METHOD}), 26),
)
# (minimum informative programmes, points); evaluated from the top down.
PROGRAMME_POINTS = ((24, 25), (12, 20), (6, 15), (2, 10))
MARKET_POINTS = {"explicit": 15, "routed": 10, "unrouted": 5, "conflict": 0, "unknown": 0}
# (maximum competitor count, points); evaluated from the bottom up.
COMPETITOR_POINTS = ((0, 10), (1, 6), (3, 3))
PRIOR_POINTS = {"agree": 10, "none": 0, "differs": 0}

HIGH_BAND = 80
MEDIUM_BAND = 50

APPROVED_ACTIONS = frozenset({"AUTO_EPGSHARE"})
EPGSHARE_SOURCES = frozenset({"epgshare", "epgshare01"})
_SYNTHETIC_ID_RE = re.compile(
    r"(?:\ASynthetic\.|(?:^|[._/\\-])dummy(?:[._/\\-]|$))", re.IGNORECASE
)
_COUNTRY_CODE_RE = re.compile(r"\A[A-Z]{2}\Z")


def _text(value: object) -> str:
    return str(value if value is not None else "").strip()


def _market(value: object) -> str:
    code = _text(value).upper()
    return "UK" if code == "GB" else code


def method_points(method: object) -> int:
    name = _text(method).casefold()
    for methods, points in METHOD_POINTS:
        if name in methods:
            return points
    return 0


def programme_points(informative_programmes: int, *, gate_passed: bool) -> int:
    if not gate_passed:
        return 0
    count = max(0, int(informative_programmes))
    for minimum, points in PROGRAMME_POINTS:
        if count >= minimum:
            return points
    return 0


def market_agreement(
    target_markets: Iterable[str],
    *,
    explicit_market: object = "",
    route_explicit: bool = False,
    route_plan: Iterable[str] = (),
) -> str:
    """Classify the target's catalog market against the provider route."""

    markets = {_market(value) for value in target_markets if _market(value)}
    if len(markets) != 1:
        return "unknown"
    target = next(iter(markets))
    if target in {"ALL", "UNKNOWN", "AMBIGUOUS"}:
        return "unknown"
    explicit = _market(explicit_market)
    if route_explicit and explicit == target:
        return "explicit"
    if target in {_market(value) for value in route_plan}:
        return "routed"
    if route_explicit and _COUNTRY_CODE_RE.match(explicit) and explicit != target:
        return "conflict"
    return "unrouted"


def competitor_points(competitors: int) -> int:
    count = max(0, int(competitors))
    for maximum, points in COMPETITOR_POINTS:
        if count <= maximum:
            return points
    return 0


def band(score: int) -> str:
    if score >= HIGH_BAND:
        return "high"
    if score >= MEDIUM_BAND:
        return "medium"
    return "low"


@dataclass(frozen=True)
class ConfidenceInputs:
    method: str
    informative_programmes: int
    gate_passed: bool
    market_agreement: str
    competitors: int
    prior: str = "none"  # "agree" | "none" | "differs"


@dataclass(frozen=True)
class ConfidenceScore:
    score: int
    components: Mapping[str, int]
    prior: str
    market_agreement: str

    @property
    def band(self) -> str:
        return band(self.score)

    def note(self) -> str:
        """Compact ``confidence=NN`` diagnostic text (never written to a Sheet)."""

        parts = ",".join(f"{name}={value}" for name, value in self.components.items())
        return f"confidence={self.score} ({parts})"


def score(inputs: ConfidenceInputs) -> ConfidenceScore:
    components = {
        "method": method_points(inputs.method),
        "programme": programme_points(
            inputs.informative_programmes, gate_passed=bool(inputs.gate_passed)
        ),
        "market": MARKET_POINTS.get(inputs.market_agreement, 0),
        "competitors": competitor_points(inputs.competitors),
        "prior": PRIOR_POINTS.get(inputs.prior, 0),
    }
    total = max(0, min(100, sum(components.values())))
    return ConfidenceScore(total, components, inputs.prior, inputs.market_agreement)


# ---------------------------------------------------------------------------
# Approved-mapping index ("learn from approved decisions")
# ---------------------------------------------------------------------------


def guide_market(epg_id: object) -> str:
    """Lower-case market suffix of an EPGShare ID (``HBO.2.ro`` -> ``ro``)."""

    parsed = ci.guide_key(_text(epg_id))
    return parsed[1] if parsed else ""


def is_approved_real_row(row: Mapping[str, Any]) -> bool:
    """An enabled AUTO EPGShare mapping that is not a synthetic placeholder.

    Rows produced by the cross-server lane are excluded: an approval copied
    from another server is not independent evidence for a further copy.
    """

    action = _text(row.get("action")).upper()
    source = _text(row.get("source")).casefold()
    enabled = _text(row.get("enabled")).casefold() in {"true", "1", "yes"}
    epg_id = _text(row.get("epg_id"))
    notes = _text(row.get("notes"))
    return bool(
        action in APPROVED_ACTIONS
        and source in EPGSHARE_SOURCES
        and enabled
        and epg_id
        and not _SYNTHETIC_ID_RE.search(epg_id)
        and "coverage-fallback-v1" not in notes
        and f"method={CROSS_SERVER_METHOD}" not in notes
        and "cross-server-v1" not in notes
    )


@dataclass(frozen=True)
class ApprovedMapping:
    server_id: str
    stream_id: str
    channel_key: str
    market: str
    epg_id: str


@dataclass
class ApprovedMappingIndex:
    """Approved real mappings by (channel_key, market)."""

    by_key_market: dict[tuple[str, str], list[ApprovedMapping]] = field(
        default_factory=dict
    )

    @classmethod
    def from_rows(cls, rows: Iterable[Mapping[str, Any]]) -> "ApprovedMappingIndex":
        index = cls()
        for row in rows:
            if not is_approved_real_row(row):
                continue
            key = ci.channel_key(row.get("channel_name", ""))
            epg_id = _text(row.get("epg_id"))
            market = guide_market(epg_id)
            if len(key) < 2 or not market:
                continue
            index.by_key_market.setdefault((key, market), []).append(
                ApprovedMapping(
                    server_id=_text(row.get("server_id")),
                    stream_id=_text(row.get("stream_id")),
                    channel_key=key,
                    market=market,
                    epg_id=epg_id,
                )
            )
        return index

    def __len__(self) -> int:
        return sum(len(items) for items in self.by_key_market.values())

    def lookup(
        self,
        channel_key: str,
        market: str,
        *,
        exclude: tuple[str, str] | None = None,
        other_server_only: bool = False,
    ) -> tuple[ApprovedMapping, ...]:
        items = self.by_key_market.get((channel_key, _text(market).casefold()), ())
        found = []
        for item in items:
            if exclude is not None and (item.server_id, item.stream_id) == tuple(exclude):
                continue
            if other_server_only and exclude is not None and item.server_id == exclude[0]:
                continue
            found.append(item)
        return tuple(found)

    def prior(
        self,
        *,
        channel_name: object,
        epg_id: object,
        exclude: tuple[str, str] | None = None,
    ) -> str:
        """``agree``, ``differs`` or ``none`` for one proposed mapping."""

        target = _text(epg_id)
        market = guide_market(target)
        key = ci.channel_key(channel_name)
        if not target or not market or len(key) < 2:
            return "none"
        matches = self.lookup(key, market, exclude=exclude)
        if not matches:
            return "none"
        if any(item.epg_id == target for item in matches):
            return "agree"
        return "differs"


# ---------------------------------------------------------------------------
# Aggregate run statistics (public summaries carry counts only)
# ---------------------------------------------------------------------------

STAT_FIELDS = (
    "version",
    "scored_rows",
    "approved_rows",
    "mean",
    "approved_mean",
    "approved_min",
    "high_rows",
    "medium_rows",
    "low_rows",
    "approved_low_rows",
    "prior_agree_rows",
    "prior_differs_rows",
    "errors",
)


def empty_stats() -> dict[str, int]:
    stats = {name: 0 for name in STAT_FIELDS}
    stats["version"] = CONFIDENCE_VERSION
    return stats


def aggregate(scored: Iterable[tuple[ConfidenceScore, bool]]) -> dict[str, int]:
    """Counts for ``(score, approved)`` pairs; no identities are retained."""

    stats = empty_stats()
    total = 0
    approved_total = 0
    approved_min: int | None = None
    for item, approved in scored:
        stats["scored_rows"] += 1
        total += item.score
        stats[f"{item.band}_rows"] += 1
        if item.prior == "agree":
            stats["prior_agree_rows"] += 1
        elif item.prior == "differs":
            stats["prior_differs_rows"] += 1
        if approved:
            stats["approved_rows"] += 1
            approved_total += item.score
            approved_min = item.score if approved_min is None else min(approved_min, item.score)
            if item.band == "low":
                stats["approved_low_rows"] += 1
    if stats["scored_rows"]:
        stats["mean"] = round(total / stats["scored_rows"])
    if stats["approved_rows"]:
        stats["approved_mean"] = round(approved_total / stats["approved_rows"])
        stats["approved_min"] = int(approved_min or 0)
    return stats


__all__ = [
    "ALIAS_METHODS",
    "ApprovedMapping",
    "ApprovedMappingIndex",
    "CONFIDENCE_VERSION",
    "ConfidenceInputs",
    "ConfidenceScore",
    "CROSS_SERVER_METHOD",
    "EXACT_ID_METHODS",
    "NORMALISED_METHODS",
    "STAT_FIELDS",
    "aggregate",
    "band",
    "competitor_points",
    "empty_stats",
    "guide_market",
    "is_approved_real_row",
    "market_agreement",
    "method_points",
    "programme_points",
    "score",
]
