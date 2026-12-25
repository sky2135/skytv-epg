"""EPGShare listings that write every programme at a fixed wrong hour.

EPGShare joins listings from many places. A few of them write their times in the
wrong zone, always by the same number of hours: Zee News showed every programme
five and a half hours early. They were found on 24 December 2026 by comparing all
listings of the same channels with each other: the hour is wrong against every
other listing of the channel, while those agree among themselves.

A source can repair its times any day. So the list below only says where to
look: each build compares the listing's channels with the same channels in other
listings again, and moves it only while they still show that error.

A channel's ID ending and the host of its picture tell the listing it came from.
Pure: no database, no network, no clock.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

if __package__:
    from . import guide_lengthening
else:
    import guide_lengthening

HOUR = 3600
# So many of the listing's channels must show the error, and four in five of those compared.
CONFIRMING_CHANNELS, CONFIRMING_SHARE = 2, 0.8


@dataclass(frozen=True)
class Listing:
    name: str
    ending: str                  # of its channel IDs
    pictures: tuple[str, ...]    # hosts of its channel pictures, "" for none
    error: int                   # seconds to add to its times
    others: str = r"(?!)"        # IDs of another listing with the same ending and pictures

    def holds(self, epg_id: str, picture: str) -> bool:
        return (epg_id.endswith(self.ending) and (urlsplit(picture).hostname or "") in self.pictures
                and not re.search(self.others, epg_id))


WRONG_LISTINGS = (
    # epg.sbb.rs, whose times are right, marks its IDs with (RS) or HD, except these.
    Listing("mts.rs", ".rs", ("mediasb2c.mts.rs", ""), -HOUR, others=(
        r"\(RS\)|\.HD\.|^(?:Pink\.Movies|Pink\.World\.Cinema|RTV\.Pančevo|Televizija\.V5"
        r"|Kanal\.9|Current\.Time\.\(srb\))\.rs$")),
    Listing("zee5.com", ".in", ("akamaividz.zee5.com",), 11 * HOUR // 2),
    Listing("france.tv", ".fr", ("www.france.tv",), HOUR),
)


def clock_errors(
    pictures: Mapping[str, str], others: Callable[[str], Iterable[str]],
    schedule: Callable[[str], Iterable[guide_lengthening.Programme]],
    listings: Iterable[Listing] = WRONG_LISTINGS,
) -> dict[str, tuple[int, frozenset[str], dict[str, int]]]:
    """{listing: (seconds to add, its channels, counts)} for this build.

    ``pictures`` holds every channel's picture address, ``others`` names the
    IDs of the same channel. The seconds are 0 where the error isn't confirmed.
    """
    result = {}
    for listing in listings:
        members = frozenset(epg_id for epg_id, picture in pictures.items() if listing.holds(epg_id, picture))
        confirming = compared = 0
        for epg_id in sorted(members):
            own = list(schedule(epg_id))
            found = [guide_lengthening.compare(own, schedule(other))
                     for other in others(epg_id) if own and other not in members]
            if any(item.clock_error == listing.error for item in found):
                confirming += 1
                compared += 1
            elif any(item.same_clock or item.clock_error for item in found):
                compared += 1
        confirmed = confirming >= CONFIRMING_CHANNELS and confirming >= CONFIRMING_SHARE * compared
        result[listing.name] = (listing.error if confirmed else 0, members, {
            "channels": len(members), "comparedChannels": compared, "confirmingChannels": confirming,
        })
    return result
