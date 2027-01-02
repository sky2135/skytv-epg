"""Names and folders as the steps that read a list know them best: "United Kingdom: BBC One" in "UK | News".

``provider_list_profile`` reads a country in front of a name or in the folder, and learns a list's own codes.
Providers have more habits than that:

    BBC One UK, BBC_One_UK, BBC One | UK, UNITED KINGDOM BBC ONE    the country behind the name, or without a sign
    VIP UK: BBC One, 4K-UK| BBC One, 🇬🇧 BBC One                     the country among other marks, or as a flag
    101 BBC One, [UK] 0101 - BBC One                               a number for each channel
    BBC OneHD, BBC One Fᴴᴰ, BBC One 🅷🅳                             the quality of the picture
    BBC One (BK), BBC One | www.best-iptv.net                      the same words behind many names
    ##### UK ##### above its channels, tvg-country="UK"            the country in another place
    TV/UK/Sports, Sports UK, Royaume-Uni | Infos                   folders
    "Seven" in "Sydney", "Main Event" in "Sky Sports"              a folder that has the rest of the names

A single name doesn't tell a habit. So words go that stand behind many names which the guides know without them, and a
country behind a name counts where that country has such a channel, or where most names of the list end with one.

This is for reading only. People keep the names and folders of their list.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from functools import lru_cache
import itertools
import operator
import re
from typing import NamedTuple
import unicodedata

if __package__:
    from . import (
        adult_channels, adult_folders, channel_countries, country_names, event_name_clock, guide_repair, provider_event_slots,
        provider_list_profile as profile, register_names, shortened_names, worldwide_channels)
    from .country_names import Place
else:
    import adult_channels
    import adult_folders
    import channel_countries
    import country_names
    import event_name_clock
    import guide_repair
    import provider_event_slots
    import provider_list_profile as profile
    import register_names
    import shortened_names
    import worldwide_channels
    from country_names import Place

# So many names must end with the same words, in a long list MARKED: a few Brazilian channels end with "Campinas". Then
# a few of them, or this share, must be known without.
REPEATED, MARKED, SHARE_KNOWN = 3, 20, 0.1
MANY = 5  # codes that fit their countries: a list writes the usual ones
PROOFS = 3  # so many channels of a country behind a label without a sign make it that country's
MOST = 0.5  # of the names, or of the folders: a habit
GLUED = 0.9  # of the names are one word where a list writes them without spaces
FEW = 0.02  # of the labels: where a list writes "US SYFY", the country isn't the first word of "India Today"
FITTING = 0.25  # so many of a country's channels are in its guide. India's has more of Pakistan's than Pakistan's own
LONGEST_MARK = 4  # words
SAMPLE = 300  # names that are asked about

_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_BRACKET = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]|\{([^{}]*)\}")
_BRACKETS_BEHIND = re.compile(r"(?:\s*(?:\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}))+\s*\Z")
_LAST_BRACKET = re.compile(r"\s*[(\[{]\s*([^()\[\]{}]{2,40}?)\s*[)\]}]\s*([\w ]*)\Z")
_LOOSE_ENDS = re.compile(r"\A[\s|:;,_/\\–—•·~-]+|(?:[\s|:;,_/\\–—•·~-]|\s\.)+\Z|[(\[{]\s*[)\]}]")
# These two are for a name whose signs are all written as "|", see ``_signs``.
_LAST_PART = re.compile(r"(?<=\S)\s*(?:\|\s*|\s-+\s)((?:(?!\s-+\s)[^|])+?)\s*\Z")
_FRONT = re.compile(r"[^\w(\[{]*(?:[(\[{]\s*([^()\[\]{}|]{1,40}?)\s*[)\]}]|([^()\[\]{}|]{1,40}?)\s*(?:\||\s-+\s|-+\s|\s-+(?=\w)))[\s|_.,-]*")
# --- what each name is cleared of ------------------------------------------
_BOXED = {first + number: chr(65 + number) for first in (0x1F150, 0x1F170) for number in range(26)}  # "🅷🅳"
_FLAG = re.compile("([\U0001f1e6-\U0001f1ff])[\u200b-\u200d\u2060\ufe0f]?([\U0001f1e6-\U0001f1ff])")
_TAGGED_FLAG = re.compile("\U0001f3f4([\U000e0061-\U000e007a]{2})[\U000e0030-\U000e007f]*")  # England's, Scotland's
# "BBC OneHD", "Kanal DHD", "ZDFHD", "Canal2HD", "Eurosport24K", "MBC 34K". Not "Switchd", and the stations KRHD and KNSD.
_GLUED_PICTURE = re.compile(
    r"(?<!\b[KW][A-Z])(?:(?<=[^\W\d_]{2})(?:HD|[48]K)|(?:(?<=[^\W\d_]{3})|(?<=TV))[UF]HD)\b"
    r"|(?<=\w [A-EG-PRTV-Z])(?:[UF]?HD|[48]K)\b|(?:(?<=[a-z]{2})|(?<=\bTV))SD\b|(?<=[^\W\d_] \d)[48]K\b"
    r"|(?:(?<=[^\W\d_]\d)|(?<=[^\W\d_]\d\d))(?:[UF]?HD|[48]K|SD)\b|(?:(?<=\w \d)|(?<=\w \d\d))(?:[UF]?HD|SD)\b")
_ENDS_IN_A_PICTURE = re.compile(r"(?<=[^\W_])([UF]?HD|SD|[48]K)\s*\Z", re.I)
_PICTURES_BEHIND = ("HD", "FHD", "UHD", "SD", "4K", "8K")
_PICTURES = ("", "HDR", "720P", "1080I", "HD", "1080P", "FHD", "2160P", "UHD", "4K", "8K")  # from worst to best
_A_NUMBER = re.compile(r"(?<![\w.])\d{1,2}(?![\w.])")
_INITIALS = re.compile(r"(?<![\w.])(?:[^\W\d_]\.)+[^\W\d_](?!\w)(?:\.(?!\w))?")  # "U.K.", "U.S.A"
_LETTERS_APART = re.compile(r"(?<![^|/])\s*[^\W\d_](?: [^\W\d_])+\s*(?![^|/])")  # "U S A | SPORTS"
_MISREAD_AS = ("cp1251", "cp1256", "cp1253", "cp1250", "cp1254")  # UTF-8 as one of these: "РџРµСЂРІС‹Р№" is "Первый"
# What a note says of the stream, not of the channel. Without brackets only what is no name: "Pink: Premium", "MC | Alternative".
_OF_THE_STREAM = (
    r"(?:back ?up|bkp?|bck)(?: ?\d+)?|(?:alt|server|src|source|option|opt|link|stream|line|mirror|ver|version) ?\d+"
    r"|\d+ ?(?:fps|[mk]bps|bit|p|i)|h ?26[45]|hevc|avc|mpeg ?[24]|av1|aac|e?ac3|multi ?(?:audio|lang\w*|subs?|subtitles?)"
    r"|[sfuq]?hd|sd|hdr(?: ?10)?|sdr|4k|8k|uhd|raw|\d{3,4} ?x ?\d{3,4}")
_IN_BRACKETS = (
    r"alt(?:ernate)?|server|src|source|option|opt|link|stream|line|mirror|ver|version"
    r"|(?:not )?24 7|geo ?block(?:ed)?|offline|catch ?up|cu|replay|archive?|dvr|rec(?:ording)?"
    r"|\d+ ?(?:d|days?|tage?|jours?|dias?|giorni|gun|dni|дней|дня|дн)|\d\d ?(?:h|hrs?|hours?)"
    r"|(?:low|high|medium)(?: (?:bitrate|quality))?|dual(?: (?:audio|lang\w*))?|multi|stereo|dd|dts"
    r"|dolby(?: (?:vision|atmos|audio|digital))?|atmos|test|vip|premium|free|gratis|fta")
_BEHIND_A_SIGN = re.compile(rf"(?:(?:{_OF_THE_STREAM})(?: |\Z))+")
_TECHNICAL = re.compile(rf"(?:(?:{_OF_THE_STREAM}|{_IN_BRACKETS})(?: |\Z))+")
_TECHNICAL_WORDS = re.compile(
    r"(?<=\S)(?:\s+(?:back-?up(?:\s\d)?|bkp|\d\d ?fps|\d{3,4}p\d\d|1[02]-?bit|hevc|[hx][ .]?26[45]))+\s*\Z", re.I)
# --- what a list does ------------------------------------------------------
_NUMBER = re.compile(r"[\W_]*(\d{1,5})(?:\s*[-–—.:|)\]}#/]+\s*|\s+)(?=[^\W\d_]|[(\[{|]|\d)")
_NUMBER_BEHIND = re.compile(r"(?<=\S)\s*(?:#\s*(\d{1,5})|\(\s*#?\s*(\d{1,5})\s*\)|\[\s*#?\s*(\d{1,5})\s*\])\s*\Z")
_ADDRESS = re.compile(r"[(\[{]?\s*(?:https?://|www\.|t\.me/|telegram\.me/|wa\.me/)[^\s)\]}|]+\s*[)\]}]?", re.I)
_MAYBE_ADDRESS = re.compile(
    r"@[^\W\d_]\w{3,}|(?<![\w.])[\w-]{3,}\.(?:com|net|org|info|xyz|club|shop|store|online|site|live|pro|vip|app|cc|io|me|to|tv|biz)"
    r"(?![\w.])", re.I)
_HEADING = re.compile(r"[\s'\"]*([^\w\s()\[\]{}|:;,.'\"&+])(?:\s*\1){2,}|\s*([^\w\s()\[\]{}|:;,.'\"&+])\2+.*\2\2\s*\Z")
_FOLDER_SIGN = re.compile(r"(?<!\d)\s*[/\\;]\s*|\s*[/\\;]\s*(?!\d)")
_FRAME = re.compile(r"\A\s*([^\w\s()\[\]{}+])\1+|([^\w\s()\[\]{}+])\2+\s*\Z")  # "### UK ###", "== UK =="
_BESIDE_A_COUNTRY = re.compile(r"[\s._/\\,-]+")  # "UK BBC One", "BBC_One_UK", "UK/BBC One", "BBC One, UK"
# Words in front of and behind a folder's name that aren't its channels': "LOCALS NEW YORK", "Sydney Free to Air".
_BEFORE_A_FOLDER = frozenset("local locals regional stations free fta ota antenna package pack".split())
_OF_A_FOLDER = _BEFORE_A_FOLDER | channel_countries._KINDS | country_names.BESIDE | profile.GENERIC_WORDS | frozenset(
    "affiliates network networks area metro city to air".split())
# Codes of countries that also are American or Canadian ones: "ABC 7 Denver CO".
_ALSO_A_STATE = frozenset("al ar az ca co de ga id il in ky la ma md me mn mo ms mt nc ne pa sc sd tn va".split())
_MEANS_TWO = {"ar": ("Arabic", "ae"), "sw": ("Switzerland", "ch")}  # besides the country with this code


class Written(NamedTuple):
    """A channel as its list writes it."""

    name: str
    folder: str
    country: str = ""  # of an M3U playlist's tvg-country


class Guides:
    """The channels' names that the guides know."""

    def __init__(self, *catalogs: profile.GuideCatalog) -> None:
        self._catalogs = catalogs
        self._markets: dict[tuple[str, ...], frozenset[str]] = {}
        names = [name for catalog in catalogs for listed in catalog.spelled.values() for name in listed]
        self._words = {word for name in names for word in name}
        self._pairs = {pair for name in names for pair in zip(name, name[1:])}
        self._cities = {city for _, _, city in guide_repair.written_down()}
        self._written_down: dict[tuple[str, ...], set[str]] = defaultdict(set)
        for country, name in register_names.read(None):
            self._written_down[name].add(country)

    def markets(self, text: str) -> frozenset[str]:
        """The countries with a channel of this name, or of the one behind its last sign: "SPORT | BBC One"."""
        if not (found := self.named(text)) and "|" in (signs := _signs(text)):
            found = self.named(text[signs.rindex("|") + 1:])
        return found

    def named(self, text: str) -> frozenset[str]:
        """The countries with a channel of exactly this name."""
        words = profile._name_words(profile._plain(text))
        if words not in self._markets:
            self._markets[words] = frozenset().union(*(
                catalog.markets_like(words) | catalog.markets_also_named(words) for catalog in self._catalogs))
        return self._markets[words]

    def in_full(self, text: str) -> frozenset[str]:
        """The same, and America for a network with the city of its station: "ABC New York"."""
        return self.named(text) | frozenset({"us"} if guide_repair._city(text) in guide_repair.written_down() else ())

    def may_be_rest(self, words: str) -> bool:
        """Whether these words stand in any channel's name, or are an American city that has stations."""
        return self.say(words.split()) or guide_repair._joined_city(profile.label_key(words).split()) in self._cities

    def with_country(self, text: str, label: _Label) -> frozenset[str]:
        """The countries with a channel whose name has the label in it: "MTV India", also in "CARIB | MTV INDIA".

        ``config/channel_names.csv`` knows more such names. What it says of one number counts for the others: beIN's
        "beIN Sports 1 France" is an Arab channel in French.
        """
        behind = text[_signs(text).rfind("|") + 1:]
        if (said := _without_quality(behind)) == label.key or f" {label.key} " not in f" {said} ":  # "BBC One | UK", "UK SPORT | BBC One"
            return self.named(text)
        return self.markets(text) | self._written_down.get(
            shortened_names.tokens(profile._name_words(profile._plain(_A_NUMBER.sub("1", behind)))), frozenset())

    def fit(self, names: Sequence[str], market: str) -> bool | None:
        """Whether these may be channels of that country ("" if no guide has channels of it). False: the guides know most
        of them in another one. None: they know too few."""
        asked = _sample(names)
        known = [markets for name in asked if (markets := self.markets(name))]
        by_market = Counter(itertools.chain.from_iterable(known))
        # One name is enough if only that country has it: "Star 4K" is a channel in many, also in Costa Rica.
        if market and by_market[market] >= FITTING * len(known) and (by_market[market] >= PROOFS or {market} in known):
            return True
        elsewhere = max(by_market.values(), default=0) > MOST * len(known) and (market or len(known) > MOST * len(asked))
        return False if len(known) >= PROOFS and elsewhere else None

    def belong_to(self, names: Sequence[str], market: str) -> bool:
        """Whether that country has most of these channels, and no other one more of them: proof for a doubtful code."""
        known = [markets for name in _sample(names) if (markets := self.markets(name))]
        by_market = Counter(itertools.chain.from_iterable(known))
        return by_market[market] >= max(PROOFS, MOST * len(known), *by_market.values())

    def say(self, words: Sequence[str]) -> bool:
        """Whether these words stand together in any channel's name, or are none: "FHD"."""
        said = shortened_names.tokens(profile._name_words(" ".join(words)))
        return all(pair in self._pairs for pair in zip(said, said[1:])) if len(said) > 1 else not said or said[0] in self._words


