"""American stations as the second guide source lists them.

"CW.KTVL-DT2.Medford.OR.us" is the CW on a side channel of KTVL. EPGShare lists
side channels by their number alone and has only some of them, so "US CW 10
(KTVL) Medford" finds nothing there but KTVL's main channel, which is CBS.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

if __package__:
    from . import channel_groups, guide_repair
else:
    import channel_groups
    import guide_repair

# "KTVL-DT2", "KESQDT7", "WTVC2", "WKTV-DTS"; the number is that of the side channel.
_SIGN = re.compile(r"([KW][A-Z]{2,3})(?:-?(?:DT|TV|LD|CD|LP|CA)S?(\d?)|(\d))?")


def _listed(epg_id: str) -> tuple[str, dict[str, str]]:
    """(network, {call sign: channel}) of a listing: "MyNet.KMYU.KUTVDT2.Salt.Lake.City.UT.us" names two stations."""
    first, *words = epg_id.removesuffix(".us").split(".")
    network = channel_groups._network(re.split(r"[-+]", first)[0])
    if not network or not channel_groups._STATION_SERVICES.isdisjoint(map(str.casefold, words)):
        return "", {}  # "Fox.5.Plus.WDCA", "PBS.KIDS.KUHT-DT3"
    signs: dict[str, str] = {}
    for word in words:
        if match := _SIGN.fullmatch(word):
            signs[match[1]] = (match[2] or match[3] or "").strip("1") or signs.get(match[1], "")
        elif signs:
            break  # the city
    return network, signs


@dataclass(frozen=True)
class ListedStations:
    """{(call sign, network): {channel: the listings that show it}}."""

    ids: Mapping[tuple[str, str], Mapping[str, tuple[str, ...]]]

    @classmethod
    def of(cls, listings: Iterable[str]) -> "ListedStations":
        found: dict[tuple[str, str], dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        for epg_id in listings:
            if epg_id.endswith(".us"):
                network, signs = _listed(epg_id)
                for sign, channel in signs.items():
                    found[sign, network][channel].append(epg_id)
        return cls({key: {channel: tuple(ids) for channel, ids in channels.items()} for key, channels in found.items()})

    def named(self, name: str) -> tuple[str, ...]:
        """The listings of the network that a name has on a station, which it states or which carries it in that city."""
        network, other, channel = "", frozenset(), ""
        if station := channel_groups.named_station(name, {sign for sign, _ in self.ids}):
            sign, network, other, channel = station.sign, station.network, station.services, station.channel
        elif (city := guide_repair._city(name)) and not guide_repair._IN_BRACKETS.search(name):
            sign, network = guide_repair.written_down().get(city, ""), city[0]
        if not network or other - guide_repair._SAME_SERVICE:
            return ()
        listed = self.ids.get((sign, network), {})
        return listed.get(channel) or listed.get("") or (next(iter(listed.values())) if len(listed) == 1 else ())
