"""Titles nobody could look up, and which folders vouch that they are not for adults.

An unknown adult mark, ``adult: null``, hides a title from everybody who keeps
adult titles hidden. TMDB does not know many Indian soaps, Pakistani dramas or
recorded cricket matches, so whole folders were missing for most viewers. A
folder vouches for its unknown titles when

* at least 20 of its titles were looked up, and at most one in 200 of those is
  for adults,
* at least 5 were looked up, none of them is for adults, and no title in it has
  a name that raises a doubt,
* it is named after a TV channel of the live lists that is not for adults,
  "SUN TAMIL" or "GEO TV": providers record shows from their own channels, or
* its name says that it holds sport, religion, children's titles, lessons or
  award shows.

The last two don't count where more than one title in 20 is for adults or has a
doubtful name. A title whose own name raises a doubt stays unknown everywhere,
and so does everything in no folder at all.
"""
from __future__ import annotations

import gzip
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

try:
    from .build_vod_catalogs import KNOWN_GENRES
    from .channel_countries import is_country
    from .vod_series_language import language_word
except ImportError:
    from build_vod_catalogs import KNOWN_GENRES
    from channel_countries import is_country
    from vod_series_language import language_word

LOOKED_UP, ADULT_SHARE = 20, 200
FEW_LOOKED_UP = 5
DOUBTFUL_SHARE = 20

_EXPLICIT = r"[eé]rot\w*|porn\w*|xxx+|18\s*\+|\+\s*18|hentai|onlyfans|bdsm|fetish\w*|softcore|эрот\w*|порно\w*"
_EXPLICIT_TEXT = re.compile(rf"(?<![a-z0-9])(?:{_EXPLICIT})(?![a-z0-9])", re.IGNORECASE)
# Words that say little in a description, but enough in a name to leave the title to a person.
_DOUBTFUL_NAME = re.compile(
    rf"(?<![a-z0-9])(?:{_EXPLICIT}|adults?|sex\w*|seks\w*|sesso|секс\w*|nud(?:e|es|ity|ist\w*)|nue|nackt\w*|desnud\w*|naked"
    r"|uncut|uncensored|unrated|hardcore|hot|beds?|intima\w*|desires?|temptations?|lust\w*|milfs?|playboy|hustler"
    r"|strip(?:pers?|tease|ping|club)|org(?:y|ies)|escorts?|prostitut\w*|seduc\w*|mistress(?:es)?|swingers?|virgins?"
    r"|sensual\w*|kink(?:s|y)?|kama\s?sutra|bhabhi\w*|suhag\s?raat|jism|masti|desi|ullu|kooku)(?![a-z0-9])", re.IGNORECASE)
# What a folder can say of itself, in the languages of the lists read so far.
_HARMLESS_KIND = re.compile(
    r"(?<!\w)(?:sports?|cricket|football|soccer|fifa|uefa|world cup|olympics?|wrestling|boxing|fitness"
    r"|quran|koran|kuran|islamic?|bible|biblia|gospel|gurbani|kirtan|bhajans?|devotional|ram[ao]?[dz]h?an"
    r"|رمضان\w*|القران|قران|دينية|دينيه|اسلامي\w*"
    r"|kids|children|cartoons?|enfants|kinder|ninos|infantil|bambini|dzieci|cocuk\w*|детям|детские|اطفال|الاطفال"
    r"|courses?|education\w*|lessons|awards?|music|musique)(?!\w)")
_STATION_WORDS = frozenset({"tv", "channel", "entertainment", "hd", "sd", "fhd", "uhd", "4k", "the"})
# A folder "Romance", "MOVIES" or "TAMIL" isn't named after the channel that is called so.
_KIND_WORDS = frozenset(word for genre in KNOWN_GENRES for word in genre.replace("-", " ").split()) | {
    "movie", "movies", "film", "films", "cinema", "series", "show", "shows", "general", "classics", "events", "live"}

Channels = Mapping[tuple[str, ...], frozenset[str]]


def _plain(text: str) -> str:
    """A name without accents and capitals; "أطفال" loses the sign on its first letter as well."""
    return "".join(letter for letter in unicodedata.normalize("NFKD", text).casefold() if not unicodedata.combining(letter))


def _name(text: str) -> tuple[str, ...]:
    return tuple(word for word in re.findall(r"\w+", _plain(text)) if word not in _STATION_WORDS)