class _NextSteps:
    """What the next steps read in a list by themselves."""

    def __init__(self, rows: Sequence[tuple[str, str]], catalog: profile.GuideCatalog) -> None:
        self._rows, self._list = rows, profile.ListProfile(rows, catalog)

    def knows_country(self, at: int, market: str = "") -> bool:
        """Whether they know this channel's country, and it is the one with this market."""
        reading = self._list.read(*self._rows[at])
        return bool(reading.markets) and (not market or any(  # "IN-MY | Sonic Kids": not Malaysia, where it learned that
            market in markets or profile.near(markets, market) for markets in (reading.home, reading.markets) if markets))

    def sees(self, at: int, label: str) -> bool:
        """Whether they take this for a label of the channel, whatever they make of it: "us" in "US Tennis Channel (Deu)"."""
        return label in self._list.read(*self._rows[at]).labels

    def guide(self, at: int, market: str = "") -> str:
        """The guide they find for this channel, "" if none, or if they don't take the channel for one of that market."""
        return "" if market and not self.knows_country(at, market) else next(
            iter(self._list.candidates(self._list.read(*self._rows[at]))), "")


class _Name(NamedTuple):
    """A name whose country is known by a label in front of it: ("UK", "BBC One")."""

    country: str
    text: str


class _Label(NamedTuple):
    """A country that stands at one end of a name."""

    key: str
    countries: tuple[tuple[str, str], ...]  # what it can mean: (the country's name, its market in the guides)
    rest: str  # the name without it
    usual: bool = False  # the next steps know how it is written: "US SYFY" and "UK-Dave"
    in_brackets: bool = False


