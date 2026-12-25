"""EPGShare listings that write their programmes at a wrong hour or a day late.

EPGShare joins listings from many places. A few of them write their times in the
wrong zone, always by the same number of hours: Zee News showed every programme
five and a half hours early. They were found on 24 December 2026 by comparing all
listings of the same channels with each other: the hour is wrong against every
other listing of the channel, while those agree among themselves.

A source can repair its times any day. So the list below only says where to
look: each build compares the listing's channels with the same channels in other
listings again, and moves it only while they still show that error.

Others print an evening twice and are a day late from there on, see
``repeated_day``. That shows in the listing itself, and is proven the same way.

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
DAY = 24 * HOUR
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


# A listing breaks off for so long, and prints at least so many programmes again.
BREAK, PRINTED_AGAIN = 12 * HOUR, 4
# What proves a late day: so many programmes on one channel, so many channels for a whole country's.
LATE_PROGRAMMES, LATE_CHANNELS = 5, 3


@dataclass(frozen=True)
class RepeatedDay:
    since: int  # the first programme that is printed again
    until: int  # the last one: what was on when the listing broke off


def _starts(programmes: Iterable[guide_lengthening.Programme], after: int = -1) -> set[tuple[int, str]]:
    return {(start, " ".join(title.casefold().split())) for start, _, title in programmes if start > after}


def repeated_day(programmes: Iterable[guide_lengthening.Programme]) -> RepeatedDay | None:
    """Where a listing breaks off and goes on with the evening before, a day late.

    On 25 December 2026 TVNorge had "Brille" from 21:45 until 15:30 the next day,
    then the six programmes of the evening before again up to "Brille", and
    behind it the programmes of that day under the date of the next. A channel
    that repeats its programmes every day anyway says nothing.
    """
    starts = sorted(_starts(programmes))
    known = set(starts)
    for (last, title), (since, _) in zip(starts, starts[1:]):
        until = last + DAY
        if not BREAK <= since - last <= DAY or (until, title) not in known:
            continue
        again = [item for item in starts if since <= item[0] <= until]
        # Programmes for which the listing also says what was on a day earlier.
        both_days = [(start, name) for start, name in starts
                     if starts[0][0] + DAY <= start <= last or start >= since + DAY]
        daily = sum((start - DAY, name) in known for start, name in both_days)
        if (len(again) >= PRINTED_AGAIN and all((start - DAY, name) in known for start, name in again)
                and starts[-1][0] > until and 2 * daily < len(both_days)):
            return RepeatedDay(since, until)
    return None


def late_days(
    channels: Iterable[str], others: Callable[[str], Iterable[str]],
    schedule: Callable[[str], Iterable[guide_lengthening.Programme]],
) -> tuple[dict[str, RepeatedDay], dict[str, dict[str, int]]]:
    """({channel: where its listing falls a day behind}, counts per country).

    The same channel in another listing must show the programmes a day earlier.
    Few channels have one. So three that prove it speak for the others of their
    country that broke off in the same way, as long as hardly any contradicts.
    """
    found = {epg_id: day for epg_id in channels if (day := repeated_day(schedule(epg_id)))}
    proven: dict[str, list[str]] = {}
    against: dict[str, list[str]] = {}
    for epg_id, day in found.items():
        own = _starts(schedule(epg_id), day.until)
        earlier = {(start - DAY, title) for start, title in own}
        compared = [
            (len(earlier & theirs), len(own & theirs))
            for other in others(epg_id) if other not in found for theirs in [_starts(schedule(other))]]
        late, same = max(compared, key=max, default=(0, 0))
        country = epg_id.rpartition(".")[2]
        if late >= LATE_PROGRAMMES and late >= 2 * same:
            proven.setdefault(country, []).append(epg_id)
        elif same >= LATE_PROGRAMMES and same >= late:
            against.setdefault(country, []).append(epg_id)
    result, counts = {}, {}
    for country in sorted({epg_id.rpartition(".")[2] for epg_id in found}):
        members = [epg_id for epg_id in found if epg_id.rpartition(".")[2] == country]
        yes, no = proven.get(country, []), against.get(country, [])
        confirmed = len(yes) >= max(LATE_CHANNELS, 10 * len(no))
        late = [epg_id for epg_id in members if epg_id not in no] if confirmed else yes
        result.update((epg_id, found[epg_id]) for epg_id in late)
        counts[country] = {
            "brokenOffChannels": len(members), "confirmingChannels": len(yes),
            "contradictingChannels": len(no), "movedChannels": len(late),
        }
    return result, counts
