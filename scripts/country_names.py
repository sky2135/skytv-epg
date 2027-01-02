"""What people write for a country, its language or a part of the world: "Allemagne", "Немецкие", "América Latina".

The steps that read a list know the English names, the countries' own and the usual codes. ``config/country_names.csv``
has for each of them what others write. The names in fifty languages are from Unicode's CLDR (Unicode License v3), and
adjectives and old names were added. Names that are also ordinary words are left out: "Island" is Iceland in German and
"Cada" Chad in Hungarian. Those in the column "alone" count where nothing stands beside them: "SUA | Filme" are the
United States in Romanian, and "A sua TV" is Portuguese. The row "word" has words that only begin like a country's name:
"Service" isn't Serbian, which is "Servia" in Spanish, and "Belgesel" are documentaries in Turkish.
"""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path
import re
from typing import NamedTuple

if __package__:
    from . import channel_countries, provider_list_profile
else:
    import channel_countries
    import provider_list_profile

PATH = Path(__file__).resolve().parents[1] / "config" / "country_names.csv"
LONGEST = 5  # words of a name: "Saint Vincent and the Grenadines"
# An adjective has more endings than the table: "немецкий" is there, and folders are called "Немецкие". What stays without
# the ending must have so many letters.
_STEM = 5
_ENDINGS = sorted((
    # Latin letters, as ``label_key`` writes them
    "a e i o u y s n t as es is os us en em er et an ne nes se ses in ie ia ii iu io ei ai ej ich ych im ym ih eho iho ego "
    "emu om og oj imi ami ca ce lar ler "
    # Russian, Ukrainian, Bulgarian, Serbian, Greek, Arabic and Hebrew
    "а е и о у ы я ю ия ии ыи ои ая яя ое ее ие ые их ых ого ому ею им ым ими та те "
    "α ασ η ησ ο οσ ου ουσ ων οι εσ ي ية يه ين ون ית ים יות").split(), key=len, reverse=True)
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)?")
_SIGNS = re.compile(r"([|:;/\\()\[\]{}]+|\s-+\s)")
# General words that stand beside a country: "VIP UK", "ITALY TV FHD".
BESIDE = provider_list_profile._QUALITY | frozenset("vip premium live tv channels channel iptv ott new local only main".split())
_UNSPACED = re.compile("[\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]{3,}")  # "日本频道" is Japan's channels


class Place(NamedTuple):
    """A country, a language or a part of the world."""

    kind: str  # "country", "language" or "area"
    code: str  # the country's, "" for a part of the world
    name: str  # what the steps that read a list call it: "Germany"


class _Table(NamedTuple):
    names: dict[str, Place]  # as ``label_key`` writes them
    adjectives: frozenset[str]  # those of them that say "American", and not "America"
    alone: dict[str, Place]  # the names that count only where nothing stands beside them
    codes: dict[str, Place]  # in small letters, of countries
    languages: dict[str, frozenset[str]]  # {"MX": {"es"}}
    words: frozenset[str]  # that only begin like a country's name


@lru_cache(maxsize=None)
def _table() -> _Table:
    key = provider_list_profile.label_key
    with PATH.open(encoding="utf-8", newline="") as table:
        rows = [(Place(row["kind"], row["code"], row["known_as"]), row) for row in csv.DictReader(table)]
    words = frozenset(word for place, row in rows if place.kind == "word" for word in row["names"].split("|"))
    rows = [(place, row) for place, row in rows if place.kind != "word"]
    found = _Table({}, frozenset(key(name) for _, row in rows for name in row["adjectives"].split("|")), {},
                   {code.casefold(): place for place, row in rows for code in row["codes"].split()},
                   {place.code: frozenset(row["languages"].split()) for place, row in rows if place.kind == "country"}, words)
    for place, row in rows:  # the countries come first: "Bosnia" is one, and it also stands for the language
        for names, written in ((found.names, [place.name] * (place.kind != "area") + [
                *row["names"].split("|"), *row["adjectives"].split("|")]), (found.alone, row["alone"].split("|"))):
            for name in filter(None, written):
                names.setdefault(key(name), place)
    return found


