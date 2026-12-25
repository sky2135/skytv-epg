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
source letters. Spelling does not: "TF 1" is "TF1", "MAV TV" is "MAVTV". A
package name ("Canal+ | Eurosport 1") also keeps rows apart unless both rows
already carry the same real guide. An American station is known by its call
sign and network, however the rest is written.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import itertools
import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

try:
    from . import provider_list_profile as profile
except ImportError:  # run as a script
    import provider_list_profile as profile

POLICY_VERSION = 2

# Ordinary channels and loops of one show ("24/7: Friends") are joined. Event
# slots, pay-per-view, radio and +1 services change what they carry or are
# separate by nature.
_JOINABLE_ROLES = frozenset({"linear", "virtual"})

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
_CANADIAN_LANGUAGES = {"fr": "fr", "french": "fr", "francais": "fr", "quebec": "fr"}
_DEFAULT_LANGUAGE = {"in": "hi", "ca": "en"}

# Places inside one country, or areas, whose edition is its own feed.
_REGIONS: Mapping[str, str] = {
    "scotland": "scotland", "wales": "wales", "england": "england", "ulster": "ulster",
    "caribbean": "caribbean", "carribean": "caribbean", "carribbean": "caribbean",
    "africa": "africa", "afrique": "africa",
}
_COASTS = frozenset({"east", "west", "pacific"})

_QUALITY_OF: Mapping[str, str] = {
    word: quality for quality, words in {
        "4k": "8k 4k uhd 2160p", "fhd": "fhd 1080p 1080i", "hd": "hd 720p", "sd": "sd lq low 576p 480p",
    }.items() for word in words.split()
}
_SPARE = frozenset({"backup", "bk", "bkp", "alt", "test"})
_SPARE_NUMBER = re.compile(r"(?i)([(\[]\s*(?:backup|bkp?))[ -]*\d+(?=\s*[)\]])")   # "(BK-2)", not channel 2
# Notes in one list ("HBO RAW", "VIP HBO"), names in another ("WWE RAW", "ViP
# Serial"). They count as notes where a category has names with and without them.
_DOUBTFUL_NOTES = ("raw", "vip")
_QUALITY_PLUS = re.compile(r"\b(4k|u?hd|fhd)\+(?!\w)", re.I)        # "TV2 SPORT 1 HD+"
_CODEC = re.compile(r"\bh\.(26[45])\b", re.I)                     # "H.264"
_SLOT = re.compile(r"^\W*(\d{1,4})\s*[.)#]\s+(?=\S)")            # "02. Festival"
# "US abc 7 (WABC) New York" and "US New York, NY WABC ABC 7" are one station.
# The network counts too: KRDO is ABC, but Telemundo on its second channel.
_CALL_SIGN = re.compile(
    r"(?<![A-Za-z0-9])([KW][A-Z]{2,3})(?:-?(?:DT|TV|LD|CD|LP|CA|D)(\d?))?(?![A-Za-z0-9])")
_GUIDE_CALL_SIGN = re.compile(  # WABC-DT.us_locals1, loc.ABC (KATV) Little Rock, CBSWBZ.us
    r"^([KW][A-Z]{2,3})-(?:DT|TV|LD|CD|LP|CA)|\(([KW][A-Z]{2,3})(?:-[A-Z]{2}\d?)?\)"
    r"|^(?:ABC|CBS|NBC|FOX|CW|PBS|MY)([KW][A-Z]{2,3})\.us$")
_TWO_STATIONS = re.compile(r"\b[KW][A-Z]{2,3}\s*[/-]\s*[KW][A-Z]{2,3}\b")  # "(WLBZ/WCSH)"
_DIGITS = "0123456789"
_NETWORKS: Mapping[str, str] = {
    word: network for network, words in {
        "abc": "abc", "cbs": "cbs", "nbc": "nbc", "fox": "fox", "cw": "cw", "pbs": "pbs", "ion": "ion",
        "my": "my mytv mynet mynetwork mynetworktv mnt", "telemundo": "telemundo",
        "univision": "univision", "unimas": "unimas",
    }.items() for word in words.split()
}
# Words that make it another service of the station: "FOX 5+", "PBS Kids", and
# "(Tubi) WAGA Fox 5 Atlanta", which is only the station's news stream.
_STATION_SERVICES = frozenset(
    "news sports sport kids plus extra encore create world weather now stream tubi pluto roku plex xumo".split())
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
    slot: bool = False             # perhaps a slot for changing games, such as "WNBA 7"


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
    place: str                     # the country, or the category when that is not enough
    letters: str                   # the channel's own name, see _letters
    apart: tuple[str, ...]         # language, region, coast, other countries, letters
    brands: tuple[str, ...]        # package names the row is filed under
    station: bool = False          # an American station: letters are its call sign and network

    def text(self) -> str:
        return ":".join(part for part in (
            self.place, self.letters, *self.apart, *(f"in {b}" for b in self.brands)) if part)