# -- one name ---------------------------------------------------------------
def _as_bytes(text: str, page: str) -> bytes:
    """Bytes that the code page doesn't have were mostly kept as they are."""
    return b"".join(char.encode("latin-1" if "\x80" <= char <= "\x9f" else page) for char in text)


def _decoded(text: str) -> str:
    """"РџРµСЂРІС‹Р№" as "Первый"."""
    text = profile._unscrambled(text)
    for page in _MISREAD_AS:
        try:
            read = _as_bytes(text, page).decode("utf-8")
        except UnicodeError:
            continue
        if len(read) <= len(text) - 2:
            return read
    return text


def _flag(code: str) -> str:
    return f"|{country_names.name_of(code) or code}|"


def _picture(token: str) -> str:
    """"Fᴴᴰ" as "FHD", while "CNNᴴᴰ" and "ᴿᴬᵂ" stay."""
    return plain.upper() if any("A" <= char <= "z" for char in token) and (
        plain := profile._plain(token).casefold()) in profile._QUALITY else token


@lru_cache(maxsize=100_000)
def clean(text: str) -> str:
    """The text without signs that nobody sees, with its flags as countries and the picture's quality apart."""
    if not text.isascii():
        text = _TAGGED_FLAG.sub(lambda tags: _flag("".join(chr(ord(tag) - 0xE0000) for tag in tags[1]).upper()), _decoded(text))
        text = _FLAG.sub(lambda flag: _flag("".join(chr(ord(char) - 0x1F1E6 + 65) for char in flag.groups())), text)
        text = "".join(char for char in text.translate(_BOXED)
                       if unicodedata.category(char) != "Cf" and not "\ufe00" <= char <= "\ufe0f")
        text = " ".join(map(_picture, text.split()))
    written = text.upper() if text == text.lower() and len(text.upper()) == len(text) else text
    for glued in reversed([*_GLUED_PICTURE.finditer(written)]):
        text = f"{text[:glued.start()]} {text[glued.start():]}"
    return _INITIALS.sub(lambda letters: letters[0].replace(".", ""), text)


@lru_cache(maxsize=100_000)
def _signs(text: str) -> str:
    """The text with "|" for every sign that parts a label from a name. It is as long as before."""
    return "".join("|" if profile._separator(char) and not (char == ":" and text[at - 1:at].isdigit() and text[at + 1:at + 2].isdigit())
                   else char for at, char in enumerate(text))


def _tidy(text: str) -> str:
    """Without the signs that stood beside what was taken away."""
    previous = None
    while previous != text:
        previous, text = text, " ".join(_LOOSE_ENDS.sub(" ", text).split())
    return text


def _place(key: str) -> Place | None:
    """The country that a label names, also by a code: "uk", "gbr", "united kingdom"."""
    found = country_names.named(key) if len(key) > 3 else country_names.of_code(key) or country_names.of_code(
        channel_countries.CODES.get(key, "").casefold())
    return found if found and found.kind == "country" else None


def _quality(note: str) -> str:
    """The best picture that a note tells: a guide can have a listing of its own for that."""
    return max((word.upper() for word in note.split() if word in profile._HIGH_QUALITY), default="", key=_PICTURES.index)


def _without_notes(name: str) -> str:
    """Without what describes the stream, and without a name's repetition: "BBC One (Backup 2)", "BBC One | BBC One HD"."""
    def kept(note: re.Match[str]) -> str:
        if not _TECHNICAL.fullmatch(key := profile.label_key(note.group())):
            return note.group()
        return (" | " if _place(profile.label_key(name[:note.start()])) else " ") + _quality(key) + " "  # "UK (FHD) BBC One"

    found, behind = _BRACKET.sub(kept, name), ""
    while last := _LAST_PART.search(_signs(found)):  # "BBC One - FHD - 50fps - H265"
        said = profile._name_words(profile._plain(last[1]))
        before = profile._name_words(profile._plain(found[:last.start()]))
        if not (_BEHIND_A_SIGN.fullmatch(key := profile.label_key(last[1])) or said and before[-len(said):] == said and not _place(key)):
            break
        found, behind = found[:last.start()], _quality(key) or behind
    found = _tidy(f"{_TECHNICAL_WORDS.sub('', found)} {behind}")
    return found if _WORD.search(found) and found != _tidy(name) else name


