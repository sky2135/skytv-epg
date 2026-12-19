"""Same-market, same-name EPGShare schedules for placeholder channels.

Provider rows such as ``FRA | France 4 HD (Local)`` or ``Eg| Nile Life`` name
a market and a channel. EPGShare publishes the same channel as
``France.4.fr`` or ``Nile.Life.ae``. When a placeholder row's market and its
whole channel name (ignoring picture-quality words and decoration) equal an
EPGShare ID in that market's feed, that schedule is the channel's guide.

Names never prove a schedule is current: callers must still apply the normal
current-and-upcoming programme gate before using an ID.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping


# Provider market prefix -> EPGShare ID suffixes (country feed) that carry
# that market's channels. Arabic-world markets are published in the AE1 feed
# with a ".ae" suffix whatever the channel's own country. "AR" is left out on
# purpose: providers use it for both Arabic and Argentina.
_ARABIC = ("ae",)
MARKET_SUFFIXES: Mapping[str, tuple[str, ...]] = {
    "UK": ("uk",), "GB": ("uk",),
    "US": ("us",), "USA": ("us",),
    "CA": ("ca",), "CAN": ("ca",),
    "IE": ("ie",),
    "FR": ("fr",), "FRA": ("fr",),
    "DE": ("de",), "GER": ("de",),
    "IT": ("it",), "ITA": ("it",),
    "ES": ("es",), "ESP": ("es",),
    "PT": ("pt",), "POR": ("pt",),
    "NL": ("nl",),
    "BE": ("be",),
    "CH": ("ch",),
    "AT": ("at",),
    "PL": ("pl",),
    "RO": ("ro",),
    "BG": ("bg",),
    "CZ": ("cz",),
    "SK": ("sk",),
    "HU": ("hu",),
    "GR": ("gr",),
    "TR": ("tr",),
    "SE": ("se",),
    "NO": ("no",),
    "DK": ("dk",),
    "FI": ("fi",),
    "AL": ("al",), "ALB": ("al",),
    "HR": ("hr",),
    "BA": ("ba",),
    "RS": ("rs",),
    "EXYU": ("rs", "hr", "ba"), "EX-YU": ("rs", "hr", "ba"), "YU": ("rs", "hr", "ba"),
    "IL": ("il",),
    "BR": ("br",),
    "MX": ("mx",),
    "AU": ("au",),
    "NZ": ("nz",),
    "ID": ("id",),
    "PH": ("ph",),
    "MY": ("my",),
    "SG": ("sg",),
    "HK": ("hk",),
    "TH": ("th",),
    "VN": ("vn",),
    "IN": ("in",), "IND": ("in",),
    "ZA": ("za",),
    "NG": ("ng",),
    "KE": ("ke",),
    "AE": _ARABIC, "UAE": _ARABIC, "EG": _ARABIC, "SA": _ARABIC,
    "QA": _ARABIC, "KW": _ARABIC, "IQ": _ARABIC, "SY": _ARABIC, "LB": _ARABIC,
    "JO": _ARABIC, "MOR": _ARABIC, "MA": _ARABIC, "DZ": _ARABIC, "TN": _ARABIC,
    "LY": _ARABIC, "OM": _ARABIC, "BH": _ARABIC, "YE": _ARABIC, "PS": _ARABIC,
    "SD": _ARABIC,
    "DSTV": ("za", "ng", "ke"),
}

_MARKET_RE = re.compile(
    r"^\s*\(?([a-z]{2,4}(?:-[a-z]{2})?)\)?\s*(?::|\|+|\s-\s)\s*(.+)$"
)
# "(ID) (V+) Trans TV": a bracketed market followed by more labels.
_BRACKET_MARKET_RE = re.compile(r"^\s*\(([a-z]{2,4})\)\s*(.+)$")
_QUALITY = frozenset({
    "hd", "fhd", "uhd", "sd", "4k", "8k", "hevc", "h265", "h264", "hdr",
    "1080p", "720p", "2160p", "50fps", "60fps", "raw", "local",
})
# Too generic to identify one channel even within one market.
_GENERIC = frozenset({
    "tv", "live", "news", "sports", "sport", "movies", "movie", "music",
    "kids", "cinema", "family", "channel", "series", "drama", "comedy",
})
_ID_TAG_RE = re.compile(r"^\[[^\]]*\]\.")
_SUFFIX_RE = re.compile(r"^([a-z]{2})\d*$")


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


def _name_key(text: str) -> str | None:
    """Whole-name identity: separators and trailing quality words only."""
    text = re.sub(r"\+", " + ", text)
    text = re.sub(r"[_|.,:;'\"!?*#~\-/]+", " ", text)
    tokens = text.split()
    while tokens and tokens[-1] in _QUALITY:
        tokens.pop()
    tokens = [token for token in tokens if token != "tv"] or tokens
    if not tokens or not any(c.isalpha() for c in "".join(tokens)):
        return None
    core = " ".join(tokens)
    if len(core.replace(" ", "")) < 3 or core in _GENERIC:
        return None
    return core


def provider_market_key(channel_name: str) -> tuple[tuple[str, ...], str] | None:
    """Return (EPGShare suffixes, name key) for a market-prefixed provider name."""
    text = _fold(channel_name)
    text = re.sub(r"[\u2600-\u27bf\U0001f300-\U0001faff]", " ", text).strip()
    match = _MARKET_RE.match(text) or _BRACKET_MARKET_RE.match(text)
    if not match:
        return None
    market = match.group(1).upper()
    suffixes = MARKET_SUFFIXES.get(market)
    if suffixes is None:
        return None
    name = match.group(2)
    # Drop further leading bracketed labels such as "(V+)" and every bracketed
    # presentation note such as "(Local)", "[Multi-sub]" or "(Tanzania)".
    name = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", name)
    key = _name_key(name)
    if key is None:
        return None
    return suffixes, key


def epgshare_id_key(epg_id: str) -> tuple[str, str] | None:
    """Return (suffix, name key) for an EPGShare ID such as ``France.4.HD.fr``.

    Bracketed qualifiers inside an ID (regional editions such as
    ``(Centro)``) stay part of the name, except a lone quality word such as
    ``(HD)``. A leading channel-number tag like ``[266].`` is dropped.
    """
    text = _fold(epg_id).strip()
    base, dot, suffix = text.rpartition(".")
    if not dot:
        return None
    match = _SUFFIX_RE.match(suffix)
    if match is None:
        return None
    base = _ID_TAG_RE.sub("", base)
    if ":" in base:  # "de:.stingray..." entries are another market's labels
        return None
    base = re.sub(
        r"\((" + "|".join(sorted(_QUALITY)) + r")\)", " ", base,
    )
    base = base.replace(".", " ").replace("(", " ( ").replace(")", " ) ")
    key = _name_key(base)
    if key is None or "(" in key or "[" in key:
        return None
    return match.group(1), key


def index_epgshare_ids(epg_ids: Iterable[str]) -> dict[tuple[str, str], tuple[str, ...]]:
    index: dict[tuple[str, str], set[str]] = defaultdict(set)
    for epg_id in epg_ids:
        key = epgshare_id_key(epg_id)
        if key is not None:
            index[key].add(str(epg_id))
    return {key: tuple(sorted(values)) for key, values in index.items()}


def candidate_ids(
    channel_name: str, index: Mapping[tuple[str, str], tuple[str, ...]],
) -> tuple[str, ...]:
    """Every EPGShare ID with the row's market and whole channel name."""
    key = provider_market_key(channel_name)
    if key is None:
        return ()
    suffixes, name = key
    found: set[str] = set()
    for suffix in suffixes:
        found.update(index.get((suffix, name), ()))
    return tuple(sorted(found))
