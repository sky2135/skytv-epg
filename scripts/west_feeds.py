"""Give a feed that shows a channel's programmes later the guide of its own hours.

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

A "+1" channel of any other country shows all of its first channel one hour
later, live or not: "UK: CBS Reality +1".  The sources list some of them, and
the others get the first channel's listing, one hour later.  Where the first
channel has another name today, the register must know a "+1" of it: "Horror
Channel" is Legend, but its "+1" went to Legend Xtra, and Syfy's closed.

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
_PLUS_ONE = ("plus", "1")  # and of "+1"
# "Eden +1" and "TF1+1", but "DISCOVERY+ 1 HD" is the first channel of Discovery+.
_AN_HOUR_LATER = re.compile(r"(?<=[\w*)\s])\+1(?!\d)")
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
    """The listings that may show a later feed's programmes, best first."""

    own: tuple[str, ...]
    east: tuple[str, ...]  # the first feed's
    delay: int = DELAY


class _Later(NamedTuple):
    """A later feed's row: how it reads, how the first feed of the channel reads, and what its name adds."""

    reading: provider_list_profile.ChannelReading
    first: provider_list_profile.ChannelReading
    mark: tuple[str, ...]

    @property
    def market(self) -> str:
        return self.reading.markets[0]

    @property
    def delay(self) -> int:
        return DELAY if self.mark == (_WEST,) else HOUR


def _later(row: ListedChannel, reading: provider_list_profile.ChannelReading) -> _Later | None:
    """``None`` for a row that is no later feed: also "West Virginia", "Wild West TV", "CANAL+ 1" and "1+1"."""
    def without(mark: tuple[str, ...]) -> _Later:
        return _Later(reading, replace(
            reading, words=reading.words[:-len(mark)], also=(), last=(),
            joined=reading.joined[:-len(mark)] if reading.joined[-len(mark):] == mark else tuple(
                word for word in reading.joined if word not in mark)), mark)

    if reading.markets == (_MARKET,) and len(reading.words) > 1 and reading.words[-1] == _WEST:
        return without((_WEST,))
    if (len(reading.markets) == 1 and reading.named and len(reading.words) > 2 and reading.words[-2:] == _PLUS_ONE
            and not all(map(str.isdigit, reading.words[:-2])) and (found := _AN_HOUR_LATER.search(row.name)) and (
                row.name[found.start() - 1].isspace()
                or not row.profile.catalog.shortened(reading.markets[0], reading.words[:-1]))):
        return without(_PLUS_ONE)
    return None


def _own_listings(catalog: provider_list_profile.GuideCatalog, first_id: str, later: _Later) -> tuple[str, ...]:
    """The source's own listings of the later feed that goes with a first feed's listing."""
    parsed = provider_list_profile.parse_guide_id(first_id, by_capitals=True)
    if parsed is None or parsed[0] != later.market:
        return ()
    return tuple(sorted(catalog.family(later.market, (*parsed[1], *later.mark)), key=lambda item: (len(item), item)))


def _is_later(guide_id: str) -> bool:
    _, words = provider_list_profile.parse_guide_id(guide_id, by_capitals=True) or ("", ())
    return _WEST in words or words[-2:] == _PLUS_ONE


def find(
    rows: Mapping[Any, ListedChannel], listed: Collection[str],
    names: provider_list_profile.TodaysNames = provider_list_profile.NO_NAMES,
) -> dict[Any, WestFeed]:
    """Every later feed among the rows, with the listings worth trying.

    ``listed`` are the IDs the source has. The first feed's listing is found by
    the channel's name, be it of today (``names``, see ``register_names``) or
    of yesterday, by the guide the later feed has now, and by the guide of the
    same channel's first feed: only that one tells that "TCM" is
    "Turner.Classic.Movies.HD.us2".
    """
    feeds: dict[Any, _Later] = {}
    guides: dict[tuple[str, tuple[str, ...]], Counter[str]] = defaultdict(Counter)
    for key, row in rows.items():
        reading = row.profile.read(row.name, row.category)
        if later := _later(row, reading):
            feeds[key] = later
        elif len(reading.markets) == 1 and row.guide_id in listed:
            guides[reading.markets[0], reading.words][row.guide_id] += 1
    result = {}
    for key, later in feeds.items():
        profile, guide_id = rows[key].profile, rows[key].guide_id
        beside = guides[later.market, later.first.words]
        other = [*profile.renamed(later.first, names), *sorted(profile.catalog.same_name(guide_id)),
                 *sorted(beside, key=lambda item: (-beside[item], item))[:1]]
        found = [*profile.candidates(later.first), *(
            epg_id for epg_id in other if later.delay == DELAY or names.sent_again(epg_id))]
        firsts = [epg_id for epg_id in dict.fromkeys(found)
                  if provider_list_profile.guide_market(epg_id) == later.market and not _is_later(epg_id)
                  and not provider_list_profile.parse_streaming_id(epg_id)]  # one feed for all of America
        own = [epg_id for epg_id in (*profile.candidates(later.reading), *profile.renamed(later.reading, names))
               if _is_later(epg_id)]
        for first_id in firsts:
            own += _own_listings(profile.catalog, first_id, later)
        result[key] = WestFeed(tuple(dict.fromkeys(own)), tuple(firsts), later.delay)
    return result


def moved_id(east_id: str, delay: int = DELAY) -> str:
    """"VH1.HD.(Pacific).us2" for "VH1.HD.us2": what the source would call it."""
    name, _, feed = east_id.rpartition(".")
    if delay == HOUR:
        return f"{name}.+1.{feed}"  # as "Animal.Planet.+1.uk"
    return re.sub(r"\.\(?East\)?(?=\.|$)", "", name) + f".(Pacific).{feed}"


def moved_name(east_name: str, delay: int = DELAY) -> str:
    """"VH1 HD (Pacific)" for "VH1 HD": TiviMate tells the feeds apart by it."""
    return f"{east_name} +1" if delay == HOUR else re.sub(r"\s+\(?East\)?(?=\s|$)", "", east_name) + " (Pacific)"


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


def has_east_hours(guide: Sequence[Programme], east: Sequence[Programme], delay: int = DELAY) -> bool:
    """Whether a later feed's present guide shows the first feed's hours."""
    if not east:
        return False
    titles: dict[int, list[str]] = defaultdict(list)
    for programme in east:
        titles[programme.start].append(programme.title)
    first, last = min(titles), max(titles)

    def share(by: int) -> float:
        inside = [item for item in guide if first <= item.start - by <= last]
        if len(inside) < _COMPARED_PROGRAMMES:
            return 0.0
        return sum(any(guide_lengthening.same_title(item.title, title) for title in titles.get(item.start - by, ()))
                   for item in inside) / len(inside)

    now = share(0)
    return now >= _EAST_SHARE and now - share(delay) >= _CLEAR_LEAD
