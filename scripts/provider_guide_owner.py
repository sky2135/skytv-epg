"""Find provider guides that belong to another channel.

A provider links its channels to guides by IDs of its own. Where it filled
those links with a fuzzy search, a Sikh temple's channel carries the ID of a
music channel ("SGPC Golden Temple Live" on ``PTC.Punjabi.Gold..in``) and
thirty Bangladeshi channels share five Indian ones.

An ID still says whose guide it is. This module compares that name with the
channel's own words. Different names alone prove nothing, because channels
are renamed ("TNT Sports" on ``BTSport``) and abbreviated ("ID" on
``InvestigationDiscovery``). A guide counts as another channel's only when the
names have nothing in common and one of these is true as well:

* ``owner``   the list has the channel the ID names, under that name;
* ``shared``  several channels with different names carry the same ID;
* ``catalog`` the ID is a channel of the public guide catalog, so what it
  stands for is certain;
* ``country`` the channel's label names a country, and the ID another one.

The module is pure: no network, no Sheet, no clock. It never looks for a
better guide; it only says which guides a channel must not carry.
"""
from __future__ import annotations

import difflib
import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property

try:
    from . import provider_list_profile as profile
except ImportError:  # pragma: no cover - direct script execution
    import provider_list_profile as profile

METHOD = "provider-guide-names-another-channel"
POLICY_VERSION = 1

# Words that say nothing about which channel it is.
_NOISE = frozenset({
    "tv", "television", "channel", "network", "the", "and", "of", "live", "online", "mobile",
    "de", "la", "le", "les", "el", "los", "das", "der", "die", "il", "al", "canal", "kanal", "tele",
    "east", "local", "backup", "test", "only", "match", "time", "fc", "afc", "cf", "sc",
})
# Words many channels share: a subject, or a place in a family of channels.
_SUBJECTS = frozenset({
    "news", "music", "musik", "musica", "sports", "sport", "movies", "movie", "cinema", "cine", "film",
    "films", "kids", "junior", "jr", "family", "comedy", "action", "drama", "series", "documentary",
    "entertainment", "religion", "religious", "gurbani", "bhakti", "radio", "fm", "classic", "classics",
    "hits", "gold", "plus", "max", "extra", "premium", "prime", "world", "international",
    "star", "west", "pacific", "north", "south", "national", "regional", "info", "club",
    "event", "events", "ppv", "pass", "football", "cricket",
})
_NAMED_BY_NUMBER = frozenset({"tv", "news", "film"})           # "TV9", "News18", "Film4"
_LANGUAGES: Mapping[str, str] = {
    "punjab": "punjabi", "panjabi": "punjabi", "bengali": "bangla",
    **{word: word for word in (
        "punjabi", "bangla", "tamil", "telugu", "hindi", "malayalam", "kannada", "marathi", "gujarati",
        "odia", "urdu", "nepali", "english", "french", "spanish", "arabic", "german", "turkish", "greek",
        "portuguese", "italian", "polish", "russian")},
}
_NUMBERS: Mapping[str, str] = {
    word: str(value) for value, words in enumerate((
        "one uno une un een erste jednotka jedynka", "two due deux dos dvojka",
        "three tre trois tres trojka", "four quatro quattro", "five cinco cinque", "six", "seven",
        "eight", "nine", "ten",
    ), start=1) for word in words.split()
}
# Channels whose guide goes by the broadcaster's name.
_OTHER_NAMES: tuple[frozenset[str], ...] = (frozenset({"das1", "ard"}), frozenset({"1", "stv1"}))
_CAMEL = re.compile(
    r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])|(?<=[A-Z])(?=[A-Z][a-z])")
