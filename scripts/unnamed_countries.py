"""Where the channels of a list are from that doesn't say so.

Most lists write a country in front of a channel or in its folder, and
``provider_list_profile`` reads that. Others never do: "Sky Sports Main Event HD"
in "Sports". Such a name alone is no proof, because one name can be a channel in
several countries. So this asks what the list as a whole tells:

1. Its guide IDs. "DasErste.de@HD" ends with a country. That counts where the ID
   names this channel: of 3,258 such IDs in a provider's list 96 % have the
   country that the list names, and most others a neighbour's. A folder that only
   names a language, "Spanish", leaves that to the ID too.
2. Its company. A list without countries is mostly made for the people of one, or
   of a few. If they have most of its names, its channels are from there. A name
   that two of these countries have stays open, unless its folder is clearly one's.

The answer is the folder with the country behind it, "Sports | United Kingdom",
for the steps that read a list. People still see the list's own folder.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
import re
from typing import NamedTuple

if __package__:
    from . import channel_countries, provider_guide_owner, provider_list_profile
else:
    import channel_countries
    import provider_guide_owner
    import provider_list_profile

# A list that names the country of half of its channels does so on purpose. Then the others are left open.
SILENT_SHARE = 0.5
# A list is one country's if that has so many of the names, and so many times more that a rival lacks than the
# other way round: (share, lead). Few names must be clearer, and many that no other country has may be less so.
CLEAR, FEW, OWN = (0.6, 2.5), (0.6, 5.0), (0.5, 1.5)
LEAST_NAMES, FEW_NAMES, MANY_OWN = 8, 25, 10
# Or it is made for a few countries. Each has so many that the ones before lack, or they have nearly all together.
MOST_COUNTRIES, NEXT_SHARE, OWN_SHARE, EXPLAINED_SHARE = 4, 0.1, 0.15, 0.8
LEAST_OWN = 4  # names that no other country has
# In a folder with so many known names one country must have most of them, to be the country of the others there.
FOLDER_NAMES, FOLDER_SHARE, CLEAR_FOLDER_SHARE = 4, 0.5, 0.9
_WORDS = {"ae": "Arabic"}  # one feed for all Arab countries
# Folders with these words have channels of several countries: Mexico's are Spanish, and Canada's French.
_LANGUAGES = channel_countries.SPOKEN | frozenset(
    "albanian bulgarian chinese croatian czech danish dutch finnish french german greek hebrew hungarian italian "
    "norwegian persian polish portuguese romanian russian serbian spanish swedish turkish ukrainian "
    "deutsch espanol francais italiano portugues".split())
_PARTS_OF_THE_WORLD = frozenset(
    "latam latin america asia africa europe dach adria andes nordic nordics scandinavia balkan balkans benelux mena arabia gulf "
    "panregional international int intl global world worldwide".split())
_PICTURE = frozenset("sd hd fhd uhd 4k 8k 720p 1080p".split())
# "4K", "Romania" and "HD" in "4KRomaniaHD", "UK" and "HD" in "UKHD"
_MARK_WORDS = re.compile(r"\d+[KkPp](?=[A-Z]|\b)|[A-Z]+?(?=[FU]?HD\b)|[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


class Listed(NamedTuple):
    """A channel as its list writes it."""

    name: str
    folder: str
    guide_id: str = ""


def _written(country: str) -> str:
    """"GB" or "uk" as the steps that read folders know it: "United Kingdom"."""
    code = "GB" if country == "uk" else country.upper()
    return _WORDS.get(country) or channel_countries.NAMES.get(code, "").partition(",")[0].title()


def _with_country(folder: str, country: str) -> str:
    """"Sports" and "GB" are "Sports | United Kingdom". A language goes, or "Spanish | Honduras" would be Spain's too."""
    parts = provider_list_profile.split_name(folder).parts
    if any(provider_list_profile.label_key(part) in _LANGUAGES for part in parts):
        folder = " | ".join(part for part in parts if provider_list_profile.label_key(part) not in _LANGUAGES)
    return " | ".join(filter(None, (folder, _written(country))))


def _signs(channel: Listed) -> tuple[bool, bool]:
    """Whether a label or the folder is one country's name or code, and whether it is a part of the world's or a language.

    That needs nothing that is learned from the list.
    """
    name = provider_list_profile.split_name(channel.name)
    country = other = False
    for key in map(provider_list_profile.label_key, (
            *name.parts[:-1], *name.opening, *provider_list_profile.split_name(channel.folder).parts)):
        markets = provider_list_profile.known_markets(key)
        if key not in _LANGUAGES and (len(markets) == 1 or channel_countries.is_country(key)):
            country = True
        else:
            other = other or bool(markets)
    return country, other