def _raw_words(text: str) -> list[str]:
    return profile._words(profile._plain(text))


def _letters(words: Iterable[str]) -> str:
    """One text for every spelling: "TF 1" and "TF1", "Nova Sport 1" and "Nova Sports 1".

    A space between two numbers stays: channel "1 1" is not channel "11". So does
    the "and" of "&TV" and "M&E TV", unlike the one in "Movies & Mysteries".
    """
    text = " ".join("sports" if word == "sport" else word for word in words)
    text = re.sub(r"(?<=\w{3}) and (?=\w{3})", " ", text)
    return re.sub(r"(?<!\d) | (?!\d)", "", text)


def _proven_notes(rows: Sequence[SourceRow]) -> frozenset[tuple[str, str]]:
    """(category, word) where RAW or VIP is a note: three names stand with and without it."""
    wanted = {(row.category, note) for row in rows for note in _DOUBTFUL_NOTES
              if note in _raw_words(row.name)}
    ignored = profile._QUALITY - set(_DOUBTFUL_NOTES) | _SPARE
    names: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    categories = {category for category, _ in wanted}
    for row in rows:
        if row.category in categories:
            names[row.category].add(tuple(w for w in _raw_words(row.name) if w not in ignored))
    return frozenset(
        (category, note) for category, note in wanted
        if sum(note in name and tuple(w for w in name if w != note) in names[category]
               for name in names[category]) >= 3)


def _plain_quality(name: str) -> str:
    """The name with "HD+" as "HD" and "H.264" as "h264", which the profile knows."""
    return _CODEC.sub(r"h\1", _QUALITY_PLUS.sub(r"\1", profile._plain(name)))


def _readable(row: SourceRow, notes: frozenset[tuple[str, str]]) -> str:
    """The row's name, written so that the profile reads its notes and words right."""
    # Small raised letters are always a note: "NOVA SPORTS 5 ᴿᴬᵂ ᴱᴼᴺ".
    name = _SPARE_NUMBER.sub(r"\1", _plain_quality(profile._without_raised_marks(row.name)))
    # Glued to its neighbour a word is part of the name; spacing does not matter
    # to the identity.
    if (row.category, "raw") not in notes and "raw" in row.name.casefold():
        name = re.sub(r"(?i)(?<=\w)\s+raw\b", "RAW", name)
    if (row.category, "vip") not in notes:  # but "VIP DE: DAZN" is a label
        name = re.sub(r"(?i)\bvip\s+(?=\w(?:(?!\s-|[|:]).)*$)", "VIP", name)
    return name


def _network(word: str) -> str:
    """The network a word such as "CBS", "abc10" or "MyTV" names."""
    return _NETWORKS.get(word.rstrip(_DIGITS).casefold(), "")


def guide_station(epg_id: str) -> str:
    """The call sign in a guide's ID: "WABC" for "WABC-DT.us_locals1"."""
    found = _GUIDE_CALL_SIGN.search(epg_id)
    return next(filter(None, found.groups()), "") if found else ""


def _proven_stations(rows: Iterable[SourceRow]) -> frozenset[str]:
    """Call signs that a row's name and its real guide agree on; "KIDS" is not one."""
    return frozenset(
        sign for row in rows if (sign := guide_station(row.real_guide))
        and any(found.group(1) == sign for found in _CALL_SIGN.finditer(profile._plain(row.name))))


@dataclass(frozen=True)
class NamedStation:
    """An American station, as a channel's name states it."""

    sign: str                      # "WABC"
    channel: str                   # "2" for WABC-DT2, "" for the station itself
    network: str                   # "abc"
    services: frozenset[str]       # words that make it another service: "news", "plus"


def named_station(name: str, known: Collection[str]) -> NamedStation | None:
    """The one station and network in a name; ``known`` are real call signs."""
    text = profile._plain(name)
    signs = {(found.group(1), (found.group(2) or "").strip("1"))
             for found in _CALL_SIGN.finditer(text) if found.group(1) in known}
    words = _raw_words(re.sub(r"(?i)newport news", "", text))
    networks = {_network(word) for word in words} - {""}
    if len(signs) != 1 or len(networks) != 1 or _TWO_STATIONS.search(text):
        return None
    (sign, channel), = signs
    return NamedStation(sign, channel, networks.pop(), _STATION_SERVICES & set(words))