def of_code(code: str) -> Place | None:
    """The country of "GB", "UK" or "GBR", in small letters."""
    return _table().codes.get(code)


def name_of(code: str) -> str:
    """"GB" is "United Kingdom"; "" for a code that is no country's."""
    return place.name if (place := of_code(code.casefold())) else ""


def _stem(word: str) -> str:
    """"немецкие" and "немецкий" without their endings."""
    return next((word[:-len(ending)] for ending in _ENDINGS if word.endswith(ending) and len(word) - len(ending) >= _STEM), word)


@lru_cache(maxsize=None)
def _stems() -> dict[str, Place]:
    """The places whose names are one word, by that without its ending. Slovakia's and Slovenia's words are alike: neither."""
    found: dict[str, set[Place]] = {}
    for key, place in _table().names.items():
        if " " not in key and len(key) >= _STEM:
            found.setdefault(_stem(key), set()).add(place)
    return {stem: min(places) for stem, places in found.items() if len({place.code for place in places}) == 1}


def named(key: str) -> Place | None:
    """The place with this name, written as ``label_key`` does."""
    return _table().names.get(key)


def is_adjective(key: str) -> bool:
    """Whether this is a country's name for what is from there: "american"."""
    return key in _table().adjectives


@lru_cache(maxsize=100_000)
def find(key: str, alone: bool = False) -> Place | None:
    """The place that a word or more of a folder means: also "Немецких". ``alone``: nothing stands beside them."""
    if found := named(key) or alone and _table().alone.get(key):
        return found
    return None if " " in key or len(key) <= _STEM or key in _table().words else _stems().get(_stem(key))


def country_of(folder: str) -> Place | None:
    """The one country that a folder names: "MEXICO | SPORTS", "MX | SPORTS"."""
    found = set()
    for part in _SIGNS.split(folder):
        key = " ".join(word for word in provider_list_profile.label_key(part).split() if word not in BESIDE)
        places = [find(key, alone=True) or of_code(key)] if key else []
        if places == [None]:
            places = [*map(find, key.split()), *(of_code(word.casefold()) for word in part.split() if len(word) < 4 and word.isupper())]
        found.update(place for place in places if place and place.kind == "country")
    return found.pop() if len({place.code for place in found}) == 1 else None


def languages_of(country: Place) -> frozenset[str]:
    """Its official languages: {"es"} for Mexico."""
    return _table().languages.get(country.code, frozenset())


def _is_known(key: str, place: Place) -> bool:
    """Whether every step reads this name already."""
    return bool(provider_list_profile.known_markets(key)) and (place.kind == "area" or channel_countries.is_country(key))


def _apart(run: re.Match[str]) -> str:
    """"日本频道" as "日本 频道"."""
    text = run.group()
    for size in range(len(text) - 1, 1, -1):
        for start, stop in ((0, size), (len(text) - size, len(text))):
            if find(provider_list_profile.label_key(text[start:stop])):
                return f"{text[:start]} {text[start:stop]} {text[stop:]}".strip()
    return text


def in_english(folder: str) -> str:
    """A folder with the names of its places as the other steps know them: "Немецкие | Спорт" is "German | Спорт"."""
    folder = folder if folder.isascii() else _UNSPACED.sub(_apart, folder)
    return "".join(_part_in_english(part) for part in _SIGNS.split(folder))


def _part_in_english(part: str) -> str:
    words = [(provider_list_profile.label_key(word.group()), *word.span()) for word in _WORD.finditer(part)]
    own = sum(word not in BESIDE for word, *_ in words)
    at, pieces, end = 0, [], 0
    while at < len(words):
        for size in range(min(LONGEST, len(words) - at), 0, -1):
            key = " ".join(word for word, *_ in words[at:at + size])
            if not (place := find(key, alone=size == own)):
                continue
            if not _is_known(key, place) and provider_list_profile.label_key(place.name) != key:
                pieces += [part[end:words[at][1]], place.name]
                end = words[at + size - 1][2]
            at += size
            break
        else:
            at += 1
    return "".join((*pieces, part[end:]))