def names_its_countries(channels: Sequence[Listed]) -> bool:
    """Whether so many channels name their country that the others don't for a reason. Most lists are like that."""
    return sum(country for country, _ in map(_signs, channels)) >= (1 - SILENT_SHARE) * len(channels)


def _speaks(country: str, language: str) -> bool:
    """Whether a language is the country's own, as far as the words for it tell: "arabic" for Qatar."""
    markets = ("uk", "us", "ca", "au", "nz", "ie") if language in ("en", "english") else provider_list_profile.known_markets(language)
    return ("ae" if country in channel_countries.ARAB else "uk" if country == "GB" else country.lower()) in markets


def _edition(mark: str, home: str) -> str:
    """The country that the part behind the @ of a guide ID tells: "DK" in "MTV.us@DK", "RO" in "Eurosport1.fr@RomaniaHD".

    It is the channel's ``home`` where the part says nothing else ("SD", "East", "Arabic" for Qatar's, "UKEurope" for
    Britain's), and "" for an edition in another language or for a part of the world. America's guides list the editions
    for North America.
    """
    words = [word for word in map(str.casefold, _MARK_WORDS.findall(mark)) if word not in _PICTURE]
    whole = " ".join(words), "".join(words)
    if "sa" not in words and (country := next(filter(None, map(channel_countries.code_of, whole)), "")):  # South Australia
        return country
    if "north america" in whole[0]:
        return "US"
    if home in map(channel_countries.code_of, words):
        return home
    foreign = {word for word in (*whole, *words) if word in _LANGUAGES and not _speaks(home, word)}
    return home if not foreign and _PARTS_OF_THE_WORLD.isdisjoint((*whole, *words)) else ""


def country_in_id(guide_id: str, name: str, *catalogs: provider_list_profile.GuideCatalog) -> str:
    """The country that a channel's guide ID tells: "DasErste.de@HD".

    "" if the ID doesn't name the channel, or the channel is an edition for elsewhere: "DW.de@Arabic". So is one whose
    name ends with another country that the ID leaves out: "Eurosport 1 Portugal" has "Eurosport1.fr", because the
    company is French. "2M Maroc" with "2MMaroc.fr" is the one in France. An ID of our own guides counts as it does
    there: "CBC.Sofra.ae" is any Arab country's, and "ТНТ4.[RU].ua" Russia's.
    """
    told, _, mark = guide_id.partition("@")
    code = channel_countries.CODES.get(re.sub(r"\d+\Z", "", told.rpartition(".")[2].casefold()), "")
    if market := next((catalog.ids[guide_id][0] for catalog in catalogs if guide_id in catalog.ids), ""):
        code = market if market in _WORDS else "GB" if market == "uk" else market.upper()
    if not _written(code) or "." not in told or not provider_guide_owner.related(
            provider_guide_owner.identity(name), provider_guide_owner.identity(provider_guide_owner.id_name(told))):
        return ""
    edition = _edition(mark, code)
    if edition != code:
        return edition
    last = name.casefold().split()[-1:]
    other = (last and len(last[0]) > 3 and last[0] not in told.casefold() and channel_countries.is_country(last[0])
             and channel_countries.code_of(last[0]) not in (channel_countries.ARAB if code == "ae" else (code,)))
    return "" if other else code


Names = Mapping[str, frozenset[str]]  # {name: the countries with a channel that is called so}


def _names(readings: Iterable[provider_list_profile.ChannelReading], catalog: provider_list_profile.GuideCatalog) -> Names:
    """A series counts once: "ESPN PLAY 1" to "ESPN PLAY 94" are one name."""
    found = {}
    for reading in readings:
        if markets := _markets(reading, catalog):
            found["".join(word for word in reading.words if not word.isdigit()) or "".join(reading.words)] = markets
    return found


def _markets(reading: provider_list_profile.ChannelReading, catalog: provider_list_profile.GuideCatalog) -> frozenset[str]:
    return catalog.markets_like(reading.words) | catalog.markets_also_named(reading.words)


def one_country(names: Names) -> str:
    """The country that a list with these names is made for, "" when that isn't clear."""
    has = Counter(market for markets in names.values() for market in markets)
    if not has or len(names) < LEAST_NAMES:
        return ""
    first = max(has, key=lambda market: (
        has[market], sum(1 / len(markets) for markets in names.values() if market in markets), market))
    both = Counter(market for markets in names.values() if first in markets for market in markets)
    share = has[first] / len(names)
    lead = min(((has[first] - both[rival]) / max(1, has[rival] - both[rival]) for rival in has if rival != first),
               default=has[first])
    own = Counter(provider_list_profile.evidence_of(names).exclusives)
    mine, others = own.pop(first, 0), max(own.values(), default=0)
    enough = [CLEAR if len(names) >= FEW_NAMES else FEW]
    if len(names) >= FEW_NAMES and mine >= max(MANY_OWN, CLEAR[1] * others):
        enough.append(OWN)
    return first if mine >= LEAST_OWN and any(share >= least and lead >= times for least, times in enough) else ""