def _says_little(name: tuple[str, ...]) -> bool:
    return _KIND_WORDS.issuperset(name) or is_country(" ".join(name)) or len(name) == 1 and language_word(name[0]) is not None


def tv_channels(servers: Iterable[Iterable[Mapping[str, Any]]]) -> Channels:
    """The TV channels in the live lists of the servers that are not for adults: their names and languages.

    Only what surely is a station: it has a guide, the public register of channels knows it, or two servers
    carry it. A provider's own channel with one series round the clock is none, and one that is only called
    after a kind of programme, a language or a country says nothing about a folder.
    """
    languages, carried, stations, adult = defaultdict(set), defaultdict(set), set(), set()
    for number, channels in enumerate(servers):
        for channel in channels:
            name = _name(str(channel.get("displayName") or channel.get("channelName") or "").split(" · ")[0])
            if channel.get("contentRating") != "general":
                adult.add(name)
            elif name and channel.get("channelRole") == "linear":
                carried[name].add(number)
                languages[name].update(channel.get("languages") or ())
                if (channel.get("guideMode") not in (None, "synthetic")
                        or (channel.get("logoProvenance") or {}).get("match") == "exact_registry_channel"):
                    stations.add(name)
    return {name: frozenset(languages[name]) for name, servers_with_it in carried.items()
            if name not in adult and not _says_little(name) and (name in stations or len(servers_with_it) > 1)}


def _live_lists(directory: Path) -> Iterator[Iterable[Mapping[str, Any]]]:
    for path in sorted(directory.glob("server_*_metadata.json.gz")):
        try:
            yield json.loads(gzip.decompress(path.read_bytes()))["streamMetadata"].values()
        except (OSError, EOFError, ValueError, KeyError, AttributeError) as error:
            print(f"{path.name} could not be read ({type(error).__name__}): its channels vouch for no folder.", file=sys.stderr)


def read_channels(directory: Path | None) -> Channels:
    """The TV channels of the published live lists, as far as they are in [directory]."""
    if directory is None:
        return {}
    channels = tv_channels(_live_lists(directory))
    print(f"{len(channels):,} TV channels of the live lists can vouch for a folder of their name.")
    return channels


def is_named_after_channel(folder: str, channels: Channels) -> bool:
    """Whether a folder has the name of a TV channel: "GEO TV", "ENGLISH | Freeform", or "SUN TAMIL" for the Tamil Sun TV."""
    for part in {folder, folder.rpartition("|")[2]}:
        name = _name(part)
        if name in channels:
            return True
        for at, word in enumerate(name):
            station = (*name[:at], *name[at + 1:])
            if len(word) > 3 and station in channels and language_word(word) in channels[station]:
                return True
    return False


def is_doubtful(item: Mapping[str, Any]) -> bool:
    """Whether the name or the description of a title says that it could be for adults."""
    return bool(_DOUBTFUL_NAME.search(f'{item["title"]} | {item["originalTitle"] or ""}')
                or _EXPLICIT_TEXT.search(item["overview"] or ""))


def _vouches(folder: str, looked_up: int, adults: int, titles: int, doubtful: int, channels: Channels) -> bool:
    if looked_up >= LOOKED_UP and adults * ADULT_SHARE <= looked_up:
        return True
    if _DOUBTFUL_NAME.search(folder):
        return False
    if looked_up >= FEW_LOOKED_UP and not adults and not doubtful:
        return True
    return ((bool(_HARMLESS_KIND.search(_plain(folder))) or is_named_after_channel(folder, channels))
            and adults * DOUBTFUL_SHARE <= looked_up and doubtful * DOUBTFUL_SHARE <= titles)


def settle(items: Sequence[dict[str, Any]], channels: Channels | None = None) -> int:
    """Count the unknown titles of the folders that vouch for them as not adult. Returns how many."""
    folders: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        if item["category"]["name"]:
            folders[item["category"]["id"], item["category"]["name"]].append(item)
    settled = 0
    for (_, folder), titles in folders.items():
        unknown = [item for item in titles if item["adult"] is None]
        if not unknown:
            continue
        seen = Counter(item["adult"] for item in titles
                       if item["adult"] is True or item["metadataMatch"].startswith(("matched_", "reviewed_")))
        if _vouches(folder, seen[True] + seen[False], seen[True], len(titles), sum(map(is_doubtful, titles)), channels or {}):
            for item in unknown:
                if not is_doubtful(item):
                    item["adult"] = False
                    settled += 1
    return settled
