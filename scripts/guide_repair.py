"""Find another guide for a channel whose guide is empty or another channel's.

A guide can stop being useful after it was chosen: the feed keeps the ID and
sends no programmes for it, or a provider files a channel under a wrong ID.
Then the channel's own guide often exists under another ID.  This module names
the guides worth trying, best first, from the names alone:

1. the station's own guide, for an American station that names its call sign,
   and of its channels the one that shows the network in the name: "US ABC
   (KHQA)" is KHQA-DT2, because KHQA itself is CBS. "MY 13 LOS ANGELES" is
   KCOP, because another list writes "US MY 13 (KCOP) Los Angeles";
2. the network's guide for "US Court TV (KSWB)", one of KSWB's side channels;
3. the guide with the channel's whole name in its own country;
4. the same guide under another ID of the feed ("CNN.uk" is also "CNN.HD.uk").

The builder tries them in this order and keeps the first that has programmes.
Two more answers need the schedules, so the builder asks for them separately:
the guide of the same channel elsewhere in the list, and "Sky.Drama" for "SKY
CINEMA DRAMA", which is right only if it shows films.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import csv
import re
from collections import ChainMap, Counter, defaultdict
from collections.abc import Collection, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path
from typing import TypeVar

if __package__:
    from . import channel_groups, own_guide_ids, provider_guide_owner, provider_list_profile, shortened_names
else:
    import channel_groups
    import own_guide_ids
    import provider_guide_owner
    import provider_list_profile
    import shortened_names

# Which station carries a network in a city, and public television under the name it has in its state. Taken from
# the names of provider lists and the public register, each proven by the programmes that the station lists.
WRITTEN_DOWN = Path(__file__).resolve().parents[1] / "config" / "american_stations.csv"
METHODS = ("own-call-sign", "network-on-a-station", "own-country-same-name", "same-guide-other-id", "renamed-channel")

# "WHDH-DT.us_locals1" is the station itself, "KNOE-DT2.us_locals1" its second channel, "WUNC-DT.20.us_locals1"
# the station with its channel's number.
_STATION_ID = re.compile(r"^([KW][A-Z]{2,3})(?:-(DT|TV|LD|CD|LP|CA)(\d*))?(?:\.\d{1,2})?\.us_locals1$")
_TRANSMITTERS = ("DT", "TV", "LD", "CD", "LP", "CA")
# Canada's and Mexico's stations: "CHOT-DT.ca2", "XHIJ-TDT.us_locals1", and how a name states them.
_NEIGHBOUR_ID = re.compile(r"^(C[B-KYZ][A-Z]{2}|X[EH][A-Z]{1,4})(?:-T?DT)?\.(?:ca2?|us_locals1)$")
_LATER = frozenset({"delay", "delayed"})
_NEIGHBOUR = re.compile(r"\((C[B-KYZ][A-Z]{2})\)|(?<!\w)(X[EH][A-Z]{1,4})(?!\w)")
_PLAIN_STATION_ID = re.compile(r"^([KW][A-Z]{2,3})\.us\d?$")  # "KCRA.us"
# Call signs that are words or names as well: "WAVE TV", "KING".
_ALSO_WORDS = frozenset(
    "KAKE KARE KEEN KENS KERA KIDZ KING KION KISA KODE KOIN KOLD KORK KRIS KUBE WALA WALE WAND WANE WARP WARZ WAVE "
    "WAVY WEAR WEEK WELL WHAM WHIZ WHO WILL WILT WINK WIRE WIS WISE WISH WOLF WOOD WOOT WORA".split())
_DATED = re.compile(r"\d{4}-\d\d-\d\d|\d:\d\d")  # an event's row
# "US IND (KSMO-DT1)": a station without a network, no side channel's name.
_NO_SIDE_CHANNEL = provider_list_profile.GENERIC_WORDS | {"ind", "independent"}
# A station's page may carry the word news; anything else is a separate service.
_SAME_SERVICE = frozenset({"news"})
_FILM_WORDS = frozenset({"cinema", "movie", "movies", "film", "films"})
_NO_NAMES = frozenset({"pacific", "plus", "tv", "channel", "canal", "kanal"})
# "(KNOE-DT2)", "(WEVV2)", "(KUON D5)"
_IN_BRACKETS = re.compile(r"\(([KW][A-Z]{2,3})(?:[- ]?(?:DT|TV|LD|CD|LP|CA|D(?=\d))?(\d?))\)")
_ALONE = re.compile(r"(?<!\w)([KW][A-Z]{2,3})(?:\s+\d{1,2})?(?!\w)([^(]*)")
_STATES = frozenset(
    "al ak az ar ca co ct dc de fl ga hi ia id il in ks ky la ma md me mi mn mo ms mt nc nd ne nh nj nm nv ny oh ok "
    "or pa pr ri sc sd tn tx ut va vt wa wi wv wy".split())
_NOT_THE_CITY = _STATES | {"de", "del", "el", "la", "hd", "fhd", "uhd", "sd", "4k"}
# Where a large city's stations are at home: New York's Telemundo is "Telemundo (WNJU) Norwalk" in the lists.
_SUBURBS: Mapping[str, tuple[str, ...]] = {
    "newyork": ("norwalk", "newark"), "losangeles": ("perris",), "chicago": ("aurora",), "houston": ("pearland",),
    "dallas": ("thecolony", "garland"), "philadelphia": ("trenton",), "atlanta": ("marietta",), "boston": ("worcester",),
    "washington": ("leesburg",), "sanfrancisco": ("sanjose", "concord"), "miami": ("doral", "fortlauderdale"),
    "denver": ("parker",), "tampa": ("pinellaspark",), "tucson": ("marana",), "lasvegas": ("northlasvegas",),
}
# Mexico's cities at the border, and the American one whose stations they receive: "ABC Aereo (Ciudad Juarez)" is El Paso's.
_RECEIVE: Mapping[str, str] = {
    "ciudadjuarez": "paso", "tijuana": "sandiego", "ensenada": "sandiego", "mexicali": "yuma", "nogales": "tucson"}
_RECEIVED = re.compile(r"(\w+)(?: a[eé]reo| aire)?(?: u?hd)?\s*\(([^()]+)\)$")


def _joined_city(words: Iterable[str]) -> str:
    """"stlouis" for "SAINT LOUIS MO" and "St. Louis"."""
    return "".join("st" if word == "saint" else word for word in words if word not in _NOT_THE_CITY)


# Where American stations are sold under their call signs alone.
_NORTH_AMERICA = frozenset({"us", "ca", "mx", "jm", "bb", "do"})
# Words that one side may leave out when both already claim the same guide.
_SPARE_WORDS = _FILM_WORDS | {"tv", "channel", "series", "entertainment"}
# A programme is a network's own when a quarter of its stations list it and four
# times as many as of any other network's; so many of them prove the network.
_OWN_SHARE, _OWN_LEAD, _OWN_PROGRAMMES = 0.25, 4, 3

Guide = TypeVar("Guide", bound=Hashable)


def learn_networks(
    claims: Iterable[tuple[Guide, str]], titles: Mapping[Guide, Collection[str]],
) -> tuple[dict[Guide, str], frozenset[str]]:
    """({station guide: network}, networks that are always recognised), told from the programmes.

    ``claims`` pair a station's main guide with the network a channel's name
    gives it. Most are right, so what many guides of one network list and
    hardly any other network's is that network's own: "CBS Mornings". A guide
    shows the network of which it lists at least three such programmes, and
    three times as many as of any other. Affiliations change, so there is no table.

    Where nine in ten stations that list any of a network's programmes list
    three, a station with none of them has left the network: its name is old,
    and its guide is not that network's.
    """
    named: dict[Guide, set[str]] = defaultdict(set)
    for guide, network in claims:
        named[guide].add(network)
    stations: Counter[str] = Counter()
    listed: dict[str, Counter[str]] = defaultdict(Counter)
    for guide, networks in named.items():
        if len(networks) == 1 and titles.get(guide):
            network, = networks
            stations[network] += 1
            listed[network].update(set(titles[guide]))
    own: dict[str, str] = {}
    for network, counts in listed.items():
        for title, count in counts.items():
            share = count / stations[network]
            if count >= _OWN_PROGRAMMES and share >= _OWN_SHARE and all(
                    _OWN_LEAD * listed[other][title] / stations[other] <= share
                    for other in listed if other != network):
                own[title] = network
    result = {}
    for guide, shown in titles.items():
        found = Counter(own[title] for title in set(shown) if title in own).most_common(2)
        if found and found[0][1] >= _OWN_PROGRAMMES and (len(found) == 1 or found[0][1] >= 3 * found[1][1]):
            result[guide] = found[0][0]
    recognised, listing = Counter(), Counter()
    for guide, networks in named.items():
        if len(networks) == 1 and titles.get(guide):
            network, = networks
            recognised[network] += result.get(guide) == network
            listing[network] += any(own.get(title) == network for title in titles[guide])
    return result, frozenset(
        network for network, count in stations.items()
        if count >= _OWN_PROGRAMMES and 3 * recognised[network] >= 2 * count
        and 10 * recognised[network] >= 9 * listing[network])


def _city(name: str) -> tuple[str, str, str] | None:
    """("fox", "2", "stlouis") for "FOX 2 SAINT LOUIS" and "US FOX 2 (KTVI) St. Louis, MO".

    Without a channel number, "TELEMUNDO MIAMI", the number is "". That says
    nothing for PBS, of which a city often has two stations, nor for "ABC News".
    """
    words = provider_list_profile._words(re.sub(r"\([^)]*\)", " ", provider_list_profile._plain(name)))
    for index, word in enumerate(words):
        if network := channel_groups._network(word):
            behind = words[index + 1:]
            if behind[:1] == ["channel"] and "".join(behind[1:2]).isdigit():
                del behind[0]  # "ABC Channel 9 Tucson"
            number = word[len(word.rstrip("0123456789")):] or (
                behind.pop(0) if behind and behind[0].isdigit() else "")
            city = _joined_city(behind)
            plain = number or network != "pbs" and channel_groups._STATION_SERVICES.isdisjoint(behind)
            return (network, number, city) if plain and city.isalpha() else None
    return None


def _received(name: str) -> tuple[str, str, str] | None:
    """("fox", "", "sandiego") for "(MX) (IZ) Fox Aire HD (Tijuana)"."""
    said = _RECEIVED.search(provider_list_profile._plain(name).casefold().strip())
    network = channel_groups._network(said[1]) if said else ""
    place = _RECEIVE.get(_joined_city(provider_list_profile._words(said[2]))) if network else None
    return (network, "", place) if place else None


def station_cities(names: Iterable[str], signs: Collection[str]) -> dict[tuple[str, str, str], str]:
    """{(network, number, city): call sign}, from the names that state all four.

    One list writes "USA - FOX 2 SAINT LOUIS", another "US FOX 2 (KTVI) St. Louis".
    A city counts without the number (""), too, where all names agree on one
    station of the network and some name gives the city with a number: the
    "Mystery" of "ion Mystery (KLKN)" is no city.
    """
    found: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for name in set(names):
        station = channel_groups.named_station(name, signs)
        if station is not None and not station.channel and (key := _city(name)):
            found[key].add(station.sign)
            if key[0] != "pbs":
                found[key[0], "", key[2]].add(station.sign)
    places = {city for _, number, city in found if number}.union(*_SUBURBS.values())
    found = {key: signs for key, signs in found.items() if key[2] in places}
    for network in {network for network, _, _ in found}:
        for city, suburbs in _SUBURBS.items():
            area = [(network, "", place) for place in (city, *suburbs)]
            signs_there = set().union(*(found.get(place, ()) for place in area))
            found.update((place, signs_there) for place in area if signs_there and place not in found)
    return {key: next(iter(signs)) for key, signs in found.items() if len(signs) == 1}


@lru_cache(maxsize=1)
def written_down() -> Mapping[tuple[str, str, str], str]:
    """What ``station_cities`` finds in large lists, for one that names no call signs: "ABC 7 NEW YORK"."""
    with WRITTEN_DOWN.open(encoding="utf-8", newline="") as table:
        return {(row["network"], row["number"], row["city"].replace(" ", "")): row["call_sign"]
                for row in csv.DictReader(table)}


def claims_written_down() -> dict[str, str]:
    """{call sign: network} of the stations that carry one network only."""
    carried: dict[str, set[str]] = defaultdict(set)
    for (network, _, _), sign in written_down().items():
        carried[sign].add(network)
    return {sign: next(iter(networks)) for sign, networks in carried.items() if len(networks) == 1}


@dataclass(frozen=True)
class Stations:
    """American stations by call sign and channel number ("" is the main one)."""

    ids: Mapping[tuple[str, str], tuple[str, ...]]
    # Canadian and Mexican stations by call sign, the own country's listing before the American one.
    neighbours: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @classmethod
    def from_ids(cls, epg_ids: Iterable[str]) -> "Stations":
        found: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
        neighbours: dict[str, set[str]] = defaultdict(set)
        for epg_id in epg_ids:
            if match := _STATION_ID.match(str(epg_id)):
                sign, transmitter, number = match.groups()
                rank = _TRANSMITTERS.index(transmitter) if transmitter else 0
                found[sign, (number or "").strip("1")].append((rank, str(epg_id)))
            elif match := _NEIGHBOUR_ID.match(str(epg_id)):
                neighbours[match.group(1)].add(str(epg_id))
        return cls(
            {key: tuple(epg_id for _, epg_id in sorted(ids)) for key, ids in found.items()},
            {sign: tuple(sorted(ids, key=lambda epg_id: (epg_id.endswith("us_locals1"), epg_id)))
             for sign, ids in neighbours.items()})

    @cached_property
    def by_sign(self) -> dict[str, tuple[str, ...]]:
        """Every guide of a station, its main channel's first."""
        found: dict[str, tuple[str, ...]] = {}
        for (sign, _), ids in sorted(self.ids.items()):
            found[sign] = found.get(sign, ()) + ids
        return found

    @cached_property
    def signs(self) -> frozenset[str]:
        return frozenset(self.by_sign)

    def of_guide(self, guide_id: str) -> str:
        """The call sign a guide's ID carries, if any."""
        if sign := channel_groups.guide_station(guide_id):
            return sign
        match = _PLAIN_STATION_ID.match(guide_id)
        return match.group(1) if match and match.group(1) in self.signs else ""