def one_after_another(names: Names) -> tuple[str, ...]:
    """The country that a list with these names is made for, then the one of the names which that lacks, and so on."""
    left, found = names, []
    while len(left) >= NEXT_SHARE * len(names) and (country := one_country(left)):
        found.append(country)
        left = {name: markets for name, markets in left.items() if country not in markets}
    return tuple(found) if len(found) <= MOST_COUNTRIES else ()


def few_countries(names: Names) -> tuple[str, ...]:
    """The few countries that have nearly all of these names, where none of them stands out."""
    left, found = names, []
    while left and len(found) <= MOST_COUNTRIES:
        first = provider_list_profile.evidence_of(left)
        has = sum(first.market in markets for markets in left.values())
        if has < max(LEAST_OWN, OWN_SHARE * len(names)) or first.exclusive < LEAST_OWN:
            break
        found.append(first.market)
        left = {name: markets for name, markets in left.items() if first.market not in markets}
    return tuple(found) if len(found) <= MOST_COUNTRIES and len(left) <= (1 - EXPLAINED_SHARE) * len(names) else ()


def countries_of(*sources: Names) -> tuple[str, ...]:
    """The few countries that a list is made for, asked of each source's names. They may not disagree on the first."""
    answers = [found for found in map(one_after_another, sources) if found]
    if not answers:
        return few_countries(sources[0])
    return min(answers, key=len) if len({found[0] for found in answers}) == 1 else ()


def _by_company(
    rows: Iterable[tuple[str, frozenset[str]]], theirs: Sequence[str],
) -> dict[tuple[str, frozenset[str]], str]:
    """The country of each (folder, the countries with such a channel) in a list that is made for ``theirs``."""
    rows = [(folder, markets, markets & {*theirs}) for folder, markets in rows]
    known, sure = defaultdict(Counter), defaultdict(Counter)
    for folder, markets, mine in rows:
        known[folder]["names"] += bool(markets)
        known[folder].update(mine)
        if len(mine) == 1:
            sure[folder].update(mine)
    found = {}
    for folder, markets, mine in dict.fromkeys(rows):
        if len(theirs) == 1:
            fits = known[folder]["names"] < FOLDER_NAMES or known[folder][theirs[0]] >= FOLDER_SHARE * known[folder]["names"]
            country = theirs[0] if mine or fits else ""
        elif len(mine) == 1:
            country = next(iter(mine))
        else:
            country, count = (sure[folder].most_common(1) or [("", 0)])[0]
            if count < LEAST_NAMES or count < CLEAR_FOLDER_SHARE * sure[folder].total() or mine and country not in mine:
                country = ""
        found[folder, markets] = country
    return found


def folders(
    channels: Sequence[Listed], catalog: provider_list_profile.GuideCatalog, *others: provider_list_profile.GuideCatalog,
) -> list[str]:
    """The folder to read each channel with. It is the list's own one where the list names the country.

    ``others`` are catalogues of some of the guides only. A source that lists each country's neighbours with it makes
    two countries look alike, and the other one may still tell.
    """
    as_listed = [channel.folder for channel in channels]
    if names_its_countries(channels):
        return as_listed
    signs = [_signs(channel) for channel in channels]
    rows = [(channel.name, channel.folder) for channel in channels]
    profile = provider_list_profile.ListProfile(rows, catalog)
    reader = channel_countries.CountryReader(rows, profile)
    readings = [profile.read(*row) for row in rows]
    # A label of the list's own can stand for a country as well: "QX7: Kanal D".
    told = [country or not other and (
                bool(reading.markets) and (reading.named or reading.evidence == "label") or bool(reader.country(*row)))
            for row, reading, (country, other) in zip(rows, readings, signs)]
    if sum(told) >= (1 - SILENT_SHARE) * len(told):
        return as_listed

    found = ["" if known else country_in_id(channel.guide_id, " ".join(reading.words), catalog)
             for channel, reading, known in zip(channels, readings, told)]
    asking = [number for number, (_, other) in enumerate(signs) if not (told[number] or other or found[number])]
    if theirs := countries_of(*(_names((readings[number] for number in asking), source) for source in (catalog, *others))):
        known = {number: _markets(readings[number], catalog) for number in asking}
        company = _by_company(((as_listed[number], known[number]) for number in asking), theirs)
        for number in asking:
            found[number] = company[as_listed[number], known[number]]
    return [_with_country(folder, country) if country else folder for folder, country in zip(as_listed, found)]
