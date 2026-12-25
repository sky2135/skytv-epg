"""Find another guide for a channel whose guide is empty or another channel's.

A guide can stop being useful after it was chosen: the feed keeps the ID and
sends no programmes for it, or a provider files a channel under a wrong ID.
Then the channel's own guide often exists under another ID.  This module names
the guides worth trying, best first, from the names alone:

1. the station's own guide, for an American station that names its call sign;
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
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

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

    @property
    def signs(self) -> frozenset[str]:
        return frozenset(sign for sign, _ in self.ids)

    def of_guide(self, guide_id: str) -> str:
        """The call sign a guide's ID carries, if any."""
        if sign := channel_groups.guide_station(guide_id):
            return sign
        match = _PLAIN_STATION_ID.match(guide_id)
        return match.group(1) if match and match.group(1) in self.signs else ""


class GuideFinder:
    """Guides worth trying for the channels of one provider list."""

    def __init__(self, profile: provider_list_profile.ListProfile, stations: Stations) -> None:
        self.profile = profile
        self.catalog = profile.catalog
        self.stations = stations

    def own_station(self, name: str) -> tuple[str, tuple[str, ...]]:
        """(call sign, its guides) for "USA - CBS 12 AUGUSTA GA (WRDW)"."""
        found = channel_groups.named_station(name, self.stations.signs)
        if found is None or found.services - _SAME_SERVICE:
            return "", ()
        return found.sign, self.stations.ids.get((found.sign, found.channel), ())

    def other_station(self, name: str, guide_id: str) -> tuple[str, ...]:
        """The station's own guides when it is filed under another station's."""
        sign, own = self.own_station(name)
        if not own:
            return ()
        used = self.stations.of_guide(guide_id)
        abroad = provider_list_profile.guide_market(guide_id) not in {"", "us"}
        return own if (used and used != sign) or abroad else ()

    def candidates(self, name: str, category: str, guide_id: str, *, native: bool) -> dict[str, str]:
        """{EPGShare ID: how it was found}, in the order to try them.

        ``guide_id`` is the present, empty guide; ``native`` says that it is
        the provider's own ID, which may itself be wrong.
        """
        reading = self.profile.read(name, category)
        found: dict[str, str] = {}
        for method, ids in zip(METHODS, (
            self.own_station(name)[1],
            self.profile.candidates(reading),
            self.twins(guide_id, reading, native=native),
        )):
            for epg_id in ids:
                if native or epg_id != guide_id:
                    found.setdefault(epg_id, method)
        return found

    def reserve(self, name: str, category: str, guide_id: str, *, native: bool) -> set[str]:
        """Every guide the builder may want for this channel after it has the schedules."""
        return {*self.candidates(name, category, guide_id, native=native), *self.film_channels(name, category)}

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
        guide_name = shortened_names.tokens(words)
        ids = self.catalog.spelled.get(market, {}).get(guide_name, frozenset())
        if reading.markets and not provider_list_profile.near(reading.markets, market):
            return ()  # "LT - TV6" under "TV6.lv": Lithuania's TV6 with Latvia's guide
        if native:
            name = tuple(word for word in shortened_names.tokens(reading.words)
                         if provider_list_profile.known_markets(word) != (market,))
            if not shortened_names.same_channel(
                    name, guide_name, generic=provider_list_profile.GENERIC_WORDS, spare=_SPARE_WORDS):
                return ()
        return tuple(sorted(ids, key=lambda epg_id: (len(epg_id), epg_id)))
