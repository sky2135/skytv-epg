"""EPGShare listings that write their programmes at a wrong hour or a day late.

EPGShare joins listings from many places. A few of them write their times in the
wrong zone, always by the same number of hours: Zee News showed every programme
five and a half hours early. They were found on 24 December 2026 by comparing all
listings of the same channels with each other: the hour is wrong against every
other listing of the channel, while those agree among themselves.

A source can repair its times any day. So the list below only says where to
look: each build compares the listing's channels with the same channels in other
listings again, and moves it only while they still show that error. Vietnam's
channels are in no other listing. There programmes that name their hour prove it,
and for India's those that name the morning.

A build reads only the channels that our lists use, which is too little to
compare some listings. So the daily job of the second guide source, which has
all of EPGShare, looks there too and for new ones, see ``wrong_hours``.

Others print an evening twice and are a day late from there on, see
``repeated_day``. That shows in the listing itself, and is proven the same way.
And part of a listing's channels can be a day late as a whole, see ``late_parts``.

A channel's ID ending and the host of its picture tell the listing it came from.
Pure: no database, no network, no clock.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Container, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlsplit

if __package__:
    from . import guide_lengthening
else:
    import guide_lengthening

HOUR = 3600
HALF_HOUR = HOUR // 2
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
    zone: int | None = None      # seconds east of Greenwich, where programmes that name their hour prove the error
    morning: str = r"(?!)"       # and those that name the morning

    def holds(self, epg_id: str, picture: str) -> bool:
        return (epg_id.endswith(self.ending) and (urlsplit(picture).hostname or "") in self.pictures
                and not re.search(self.others, epg_id))


WRONG_LISTINGS = (
    # epg.sbb.rs, whose times are right, marks its IDs with (RS) or HD, except these.
    Listing("mts.rs", ".rs", ("mediasb2c.mts.rs", ""), -HOUR, others=(
        r"\(RS\)|\.HD\.|^(?:Pink\.Movies|Pink\.World\.Cinema|RTV\.Pančevo|Televizija\.V5"
        r"|Kanal\.9|Current\.Time\.\(srb\))\.rs$")),
    Listing("zee5.com", ".in", ("akamaividz.zee5.com",), 11 * HOUR // 2, zone=11 * HOUR // 2,
            morning=r"(?i)\b(?:morning|breakfast|subah|fajr)\b"),  # "Good Morning MPCG", "Namaz-E-Fajr"
    Listing("france.tv", ".fr", ("www.france.tv",), HOUR),
    # Local times under the American zone of the website that collects them: the news of 7 PM stood at 8 AM.
    Listing("mytv.com.vn", ".vn", ("s7729.cdn.mytvnet.vn", ""), -13 * HOUR, zone=7 * HOUR, morning="(?i)chào buổi sáng"),
)
_NAMED_HOUR = re.compile(
    r"(?<![\w:./-])([01]?\d|2[0-3])(?: ?(?:h|giờ) ?|[:g](?=\d\d))([0-5]\d)?(?!\w|:\d)", re.I)  # "9h", "11 giờ 30", "19g45"

MORNING = range(4 * HOUR, 12 * HOUR)


def named_hours_late(programmes: Iterable[Iterable], zone: int) -> int | None:
    """How late programmes start that name their hour: "Bản tin 9h" at 10 PM, 13 hours. None if they don't agree."""
    late: Counter[int] = Counter()
    for start, _, title, *_ in programmes:
        if hour := _NAMED_HOUR.search(title):
            seconds = start + zone - int(hour[1]) * HOUR - int(hour[2] or 0) * 60
            late[round(seconds / HALF_HOUR) * HALF_HOUR % DAY] += 1
    seconds, count = max(late.items(), key=lambda item: item[1], default=(None, 0))
    return seconds if count >= 2 and count >= CONFIRMING_SHARE * sum(late.values()) else None


def says_its_hour(programmes: Collection[Iterable], listing: Listing) -> bool | None:
    """Whether programmes that name their hour or the morning show the listing's error. None without any."""
    if listing.zone is None:
        return None
    if (late := named_hours_late(programmes, listing.zone)) is not None:
        return late == -listing.error % DAY
    found = [(start + listing.zone) % DAY for start, _, title, *_ in programmes if re.search(listing.morning, title)]
    if not found:
        return None
    return sum((start + listing.error) % DAY in MORNING for start in found) > sum(start in MORNING for start in found)


