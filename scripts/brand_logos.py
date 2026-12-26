"""The logos of networks whose channels say in a known way that they are theirs.

"USA - CBS 13 (KOVR)" is a CBS station and "US (ESPN+ 500) | Kansas vs. ..." a
place for a game on ESPN+. A small reviewed list (config/brand_logos.csv) has the
logos. The rule reads the whole beginning of a name, never a word somewhere in it:
CBS Justice is not CBS.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from pathlib import Path
from typing import Mapping

try:
    from .logo_enrichment import normalize_logo_url
except ImportError:  # run as a script
    from logo_enrichment import normalize_logo_url


NOTE = "BRAND_LOGO:"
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
        "stan",
        "tsn",
        "wgn",
    }
)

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


def brand_logo_index(path: Path) -> dict[str, dict[str, str]]:
    """Load the small reviewed public brand catalog."""

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers, rows = reader.fieldnames or (), list(reader)
    if tuple(headers) != BRAND_CATALOG_COLUMNS:
        raise ValueError("Brand-logo catalog has an unsupported schema.")
    result: dict[str, dict[str, str]] = {}
    for row in rows:
        brand_id = str(row.get("brand_id") or "").strip().casefold()
        icon_url = normalize_logo_url(row.get("icon_url", ""))
        source_page_url = normalize_logo_url(row.get("source_page_url", ""))
        if brand_id not in SUPPORTED_BRAND_IDS:
            raise ValueError(f"Brand-logo catalog has unknown ID: {brand_id!r}.")
        if not icon_url or not source_page_url or not str(row.get("rights_notes") or "").strip():
            raise ValueError(f"Brand-logo catalog row {brand_id!r} is incomplete.")
        if brand_id in result:
            raise ValueError(f"Brand-logo catalog has duplicate ID: {brand_id!r}.")
        result[brand_id] = {
            "brand_id": brand_id,
            "icon_url": icon_url,
            "source_page_url": source_page_url,
            "rights_notes": str(row["rights_notes"]).strip(),
        }
    return result


def brand_note(brand: Mapping[str, str]) -> str:
    """Where the logo is from, as ``logo_enrichment.logo_provenance`` reads it."""
    return f"{NOTE} {brand['brand_id']}; exact anchored brand family; source {brand['source_page_url']}"


_NETWORKS = {
    "MY": "mynetworktv", "ABC": "abc", "CBS": "cbs", "CW": "cw", "FOX": "fox", "NBC": "nbc", "PBS": "pbs"}
# A station of the United States: the network, perhaps a number, and the call sign in brackets.
_STATION = re.compile(
    rf"(?:\(\s*\w{{2,3}}\s*\)\s*)?(?:US|USA)\s*[-:|]?\s*(?P<network>{'|'.join(_NETWORKS)})\s+(?:[0-9]{{1,2}}(?:\.[0-9])?\s+)?"
    r"\(\s*[KW][A-Z]{2,3}(?:-?(?:DT|TV|CD|LD|LP)[0-9]?)?(?:\s*/\s*[KW][A-Z]{2,3})*\s*\)")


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
        or re.match(r"^\(\s*[A-Z]{2}\s*\)\s*ESPN\s+PLAY(?:\s|$)", name)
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
        or (re.search(r"\bFLO\s*SPORTS\b", category) and re.match(r"^FLO\s+[0-9]{1,4}\s*(?::|$)", name))
    ):
        return "flosports"

    if re.match(r"^AU\s*\(\s*STAN\s+[0-9]{1,3}\s*\)\s*\|", name):
        return "stan"

    # Network-family fallbacks are limited to the explicit North-American
    # provider namespace. An exact station/manual/source icon still wins.
    if not re.search(r"\bUSA\b", category):
        return ""
    if re.match(r"^USA\s*-\s*WGN\s*9?\b", name):
        return "wgn"
    for token, brand_id in _NETWORKS.items():
        if re.match(rf"^USA\s*-\s*{token}(?:\s|$)", name):
            return brand_id
    return ""


def network_id(row: Mapping[str, str]) -> str:
    """The network of a channel that has no logo at all, also of a station by its call sign."""
    if brand_id := exact_brand_id(row):
        return brand_id
    station = _STATION.match(" ".join(str(row.get("channel_name", "") or "").upper().split()))
    return _NETWORKS[station["network"]] if station else ""  # "US NBC 13 (WHO) Des Moines"