_ID_COUNTRY = re.compile(r"^[a-z]{2}\.(?=[A-Z])")          # "ca.SRC Ottawa"
_ID_SUFFIX = re.compile(r"\.+[a-z]{2,9}\d?$")               # ".in", "..in", ".mls"
_LEAGUE_ID = re.compile(r"\.[a-z]{3,9}$")                    # "AustinFC.mls": a club's own channel
_OPAQUE_ID = re.compile(r"[a-z]{0,3}\d+", re.I)             # "ts943", "1069"
_STAND_IN = re.compile(r"dummy|placeholder|check ?fixtures", re.I)
_CALL_SIGN = re.compile(r"(?:[KW][A-Z]{2,3}|C[A-Z]{3})(?:-?(?:DT|TV|LD|CD)\d?)?")
_CALL_SIGN_NOTE = re.compile(r"\((?:[KW][A-Z]{2,3}|C[A-Z]{3})(?:-(?:DT|TV|LD|CD)\d?)?\)")
_WEEKDAY_NOTE = re.compile(r"\((?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\)", re.I)
# An ID that this many unrelated channels carry is where the provider's search
# put whatever it could not place.
_DUMPING_GROUND = 3


@dataclass(frozen=True)
class ProviderGuideRow:
    """One channel that carries its provider's own guide."""

    key: tuple[str, str]           # server, stream
    name: str
    category: str
    epg_id: str


@dataclass(frozen=True)
class Identity:
    """A name broken into the words that tell channels apart."""

    words: tuple[str, ...]
    glued: frozenset[str] = frozenset()   # "tv9", "news18", "f1": a name only with its number

    @cached_property
    def brand(self) -> frozenset[str]:
        return self.glued | frozenset(
            word for word in self.words
            if word not in _NOISE and word not in _SUBJECTS and word not in _LANGUAGES and not word.isdigit())

    @cached_property
    def subjects(self) -> frozenset[str]:
        return frozenset(word for word in self.words if word in _SUBJECTS)

    @cached_property
    def languages(self) -> frozenset[str]:
        return frozenset(_LANGUAGES[word] for word in self.words if word in _LANGUAGES)

    @cached_property
    def numbers(self) -> str:
        return "".join(word for word in self.words if word.isdigit())

    @cached_property
    def joined(self) -> str:
        return "".join(self.words)

    @cached_property
    def squeezed(self) -> str:
        return "".join(word for word in self.words if word not in _NOISE) or self.joined

    @cached_property
    def initials(self) -> frozenset[str]:
        """"hc", "hcn" and "hctv" for "Home Channel Network TV"; "h2" for "History 2"."""
        def letters(skipped: Collection[str]) -> str:
            return "".join(
                word if word.isdigit() or word == "tv" else word[0]
                for word in self.words if word not in skipped)
        short = letters(_NOISE)
        found = {short, letters({"the", "and", "of"}), letters(_NOISE - {"tv"}),
                 letters(_NOISE - {"channel"}), letters(_NOISE - {"network"})}
        if len(short) >= 2:
            found.update((short + "tv", short + "c", short + "n"))
        return frozenset(item for item in found if len(item) >= 2)


def identity(text: str) -> Identity:
    """The words of a written name or of a run-together ID ("KetnetOp12")."""
    plain = profile._plain(text).replace("&", " and ").replace("+", " plus ").replace("'", "")
    words: list[str] = []
    glued: set[str] = set()
    for token in re.findall(r"[^\W_]+", plain):
        if token.casefold() in profile._QUALITY:
            continue
        parts = [part.casefold() for part in _CAMEL.sub(" ", token).split()]
        parts = [part for part in parts if part not in profile._QUALITY]
        words.extend(_NUMBERS.get(part, part) for part in parts)
        glued.update(
            letters + digits for letters, digits in zip(parts, parts[1:])
            if digits.isdigit() and letters.isalpha()
            and (letters in _NAMED_BY_NUMBER or letters not in _NOISE and letters not in _SUBJECTS))
    return Identity(tuple(words), frozenset(glued))


def id_name(epg_id: str) -> str:
    """The channel an ID names, "" when it names none ("ts943")."""
    text = str(epg_id or "").strip()
    if _OPAQUE_ID.fullmatch(text) or _STAND_IN.search(text):
        return ""
    text = _ID_SUFFIX.sub("", _ID_COUNTRY.sub("", profile.without_feed_marks(text)))
    return re.sub(r"[._]+", " ", text).strip()