def clock_errors(
    pictures: Mapping[str, str], others: Callable[[str], Iterable[str]],
    schedule: Callable[[str], Iterable[guide_lengthening.Programme]],
    listings: Iterable[Listing] = WRONG_LISTINGS, proven: Container[str] = (),
) -> dict[str, tuple[int, frozenset[str], dict[str, int]]]:
    """{listing: (seconds to add, its channels, counts)} for this build.

    ``pictures`` holds every channel's picture address, ``others`` names the
    IDs of the same channel. The seconds are 0 where the error isn't confirmed.
    ``proven`` names the listings whose error was found a few hours ago with all
    of the source at hand. It holds where the channels here are too few to tell,
    as long as these don't contradict.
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
                shown = True
            elif any(item.same_clock or item.clock_error for item in found):
                shown = False
            else:
                shown = says_its_hour(own, listing)
            confirming += shown is True
            compared += shown is not None
        confirmed = confirming >= CONFIRMING_SHARE * compared and (
            confirming >= CONFIRMING_CHANNELS or listing.name in proven)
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


# Channels of a listing that begin further apart than this were not read on the same day.
SAME_READING = 6 * HOUR
# So much of what a channel shows makes another channel comparable with it.
COMPARABLE_SHARE = 0.2
LATE_LISTINGS = 3


def _listing(epg_id: str, picture: str) -> str:
    return f".{epg_id.rpartition('.')[2]} {urlsplit(picture or '').hostname or ''}".strip()


def _parts(begins: Iterable[tuple[int, str]]) -> Iterator[frozenset[str]]:
    """The channels of a listing, split where hours lie between their first programmes."""
    begins = sorted(begins)
    splits = [index for index in range(1, len(begins)) if begins[index][0] - begins[index - 1][0] >= SAME_READING]
    for first, last in zip([0, *splits], [*splits, len(begins)]):
        yield frozenset(epg_id for _, epg_id in begins[first:last])


def late_parts(
    programmes: Mapping[str, Collection[tuple[int, str]]], pictures: Mapping[str, str],
) -> tuple[frozenset[str], list[dict[str, object]]]:
    """(channels whose whole listing is a day late, counts per listing with such a part).

    A website is read one channel after the other, and some channels come out
    with every programme under the date of the next day. On 25 December 2026 the
    King of Spain's Christmas message stood on the 24th on Antena 3 and on the
    25th on La 1 and Telecinco. Such channels begin a day behind the others of
    their listing, so each part of a listing is judged by itself.

    The proof are other channels that show the same programmes a day earlier,
    whatever they are called: the same channel in another listing, or its
    international edition. Three channels of a part that have one speak for all
    of it, if they lean on three different listings and hardly any contradicts.

    ``programmes`` holds (start, title) of every channel.
    """
    shown_by: dict[tuple[int, str], list[str]] = defaultdict(list)
    begins: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for epg_id, entries in programmes.items():
        if entries:
            begins[_listing(epg_id, pictures.get(epg_id, ""))].append((min(entries)[0], epg_id))
        for entry in entries:
            shown_by[entry].append(epg_id)

    def closest(epg_id: str, part: frozenset[str]) -> tuple[int, int, str]:
        """(programmes shown a day earlier, at the same time, by whom) for the most similar channel."""
        shared: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for start, title in programmes[epg_id]:
            for index, when in enumerate((start - DAY, start)):
                for other in shown_by.get((when, title), ()):
                    if other not in part:
                        shared[other][index] += 1
        _, earlier, same, other = max((
            (share, *counts, other) for other, counts in shared.items()
            if max(counts) >= LATE_PROGRAMMES and (share := max(counts) / min(
                len(programmes[epg_id]), len(programmes[other]))) >= COMPARABLE_SHARE
        ), default=(0, 0, 0, ""))
        return earlier, same, other

    late: set[str] = set()
    found: list[dict[str, object]] = []
    for listing, channels in sorted(begins.items()):
        for part in _parts(channels):
            if len(part) < LATE_CHANNELS:
                continue
            compared = [closest(epg_id, part) for epg_id in sorted(part)]
            confirming = [other for earlier, same, other in compared if other and earlier >= 2 * same]
            against = sum(bool(other) and same >= 2 * earlier for earlier, same, other in compared)
            if len(confirming) < LATE_CHANNELS:
                continue
            listings = {_listing(other, pictures.get(other, "")) for other in confirming}
            confirmed = len(confirming) >= 10 * against and len(listings) >= LATE_LISTINGS
            if confirmed:
                late |= part
            found.append({
                "listing": listing, "channels": len(part), "confirmingChannels": len(confirming),
                "confirmingListings": len(listings), "contradictingChannels": against,
                "movedChannels": len(part) if confirmed else 0,
            })
    return frozenset(late), found


# --- Whole listings that stand at another hour, found by themselves ------------

# So many channels of a listing must show the error, four in five of those compared, against so many other listings.
WRONG_CHANNELS, WRONG_SHARE, WITNESSES = 3, 0.8, 3
# Titles that two listings must share to tell their difference, and the share of these that must agree on it.
# One that comes more often than this in a few days says nothing about the hour.
SHARED_TITLES, AGREEING_TITLES, MOST_SHOWINGS = 4, 0.6, 6
QUARTER = HOUR // 4
MOST_HOURS = 16 * HOUR

Titles = Mapping[str, Collection[int]]  # {title: when it begins}


def listing_of(epg_id: str, picture: str) -> str:
    """Where a channel comes from: one of ``WRONG_LISTINGS``, or its country and the host of its picture."""
    return next((listing.name for listing in WRONG_LISTINGS if listing.holds(epg_id, picture)), _listing(epg_id, picture))


def telling_titles(programmes: Iterable[tuple[int, str]]) -> dict[str, tuple[int, ...]]:
    """What ``differences`` compares."""
    found: dict[str, list[int]] = defaultdict(list)
    for start, title in programmes:
        if len(plain := "".join(filter(str.isalnum, title.casefold()))[:24]) > 3:
            found[plain].append(start)
    return {title: tuple(starts) for title, starts in found.items() if len(starts) <= MOST_SHOWINGS}


def differences(one: Titles, other: Titles) -> tuple[int, ...]:
    """Seconds by which the other listing may have the same programmes later; none if they share too little.

    There is more than one where a channel shows the same every day: 13 hours earlier is 11 hours later.
    """
    common = one.keys() & other.keys()
    if len(common) < SHARED_TITLES:
        return ()
    found: Counter[int] = Counter()
    for title in common:
        found.update({round((theirs - own) / QUARTER) * QUARTER for own in one[title] for theirs in other[title]})
    enough = max(SHARED_TITLES, AGREEING_TITLES * len(common))
    return tuple(seconds for seconds, count in found.items() if count >= enough and abs(seconds) <= MOST_HOURS)


@dataclass(frozen=True)
class WrongHours:
    seconds: int              # to add to its times
    channels: frozenset[str]  # all of the listing's, without those that are right
    right: tuple[str, ...]
    confirming: int
    compared: int


def wrong_hours(
    titles: Mapping[str, Titles], names: Mapping[str, str], listings: Mapping[str, str],
) -> dict[str, WrongHours]:
    """{listing: its error} for listings that are wrong as a whole.

    ``names`` says which IDs are one channel, in whatever country, and
    ``listings`` where an ID comes from (``listing_of``). On 1 January 2027
    Luxembourg's listing stood an hour late: 125 of its channels against the
    same channels in 59 others, which agree among themselves. The most obvious
    one is taken first, and the rest is judged with its times put right.
    """
    channels: dict[str, list[str]] = defaultdict(list)
    for epg_id in titles:
        channels[names[epg_id]].append(epg_id)
    pairs = [(one, other, seconds) for ids in channels.values() for index, one in enumerate(ids) for other in ids[index + 1:]
             if listings[one] != listings[other] for seconds in differences(titles[one], titles[other])]
    errors: dict[str, int] = {}
    counts: dict[str, tuple[int, int]] = {}

    def left(one: str, other: str, seconds: int) -> int:
        return seconds + errors.get(listings[other], 0) - errors.get(listings[one], 0)

    while True:
        seen: dict[str, dict[int, set[tuple[str, str]]]] = defaultdict(lambda: defaultdict(set))
        for one, other, seconds in pairs:
            seen[listings[one]][left(one, other, seconds)].add((names[one], listings[other]))
            seen[listings[other]][-left(one, other, seconds)].add((names[other], listings[one]))
        best = (0, 0, "", 0)
        for listing, found in seen.items():
            if listing in errors:
                continue
            shown = {seconds: {name for name, _ in against} for seconds, against in found.items()}
            compared = len(set().union(*shown.values()))
            for seconds, against in found.items():
                confirming = len(shown[seconds] - shown.get(0, set())) if seconds else 0
                if (confirming >= max(WRONG_CHANNELS, WRONG_SHARE * compared)
                        and len({witness for _, witness in against}) >= WITNESSES):
                    best = max(best, (confirming, compared, listing, seconds))
        confirming, compared, listing, seconds = best
        if not listing:
            break
        errors[listing], counts[listing] = seconds, (confirming, compared)

    right: set[str] = set()   # channels of a wrong listing that agree with a right one as they are
    wrong: set[str] = set()
    for one, other, seconds in pairs:
        for own, theirs, later in ((one, other, seconds), (other, one, -seconds)):
            if listings[own] in errors and listings[theirs] not in errors:
                (right if later == 0 else wrong if later == errors[listings[own]] else set()).add(own)
    members: dict[str, set[str]] = defaultdict(set)
    for epg_id, listing in listings.items():
        if listing in errors:
            members[listing].add(epg_id)
    return {listing: WrongHours(seconds, frozenset(members[listing] - (right - wrong)), tuple(sorted(
        members[listing] & (right - wrong))), *counts[listing]) for listing, seconds in errors.items()}


def to_check(errors: Mapping[str, Mapping[str, Any]]) -> tuple[Listing, ...]:
    """The listings for a build to look at: the known ones, and those that the daily job found with ``wrong_hours``."""
    known = {listing.name: listing for listing in WRONG_LISTINGS}
    found = {}
    for name, error in errors.items():
        ending, _, host = name.partition(" ")
        listing = known.get(name, Listing(name, ending, (host,), 0))
        right = (f"^{re.escape(epg_id)}$" for epg_id in error.get("right", ()))
        found[name] = replace(listing, error=error["seconds"], others="|".join((*right, listing.others)))
    return tuple((known | found).values())