def _by_place(rows: Iterable[SourceRow]) -> dict[str, list[SourceRow]]:
    """One call sign's rows, apart where neither the city nor the channel number agrees.

    "NBC (KSL) Shreveport" stands beside four rows for Salt Lake City: either its
    sign or its city is wrong. The largest set comes first, under "".
    """
    sets: list[tuple[set[str], list[SourceRow]]] = []
    unplaced = []
    for row in rows:
        words = [word for word in _raw_words(_CALL_SIGN.sub(" ", _plain_quality(row.name)))
                 if word not in profile._QUALITY | _SPARE]
        clues = {word for word in words if len(word) > 2 and word.isalpha()
                 and word not in _NETWORKS and not profile.known_markets(word)}
        if not clues:
            unplaced.append(row)
            continue
        clues.update(*(re.findall(r"\d+", word) for word in words))
        same = [item for item in sets if item[0] & clues]
        sets = [item for item in sets if not item[0] & clues]
        sets.append((clues.union(*(known for known, _ in same)),
                     [row, *itertools.chain.from_iterable(found for _, found in same)]))
    sets.sort(key=lambda item: (-len(item[1]), min(item[0])))
    result = {min(filter(str.isalpha, clues)) if index else "": found
              for index, (clues, found) in enumerate(sets)}
    result.setdefault("", []).extend(unplaced)
    return result


def source_quality(name: str, category: str = "") -> str:
    """The picture quality a row states; its own name wins over its category.

    The last mark counts: "8K - BEIN SPORTS 1 SD" is the SD copy in a package called 8K.
    """
    for text in (name, category):
        words = _raw_words(text)
        if profile._ends_in_height(words):  # "BEIN SPORTS 1 1080"
            words[-1] += "p"
        marks = [word[-3:] if word.endswith("fhd") else word for word in words]
        stated = [_QUALITY_OF[mark] for mark in marks if mark in _QUALITY_OF]
        if stated:
            return stated[-1]
    return ""


def _identity(
    row: SourceRow, reading: profile.ChannelReading, *, numbered: bool = False,
    stations: frozenset[str] = frozenset(),
) -> _Identity | None:
    if row.role not in _JOINABLE_ROLES or reading.no_guide or _EVENT_NAME.search(profile._plain(row.name)):
        return None
    words = reading.words
    if reading.joined and not profile._usable_key(words):
        words = reading.joined
    words = tuple(word for word in words if word not in _COASTS and word not in _SPARE)
    if not any(char.isalpha() for word in words for char in word):
        return None
    if station := named_station(row.name, stations):  # also as "CA NBC 2 (WGRZ) Buffalo"
        letters = f"{station.sign.casefold()}{station.channel} {station.network}"
        marks = station.services | {"adult"} if row.adult else station.services
        return _Identity("us", letters, tuple(sorted(marks)), (), station=True)
    markets = reading.preferred or reading.markets
    if len(markets) == len(reading.home) == 1 and profile.states_language(reading.home[0], markets[0]):
        markets = reading.home  # "CA (FR) RDS" is Canada's in French, like "CA RDS (FR)"
    category = profile.label_key(row.category)
    market = markets[0] if len(markets) == 1 else ""
    place = market or f"?{category}"
    if market and not profile._usable_key(words):
        place = f"{market}?{category}"  # "Sport TV 1", "FX": too short or general on its own
    item = profile.split_name(row.name)
    # Notes in brackets are read by the profile only as far as guides need them.
    labels = [*reading.labels, *(profile.label_key(note) for note in item.notes)]
    raw = _raw_words(row.name)
    apart: set[str] = {word for word in raw if word in _COASTS}
    if market == "us" and "sportsnet" not in words:  # the plain name is the east coast feed
        apart.discard("east")  # but Sportsnet East is one of four Canadian channels
    apart.update(_REGIONS[word] for word in (*raw, *category.split()) if word in _REGIONS)
    apart.update(f"({label})" for label in labels if len(label) == 1 and label.isalnum())
    slot = _SLOT.match(profile._plain(row.name))
    if slot and not numbered:  # "01. Festival" and "02. Festival" are two streams of one event
        apart.add(f"#{int(slot.group(1))}")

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
    return _Identity(place, _letters(words), tuple(sorted(apart)), tuple(sorted(brands)))


def _guide_family(epg_id: str) -> str:
    """One text for a channel's guides in any quality: TSN5.ca, TSN.5.HD.ca2."""
    parsed = profile.parse_guide_id(epg_id) if epg_id else None
    return f"{parsed[0]}:{''.join(parsed[1])}" if parsed else ""


