"""One entry per channel, with every stream that carries it behind that entry.

Providers list one channel many times: ``UK: SKY SPORTS NEWS FHD``, ``UK HD :
Sky Sports News``, ``SKY SPORTS NEWS HD``. This module says which rows of one
server are the same channel, and in which order their streams should be tried.
Every app reads the result from the published metadata (``channelGroup``), so
no app has to work it out. The rules are written down in
``docs/CHANNEL_GROUPS.md`` with shared examples in
``contracts/channel_groups_cases.json``.

Joining two different channels is worse than showing one twice: a viewer would
be switched to the wrong programme. So anything that could tell two feeds apart
keeps them apart: country, language, region, coast, +1, numbers, bracketed
source letters. A package name ("Canal+ | Eurosport 1") also keeps rows apart
unless both rows already carry the same real guide.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

try:
    from . import provider_list_profile as profile
except ImportError:  # run as a script
    import provider_list_profile as profile

POLICY_VERSION = 1

# Only ordinary channels are joined. Event slots, pay-per-view, radio, loops of
# one show and +1 services change what they carry or are separate by nature.
_JOINABLE_ROLES = frozenset({"linear"})

# The same slot name can carry a different fight on each row.
_EVENT_NAME = re.compile(r"\b(?:box\s*office|ppv|pay\s*per\s*view|no event)\b", re.I)

# Languages an Indian channel is broadcast in, as providers write them. One
# channel name ("Colors", "Star Sports 1") is a different feed in each.
_INDIAN_LANGUAGES: Mapping[str, str] = {
    word: code for code, words in {
        "hi": "hi hin hindi", "pa": "pb pun punjabi", "ta": "ta tm tam tml tamil",
        "te": "te tg tl tel tlg telugu", "kn": "kn kan knd kannada",
        "ml": "ml mly mal mlm malayalam", "mr": "mr mar marathi",
        "gu": "gu guj gujarati gujrati", "bn": "bn bgl ben bangla bengali",
        "or": "or odia oriya", "ur": "ur urdu", "as": "assamese", "bho": "bhojpuri",
    }.items() for word in words.split()
}
_CANADIAN_LANGUAGES = {"f": "fr", "fr": "fr", "french": "fr", "francais": "fr", "quebec": "fr"}
_DEFAULT_LANGUAGE = {"in": "hi", "ca": "en"}

# Places inside one country, or areas, whose edition is its own feed.
_REGIONS: Mapping[str, str] = {
    "scotland": "scotland", "wales": "wales", "england": "england", "ulster": "ulster",
    "caribbean": "caribbean", "carribean": "caribbean", "carribbean": "caribbean",
    "africa": "africa", "afrique": "africa",
}
_COASTS = frozenset({"east", "west", "pacific"})

_UHD = frozenset({"8k", "4k", "uhd", "2160p"})
_FHD = frozenset({"fhd", "1080p", "1080i"})
_HD = frozenset({"hd", "720p"})
_LOW = frozenset({"sd", "lq", "low", "576p", "480p"})
_SPARE = frozenset({"backup", "bk", "bkp", "alt", "test"})
_QUALITY_RANK = {"4k": 4, "fhd": 3, "hd": 2, "": 1, "sd": 0}


@dataclass(frozen=True)
class SourceRow:
    """One provider row, as the guide builder knows it."""

    stream_id: str
    name: str
    category: str
    role: str = "linear"
    adult: bool = False
    real_guide: str = ""           # the EPG ID, only when it has a real schedule


@dataclass(frozen=True)
class ChannelGroup:
    """Where one stream belongs."""

    group_id: str
    name: str
    quality: str                   # "4k", "fhd", "hd", "sd" or "" when not stated
    order: int                     # 1 is tried first
    size: int

    def payload(self) -> dict[str, object]:
        return {"id": self.group_id, "name": self.name, "quality": self.quality,
                "order": self.order, "size": self.size}


@dataclass(frozen=True)
class _Identity:
    place: str                     # the country, or the category when unknown
    words: tuple[str, ...]
    apart: tuple[str, ...]         # language, region, coast, other countries, letters
    brands: tuple[str, ...]        # package names the row is filed under

    def text(self) -> str:
        return ":".join(part for part in (
            self.place, " ".join(self.words), *self.apart, *(f"in {b}" for b in self.brands)) if part)


def _raw_words(text: str) -> list[str]:
    return profile._words(profile._plain(text))


def source_quality(name: str, category: str = "") -> str:
    """The picture quality a row states; its own name wins over its category."""
    for text in (name, category):
        words = set(_raw_words(text))
        words |= {word[-3:] for word in words if word.endswith("fhd")}
        for quality, found in (("4k", _UHD), ("fhd", _FHD), ("hd", _HD), ("sd", _LOW)):
            if words & found:
                return quality
    return ""


def _identity(row: SourceRow, reading: profile.ChannelReading) -> _Identity | None:
    if row.role not in _JOINABLE_ROLES or reading.no_guide or _EVENT_NAME.search(profile._plain(row.name)):
        return None
    words = reading.words if profile._usable_key(reading.words) else reading.joined
    if not profile._usable_key(words):
        return None  # "Sports 1" alone names no channel
    words = tuple(word for word in words if word not in _COASTS and word not in _SPARE)
    if not profile._usable_key(words):
        return None
    markets = reading.preferred or reading.markets
    category = profile.label_key(row.category)
    market = markets[0] if len(markets) == 1 else ""
    place = market or f"?{category}"
    item = profile.split_name(row.name)
    # Notes in brackets are read by the profile only as far as guides need them.
    labels = [*reading.labels, *(profile.label_key(note) for note in item.notes)]
    raw = _raw_words(row.name)
    apart: set[str] = {word for word in raw if word in _COASTS}
    if market == "us" and "sportsnet" not in words:  # the plain name is the east coast feed
        apart.discard("east")  # but Sportsnet East is one of four Canadian channels
    apart.update(_REGIONS[word] for word in (*raw, *category.split()) if word in _REGIONS)
    apart.update(f"({label})" for label in labels if len(label) == 1 and label.isalnum())

    codes = {"in": _INDIAN_LANGUAGES, "ca": _CANADIAN_LANGUAGES}.get(market, {})
    language_labels: set[str] = set()
    for clue in (raw if market == "in" else (), [w for label in labels for w in label.split()], category.split()):
        # A two- or three-letter word in a name ("MAL", "TE") is not a language.
        spoken = {codes[word] for word in clue if word in codes and (clue is not raw or len(word) > 3)}
        if clue is not raw:
            language_labels.update(word for word in clue if word in codes)
        if spoken:
            apart.update(f"lang {code}" for code in spoken if code != _DEFAULT_LANGUAGE.get(market))
            break

    brands: set[str] = set()
    for label in labels:
        if len(label) <= 1:
            continue
        named = profile.known_markets(label)
        if len(named) == 1:
            if named[0] != market:  # "US (IN) Star Plus" is America's edition
                apart.add(f"for {named[0]}")
            continue
        parts = [word for word in label.split() if not (
            word in profile._IGNORED_NOTES or word in profile._GENERIC or word in profile._AMBIGUOUS_CODES
            or word in language_labels or word in _REGIONS or word in _SPARE or word in _COASTS
            or profile.known_markets(word) == (market,))]
        # A note such as "(Phoenix)" is already one of the channel's own words.
        if parts and not set(parts) <= set(words):
            brands.add(" ".join(parts))
    for note in profile.split_name(row.category).notes:  # "AR| BEIN SPORTS (UK)": English sound
        named = profile.known_markets(profile.label_key(note))
        if len(named) == 1 and named[0] != market:
            apart.add(f"for {named[0]}")
    if row.adult:
        apart.add("adult")
    return _Identity(place, words, tuple(sorted(apart)), tuple(sorted(brands)))


def _guide_family(epg_id: str) -> str:
    """One text for a channel's guides in any quality: TSN5.ca, TSN.5.HD.ca2."""
    parsed = profile.parse_guide_id(epg_id) if epg_id else None
    return f"{parsed[0]}:{''.join(parsed[1])}" if parsed else ""


