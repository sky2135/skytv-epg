"""Country-aware exact channel identity for EPGShare's combined catalog.

The frozen v8 matcher routes only a few markets (IN, UK, CA, US, PK). A
provider row such as ``RO: HBO 2`` in ``EUROPE | ROMANIA`` therefore never
reaches ``HBO.2.ro`` even though the combined catalog carries it. This module
adds one narrow, deterministic step:

1. derive the provider's market(s) from explicit name prefixes and category
   words, never from the channel name itself;
2. reduce the channel name and every catalog ID to the same identity key,
   removing only provider decoration (quality, codec, platform prefixes);
3. accept a key only when it names exactly one channel family inside those
   markets. Families are the HD/SD/backup variants of one catalog name in one
   country; two different families, or the same name in two markets, are
   ambiguous and never guessed.

It is pure (no network, no Sheets) and only proposes. Callers must still
prove the guide with real programmes before enabling anything.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

METHOD = "country_exact_identity"
POLICY_VERSION = 1

# Category words → markets. Only markets present in the combined catalog are
# useful; absent ones (RU, IR, PK, IQ, EG) are deliberately not listed so those
# rows stay honestly unmatched instead of reaching a neighbouring market.
_CATEGORY_MARKETS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"poland|polska|polski", ("pl",)),
    (r"germany|deutschland|deutsch", ("de",)),
    (r"austria|osterreich", ("at",)),
    (r"switzerland|swiss|schweiz", ("ch",)),
    (r"turkey|turkiye|turkish", ("tr",)),
    (r"albania|shqip", ("al",)),
    (r"france|french|francais", ("fr",)),
    (r"belgium|belgie|belgique", ("be",)),
    (r"netherlands?|holland|dutch", ("nl",)),
    (r"luxembourg", ("lu",)),
    (r"italy|italia|italian", ("it",)),
    (r"spain|espana|spanish", ("es",)),
    (r"portugal|portugues", ("pt",)),
    (r"romania|romana", ("ro",)),
    (r"bulgaria", ("bg",)),
    (r"greece|greek|hellas", ("gr",)),
    (r"cyprus", ("cy",)),
    (r"hungary|magyar", ("hu",)),
    (r"czech|cesko", ("cz",)),
    (r"slovakia|slovensko", ("sk",)),
    (r"croatia|hrvatska", ("hr",)),
    (r"serbia|srbija", ("rs",)),
    (r"bosnia", ("ba",)),
    (r"ex[\s-]?yu", ("rs", "hr", "ba")),
    (r"ukraine|ukraina", ("ua",)),
    (r"latvia", ("lv",)),
    (r"lithuania", ("lt",)),
    (r"malta", ("mt",)),
    (r"sweden|swedish|sverige", ("se",)),
    (r"norway|norge|norwegian", ("no",)),
    (r"denmark|danish|danmark", ("dk",)),
    (r"finland|suomi|finnish", ("fi",)),
    (r"scandinavia|nordic", ("se", "no", "dk", "fi")),
    (r"ireland|irish", ("ie",)),
    (r"israel", ("il",)),
    (r"arabic|arab\b|saudi|uae|emirates|mbc|shahid", ("ae", "sa")),
    (r"mexico|mexican", ("mx",)),
    (r"brazil|brasil", ("br",)),
    (r"argentina", ("ar",)),
    (r"chile", ("cl",)),
    (r"colombia", ("co",)),
    (r"peru\b", ("pe",)),
    (r"ecuador", ("ec",)),
    (r"uruguay", ("uy",)),
    (r"costa rica", ("cr",)),
    (r"panama", ("pa",)),
    (r"el salvador", ("sv",)),
    (r"dominican", ("do",)),
    (r"latin|latino|latam", ("mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do")),
    (r"jamaica", ("jm",)),
    (r"barbados", ("bb",)),
    (r"caribbean|carribean|carib\b", ("jm", "bb", "do")),
    (r"australia|aussie", ("au",)),
    (r"new zealand", ("nz",)),
    (r"philippines|pinoy|filipino", ("ph",)),
    (r"malaysia", ("my",)),
    (r"singapore", ("sg",)),
    (r"indonesia", ("id",)),
    (r"thailand|thai\b", ("th",)),
    (r"vietnam", ("vn",)),
    (r"hong kong", ("hk",)),
    (r"japan|japanese", ("jp",)),
    (r"korea|korean", ("kr",)),
    (r"mongolia", ("mn",)),
    (r"south africa|dstv|showmax", ("za",)),
    (r"nigeria", ("ng",)),
    (r"kenya", ("ke",)),
    (r"africa", ("za", "ng", "ke")),
    (r"united states|usa\b|^\W*us\b", ("us",)),
    (r"canada|canadian|^\W*ca\b", ("ca",)),
    (r"united kingdom|british|england|^\W*\|?uk\b", ("uk",)),
    (r"india\b|hindi|punjabi|tamil|telugu|malayalam|bengali|marathi|kannada|gujarati", ("in",)),
)
_CATEGORY_PATTERNS = tuple((re.compile(rf"\b(?:{pattern})", re.I), codes) for pattern, codes in _CATEGORY_MARKETS)

# Explicit two/three-letter provider prefixes ("RO:", "|PL|", "(MX)", "ALB:").
# Ambiguous codes are absent: "AR" (Arabic or Argentina) and "IN" (India or a
# word) are resolved only through category words.
_PREFIX_MARKETS: Mapping[str, tuple[str, ...]] = {
    "pl": ("pl",), "de": ("de",), "ger": ("de",), "at": ("at",), "ch": ("ch",), "tr": ("tr",),
    "al": ("al",), "alb": ("al",), "fr": ("fr",), "fra": ("fr",), "be": ("be",), "nl": ("nl",),
    "it": ("it",), "ita": ("it",), "es": ("es",), "spa": ("es",), "pt": ("pt",), "por": ("pt",),
    "ro": ("ro",), "bg": ("bg",), "gr": ("gr",), "hu": ("hu",), "cz": ("cz",), "sk": ("sk",),
    "hr": ("hr",), "rs": ("rs",), "ba": ("ba",), "ua": ("ua",), "lv": ("lv",), "lt": ("lt",),
    "se": ("se",), "sw": ("se",), "swe": ("se",), "no": ("no",), "nor": ("no",), "dk": ("dk",),
    "fi": ("fi",), "ie": ("ie",), "il": ("il",), "mx": ("mx",), "br": ("br",), "cl": ("cl",),
    "co": ("co",), "pe": ("pe",), "uy": ("uy",), "au": ("au",), "nz": ("nz",), "ph": ("ph",),
    "my": ("my",), "sg": ("sg",), "id": ("id",), "th": ("th",), "vn": ("vn",), "hk": ("hk",),
    "jp": ("jp",), "kr": ("kr",), "za": ("za",), "ng": ("ng",), "ke": ("ke",), "jm": ("jm",),
    "ex-yu": ("rs", "hr", "ba"), "exyu": ("rs", "hr", "ba"),
    "us": ("us",), "usa": ("us",), "ca": ("ca",), "can": ("ca",), "uk": ("uk",), "gb": ("uk",),
}
_PREFIX = re.compile(r"^\W*[(\[|]?\s*([a-z]{2,3}|ex-?yu)\s*[)\]|]?\s*(?:[:|\-]|\)|\])", re.I)

# The same broadcaster is often carried by a neighbouring feed. These are
# consulted only when the primary markets have no family at all.
_SECONDARY_MARKETS: Mapping[str, tuple[str, ...]] = {
    "uk": ("ie",), "ie": ("uk",), "de": ("at", "ch"), "at": ("de",), "fr": ("be", "ch", "lu"),
    "nl": ("be",), "be": ("nl", "fr"),
}

_DECORATION = re.compile(
    r"\b(?:fhd|uhd|hd|sd|4k|8k|hdr|hevc|h\s?26[45]|raw|backup|local|vip|multi|audio|"
    r"\d{3,4}p|\d{2}fps|fps|orig|original|nw|tp|t|d|fl|iz|hq|lq)\b",
    re.I,
)
_LEADING_TAG = re.compile(
    r"^\W*(?:[(\[|]\s*[a-z0-9+\- ]{1,8}\s*[)\]|]|[a-z]{2,4}(?:-[a-z]{1,2})?\s*[:|\-])\s*", re.I)
_GUIDE_CODE = re.compile(r"^\[[^\]]{1,16}\]\.?")
_GUIDE_ID = re.compile(r"^(.+)\.([a-z]{2})\Z")


def _ascii(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).encode("ascii", "ignore").decode()


def _finish(text: str) -> str:
    text = text.lower().replace("&", " and ").replace("+", " plus ")
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|'[^']*'|\"[^\"]*\"", " ", text)
    text = _DECORATION.sub(" ", text)
    return re.sub(r"[^a-z0-9]", "", text)


def channel_key(channel_name: object) -> str:
    """Identity key for a provider channel name (decoration removed)."""
    text = _ascii(channel_name).strip()
    if re.fullmatch(r"\W*#{2,}.*", text):
        return ""  # decorative heading rows
    for _ in range(4):
        stripped = _LEADING_TAG.sub("", text, count=1).strip()
        if stripped == text:
            break
        text = stripped
    segments = [segment for segment in re.split(r"\s+\|\s+|\|", text) if _finish(segment)]
    if segments:
        text = segments[-1]  # platform prefixes ("Canal+ | BBC Brit") come first
    return _finish(text)


def catalog_name_key(guide_name: object) -> str:
    """Identity key for a catalog ID whose market suffix was already removed."""
    name = _GUIDE_CODE.sub("", _ascii(guide_name).strip()).replace(".", " ").replace("_", " ")
    return _finish(name)


def guide_key(guide_id: object) -> tuple[str, str] | None:
    """(identity key, market) for an EPGShare ID such as ``TRT.1.HD.tr``."""
    match = _GUIDE_ID.match(_ascii(guide_id).strip())
    if not match:
        return None
    key = catalog_name_key(match.group(1))
    return (key, match.group(2)) if key else None


def provider_markets(channel_name: object, category_name: object) -> tuple[str, ...]:
    """Markets named by an explicit prefix, else by category words."""
    name, category = _ascii(channel_name), _ascii(category_name)
    for source in (name, category):
        match = _PREFIX.match(source)
        if match and match.group(1).lower() in _PREFIX_MARKETS:
            return _PREFIX_MARKETS[match.group(1).lower()]
    markets: list[str] = []
    for pattern, codes in _CATEGORY_PATTERNS:
        if pattern.search(category):
            markets.extend(code for code in codes if code not in markets)
    return tuple(markets)


class CountryCatalog:
    """Index of the combined catalog by (market, identity key)."""

    def __init__(self, guide_ids: Iterable[str]):
        self._families: dict[tuple[str, str], set[str]] = {}
        for guide_id in guide_ids:
            parsed = guide_key(guide_id)
            if parsed:
                self._families.setdefault((parsed[1], parsed[0]), set()).add(str(guide_id).strip())

    def __len__(self) -> int:
        return len(self._families)

    def family(self, market: str, key: str) -> frozenset[str]:
        return frozenset(self._families.get((market, key), ()))


@dataclass(frozen=True)
class CountryProposal:
    status: str  # "match", "ambiguous", "no_market", "no_name", "no_key"
    market: str = ""
    guide_ids: tuple[str, ...] = ()
    key: str = ""
    method: str = METHOD
    policy_version: int = POLICY_VERSION

    @property
    def preferred_id(self) -> str:
        """Deterministic choice inside one family: the plainest variant."""
        return min(self.guide_ids, key=lambda value: (len(value), value)) if self.guide_ids else ""


def propose(channel_name: object, category_name: object, catalog: CountryCatalog) -> CountryProposal:
    key = channel_key(channel_name)
    if len(key) < 2:
        return CountryProposal("no_key")
    markets = provider_markets(channel_name, category_name)
    if not markets:
        return CountryProposal("no_market", key=key)
    for tier in (markets, tuple(dict.fromkeys(code for market in markets for code in _SECONDARY_MARKETS.get(market, ())
                                              if code not in markets))):
        found = [(market, catalog.family(market, key)) for market in tier]
        found = [(market, family) for market, family in found if family]
        if len(found) > 1:
            return CountryProposal("ambiguous", key=key, guide_ids=tuple(sorted(i for _, f in found for i in f)))
        if found:
            market, family = found[0]
            return CountryProposal("match", market=market, guide_ids=tuple(sorted(family)), key=key)
    return CountryProposal("no_name", key=key)


def summarize(rows: Sequence[Mapping[str, str]], catalog: CountryCatalog) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        status = propose(row.get("channel_name", ""), row.get("category_name", ""), catalog).status
        counts[status] = counts.get(status, 0) + 1
    return counts