def _with_label(name: str) -> _Name:
    """The name and the country of the labels in front of it, if they name one: "VIP UK:", "4K-UK|", "[CRI]", "AR | EG |"."""
    signs, countries, quality, at = _signs(name), {}, "", 0
    while (front := _FRONT.match(signs, at)) and _says_more(name[front.end():]):
        label = profile.label_key(name[slice(*front.span(1 if front[1] is not None else 2))])
        kept = " ".join(word for word in label.split() if word not in country_names.BESIDE)
        if kept and not (place := _place(kept)):
            break
        if _without_quality(label) not in (kept, f"vip {kept}", f"{kept} vip") and _place(_without_quality(name[front.end():])):
            break  # a channel: "Qatar TV | AE | HD"
        if kept:
            countries[place] = kept.upper() if len(kept) < 4 or _is_known(kept) else place.name
        quality, at = _quality(label) or quality, front.end()
    if not countries:
        return _Name("", name)
    rest = _spaced(name[at:])
    return _Name(" | ".join(countries.values()), rest if _quality(profile.label_key(rest)) else f"{rest} {quality}".strip())


def _without_quality(text: str) -> str:
    return " ".join(word for word in profile.label_key(text).split() if word not in profile._QUALITY)


def _says_more(text: str) -> bool:
    """Whether a name is left, and not only the picture's quality: in "DE - BR - FHD" that is "BR"."""
    return bool(_without_quality(text))


def _is_known(key: str) -> bool:
    """Whether the steps that read a list know this label. It may also stand for something else there: they find out."""
    return key in profile._COUNTRY_INDEX and channel_countries.is_country(key) or key in channel_countries._DOUBTFUL


def _spaced(name: str) -> str:
    """"BBC.One" and "BBC_One" as "BBC One"."""
    return name if " " in name or not re.search(r"[^\W\d_][._][^\W_]|[^\W_][._][^\W\d_]", name) else re.sub(
        r"(?<=\w)[._]+(?=[\W\w])", " ", name).replace("_", " ")


def _market(place: Place) -> str:
    """The country as the guides call it, "" if they have no channel of it."""
    markets = profile.known_markets(profile.label_key(place.name))
    return markets[0] if len(markets) == 1 else ""


def _meanings(written: str) -> tuple[tuple[str, str], ...]:
    """The countries that a label names, with their markets: "UK", "United Kingdom", "AR". Not "SD", which also is Sudan."""
    key = profile.label_key(written)
    place = _place(key) if key not in profile._QUALITY else None
    return (*([(place.name, _market(place))] if place else ()), *([_MEANS_TWO[key]] if key in _MEANS_TWO else ()))


def _may_be_a_label(written: str, sign: str, text: str) -> bool:
    """Whether these words may be no part of the name: "UK", "bbc-one-uk". Not in "Made in", "American Dad", "TV Ile-de-France"."""
    if len(written) > 3:
        return (bool(sign.strip(" ._")) or not country_names.is_adjective(profile.label_key(written))) and not (
            sign == "-" and " " in text)
    return written.isupper() or not sign.isspace() or text == text.lower()


def _label_behind(name: str) -> _Label | None:
    """The country behind a name: "BBC One (UK)", "BBC One UK HD", "TF1 | France", "bbc.one.uk"."""
    bracket = _LAST_BRACKET.search(name)
    if bracket and not _says_more(bracket[2]) and (countries := _meanings(bracket[1])):
        return _Label(profile.label_key(bracket[1]), countries, _tidy(f"{name[:bracket.start()]} {bracket[2]}"), in_brackets=True)
    notes = _BRACKETS_BEHIND.search(name)
    text, notes = (name[:notes.start()], name[notes.start():]) if notes else (name, "")
    words, signs = list(_WORD.finditer(text)), _signs(text)
    end = len(words)
    while end and profile.label_key(words[end - 1].group()) in profile._QUALITY:
        end -= 1
    for size in range(min(country_names.LONGEST, end - 1), 0, -1):
        said = words[end - size:end]
        before = signs[words[end - size - 1].end():said[0].start()].replace("|", ",")
        own = len(before) - len(before.lstrip("+!?'’"))  # the channel's own sign: "Piwi+ | FR"
        between = [text[one.end():other.start()] for one, other in zip(said, said[1:])]
        written = text[said[0].start():said[-1].end()]
        if (_BESIDE_A_COUNTRY.fullmatch(before[own:]) and not any(gap.strip(" ._-") for gap in between)
                and _may_be_a_label(written, before[own:], text) and (countries := _meanings(written))):
            rest = text[:words[end - size - 1].end() + own] + " " + text[said[-1].end():] + notes
            return _Label(profile.label_key(written), countries, _spaced(_tidy(rest)))
    return None


def _label_in_front(name: str) -> _Label | None:
    """The country that no usual sign parts from the name: "UNITED KINGDOM BBC ONE", "UK_BBC_ONE", "UK/BBC One"."""
    words = list(_WORD.finditer(name))
    for size in range(min(country_names.LONGEST, len(words) - 1), 0, -1):
        said = words[:size]
        between = [name[one.end():other.start()] for one, other in zip(said, said[1:])]
        behind = name[said[-1].end():words[size].start()]
        written = name[said[0].start():said[-1].end()]
        if (not name[:said[0].start()].strip() and _BESIDE_A_COUNTRY.fullmatch(behind) and not any(map(str.strip, between))
                and _may_be_a_label(written, behind, name) and (countries := _meanings(written))):
            key = profile.label_key(written)
            return _Label(key, countries, _spaced(_tidy(name[words[size].start():])),
                          len(key) < 4 and behind in (" ", "-") and _is_known(key) and written.isupper())
    return None


def _is_a_local_channel(label: _Label, market: str) -> bool:
    """Whether a worldwide network has a channel of its own there that isn't what people call the plain name:
    "CNBC Indonesia". In Bulgaria "Euronews" is Euronews Bulgaria."""
    network = "".join(profile._name_words(profile._plain(label.rest)))
    return len(label.key) > 3 and not label.in_brackets and worldwide_channels.is_one(network) and not (
        worldwide_channels.has_own_edition(network, market))


# -- the names of a list ----------------------------------------------------
def _without_glue(name: str, guides: Guides) -> str:
    """"TLCSD" as "TLC SD" and "BRFHD" as "BR FHD", where the guides know only that. "KNSD" is a station."""
    if (glued := _ENDS_IN_A_PICTURE.search(name)) and not guides.markets(name):
        for picture in glued[1], glued[1][1:]:
            if picture.upper() in _PICTURES_BEHIND and guides.markets(rest := name[:glued.end(1) - len(picture)]):
                return f"{rest} {picture}"
    return name


def _begins_a_word(text: str, at: int) -> bool:
    """Whether a capital letter or a number shows that: "Sky|Sports|News", "CTV|Edmonton", "FOX|49|Osage|Beach"."""
    before, char = text[at - 1], text[at]
    if char.isdigit() or before.isdigit():
        return before.isalpha() or char.isalpha()
    return char.isupper() and (before.islower() and not text[:at].islower() or before.isupper() and text[at + 1:at + 2].islower())


def _with_words_apart(names: Sequence[str]) -> list[str]:
    """"SkySportsNews" as "Sky Sports News", if nearly no name of the list has a space. "beINSports" begins with "beIN"."""
    def is_picture(word: str) -> bool:
        return profile.label_key(word) in profile._QUALITY

    def apart(word: str) -> str:
        return word if is_picture(word) else "".join(
            f" {char}" if at and _begins_a_word(word, at) else char for at, char in enumerate(word))

    different = {name: name.split() for name in {*names}}
    single = {name: " ".join(map(apart, words)) for name, words in different.items()
              if len(words) - sum(map(is_picture, words)) < 2}
    glued = sum(name != parts for name, parts in single.items())
    if glued < max(REPEATED, MOST * len(different)) or len(single) < GLUED * len(different):
        return [*names]
    return [single.get(name, name) for name in names]