def _display_name(rows: Sequence[SourceRow], identity: _Identity) -> str:
    """The channel's own name as the provider writes it, without labels or quality."""
    choices = []
    wanted = "".join(identity.words)
    for row in rows:
        parts = profile.split_name(row.name)
        text = re.sub(r"[\W_]+$", "", " ".join(
            word for part in (*parts.parts, *parts.notes) for word in part.split()
            if profile.label_key(word) not in profile._QUALITY | _SPARE))
        # Drop leading labels word by word until only the channel's words are left.
        tokens = text.split()
        while tokens and "".join(w for w in _raw_words(" ".join(tokens)) if w not in _COASTS) != wanted:
            tokens.pop(0)
        if tokens:
            choices.append(" ".join(tokens))
    if not choices:
        return " ".join(identity.words).title()
    # "Sky Sports News" reads better than "SKY SPORTS NEWS".
    return min(choices, key=lambda text: (text.isupper() or text.islower(), len(text), text))


def _source_rank(row: SourceRow) -> tuple[object, ...]:
    spare = bool(set(_raw_words(row.name)) & _SPARE)
    number = int(row.stream_id) if row.stream_id.isdigit() else 0
    return (spare, -_QUALITY_RANK[source_quality(row.name, row.category)], not row.real_guide,
            number, row.stream_id)


def group_channels(
    rows: Iterable[SourceRow], learned: profile.ListProfile,
) -> dict[str, ChannelGroup]:
    """Groups of two or more streams of one server, by stream ID.

    A stream that is missing from the result is a channel of its own.
    """
    members: dict[_Identity, list[SourceRow]] = defaultdict(list)
    for row in rows:
        identity = _identity(row, learned.read(row.name, row.category))
        if identity is not None:
            members[identity].append(row)
    # The same channel in two packages, proved by the same real guide.
    by_guide: dict[tuple[object, ...], list[_Identity]] = defaultdict(list)
    for identity, found in members.items():
        families = {_guide_family(row.real_guide) for row in found} - {""}
        # "HT - TV5 MONDE": an unknown two-letter code is probably a country with
        # its own feed. The Arab world shares its satellite feeds.
        coded = identity.place != "ae" and any(len(b) == 2 and b.isalpha() for b in identity.brands)
        if len(families) == 1 and not coded:
            by_guide[(identity.place, identity.words, identity.apart, families.pop())].append(identity)
    joined: dict[_Identity, _Identity] = {}
    for identities in by_guide.values():
        first = min(identities, key=lambda item: (len(item.brands), item.text()))
        joined.update({identity: first for identity in identities})
    groups: dict[_Identity, list[SourceRow]] = defaultdict(list)
    for identity, found in members.items():
        groups[joined.get(identity, identity)].extend(found)

    result: dict[str, ChannelGroup] = {}
    for identity, found in groups.items():
        if len(found) < 2:
            continue
        name = _display_name(found, identity)
        for order, row in enumerate(sorted(found, key=_source_rank), start=1):
            result[row.stream_id] = ChannelGroup(
                identity.text(), name, source_quality(row.name, row.category), order, len(found))
    return result