@dataclass
class GuideFinder:
    """Guides worth trying for the channels of one provider list."""

    profile: provider_list_profile.ListProfile
    stations: Stations
    # What ``learn_networks`` found once the schedules are there: {guide ID: network}.
    networks: Mapping[str, str] = field(default_factory=dict)
    recognised: Collection[str] = ()
    # (call sign, network) of every channel in the list that stands for the station itself.
    main_channels: Collection[tuple[str, str]] = ()
    # What ``station_cities`` learned from all lists, and behind that what is written down.
    cities: ChainMap[tuple[str, str, str], str] = field(default_factory=ChainMap)
    # Names in front of two or more call signs, such as "metv": a side channel of each.
    side_channels: Collection[str] = ()
    # What ``learn_own_ids`` found: words the list writes otherwise than its provider's guide IDs do.
    habits: Collection[own_guide_ids.Habit] = ()
    names: provider_list_profile.TodaysNames = field(default_factory=provider_list_profile.TodaysNames)  # ``register_names``

    @property
    def catalog(self) -> provider_list_profile.GuideCatalog:
        return self.profile.catalog

    def station(self, name: str, category: str = "") -> channel_groups.NamedStation | None:
        """The station that "USA - CBS 12 AUGUSTA GA (WRDW)" names."""
        found = channel_groups.named_station(name, self.stations.signs) or self._station_of_a_city(
            name, category) or self._station_alone(name, category) or self._station_among_words(name, category)
        return None if found is None or found.services - _SAME_SERVICE else found

    def _station_among_words(self, name: str, category: str) -> channel_groups.NamedStation | None:
        """The one call sign of an American row: "KTLA 5 Los Angeles", "Reno, NV KNSN IND 21", "NBC (KVDA) Telemundo".

        What stands in front of it may be a network, a number or a place, but no
        channel of its own: "MeTV (KYAZ)" runs on one of the station's side channels.
        """
        text = provider_list_profile._plain(name)
        found = [match for match in channel_groups._CALL_SIGN.finditer(text) if match.group(1) in self.stations.signs]
        reading = self.profile.read(name, category)
        if (len({(match.group(1), match.group(2)) for match in found}) != 1 or found[0].group(1) in _ALSO_WORDS
                or reading.markets != ("us",) or reading.no_guide or _DATED.search(text)
                or channel_groups._EVENT_NAME.search(text) or self.catalog.family("us", reading.words)):  # "WAPA America"
            return None
        words = channel_groups._raw_words(text)
        front = [word for word in self._in_front(text[:found[0].start()], category) if word.isalpha()
                 and not channel_groups._network(word) and word not in provider_list_profile.GENERIC_WORDS]
        if (not _LATER.isdisjoint(words) or front and (
                "(" in text[:found[0].start()][-5:] or self.catalog.markets(front) or self.catalog.shortened("us", front))):
            return None
        networks = {network for network in map(channel_groups._network, words) if network}
        return channel_groups.NamedStation(
            found[0].group(1), (found[0].group(2) or "").strip("1"), networks.pop() if len(networks) == 1 else "",
            channel_groups._STATION_SERVICES & {*words})

    def _station_of_a_city(self, name: str, category: str) -> channel_groups.NamedStation | None:
        words = provider_list_profile._words(provider_list_profile._plain(name))
        city = self._place(name, words)
        sign = self.cities.get(city, "") or self._misspelled_city(*city) if city else ""
        proven = written_down().get(city, "")
        if proven != sign and self._shows(proven, city[0]) and not self._shows(sign, city[0]):
            sign = proven  # the lists' names still have CBS on Atlanta's old station
        if not sign or _IN_BRACKETS.search(name) or any(word.upper() in self.stations.signs for word in words):
            return None  # "CBS 46 ATLANTA GA (WGCL)" has a call sign, though an old one
        if not city[1] and not provider_list_profile.AMERICAS.issuperset(self.profile.read(name, category).markets):
            return None
        return channel_groups.NamedStation(sign, "", city[0], channel_groups._STATION_SERVICES & {*words})

    def _place(self, name: str, words: Sequence[str]) -> tuple[str, str, str] | None:
        return (_received(name) or _city(name) or self._public_television(words)) if self.cities else None

    def named_by_lists(self, name: str) -> bool:
        """Whether a list itself says which station this is: by a call sign, here or in another name for the same place."""
        words = provider_list_profile._words(provider_list_profile._plain(name))
        return any(word.upper() in self.stations.signs for word in words) or self._place(name, words) in self.cities.maps[0]

    def _shows(self, sign: str, network: str) -> bool:
        """Whether one of the station's listings has the network's own programmes."""
        return any(self.networks.get(epg_id) == network for epg_id in self.stations.by_sign.get(sign, ()))

    def _public_television(self, words: Sequence[str]) -> tuple[str, str, str] | None:
        """PBS under the name it has in a state: "PBS Arkansas", "Blue Ridge PBS Roanoke", "PBS Nashville Public Television".

        Of several names the first counts, and of those that begin there the longest: "PBS North Carolina" isn't "PBS North".
        """
        if words.count("pbs") != 1:
            return None
        names = [word for word in words if word != "pbs"]
        return next((key for start in range(len(names)) for end in range(len(names), start, -1)
                     if (key := ("pbs", "", "".join(names[start:end]))) in self.cities), None)

    def _misspelled_city(self, network: str, number: str, city: str) -> str:
        """The station when one letter of its city is wrong: "TELEMUNDO SAN FRANSISCO"."""
        signs = {sign for known, sign in self._cities_with.get((network, number), {}).items()
                 if shortened_names.typing_mistake(city, known)} if len(city) > 5 else ()
        return next(iter(signs)) if len(signs) == 1 else ""

    @cached_property
    def _cities_with(self) -> Mapping[tuple[str, str], dict[str, str]]:
        found: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
        for (network, number, city), sign in self.cities.items():
            found[network, number][city] = sign
        return found

    def _station_alone(self, name: str, category: str) -> channel_groups.NamedStation | None:
        """A station without a network in its name: "7NEWS BOSTON (WHDH)", "CA-F | WGN 9".

        "MeTV (WYFF)" is another service, and "WAVE TV" no station at all:
        without brackets nothing but the station's city may follow.
        """
        if noted := self.noted_station(name, category):
            station, title = noted
            return station if station.channel or title not in self.side_channels else None
        alone = _ALONE.search(provider_list_profile._plain(name))
        if alone is None or alone.group(1) not in self.stations.signs:
            return None
        sign, city = alone.group(1), _joined_city(provider_list_profile._words(alone.group(2)))
        reading = self.profile.read(name, category)
        if (reading.words[:1] != (sign.casefold(),) or city and city not in self._cities_of[sign]
                or not reading.markets or not _NORTH_AMERICA.issuperset(reading.markets)):
            return None
        return channel_groups.NamedStation(sign, "", "", frozenset())

    @cached_property
    def _cities_of(self) -> Mapping[str, set[str]]:
        found: dict[str, set[str]] = defaultdict(set)
        for (_, _, city), sign in self.cities.items():
            found[sign].add(city)
        return found

    def noted_station(self, name: str, category: str) -> tuple[channel_groups.NamedStation, str] | None:
        """The one call sign in brackets, and the letters in front: (KSMO, "ind") for "US IND (KSMO-DT1)"."""
        text = provider_list_profile._plain(name)
        noted = [found for found in _IN_BRACKETS.finditer(text) if found.group(1) in self.stations.signs]
        if len(noted) != 1:
            return None
        before = self._in_front(text[:noted[0].start()], category)
        if any(map(channel_groups._network, before)) or self.catalog.markets(before):
            return None
        return (channel_groups.NamedStation(noted[0].group(1), noted[0].group(2) or "", "", frozenset()),
                "".join(filter(str.isalpha, before)))

    def by_call_sign(self, name: str, category: str) -> tuple[str, ...]:
        """The guides of the station that the name states, in the United States, Canada or Mexico."""
        return self.own_station(name, category) or self._neighbour_station(name, category)

    def _neighbour_station(self, name: str, category: str) -> tuple[str, ...]:
        """Canada's or Mexico's station by its call sign: "CA TVA Hull (CHOT)", "44 XHIJ TV Juarez".

        Canada's only in brackets: "CHAN" or "CITY" can be a word as well.
        "Canal 66 XHILA TV Delay -2 hr" shows the station's programmes later.
        """
        signs = {canadian or mexican for canadian, mexican in _NEIGHBOUR.findall(provider_list_profile._plain(name))}
        reading = self.profile.read(name, category)
        if len(signs) != 1 or reading.no_guide or not _LATER.isdisjoint(reading.words):
            return ()
        sign, = signs
        market = "ca" if sign.startswith("C") else "mx"
        return self.stations.neighbours.get(sign, ()) if market in reading.markets else ()

    def network_on_a_station(self, name: str, category: str) -> tuple[str, ...]:
        """Court TV's own listing for "US Court TV (KSWB)".

        Small networks run on side channels, and the station's listing shows its
        main one. That can be the network too ("MeTV (KYAZ)"); only the
        programmes tell it.
        """
        text = provider_list_profile._plain(name)
        noted = [found for found in _IN_BRACKETS.finditer(text)
                 if found.group(1) in self.stations.signs or found.group(2)]
        if len(noted) != 1:
            return ()
        words = [word for word in self._in_front(text[:noted[0].start()], category)
                 if not channel_groups._network(word) and word not in channel_groups._COASTS and not word.isdigit()]
        return self.profile.candidates(self.profile.read(f"US: {' '.join(words)}", category)) if words else ()

    def _in_front(self, text: str, category: str) -> tuple[str, ...]:
        """The words in front of a call sign, without the country."""
        return tuple(word for word in self.profile.read(text, category).words
                     if provider_list_profile.known_markets(word) != ("us",))

    def is_named(self, name: str, category: str, guide_id: str) -> bool:
        """Whether a guide's ID carries the channel's own name, number included."""
        return provider_guide_owner.same(*map(provider_guide_owner.identity, (
            " ".join(self.profile.read(name, category).words), provider_guide_owner.id_name(guide_id))))

    def own_station(self, name: str, category: str = "", *, sure: bool = True) -> tuple[str, ...]:
        """The guides of the named station's channel that carries the named network.

        With ``sure`` a guide that shows none of a well known network's
        programmes doesn't count; the station may have lost that network.
        """
        found = self.station(name, category)
        if found is None:
            return ()
        own = self.stations.ids.get((found.sign, found.channel.strip("1")), ())
        if not found.network:
            return own
        shown = self.networks.get(own[0], "") if own else ""
        if shown == found.network:
            return own
        right = tuple(epg_id for epg_id in self.stations.by_sign[found.sign]
                      if self.networks.get(epg_id) == found.network)
        return right if right or shown or (sure and found.network in self.recognised) else own

    def other_station(self, name: str, category: str, guide_id: str, shown: str = "") -> tuple[str, ...]:
        """The channel's own guides when it has another station's or network's.

        ``shown`` is the network of the present guide, as far as it is known.
        """
        own = self.own_station(name, category, sure=False)
        if not own:
            return ()
        found = self.station(name, category)
        used = self.stations.of_guide(guide_id)
        abroad = provider_list_profile.guide_market(guide_id) not in {"", "us"} and (
            found.sign.casefold() not in provider_list_profile._words(guide_id))  # but "KTLA.ca2" is KTLA
        other_network = bool(shown and found.network) and shown != found.network == self.networks.get(own[0])
        return own if (used and used != found.sign) or abroad or other_network else ()

    def sister_guide(self, name: str, shown: str) -> bool:
        """The present guide is the station's main channel's, and this is not that channel.

        "US CW 13 (KYUR)" with ABC's programmes, in a list that also has "US ABC
        13 (KYUR)". Without such a second row the station may have changed its
        network, and the name is old.
        """
        found = self.station(name)
        return (found is not None and bool(shown and found.network) and shown != found.network
                and (found.sign, shown) in self.main_channels)

    def candidates(self, name: str, category: str, guide_id: str, *, native: bool) -> dict[str, str]:
        """{EPGShare ID: how it was found}, in the order to try them.

        ``guide_id`` is the present, empty guide; ``native`` says that it is
        the provider's own ID, which may itself be wrong.
        """
        reading = self.profile.read(name, category)
        found: dict[str, str] = {}
        for method, ids in zip(METHODS, (
            self.by_call_sign(name, category),
            self.network_on_a_station(name, category),
            self.profile.candidates(reading),
            self.twins(guide_id, reading, native=native),
            self._under_another_name(guide_id, reading, native=native),
        )):
            for epg_id in ids:
                if native or epg_id != guide_id:
                    found.setdefault(epg_id, method)
        return found

    def reserve(self, name: str, category: str, guide_id: str, *, native: bool) -> set[str]:
        """Every guide the builder may want for this channel after it has the schedules."""
        found = self.station(name, category)
        place = self._place(name, provider_list_profile._words(provider_list_profile._plain(name)))
        return {*self.candidates(name, category, guide_id, native=native), *self.film_channels(name, category),
                *(self.stations.by_sign[found.sign] if found else ()),
                *self.stations.by_sign.get(written_down().get(place, ""), ()),  # should the programmes speak for that one
                *(epg_id for ids in self.profile.alike(self.profile.read(name, category), self.names) for epg_id in ids)}

    def film_channels(self, name: str, category: str) -> tuple[str, ...]:
        """"Sky.Drama.HD" for "SKY CINEMA DRAMA": right only if it shows films.

        Sky Comedy is another channel than Sky Cinema Comedy, so the caller
        must look at the schedule.  Without a second name ("Starz Cinema",
        "Canal+ Cinema") the film word tells two channels apart.
        """
        reading = self.profile.read(name, category)
        words = shortened_names.tokens(reading.words)
        rest = tuple(word for word in words if word not in _FILM_WORDS)
        if (len(words) - len(rest) != 1 or len(reading.markets) != 1 or not reading.named or reading.no_guide
                or len([word for word in rest if word.isalpha() and word not in _NO_NAMES]) < 2):
            return ()
        return tuple(sorted(self.catalog.shortened(reading.markets[0], rest, slack=1)))

    def twins(
        self, guide_id: str, reading: provider_list_profile.ChannelReading, *, native: bool,
    ) -> tuple[str, ...]:
        """Other IDs of the same channel in the same country's feed."""
        if self._name_in_id(guide_id, reading, native=native) is None:
            return ()
        return tuple(sorted(self.catalog.same_name(guide_id), key=lambda epg_id: (len(epg_id), epg_id)))

    def _under_another_name(
        self, guide_id: str, reading: provider_list_profile.ChannelReading, *, native: bool,
    ) -> tuple[str, ...]:
        """The guides under another name of the channel, or of the present guide.

        "IN: SONY" had "Sony.Entertainment.Television.in", and that is SET.HD.in today.
        """
        market, words = self._name_in_id(guide_id, reading, native=native) or ("", ())
        also = self.names.of(market, words)
        return (*self.profile.renamed(reading, self.names),
                *(self.profile.listed_as(reading, market, also) if also else ()))

    def _name_in_id(
        self, guide_id: str, reading: provider_list_profile.ChannelReading, *, native: bool,
    ) -> tuple[str, tuple[str, ...]] | None:
        """The country and the name that a guide's ID says, if they are the channel's.

        A provider's own ID proves nothing by itself: "MTV.uk" stands on an
        African news channel.  There the names must agree as well.
        """
        parsed = provider_list_profile.parse_guide_id(guide_id, by_capitals=True)
        if parsed is None:
            return None
        market, words = parsed
        if reading.markets and not provider_list_profile.near(reading.markets, market):
            return None  # "LT - TV6" under "TV6.lv": Lithuania's TV6 with Latvia's guide
        return None if native and not self._named_by_own_id(reading, market, words) else parsed

    def _named_by_own_id(
        self, reading: provider_list_profile.ChannelReading, market: str, words: Sequence[str],
    ) -> bool:
        """Whether the provider's own ID, of this country and with these words, names the channel."""
        said, guide = shortened_names.tokens(reading.words), shortened_names.tokens(words)
        return shortened_names.same_channel(
            own_guide_ids.without_country(said, market), guide,
            generic=provider_list_profile.GENERIC_WORDS, spare=_SPARE_WORDS,
        ) or own_guide_ids.same_channel(
            said, guide, market, label=next(iter(reading.labels), ""), habits=self.habits,
            listed=bool(self.catalog.family(market, reading.words)))

    def learn_own_ids(self, channels: Iterable[tuple[str, str, str]]) -> None:
        """Learn from (name, category, the provider's own guide ID) how the list's names differ from its IDs."""
        pairs = []
        for name, category, guide_id in channels:
            reading, parsed = self.profile.read(name, category), provider_list_profile.parse_guide_id(
                guide_id, by_capitals=True)
            if parsed and not reading.no_guide and provider_list_profile.near(reading.markets, parsed[0]):
                pairs.append((parsed[0], *map(shortened_names.tokens, (reading.words, parsed[1]))))
        self.habits = own_guide_ids.learn_habits(pairs)