def _sample(rows: Sequence) -> Sequence:
    return rows[::max(1, len(rows) // SAMPLE)]


def _without_numbers(names: Sequence[str], folders: Sequence[str], guides: Guides) -> list[str]:
    """Without the number that each channel has in this list, or in one of its folders: "101 BBC One", "BBC One #101"."""
    names = [*names]
    groups: dict[str, list[int]] = defaultdict(list)
    for at, folder in enumerate(folders):
        groups[folder].append(at)
    for find, cut in ((_NUMBER.match, lambda name, number: name[number.end():]),
                      (_NUMBER_BEHIND.search, lambda name, number: name[:number.start()])):
        numbers = {at: found for at, name in enumerate(names) if (found := find(name))}
        rests = {at: _tidy(cut(names[at], found)) for at, found in numbers.items()}
        if not numbers:
            continue
        every = range(len(names))
        for group in [every] if _are_numbered(every, names, numbers, rests, guides) else groups.values():
            if group is every or _are_numbered(group, names, numbers, rests, guides):
                for at in group:
                    if _says_more(rests.get(at, "")):  # "1 HD" in "beIN Sports"
                        names[at] = rests[at]
    return names


def _are_numbered(group: Sequence[int], names: Sequence[str], numbers: dict[int, re.Match[str]], rests: dict[int, str],
                  guides: Guides) -> bool:
    """Whether most of these names have a number, mostly each another one, which the guides don't know with the name."""
    having = [at for at in group if at in numbers]
    found = [int(next(filter(None, numbers[at].groups()))) for at in having]
    if len(having) < max(REPEATED, MOST * len(group)) or 2 * len(set(found)) < len(found):
        return False
    with_it = sum(bool(guides.markets(names[at])) for at in _sample(having))
    without = sum(bool(guides.markets(rests[at])) for at in _sample(having))
    in_order = len(having) == len(group) and found == sorted(set(found))
    return without > 3 * with_it or in_order and without >= with_it


def _without_addresses(names: Sequence[str], guides: Guides) -> list[str]:
    """Without the provider's own address in the names: "BBC One @BestIPTV", "ITV | www.best-iptv.net"."""
    different = set(names)
    counted = Counter(said.casefold() for name in different for said in set(_MAYBE_ADDRESS.findall(name)))
    enough = max(min(REPEATED, len(different)), SHARE_KNOWN * len(different))  # "DAZN 1: NHL.TV" is no provider's
    theirs = {said for said, count in counted.items() if count >= enough and not guides.say(profile._words(said))}

    def bare(name: str) -> str:
        rest = _ADDRESS.sub(" ", name)
        rest = _MAYBE_ADDRESS.sub(lambda said: " " if said.group().casefold() in theirs else said.group(), rest)
        return _tidy(rest) if rest != name and _WORD.search(rest) else name

    return [bare(name) if "." in name or "@" in name or "://" in name else name for name in names]


def _endings(name: str) -> Iterable[tuple[tuple[str, ...], bool, int]]:
    """(the last one to four words, whether a bracket or a sign parts them from the name, where they begin)."""
    words = list(_WORD.finditer(name))
    while words and profile.label_key(words[-1].group()) in profile._QUALITY:
        words.pop()
    for size in range(1, min(LONGEST_MARK, len(words) - 1) + 1):
        start = words[-size].start()
        yield (tuple(profile.label_key(word.group()) for word in words[-size:]),
               bool(name[words[-size - 1].end():start].strip(" ._-")), start)


def _without_marks(names: Sequence[str], guides: Guides) -> list[str]:
    """Without the words that stand behind many names, and that no channel has in its name: "BBC One (BK)"."""
    def may_be_one(words: tuple[str, ...], apart: bool) -> bool:
        """No channel has these words together. Without a sign, one of them must be in no channel's name at all."""
        return not (guides.say(words) or all(word.isdigit() for word in words) or any(
            word in profile._SAYS_MORE or word in profile._QUALITY or word in ("west", "plus") or _is_a_place(word)
            for word in (*words, " ".join(words)))) and (
            apart or any(not word.isdigit() and not guides.say((word,)) for word in words))

    enough = max(REPEATED, min(MARKED, len(set(names)) // 50))
    for _ in range(3):  # "(BK) [7 Tage]"
        behind: dict[tuple[tuple[str, ...], bool], set[str]] = defaultdict(set)
        for name in set(names):
            for *mark, start in _endings(name):
                behind[tuple(mark)].add(name[:start])
        marks = {mark for mark, rests in behind.items() if len(rests) >= enough and may_be_one(*mark) and sum(
            bool(guides.markets(rest)) for rest in _sample(sorted(rests))) >= max(REPEATED, SHARE_KNOWN * min(SAMPLE, len(rests)))}
        if not marks:
            break
        names = [next((_tidy(name[:start].rstrip("([{ ")) for *mark, start in _endings(name) if tuple(mark) in marks), name)
                 for name in names]
    return [*names]


def _is_a_place(word: str) -> bool:
    return bool(profile.known_markets(word)) or channel_countries.is_country(word) or country_names.find(word) is not None


def _with_countries(
    names: Sequence[_Name], folders: Sequence[str], guides: Guides, find: Callable[[str], _Label | None], as_written: _NextSteps,
) -> list[_Name]:
    """With the country that ``find`` sees at one end of the names, where it is one: "BBC One UK", "UNITED KINGDOM BBC ONE"."""
    different = {name.text for name in names if not name.country and not _HEADING.match(name.text)}
    labels = {text: label for text in different if (label := find(text))}
    proven: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    elsewhere: Counter[str] = Counter()
    for text, label in labels.items():
        known, whole = guides.markets(label.rest), guides.with_country(text, label)
        for country, market in label.countries:
            if market in known and not whole:
                proven[label.key][country].add(label.rest.casefold())
        elsewhere[label.key] += bool(whole or known) and known.isdisjoint(market for _, market in label.countries)
    means: dict[str, tuple[str, int]] = {}  # {label: (the country it stands for, how many channels prove it)}
    for key, countries in proven.items():
        (country, rests), *others = sorted(countries.items(), key=lambda item: -len(item[1]))
        if not others or len(rests) > 2 * len(others[0][1]):
            means[key] = country, len(rests)
    sure = {key for key, (_, count) in means.items() if count >= PROOFS and (
        count > elsewhere[key] or key not in _ALSO_A_STATE and 3 * count > elsewhere[key])}
    habit = (len(labels) >= MOST * len(different) and sum(count for _, count in means.values())
             >= max(1, 0.3 * sum(bool(guides.markets(label.rest)) for label in labels.values())))
    codes = sum(len(label.key) < 4 for label in labels.values())
    habits = {is_code for is_code, count in ((True, codes), (False, len(labels) - codes)) if habit and count >= FEW * len(labels)}

    usual = {at: labels[name.text] for at, name in enumerate(names) if not name.country and name.text in labels and labels[name.text].usual}
    known_already = {at for at, label in usual.items() if any(as_written.knows_country(at, market) for _, market in label.countries)}
    written, understood = Counter(label.key for label in usual.values()), Counter(usual[at].key for at in known_already)
    first_words = Counter(label.rest.split()[0].casefold() for label in labels.values() if " " in label.rest)
    # Of "US SYFY" the next steps learn what "US" is. They would learn less if only some of these names were changed. But
    # beside "AE: AL MAMLAKA" they wouldn't know what "AL" is in "AL-FILM".
    understood_codes = {code for code, count in written.items() if understood[code] > MOST * count and 3 * first_words[code] < count}

    def read(at: int, name: _Name, folder: str) -> _Name:
        label = None if name.country else labels.get(name.text)
        as_it_is = at in usual and label.key in understood_codes
        if label is None or as_it_is and (at in known_already or as_written.sees(at, label.key) or as_written.guide(at)):
            return name
        country, market = next((meant for meant in label.countries if meant[0] == means.get(label.key, ("",))[0]), label.countries[0])
        known, whole = guides.markets(label.rest), guides.with_country(name.text, label)
        # Else only this name tells it: "Nickelodeon DE" is Germany's, but "FOX 31 Denver CO" isn't Colombia's.
        if (len(label.key) < 4) in habits or not _another_country(folder, market) and not _is_a_local_channel(label, market) and (
                label.key in sure or find is _label_behind and market in known and not whole and not (
                    label.key in _ALSO_A_STATE and "us" in known)):
            own = market in whole and len(label.key) > 3 and not label.in_brackets  # "CNN Portugal", but not "AXN BG"
            keep = whole and (own or market not in known)
            return _Name(label.key.upper() if as_it_is else country, name.text if keep else label.rest)
        return name

    return [read(at, name, folder) for at, (name, folder) in enumerate(zip(names, folders))]


def _said_once(names: Sequence[_Name], guides: Guides) -> list[_Name]:
    """Without the second country, if most names have one: "UK: BBC One (United Kingdom)". "TLC Austria" is a name."""
    def once(name: _Name) -> _Name:
        label = _label_behind(name.text) if name.country and not guides.named(name.text) else None
        own = _place(profile.label_key(name.country)) if label else None
        return name._replace(text=label.rest) if own and any(country == own.name for country, _ in label.countries) else name

    found = [once(name) for name in names]
    return found if sum(map(operator.ne, found, names)) > MOST * sum(bool(name.country) for name in names) else [*names]


def _with_names_of_codes(names: Sequence[_Name], folders: Sequence[str], guides: Guides) -> list[_Name]:
    """"CRI" as "Costa Rica", if that fits its channels. Some lists write "IS" for Israel, and "CRI" for cricket."""
    behind: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for name, folder in zip(names, folders):
        if 0 < len(name.country) < 4:
            behind[name.country][folder].append(name.text)
    means = _meanings_of_codes({code: [*itertools.chain(*texts.values())] for code, texts in behind.items()}, guides)
    other = {(code, folder) for code in means for folder, texts in behind[code].items()
             if _is_short_for_a_word(code.casefold(), folder, texts)}
    return [name._replace(country=means[name.country]) if name.country in means and (name.country, folder) not in other else name
            for name, folder in zip(names, folders)]


def _is_short_for_a_word(code: str, folder: str, names: Sequence[str]) -> bool:
    """Whether a code abbreviates a word that is no country: "CRI" in CRICKET, "MG" in front of each "MOTOGP"."""
    def abbreviates(word: str) -> bool:
        return len(word) > 3 and channel_countries._in_order(code, word) and not _is_a_place(word)

    first = [words[0] for name in names if (words := profile.label_key(name).split())]
    return country_names.country_of(folder) != _place(code) and (
        any(map(abbreviates, profile.label_key(folder).split())) or sum(map(abbreviates, first)) > MOST * len(names))


def _meanings_of_codes(behind: Mapping[str, Sequence[str]], guides: Guides) -> dict[str, str]:
    """{a code that the next steps don't know: its country}, for the codes of a list with the channels behind each."""
    places = {code: place for code in behind if (place := _place(code.casefold()))}
    fit = {code: guides.fit(behind[code], _market(place)) for code, place in places.items()
           if code.casefold() not in channel_countries._DOUBTFUL}
    usual = MANY <= [*fit.values()].count(True) >= 10 * [*fit.values()].count(False)  # the list writes the usual codes
    return {code: places[code].name for code, fits in fit.items()
            if not _is_known(code.casefold()) and (fits or fits is None and usual)}


def _without_languages(names: Sequence[_Name], folders: Sequence[str]) -> list[_Name]:
    """"ES" in front of a Mexican channel is its language where the list also writes "EN", which is no country."""
    if sum(bool(re.match(r"\W*en\s*[|:\])-]", name.text, re.I)) for name in names) < PROOFS:
        return [*names]
    homes = {folder: country_names.country_of(folder) for folder in set(folders)}

    def is_language(label: str, home: Place | None) -> bool:
        return home is not None and label in country_names.languages_of(home) and _place(label) != home

    return [name._replace(country="") if name.country and is_language(name.country.casefold(), homes[folder]) else name
            for name, folder in zip(names, folders)]


# -- folders ----------------------------------------------------------------
def _parts(text: str) -> list[str]:
    return [profile.label_key(part) for part in profile.split_name(text).parts]


def _names_a_country(folder: str) -> bool:
    """Whether a folder is, or has, one country's name or code."""
    return any(len(profile.known_markets(key)) == 1 or channel_countries.is_country(key) for key in _parts(folder))


def _is_read(folder: str) -> bool:
    """Whether each of the next steps knows the country that it names: that for the guide and that for what people see."""
    return any(len(profile.known_markets(key)) == 1 and channel_countries.is_country(key) and key not in channel_countries._DOUBTFUL
               for key in _parts(folder))


def _another_country(folder: str, market: str) -> bool:
    named = profile.known_markets(profile.label_key(folder))
    return len(named) == 1 and market not in named and not profile.near(named, market)


def _without_ornaments(folder: str) -> str:
    """"═══ UK ═══" and "★ UK ★" as "UK". Later steps take such signs for a heading."""
    bare = "".join(" " if unicodedata.category(char) == "So" else char for char in folder)
    bare = _LETTERS_APART.sub(lambda letters: f" {letters[0].replace(' ', '')} ", _FRAME.sub(" ", bare))
    return " ".join(bare.split())


@lru_cache(maxsize=10_000)
def _folder(text: str) -> str:
    """A folder with the English names of its places, and "TV/UK/Sports" as "TV | UK | Sports". Not "DAZN CA/GB"."""
    if _is_read(text := _without_ornaments(clean(text))):
        return text
    text = country_names.in_english(text)
    apart = _FOLDER_SIGN.sub(" | ", text)
    return apart if apart != text and _names_a_country(apart) and country_names.country_of(apart) else text


def _says_something(part: str) -> bool:
    """Whether a part of a folder has a word besides "TV" and "CHANNELS"."""
    return any(word in profile._QUALITY or word not in country_names.BESIDE for word in profile.label_key(part).split())


def _code_of(folder: str) -> tuple[str, str]:
    """(the code at one end of a part of a folder, the folder without it): "SPORTS UK" and "Kids (UK)" are ("UK", …)."""
    parts = [part.strip() for part in re.split(r"[|()\[\]{}]|\s-+\s", _signs(folder)) if _WORD.search(part)]
    found = {}
    for at, part in enumerate(parts):
        own = [word.group() for word in _WORD.finditer(part) if word.group().casefold() not in country_names.BESIDE]
        for code in {*own[:1], *own[-1:]}:
            if len(code) < 4 and (len(own) == 1 or code.isupper()) and (place := _place(code.casefold())):
                rest = re.sub(rf"(?<![^\W_]){re.escape(code)}(?![^\W_])", " ", part, count=1)
                found.setdefault(place, (code.upper(), " | ".join(
                    filter(_says_something, map(_tidy, (*parts[:at], rest, *parts[at + 1:]))))))
    return [*found.values()][0] if len(found) == 1 else ("", folder)


def _with_codes_apart(folders: Sequence[str], names: Sequence[_Name], guides: Guides) -> list[str]:
    """"SPORTS UK" as "UK | SPORTS", if most folders are written so, and "CRI | Movies" as "Costa Rica | Movies".

    In a list with "US | Sports" the folder "PL+ (EPL)" has the Premier League, and not Poland.
    """
    found = {folder: (code, rest) for folder in set(folders) for code, rest in [_code_of(folder)] if code and not _is_read(folder)}
    moved = {folder for folder, (code, _) in found.items() if code.casefold() not in _parts(folder)}
    if sum(folder in moved for folder in folders) < MOST * len(folders):
        found = {folder: apart for folder, apart in found.items() if folder not in moved}
    inside: dict[str, list[str]] = defaultdict(list)
    for name, folder in zip(names, folders):
        if folder in found:
            inside[found[folder][0]].append(name.text)
    means = _meanings_of_codes(inside, guides) | {
        code: place.name for code, texts in inside.items() if code.casefold() in channel_countries._DOUBTFUL
        and (place := _place(code.casefold())) and guides.belong_to(texts, _market(place))}  # "AR" is Arabic, or Argentina
    return [" | ".join(filter(None, (means.get(found[folder][0], found[folder][0]), found[folder][1])))
            if folder in found and (folder in moved or found[folder][0] in means) else folder for folder in folders]


def _with_their_heading(names: Sequence[str], folders: Sequence[str], guides: Guides, as_written: _NextSteps) -> list[str]:
    """Each channel's folder, with the heading above it where only that names a country: "##### TURKEY #####"."""
    titles = {at: country_names.in_english(_tidy(re.sub(r"[^\w\s|/&+-]|_|--+", " ", name)))
              for at, name in enumerate(names) if _HEADING.match(name)}
    if not 0 < len(titles) <= MOST * len(names):
        return [*folders]
    under: dict[tuple[int, bool], list[int]] = defaultdict(list)  # {(a heading, whether it is in the same folder): channels}
    heading = None
    for at, folder in enumerate(folders):
        if at in titles:
            heading = at if _names_a_country(titles[at]) else None
        elif heading is not None and not _names_a_country(folder) and not _with_label(names[at]).country:
            under[heading, folder == folders[heading]].append(at)
    places = {at: country_names.country_of(title) for at, title in titles.items()}
    fit = {key: guides.fit([names[at] for at in channels], _market(place) if (place := places[key[0]]) else "")
           for key, channels in under.items()}
    found = [*folders]
    for same in (True, False):
        # In some lists the same folders come again under each country. In others each folder has its own headings, or none.
        answers = [fits for key, fits in fit.items() if key[1] == same]
        usual = answers.count(True) > 2 * answers.count(False)
        for heading, channels in ((key[0], channels) for key, channels in under.items() if key[1] == same):
            if usual or same and fit[heading, same] is not False:
                for at in channels:
                    if not as_written.knows_country(at):  # else its folder would lose a witness
                        found[at] = f"{folders[at]} | {titles[heading]}" if folders[at] else titles[heading]
    return found


def _with_their_country(name: _Name, folder: str, country: str) -> str:
    """The folder with a playlist's tvg-country, where neither it nor the name tells one."""
    if not country or name.country or _names_a_country(folder):
        return folder
    told = {place.name for part in re.split(r"[;,|/]", country) if (place := _place(profile.label_key(part)))}
    return f"{folder} | {told.pop()}".strip(" |") if len(told) == 1 else folder


# -- a folder that has the rest of its channels' names ----------------------
class _Rest(NamedTuple):
    """What a folder's channels are called besides their names: "Sydney" behind "Seven", "Sky Sports" in front of "Main Event"."""

    words: str
    behind: bool
    market: str = ""  # of a city: its country, which has all these channels

    def together(self, name: str) -> str:
        """With the picture's quality at the end, as in other names."""
        words = name.split()
        size = next((size for size in range(len(words), 0, -1) if profile.label_key(words[size - 1]) not in profile._QUALITY), 0)
        return " ".join((*words[:size], self.words, *words[size:]) if self.behind else (self.words, *words))

    def is_in(self, name: str) -> bool:
        return f" {profile.label_key(self.words)} " in f" {profile.label_key(name)} "


def _own_words(folder: str) -> Iterable[str]:
    """The words of a folder's parts without its country: "Sky Sports" of "UK | Sky Sports HD", then also "Sky"."""
    for part in re.split(r"[|()\[\]{}]|\s-+\s", _signs(folder)):
        words = [(word, key) for word in part.split() if (key := profile.label_key(word))
                 and key not in profile._QUALITY and not _is_a_place(key)]
        while any(key not in _OF_A_FOLDER and not key.isdigit() for _, key in words) or [key for _, key in words][:1] == ["tv"] and (
                words[-1][1].isdigit()):  # "TV 2" is a broadcaster's name
            yield " ".join(word for word, _ in words)
            if words[-1][1] in _OF_A_FOLDER:
                del words[-1]
            elif words[0][1] in _BEFORE_A_FOLDER:
                del words[0]
            else:
                break


def _rest_of(texts: Iterable[str], folder: str, guides: Guides, usual: Collection[tuple[bool, str]] = ()) -> _Rest | None:
    """What a folder adds to its channels' names, if the guides know at least three of them together with it.

    ``usual``: one is enough where the list does so elsewhere, (behind the names, in this country).
    """
    different = {_without_quality(text): text for text in texts}
    alone = sum(bool(guides.named(text)) for text in different)
    enough = 1 if usual else 2 if len(different) == 2 and not alone else max(PROOFS, FITTING * alone)
    numbers = sum(map(str.isdigit, different)) > MOST * len(different)  # "5 HD" in "QA | Alkass" says nothing by itself
    for words in _own_words(folder):
        if not guides.may_be_rest(words):
            continue
        if numbers:
            return _Rest(words, behind=False)
        for behind in (True, False):
            rest = _Rest(words, behind)
            known = [found for text in different.values() if not rest.is_in(text) and (found := guides.in_full(rest.together(text)))]
            if len(known) < enough:
                continue
            if behind:  # a city's channels are all in one country
                theirs = [market for market, count in Counter(itertools.chain(*known)).items() if count >= GLUED * len(known)]
                if len(theirs) != 1:
                    continue
                rest = rest._replace(market=theirs[0])
            if not usual or (behind, rest.market) in usual:
                return rest
    return None


def _with_the_rest(names: Sequence[_Name], folders: Sequence[str], guides: Guides, as_written: _NextSteps) -> tuple[list[_Name], list[str]]:
    """"Seven" in "Sydney" as "Seven Sydney", and the country of a city's folder.

    A channel that has a guide in another city of the list gets the name of its own city too, and then mostly no guide:
    Perth is three hours behind Sydney. In "beIN Sports" a name that nobody knows, "2 En", isn't whole either.
    """
    inside: dict[str, list[int]] = defaultdict(list)
    for at, (name, folder) in enumerate(zip(names, folders)):
        if folder and not _HEADING.match(name.text):
            inside[folder].append(at)
    texts = {folder: {names[at].text for at in channels} for folder, channels in inside.items()}
    rests = {folder: rest for folder in inside if (rest := _rest_of(texts[folder], folder, guides))}
    usual = {way for way, count in Counter((rest.behind, rest.market) for rest in rests.values()).items() if count >= 2}
    if usual:
        rests |= {folder: rest for folder in inside if folder not in rests and (rest := _rest_of(texts[folder], folder, guides, usual))}
    found, read_in = [*names], [*folders]

    def is_half(at: int, rest: _Rest, cities: Sequence[_Rest]) -> bool:
        text = names[at].text
        return any(guides.in_full(other.together(text)) for other in (rest, *cities)) or not (rest.behind or rest.is_in(text)) and (
            _without_quality(text).isdigit() or not (guides.markets(text) or as_written.guide(at)))

    for folder, rest in rests.items():
        cities = [other for other in rests.values() if other.behind and rest.behind and other.market == rest.market]
        country = country_names.name_of(rest.market) if rest.market and not _names_a_country(folder) else ""
        for at in inside[folder]:
            if is_half(at, rest, cities):
                found[at] = names[at]._replace(text=rest.together(names[at].text))
            if country and not names[at].country:
                read_in[at] = f"{folder} | {country}"
    return found, read_in


# -- together ---------------------------------------------------------------
def _as_read(name: _Name, folder: str, written: str) -> tuple[str, str]:
    """Where the steps look for the country. Few of them know "Sudan:" in front of a name, and all know it as a folder."""
    if not name.country:
        return name.text, folder
    if (len(name.country) > 3 and " | " not in name.country and not _is_known(profile.label_key(name.country))
            and not _names_a_country(folder)):
        return name.text, f"{folder} | {name.country}".strip(" |")
    read, front = f"{name.country}: {name.text}", _FRONT.match(_signs(written))
    as_it_was = name.text in written and profile.label_key(read) == profile.label_key(written) and front and profile.label_key(
        name.country).startswith(profile.label_key(written[slice(*front.span(1 if front[1] is not None else 2))]))
    return written if as_it_was else read, folder  # "UK| BBC One" needs no help


def _is_a_game(name: str, folder: str) -> bool:
    """"US (MLS 001) | Nashville vs. Miami (2025-10-18 17:55:00)": later steps read such a name, and know some folders."""
    return (provider_event_slots.dated_event_slot(name) is not None or event_name_clock.names_an_event(name)
            or provider_event_slots.event_slot_identity(name, folder) is not None or provider_event_slots.is_empty_place(name))


def _home(name: _Name, folder: str) -> str:
    """The market of the country that a label or else the folder names, "" if none does or it has no guide."""
    place = _place(profile.label_key(name.country)) if name.country else country_names.country_of(folder)
    return _market(place) if place else ""


@lru_cache(maxsize=10_000)
def _says_adult(folder: str) -> bool:
    return any(map(adult_folders.channels_for_adults, {folder, profile._plain_text(clean(folder))}))


def _is_for_adults(channel: Written, name: str, folder: str) -> bool:
    """Whether the list says that a channel is for adults, and what is read of it doesn't say so in the later steps' words."""
    if _says_adult(channel.folder) and not adult_channels.says_adult(folder):
        return True
    return ("\U0001f51e" in channel.name or name != channel.name and adult_channels.says_adult(channel.name)) and not (
        adult_channels.says_adult(f"{folder}\n{name}"))


def to_read(channels: Sequence[Written], *catalogs: profile.GuideCatalog) -> list[tuple[str, str]]:
    """The name and the folder to read each channel with.

    A name stays as its list writes it where only that leads the next steps to a guide: they are nearly always right
    then, and "EX-YU: ARENA SPORT 4 | HR" has two labels for them.
    """
    guides, as_written = Guides(*catalogs), _NextSteps([(channel.name, channel.folder) for channel in channels], catalogs[0])
    cleaned = [clean(_without_glue(channel.name, guides)) for channel in channels]
    folders = _with_their_heading(cleaned, [_folder(channel.folder) for channel in channels], guides, as_written)
    cleaned = [name if _HEADING.match(name) else _without_notes(name) for name in cleaned]
    unnumbered = _without_numbers(cleaned, folders, guides)
    names = _without_languages([_with_label(name) for name in unnumbered], folders)
    for change in (lambda texts: _without_numbers(texts, folders, guides), lambda texts: _without_addresses(texts, guides),
                   _with_words_apart, lambda texts: _without_marks(texts, guides)):
        names = [name._replace(text=text) for name, text in zip(names, change([name.text for name in names]))]
    for find in (_label_behind, _label_in_front):
        names = _with_countries(names, folders, guides, find, as_written)
    parts = _with_names_of_codes(_said_once(names, guides), folders, guides)
    names, folders = _with_the_rest(parts, _with_codes_apart(folders, parts, guides), guides, as_written)
    folders = [_with_their_country(name, folder, channel.country) for name, folder, channel in zip(names, folders, channels)]
    found = []
    for channel, name, folder, written in zip(channels, names, folders, cleaned):
        read = _as_read(name, folder, written)
        if _HEADING.match(written) or not _says_more(name.text) or _is_a_game(channel.name, channel.folder):
            read = channel.name, folder
        found.append((read[0] or channel.name, read[1] or channel.folder))
    changed = [at for at, (channel, read, part, name) in enumerate(zip(channels, found, parts, names))
               if channel.name != read[0] and part == name]  # "Sport" in "TV 2" can't be another channel
    now = _NextSteps(found, catalogs[0]) if changed else None
    for at in changed:
        guide = as_written.guide(at, _home(names[at], folders[at]))
        found_now = now.guide(at) if now.knows_country(at) or not as_written.knows_country(at) else ""
        if guide and (not found_now or guide != found_now and _FRONT.match(_signs(names[at].text))):
            place = _place(profile.label_key(names[at].country)) if names[at].country else None
            found[at] = channels[at].name, folders[at] if not place or _names_a_country(folders[at]) else (
                f"{folders[at]} | {place.name}".strip(" |"))
    return [(name, f"{folder} | XXX".strip(" |") if _is_for_adults(channel, name, folder) else folder)
            for channel, (name, folder) in zip(channels, found)]
