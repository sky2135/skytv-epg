"""Give an American channel's West feed the guide of its own hours.

American channels are sent twice: the East feed, and the West feed three hours
later, so that the evening starts at eight in Los Angeles too.  The sources
list some West feeds under an ID of their own ("TNT.HD.(Pacific).us2");
provider lists name many more: "US TCM (West)".  Those had no guide or, worse,
the East feed's, in which every programme stands three hours too early.

A West feed gets, in this order:

1. its own listing;
2. the East listing, three hours later.  On 25 December 2026 all 43 American
   channels with two listings that could be compared stood exactly three hours
   apart.  Canada's stood zero, one or two, so this is for America only.

What is live is on at the same moment on both coasts.  A listing with a live
programme, or with more than a little news, sport, weather or shopping, is
therefore never moved.

The module is pure: no database, no network, no clock.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, NamedTuple

if __package__:
    from . import guide_lengthening, provider_list_profile
else:
    import guide_lengthening
    import provider_list_profile

HOUR = 3600
DELAY = 3 * HOUR

_MARKET = "us"
_WEST = "pacific"  # what the list reader makes of both "West" and "Pacific"
_LIVE = re.compile(r"\s*live\s*[:\-–—|]", re.IGNORECASE)  # not "Live PD"
_SAME_MOMENT = re.compile(r"\b(?:news|sports?|weather|shopping)\b", re.IGNORECASE)
_SAME_MOMENT_SHARE = 0.1
# So many programmes tell whose hours a guide shows: this share of them stand in
# the East listing, and clearly more than three hours later.
_COMPARED_PROGRAMMES, _EAST_SHARE, _CLEAR_LEAD = 6, 0.8, 0.15


class Programme(NamedTuple):
    start: int
    stop: int
    title: str
    categories: tuple[str, ...] = ()
    live: bool = False


class ListedChannel(NamedTuple):
    """One row of a provider list with the guide it has now, "" for none."""

    profile: provider_list_profile.ListProfile
    name: str
    category: str
    guide_id: str


@dataclass(frozen=True)
class WestFeed:
    """The listings that may show a West feed's programmes, best first."""

    own: tuple[str, ...]
    east: tuple[str, ...]


def _east_reading(
    reading: provider_list_profile.ChannelReading,
) -> provider_list_profile.ChannelReading | None:
    """How the East feed of the same channel reads; ``None`` if this is no West feed."""
    if reading.markets != (_MARKET,) or len(reading.words) < 2 or reading.words[-1] != _WEST:
        return None  # also "West Virginia" and "Wild West TV"
    return replace(reading, words=reading.words[:-1],
                   joined=tuple(word for word in reading.joined if word != _WEST))


def _own_listings(catalog: provider_list_profile.GuideCatalog, east_id: str) -> tuple[str, ...]:
    """The source's own listings of the West feed that goes with an East listing."""
    parsed = provider_list_profile.parse_guide_id(east_id, by_capitals=True)
    if parsed is None or parsed[0] != _MARKET:
        return ()
    return tuple(sorted(catalog.family(_MARKET, (*parsed[1], _WEST)), key=lambda item: (len(item), item)))


def _is_west(guide_id: str) -> bool:
    parsed = provider_list_profile.parse_guide_id(guide_id, by_capitals=True)
    return parsed is not None and _WEST in parsed[1]


def find(rows: Mapping[Any, ListedChannel], listed: Collection[str]) -> dict[Any, WestFeed]:
    """Every American West feed among the rows, with the listings worth trying.

    ``listed`` are the IDs the source has. The East listing is found by the
    channel's name, by the guide the West feed has now, and by the guide of the
    same channel's East feed: only that one tells that "TCM" is
    "Turner.Classic.Movies.HD.us2".
    """
    west = {}
    guides: dict[tuple[str, ...], Counter[str]] = defaultdict(Counter)
    for key, row in rows.items():
        reading = row.profile.read(row.name, row.category)
        east = _east_reading(reading)
        if east is not None:
            west[key] = reading, east
        elif reading.markets == (_MARKET,) and row.guide_id in listed:
            guides[reading.words][row.guide_id] += 1
    result = {}
    for key, (reading, east) in west.items():
        profile, guide_id = rows[key].profile, rows[key].guide_id
        found = [*profile.candidates(east), *sorted(profile.catalog.same_name(guide_id)),
                 *sorted(guides[east.words], key=lambda item: (-guides[east.words][item], item))[:1]]
        easts = [epg_id for epg_id in dict.fromkeys(found)
                 if provider_list_profile.guide_market(epg_id) == _MARKET and not _is_west(epg_id)
                 and not provider_list_profile.parse_streaming_id(epg_id)]  # one feed for all of America
        own = [epg_id for epg_id in profile.candidates(reading) if _is_west(epg_id)]
        for east_id in easts:
            own += _own_listings(profile.catalog, east_id)
        result[key] = WestFeed(tuple(dict.fromkeys(own)), tuple(easts))
    return result


def moved_id(east_id: str) -> str:
    """"VH1.HD.(Pacific).us2" for "VH1.HD.us2": what the source would call it."""
    name, _, feed = east_id.rpartition(".")
    return re.sub(r"\.\(?East\)?(?=\.|$)", "", name) + f".(Pacific).{feed}"


def moved_name(east_name: str) -> str:
    """"VH1 HD (Pacific)" for "VH1 HD": TiviMate tells the feeds apart by it."""
    return re.sub(r"\s+\(?East\)?(?=\s|$)", "", east_name) + " (Pacific)"


def runs_later(east: Iterable[Programme]) -> bool:
    """Whether the West feed can show this East listing three hours later."""
    hours = same_moment = 0
    for programme in east:
        if programme.live or _LIVE.match(programme.title):
            return False
        length = programme.stop - programme.start
        hours += length
        same_moment += length * any(map(_SAME_MOMENT.search, programme.categories))
    return hours > 0 and same_moment <= _SAME_MOMENT_SHARE * hours


def has_east_hours(guide: Sequence[Programme], east: Sequence[Programme]) -> bool:
    """Whether a West feed's present guide shows the East feed's hours."""
    if not east:
        return False
    titles: dict[int, list[str]] = defaultdict(list)
    for programme in east:
        titles[programme.start].append(programme.title)
    first, last = min(titles), max(titles)

    def share(delay: int) -> float:
        inside = [item for item in guide if first <= item.start - delay <= last]
        if len(inside) < _COMPARED_PROGRAMMES:
            return 0.0
        return sum(any(guide_lengthening.same_title(item.title, title) for title in titles.get(item.start - delay, ()))
                   for item in inside) / len(inside)

    now = share(0)
    return now >= _EAST_SHARE and now - share(DELAY) >= _CLEAR_LEAD