def guide_country(epg_id: str) -> str:
    """The country in an ID: ``Channel11.il`` or ``ca.Game Show Network - East``."""
    text = str(epg_id or "").strip()
    match = _ID_COUNTRY.match(text)
    return text[:2] if match else profile.guide_market(text)


def _shortens(word: str, name: Identity) -> bool:
    """"ID", "H2", "NGC", "FETV" and "PL" against the names they stand for."""
    return 2 <= len(word) <= 5 and any(word in letters for letters in name.initials)


def _alike(first: str, second: str, least: float) -> bool:
    return min(len(first), len(second)) >= 4 and difflib.SequenceMatcher(None, first, second).ratio() >= least


def related(first: Identity, second: Identity) -> bool | None:
    """Whether two names could mean one channel; None when little tells."""
    if not first.words or not second.words or any(
            not word.isascii() for word in (*first.words, *second.words)):
        return True  # another alphabet, or nothing left to compare
    if first.brand & second.brand or first.joined == second.joined:
        return True
    if any({first.joined, second.joined} == names for names in _OTHER_NAMES):
        return True
    for a, b in ((first, second), (second, first)):
        for whole, part in ((a.joined, b.joined), (a.squeezed, b.squeezed)):
            if len(part) >= 3 and part in whole and (b.brand or b.numbers):
                return True
        if any(len(word) >= 3 and word in b.joined for word in a.brand):
            return True
        if _shortens(a.joined, b) or any(_shortens(word, b) for word in a.brand):
            return True
        for word in a.brand:
            for other in b.words:
                if other in _NOISE or other.isdigit():
                    continue
                if len(word) >= 2 and len(other) >= 2 and other not in _SUBJECTS and (
                        other.startswith(word) or word.startswith(other)):
                    return True
                if len(word) == 1 and len(other) >= 5 and other.startswith(word) and (
                        a.subjects & b.subjects):
                    return True  # "V Sport" and "Viasat Sport"
                if _alike(word, other, 0.75 if other not in _SUBJECTS else 0.85):
                    return True
    if not first.brand and not second.brand:
        # "Channel 9" and "Channel9": the number or the subject decides.
        if first.numbers and second.numbers:
            return first.numbers == second.numbers
        if first.subjects & second.subjects:
            return True
        return False if first.subjects and second.subjects else None
    if not first.brand or not second.brand:
        if first.numbers and first.numbers == second.numbers:
            return True  # "Channel 12" and "12 Keshet"
        return None if first.subjects & second.subjects or first.languages & second.languages else False
    ordered = [
        "".join(word for word in item.words if word in item.brand) or item.joined for item in (first, second)]
    return _alike(ordered[0], ordered[1], 0.72) or (
        not (first.subjects or second.subjects or first.languages or second.languages)
        and _alike(first.joined, second.joined, 0.75))  # "HRT 1" and "HTV 1"


def same(first: Identity, second: Identity) -> bool:
    """Whether two names certainly mean one channel, numbers included."""
    if first.joined == second.joined or (
            len(first.squeezed) >= 3 and first.squeezed == second.squeezed and first.brand):
        return True
    return bool(first.brand) and first.brand == second.brand and first.numbers == second.numbers and (
        first.subjects == second.subjects) and (
        not first.languages or not second.languages or first.languages == second.languages)