def finders_by_server(
    channels: Iterable[tuple[str, str, str]], catalog_ids: Iterable[str], *,
    own_ids: Iterable[tuple[str, str, str, str]] = (),
    names: provider_list_profile.TodaysNames = provider_list_profile.NO_NAMES,
) -> dict[str, GuideFinder]:
    """What finds guides for the channels of each server, given as (server, name, category).

    ``own_ids`` are those of them that the provider itself files under a guide
    ID: (server, name, category, ID). ``names`` come from ``register_names``.
    """
    channels, catalog_ids = tuple(channels), tuple(catalog_ids)
    stations = Stations.from_ids(catalog_ids)
    cities = ChainMap(
        station_cities((name for _, name, _ in channels), stations.signs),
        {key: sign for key, sign in written_down().items() if sign in stations.signs})
    finders = {
        server_id: GuideFinder(profile, stations, cities=cities, names=names)
        for server_id, profile in provider_list_profile.profiles_by_server(
            channels, provider_list_profile.GuideCatalog.from_ids(catalog_ids)).items()
    }
    noted: dict[str, set[str]] = defaultdict(set)
    for server_id, name, category in channels:
        if _IN_BRACKETS.search(name) and (found := finders[server_id].noted_station(name, category)):
            noted[found[1]].add(found[0].sign)
    side_channels = frozenset(
        title for title, signs in noted.items() if title and title not in _NO_SIDE_CHANNEL and len(signs) > 1)
    filed: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for server_id, *channel in own_ids:
        filed[server_id].append(tuple(channel))
    for server_id, finder in finders.items():
        finder.side_channels = side_channels
        finder.learn_own_ids(filed[server_id])
    return finders
