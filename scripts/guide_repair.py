"""Find another guide for a channel whose guide is empty or another channel's.

A guide can stop being useful after it was chosen: the feed keeps the ID and
sends no programmes for it, or a provider files a channel under a wrong ID.
Then the channel's own guide often exists under another ID.  This module names
the guides worth trying, best first, from the names alone:

1. the station's own guide, for an American station that names its call sign,
   and of its channels the one that shows the network in the name: "US ABC
   (KHQA)" is KHQA-DT2, because KHQA itself is CBS;
2. the guide with the channel's whole name in its own country;
3. the same guide under another ID of the feed ("CNN.uk" is also "CNN.HD.uk").

The builder tries them in this order and keeps the first that has programmes.
Two more answers need the schedules, so the builder asks for them separately:
the guide of the same channel elsewhere in the list, and "Sky.Drama" for "SKY
CINEMA DRAMA", which is right only if it shows films.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import TypeVar

if __package__:
    from . import channel_groups, provider_list_profile, shortened_names
else:
    import channel_groups
    import provider_list_profile
    import shortened_names

METHODS = ("own-call-sign", "own-country-same-name", "same-guide-other-id")

# "WHDH-DT.us_locals1" is the station itself, "KNOE-DT2.us_locals1" its second channel.
_STATION_ID = re.compile(r"^([KW][A-Z]{2,3})(?:-(DT|TV|LD|CD|LP|CA)(\d*))?\.us_locals1$")
_TRANSMITTERS = ("DT", "TV", "LD", "CD", "LP", "CA")
_PLAIN_STATION_ID = re.compile(r"^([KW][A-Z]{2,3})\.us\d?$")  # "KCRA.us"
# A station's page may carry the word news; anything else is a separate service.
_SAME_SERVICE = frozenset({"news"})
_FILM_WORDS = frozenset({"cinema", "movie", "movies", "film", "films"})
_NO_NAMES = frozenset({"pacific", "plus", "tv", "channel", "canal", "kanal"})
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


@dataclass(frozen=True)
class Stations:
    """American stations by call sign and channel number ("" is the main one)."""

    ids: Mapping[tuple[str, str], tuple[str, ...]]

    @classmethod
    def from_ids(cls, epg_ids: Iterable[str]) -> "Stations":
        found: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
        for epg_id in epg_ids:
            if match := _STATION_ID.match(str(epg_id)):
                sign, transmitter, number = match.groups()
                rank = _TRANSMITTERS.index(transmitter) if transmitter else 0
                found[sign, (number or "").strip("1")].append((rank, str(epg_id)))
        return cls({key: tuple(epg_id for _, epg_id in sorted(ids)) for key, ids in found.items()})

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

    @property
    def catalog(self) -> provider_list_profile.GuideCatalog:
        return self.profile.catalog

    def station(self, name: str) -> channel_groups.NamedStation | None:
        """The station that "USA - CBS 12 AUGUSTA GA (WRDW)" names."""
        found = channel_groups.named_station(name, self.stations.signs)
        return None if found is None or found.services - _SAME_SERVICE else found

    def own_station(self, name: str, *, sure: bool = True) -> tuple[str, ...]:
        """The guides of the named station's channel that carries the named network.

        With ``sure`` a guide that shows none of a well known network's
        programmes doesn't count; the station may have lost that network.
        """
        found = self.station(name)
        if found is None:
            return ()
        own = self.stations.ids.get((found.sign, found.channel), ())
        shown = self.networks.get(own[0], "") if own else ""
        if shown == found.network:
            return own
        right = tuple(epg_id for epg_id in self.stations.by_sign[found.sign]
                      if self.networks.get(epg_id) == found.network)
        return right if right or shown or (sure and found.network in self.recognised) else own

    def other_station(self, name: str, guide_id: str, shown: str = "") -> tuple[str, ...]:
        """The channel's own guides when it has another station's or network's.

        ``shown`` is the network of the present guide, as far as it is known.
        """
        own = self.own_station(name, sure=False)
        if not own:
            return ()
        found = self.station(name)
        used = self.stations.of_guide(guide_id)
        abroad = provider_list_profile.guide_market(guide_id) not in {"", "us"}
        other_network = bool(shown) and shown != found.network and self.networks.get(own[0]) == found.network
        return own if (used and used != found.sign) or abroad or other_network else ()

    def sister_guide(self, name: str, shown: str) -> bool:
        """The present guide is the station's main channel's, and this is not that channel.

        "US CW 13 (KYUR)" with ABC's programmes, in a list that also has "US ABC
        13 (KYUR)". Without such a second row the station may have changed its
        network, and the name is old.
        """
        found = self.station(name)
        return (found is not None and bool(shown) and shown != found.network
                and (found.sign, shown) in self.main_channels)

    def candidates(self, name: str, category: str, guide_id: str, *, native: bool) -> dict[str, str]:
        """{EPGShare ID: how it was found}, in the order to try them.

        ``guide_id`` is the present, empty guide; ``native`` says that it is
        the provider's own ID, which may itself be wrong.
        """
        reading = self.profile.read(name, category)
        found: dict[str, str] = {}
        for method, ids in zip(METHODS, (
            self.own_station(name),
            self.profile.candidates(reading),
            self.twins(guide_id, reading, native=native),
        )):
            for epg_id in ids:
                if native or epg_id != guide_id:
                    found.setdefault(epg_id, method)
        return found

    def reserve(self, name: str, category: str, guide_id: str, *, native: bool) -> set[str]:
        """Every guide the builder may want for this channel after it has the schedules."""
        found = self.station(name)
        return {*self.candidates(name, category, guide_id, native=native), *self.film_channels(name, category),
                *(self.stations.by_sign[found.sign] if found else ())}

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
        """Other IDs of the same channel in the same country's feed.

        A provider's own ID proves nothing by itself: "MTV.uk" stands on an
        African news channel.  There the names must agree as well.
        """
        parsed = provider_list_profile.parse_guide_id(guide_id, by_capitals=True)
        if parsed is None:
            return ()
        market, words = parsed
        if reading.markets and not provider_list_profile.near(reading.markets, market):
            return ()  # "LT - TV6" under "TV6.lv": Lithuania's TV6 with Latvia's guide
        if native:
            name = tuple(word for word in shortened_names.tokens(reading.words)
                         if provider_list_profile.known_markets(word) != (market,))
            if not shortened_names.same_channel(
                    name, shortened_names.tokens(words), generic=provider_list_profile.GENERIC_WORDS, spare=_SPARE_WORDS):
                return ()
        return tuple(sorted(self.catalog.same_name(guide_id), key=lambda epg_id: (len(epg_id), epg_id)))
