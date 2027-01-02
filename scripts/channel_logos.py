"""Logos for channels whose provider dresses their names up.

A channel finds its logo by the guide it is connected to and by its whole name.
"IT - CINE 34 ᴴᴰ" without a guide has neither, although the guide source and the
public channel list both know Cine 34. Here the list's labels and marks are
taken off and the country is the one the list means (``channel_countries``), so
that the name can be looked up in its own country. Without a country there is no
logo: UTV is another channel in India than in Northern Ireland. A name that many
countries have, "Animal Planet", may be a brand with one logo everywhere.

The public list often writes a name a little differently: "Samaa" is Samaa TV
there, and "9Gem Melbourne" is 9Gem. ``NearNames`` finds those.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Iterable, Mapping, Sequence

try:
    from . import channel_countries, provider_list_profile as profile
    from .side_by_side import for_each
except ImportError:  # run as a script
    import channel_countries
    import provider_list_profile as profile
    from side_by_side import for_each

if TYPE_CHECKING:
    from logo_enrichment import RegistryLogoIndex


MANY_COUNTRIES = 5
# "EX-YU: TV ZDRAVLJE" and "Carib CNBC" name an area. By the first market of it: its countries, and the one whose
# channels its cable services carry, too.
_AREAS = {
    "rs": (("RS", "HR", "BA", "ME", "MK", "SI", "XK"), ""),
    "jm": (("JM", "TT", "BB", "BS", "GY", "SR", "DO", "PR", "HT", "CW", "AW", "BZ", "GD", "LC", "VC", "AG", "KN", "DM"), "US"),
    "za": (("ZA", "NG", "KE", "GH", "TZ", "UG", "ZM", "ZW", "BW", "NA", "MW", "MZ", "AO"), ""),
}
# A word that stands behind four names of a country, all known without it, is a place or an edition: "9Gem Perth".
_NAMES_WITH_AN_EDITION = 4
_NO_EDITION = profile.GENERIC_WORDS | {"plus"}
_KINDS = {"tv": "tv", "television": "tv", "channel": "channel", "network": "network"}
_QUALITY = frozenset({"hd", "fhd", "uhd", "sd", "4k"})


@dataclass(frozen=True)
class ListedName:
    """What a list says about one row."""

    name: str
    countries: tuple[str, ...]     # () when the row names only an area
    listings: tuple[str, ...]      # guide IDs of that name and country, best first
    label: str = ""                # "music choice" of "US Music Choice: Blues": what is in front besides a country
    area: tuple[str, ...] = ()     # the countries of "EX-YU"
    carried_from: str = ""         # the country whose channels the area's cable services carry, too


def read_names(
    rows: Iterable[Mapping[str, str]], guide_ids: Iterable[str],
) -> dict[tuple[str, str], ListedName]:
    """The own name and country of every row that tells them, by server and stream ID."""
    by_server: dict[str, list[Mapping[str, str]]] = defaultdict(list)
    for row in rows:
        by_server[row["server_id"]].append(row)
    catalog = profile.GuideCatalog.from_ids(tuple(guide_ids))
    names = {server_id: [(row.get("channel_name", ""), row.get("category_name", "")) for row in members]
             for server_id, members in by_server.items()}
    lists = {server_id: profile.ListProfile(members, catalog) for server_id, members in names.items()}
    lands = {server_id: channel_countries.CountryReader(members, lists[server_id]) for server_id, members in names.items()}

    def read(row: Mapping[str, str]) -> ListedName | None:
        learned, name = lists[row["server_id"]], (row.get("channel_name", ""), row.get("category_name", ""))
        reading = learned.read(*name)
        countries = lands[row["server_id"]].country(*name)
        if not countries and reading.markets == ("ae",):  # Arabic channels rarely say which country's they are
            countries = tuple(sorted(channel_countries.ARAB))
        area, carried_from = (), ""
        if not countries and len(reading.markets) > 1:
            area, carried_from = _AREAS.get(reading.markets[0], (area, carried_from))
        if reading.no_guide or not reading.words or not (countries or area):
            return None
        return ListedName(
            " ".join(reading.words), countries,
            # "FR (C+CAR) TF1" runs hours later, but it is TF1.
            learned.candidates(replace(reading, resold=(), sold_to="")) if countries else (),
            " ".join(reading.joined[:len(reading.joined) - len(reading.words)]), area, carried_from)

    channels = [row for members in by_server.values() for row in members]
    return {(row["server_id"], row["stream_id"]): own for row, own in zip(channels, for_each(read, channels)) if own}


def in_many_countries(names: Iterable[ListedName]) -> dict[str, int]:
    """In how many countries the lists have a channel of this name, where they are many.

    The Arab countries count as one. General words, "Sport 1" and "One TV", are
    the names of many different channels and are left out.
    """
    homes: dict[str, set[str]] = defaultdict(set)
    for own in names:
        if not own.countries:
            continue
        homes[own.name].add("Arab" if channel_countries.ARAB.issuperset(own.countries) else own.countries[0])
    return {
        name: len(countries) for name, countries in homes.items()
        if len(countries) >= MANY_COUNTRIES
        and not all(word.isdigit() or word in profile.GENERIC_WORDS for word in name.split())}


def words_of(name: str) -> list[str]:
    plain = "".join(letter for letter in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(letter))
    return re.findall(r"[^\W_]+", plain.replace("&", " and ").replace("+", " plus "))


def without_kind(words: Sequence[str]) -> tuple[str, str]:
    """A name in one word without what only says that it is a channel, and that word: "Red Sea TV" is ("redsea", "tv")."""
    words = [word for word in words if word not in _QUALITY]
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    kind = ""
    if len(words) > 1 and words[-1] in _KINDS:
        kind = _KINDS[words[-1]]
        words = words[:-1]
    elif len(words) > 1 and words[0] == "tv":
        kind, words = "tv", words[1:]
    if all(word.isdigit() or word in profile.GENERIC_WORDS for word in words):
        return "", ""  # "Channel 24", "News TV"
    return "".join(words), kind


class NearNames:
    """The public list's logos for names that it writes a little differently, and for those of an area."""

    def __init__(self, logos: RegistryLogoIndex, names: Iterable[ListedName] = ()) -> None:
        self._logos = logos
        self._near: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
        for channel in logos.by_channel:
            record = logos.registry.records[channel]
            for name in record.names:
                plain, kind = without_kind(words_of(name))
                if len(plain) > 1:
                    self._near[record.country, plain][channel] = kind
        names = tuple(names)
        self._listed = {(own.countries[0], own.name.replace(" ", "")) for own in names if len(own.countries) == 1}
        behind: dict[tuple[str, str], set[str]] = defaultdict(set)
        parts: dict[tuple[tuple[str, ...], str], tuple[set[str], set[str]]] = defaultdict(lambda: (set(), set()))
        for own in names:
            words, countries = own.name.split(), own.countries or own.area
            if own.label:
                with_it, without_it = parts[countries, own.label]
                if logos.named(f"{own.label} {own.name}", countries):
                    with_it.add(own.name)
                elif own.listings or self._carried(own) or self._spelled(own.name, countries):
                    without_it.add(own.name)
            if len(own.countries) == 1 and len(words) > 1 and not words[-1].isdigit() and words[-1] not in _NO_EDITION:
                name = " ".join(words[:-1])
                if self._spelled(name, countries) and not self._spelled(own.name, countries):
                    behind[countries[0], words[-1]].add(name)
        # "Pink" and "Music Choice" are part of the names behind them; "Canal+" and "Flow" sell other companies' channels.
        self.parts_of_names = frozenset(
            label for label, (with_it, without_it) in parts.items() if len(with_it) > len(without_it))
        self.editions = frozenset(word for word, names_ in behind.items() if len(names_) >= _NAMES_WITH_AN_EDITION)

    def _spelled(self, name: str, countries: Iterable[str]) -> tuple[str, str] | None:
        """The one channel of this name in these countries, with or without "TV", "Channel" or "Network".

        "Islam Channel" is not TV Islam: where both sides have such a word, it is the same one.
        """
        countries = tuple(countries)
        if found := self._logos.named(name, countries):
            return found
        plain, kind = without_kind(name.split())
        channels = {channel for country in countries for channel, other in self._near.get((country, plain), {}).items()
                    if kind == other or not kind or not other}
        if len(channels) != 1:
            return None
        channel = channels.pop()
        return channel, self._logos.by_channel[channel]

    def _carried(self, own: ListedName) -> tuple[str, str] | None:
        """The American network of "Carib TBN", rather than TBN TV of Suriname.

        That the lists have this name among the American channels, too, tells
        it from a small channel there that is called like one of the area.
        """
        if (own.carried_from, own.name.replace(" ", "")) not in self._listed:
            return None
        return self._logos.named(own.name, (own.carried_from,))

    def only_with_label(self, own: ListedName) -> bool:
        """Whether the label belongs to the name: "EX-YU PINK: FOLK" is no channel called Folk."""
        return (own.countries or own.area, own.label) in self.parts_of_names

    def find(self, own: ListedName) -> tuple[str, str] | None:
        """The channel and its logo."""
        countries = own.countries or own.area
        if own.label and (found := self._logos.named(f"{own.label} {own.name}", countries)):
            return found  # "US Music Choice: Blues"
        if self.only_with_label(own):
            return None
        if own.area and (found := self._logos.named(own.name, own.area) or self._carried(own)):
            return found
        words = own.name.split()
        for _ in range(3):  # "10 Peach Adelaide"
            if found := self._spelled(" ".join(words), countries):
                return found
            if len(words) < 2 or len(countries) != 1 or (countries[0], words[-1]) not in self.editions:
                break
            words.pop()
        return None