def _own_name(row: SourceRow, identity: _Identity) -> str:
    """The part of a row's name that is the channel's own, as the provider writes it."""
    item = profile.split_name(_plain_quality(row.name))
    parts = [*item.parts, *(
        note for note in item.notes if profile.label_key(note) not in profile._IGNORED_NOTES)]
    quality = profile._QUALITY | _SPARE
    coasts = _COASTS & set(identity.apart)
    for text, dropped in itertools.product(
        # "UK-Gold" is Gold with a label, and "WWE RAW" keeps its RAW.
        (" ".join(parts), " ".join(profile._TIGHT_DASH.sub(r"\1 ", part) for part in parts)),
        (quality, quality - set(_DOUBTFUL_NOTES)),
    ):
        tokens = [token for token in text.split() if profile.label_key(token) not in dropped]
        for size in range(1, len(tokens) + 1):  # the shortest run is free of labels and notes
            for start in range(len(tokens) - size + 1):
                name = " ".join(tokens[start:start + size])
                words = _raw_words(name)
                if (_letters(word for word in words if word not in _COASTS) == identity.letters
                        and _COASTS & set(words) == coasts):
                    return re.sub(r"^[^\w&]+|[^\w+!]+$", "", name)
    return ""


def _station_name(rows: Sequence[SourceRow]) -> str:
    """The best written of a station's names: "ABC 7 (WABC) New York"."""
    names = []
    for row in rows:
        tokens = [token for token in _plain_quality(row.name).replace(" )", ")").split()
                  if profile.label_key(token) not in profile._QUALITY | _SPARE]
        # Labels in front: "USA -", "(SP2) US".
        while len(tokens) > 1 and not _network(tokens[0]) and (
                re.fullmatch(r"\W*|\(.*\)", tokens[0]) or profile.known_markets(profile.label_key(tokens[0]))):
            tokens.pop(0)
        if _network(tokens[0]):  # "abc10"
            network = tokens[0].rstrip(_DIGITS)
            tokens[:1] = filter(None, [network.upper() if network.islower() else network, tokens[0][len(network):]])
        # "PBS (KBDI) CO | Denver"
        names.append(re.sub(r"\b[A-Z]{2} \| ", "", " ".join(tokens)).strip(" -|:"))
    usual = Counter(names)
    return min(names, key=lambda text: (
        "#" in text, not _network(text.split()[0]), text.isupper(), not re.search(r"\d", text),
        -usual[text], -len(text), text))


def _display_name(rows: Sequence[SourceRow], identity: _Identity) -> str:
    """The channel's own name, without labels or quality."""
    if identity.station:
        return _station_name(rows)
    choices = [text for row in rows if (text := _own_name(row, identity))]
    if not choices:
        return identity.letters.upper()
    # "Sky Sports News" reads better than "SKY SPORTS NEWS"; then the usual spelling.
    usual = Counter(text.casefold() for text in choices)
    return min(choices, key=lambda text: (
        text.isupper() or text.islower(), -usual[text.casefold()], -len(text), text))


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
    rows = list(rows)
    notes = _proven_notes(rows)
    stations = _proven_stations(rows)
    # In a list that numbers every row, "12." is only the row's place.
    numbered = 2 * sum(bool(_SLOT.match(profile._plain(row.name))) for row in rows) > len(rows)
    members: dict[_Identity, list[SourceRow]] = defaultdict(list)
    for row in rows:
        identity = _identity(
            row, learned.read(_readable(row, notes), row.category), numbered=numbered, stations=stations)
        if identity is not None:
            members[identity].append(row)
    for identity in [identity for identity in members if identity.station]:
        for place, found in _by_place(members.pop(identity)).items():
            members[replace(identity, apart=(*identity.apart, place) if place else identity.apart)] = found
    # "WNBA 7" may be another game in another category.
    for identity, found in list(members.items()):
        if "?" not in identity.place and all(row.slot for row in found):
            for row in members.pop(identity):
                place = f"{identity.place}?{profile.label_key(row.category)}"
                members[replace(identity, place=place)].append(row)
    # The same channel in two packages, proved by the same real guide.
    by_guide: dict[tuple[object, ...], list[_Identity]] = defaultdict(list)
    for identity, found in members.items():
        families = {_guide_family(row.real_guide) for row in found} - {""}
        # "HT - TV5 MONDE": an unknown two-letter code is probably a country with its
        # own feed. The Arab world shares its satellite feeds, but not the English one.
        coded = any(len(b) == 2 and b.isalpha() and (identity.place != "ae" or b == "en")
                    for b in identity.brands)
        if len(families) == 1 and not coded:
            by_guide[(identity.place, identity.letters, identity.apart, families.pop())].append(identity)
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