class _List:
    """One provider's list, read the way the list itself is written."""

    def __init__(self, listed: Iterable[tuple[str, str]], reader: profile.ListProfile):
        self.reader = reader
        self._read: dict[tuple[str, str], tuple[Identity, tuple[Identity, ...], tuple[str, ...]]] = {}
        self._written: set[str] = set()
        self._brands: dict[frozenset[str], list[Identity]] = defaultdict(list)
        for name, category in set(listed):
            own = self.read(name, category)[0]
            self._written.add(own.joined)
            if own.brand:
                self._written.add(own.squeezed)
                self._brands[own.brand].append(own)

    def read(self, name: str, category: str) -> tuple[Identity, tuple[Identity, ...], tuple[str, ...]]:
        """The channel's own name, its other labels, and the country it states."""
        if (name, category) not in self._read:
            reading = self.reader.read(name, category)
            written = {token.casefold(): token for token in re.findall(r"[^\W_]+", profile._plain(name))}
            own = identity(" ".join(
                "West" if word == "pacific" and word not in written else written.get(word, word)
                for word in reading.words))
            key = profile.label_key(category)
            labels = tuple(  # "F1 Helmet Cam", but not "IN-PUNJ"
                identity(label) for label in reading.labels
                if not self.reader._label_markets((label,), key)[0])
            self._read[name, category] = (
                own, labels, reading.markets if reading.evidence == "label" else ())
        return self._read[name, category]

    def has(self, guide: Identity) -> bool:
        """Whether the list has the channel an ID names, under its own name."""
        if guide.joined in self._written or guide.brand and guide.squeezed in self._written:
            return True
        return any(same(own, guide) for own in self._brands.get(guide.brand, ()))


def foreign_guides(
    rows: Iterable[ProviderGuideRow], listed: Mapping[str, Iterable[tuple[str, str]]],
    profiles: Mapping[str, profile.ListProfile], catalog_ids: Collection[str],
) -> dict[tuple[str, str], str]:
    """Channels whose provider guide is another channel's, with the proof.

    ``listed`` holds every (name, category) of each server's list, so that the
    ID's rightful channel is recognised even when it has another guide.
    """
    groups: dict[tuple[str, str], list[ProviderGuideRow]] = defaultdict(list)
    for row in rows:
        if id_name(row.epg_id):
            groups[row.key[0], row.epg_id].append(row)
    lists = {server: _List(listed.get(server, ()), profiles[server]) for server in {key[0] for key in groups}}
    output: dict[tuple[str, str], str] = {}
    for (server, epg_id), group in groups.items():
        guide = identity(id_name(epg_id))
        owned, certain = lists[server].has(guide), epg_id in catalog_ids
        market = guide_country(epg_id)
        call_sign = bool(_CALL_SIGN.fullmatch(id_name(epg_id)))
        certain = certain or bool(_LEAGUE_ID.search(epg_id)) and market not in profile._COUNTRY_WORDS
        readings = {row.key: lists[server].read(row.name, row.category) for row in group}
        verdicts: dict[tuple[str, str], bool | None] = {}
        for row in group:
            own, labels, _markets = readings[row.key]
            verdict = related(own, guide)
            if _WEEKDAY_NOTE.search(row.name) or any(label.brand & guide.brand for label in labels):
                verdict = True  # "AEW: Dynamite (Wed)" is a programme; "F1 | Driver Data" is F1 TV
            verdicts[row.key] = verdict
            owned = owned or bool(own.brand & guide.brand)
        strangers = sorted(
            {readings[key][0] for key, verdict in verdicts.items() if verdict is False},
            key=lambda item: item.words)
        dumped = sum(
            not any(related(own, other) for other in strangers[:index])
            for index, own in enumerate(strangers)) >= _DUMPING_GROUND
        for row in group:
            own, _labels, markets = readings[row.key]
            if verdicts[row.key] or verdicts[row.key] is None and not dumped:
                continue
            shared = dumped or any(related(own, other) is False for other in strangers)
            abroad = bool(markets) and market in profile._COUNTRY_WORDS and not any(
                profile.near((mine,), market) or profile.near((market,), mine) for mine in markets)
            if (call_sign or _CALL_SIGN_NOTE.search(row.name)) and not abroad:
                continue  # an American station; which one it is, the builder checks elsewhere
            proof = ("owner" if owned else "shared" if shared else "catalog" if certain
                     else "country" if abroad else "")
            if proof:
                output[row.key] = proof
    return output
