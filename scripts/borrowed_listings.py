"""Find listings of the guide source that show another channel's programmes.

One website that EPGShare reads has programmes for a third of its Arabic
channels. Each of the others gets those of the next channel in the website's
list that has some. On 25 December 2026 the children's channel Sat-7 Kids showed
Zad TV's Koran lessons, Rotana Clip the BBC's news, and Outdoor Channel's
fishing trips stood on four sports channels. The names of these listings are
right, so comparing names can't show it.

What shows it: in the source's own order, neighbours that have nothing to do
with each other have the same programmes at the same minutes. Such a run ends
with the channel the programmes belong to. The runs have to prove that
themselves: other feeds list the programmes of a few of them too, under the name
of the last channel (BBC World News, France 24, Al Jazeera). If they don't, only
those few channels are believed.

A second fault needs no neighbours: two listings have one name, and one of them
is another channel's. "U.and.Gold.uk" lists the radio station Gold. The channel's
own +1 tells which: it repeats the right one an hour later.

The module is pure: no database, no network, no clock.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

if __package__:
    from . import guide_lengthening, station_names
    from .provider_list_profile import GENERIC_WORDS, parse_guide_id
else:
    import guide_lengthening
    import station_names
    from provider_list_profile import GENERIC_WORDS, parse_guide_id

# Fewer programmes than this could be the same by chance.
SHARED_PROGRAMMES = 6
# So many listings, and this share of a feed's, must repeat an unrelated neighbour's.
BORROWING_LISTINGS, BORROWING_SHARE = 12, 0.25
# So many runs, and this share of those another feed can judge, must belong to their last channel.
PROVEN_RUNS, PROVEN_SHARE = 2, 0.8
HOUR = 60 * 60

Programme = Sequence[Any]
Run = Sequence[str]


def _name(epg_id: str) -> tuple[str, ...]:
    parsed = parse_guide_id(epg_id, by_capitals=True)
    return tuple(word for word in parsed[1] if word not in {"tv", "channel"}) if parsed else ()


def _own_words(epg_id: str) -> frozenset[str]:
    """What tells a channel from others: "jazeera" in Al Jazeera News."""
    return frozenset(word for word in _name(epg_id) if len(word) > 2 and word not in GENERIC_WORDS)


def _unrelated(run: Run) -> bool:
    """Whether two of these channels have names with nothing in common."""
    names = {words for epg_id in run if (words := _own_words(epg_id))}
    return any(first.isdisjoint(second) for first in names for second in names)


def repeating_feeds(marks: Mapping[str, tuple[int, object]]) -> dict[str, list[list[str]]]:
    """For each feed that borrows, the runs of neighbours with the same programmes.

    ``marks`` holds for every ID, in the source's order, the number of its
    programmes and something that is equal only for equal ones.
    """
    feeds: dict[str, list[str]] = defaultdict(list)
    for epg_id, (programmes, _) in marks.items():
        if programmes >= SHARED_PROGRAMMES:
            feeds[epg_id.rpartition(".")[2].casefold()].append(epg_id)
    result = {}
    for feed, channels in feeds.items():
        runs = [channels[:1]]
        for before, epg_id in zip(channels, channels[1:]):
            if marks[before] == marks[epg_id]:
                runs[-1].append(epg_id)
            else:
                runs.append([epg_id])
        repeated = sum(len(run) for run in runs if _unrelated(run))
        if repeated >= max(BORROWING_LISTINGS, BORROWING_SHARE * len(channels)):
            result[feed] = [run for run in runs if len(run) > 1]
    return result


def _proven_owner(run: Run, listings: Mapping[str, Sequence[Programme]], by_word: Mapping[str, set[str]]) -> str:
    """The channel of a run under whose name another feed lists these programmes."""
    programmes = next(filter(None, map(listings.get, run)))
    feed = run[0].rpartition(".")[2]
    return next((
        epg_id for epg_id in reversed(run)
        if any(guide_lengthening.compare(programmes, listings[other]).same_clock
               for other in sorted(set().union(*(by_word[word] for word in _own_words(epg_id))))
               if other.rpartition(".")[2] != feed)), "")


def borrowed(runs: Iterable[Run], listings: Mapping[str, Sequence[Programme]]) -> dict[str, str]:
    """IDs whose programmes are another channel's, each with whose they are ("" when unknown).

    ``runs`` are one feed's from ``repeating_feeds``; ``listings`` holds the
    programmes still to come, in order, for the IDs that were read. A programme
    is any sequence that starts with (start, stop, title).
    """
    by_word: dict[str, set[str]] = defaultdict(set)
    for epg_id, programmes in listings.items():
        if programmes:
            for word in _own_words(epg_id):
                by_word[word].add(epg_id)
    owners = [(run, _proven_owner(run, listings, by_word)) for run in runs if any(map(listings.get, run))]
    proven = [_name(owner) == _name(run[-1]) for run, owner in owners if owner]
    last_owns = sum(proven) >= max(PROVEN_RUNS, PROVEN_SHARE * len(proven))
    result = {}
    for run, owner in owners:
        owner = owner or (run[-1] if last_owns else "")
        result.update((epg_id, owner) for epg_id in run if not owner or _name(epg_id) != _name(owner))
    # Lebanon's "One.TV.ae" borrows, Dubai's "One.Tv.ae" doesn't, and a list's "One TV" may be either.
    names = {epg_id.casefold() for epg_id in result}
    result.update((epg_id, "") for epg_id in listings if epg_id not in result and epg_id.casefold() in names)
    return result


def disowned(listings: Mapping[str, Sequence[Programme]]) -> set[str]:
    """IDs that were seen with another channel's programmes, or share a name, but not what its +1 repeats an hour later.

    "U.and.GOLD+1.uk" repeats all of "U.and.GOLD.HD.uk" and nothing of
    "U.and.Gold.uk". Without a second listing that fits, the +1 may be the wrong one.
    """
    named: dict[tuple[str, tuple[str, ...]], list[str]] = defaultdict(list)
    for epg_id, programmes in listings.items():
        if programmes and (parsed := parse_guide_id(epg_id, by_capitals=True)):
            named[parsed[0], tuple(parsed[1])].append(epg_id)
    result = {epg_id for epg_id in listings if station_names.shows_another(epg_id)}
    for (market, words), later in named.items():
        namesakes = named.get((market, words[:-2]), []) if words[-2:] == ("plus", "1") else []
        if len(namesakes) < 2:
            continue
        repeated = {epg_id: guide_lengthening.compare(
            [(start + HOUR, stop + HOUR, title) for start, stop, title, *_ in listings[epg_id]], listings[later[0]])
            for epg_id in namesakes}
        if any(found.agreeing >= max(SHARED_PROGRAMMES, PROVEN_SHARE * found.compared) for found in repeated.values()):
            result.update(epg_id for epg_id, found in repeated.items()
                          if found.compared >= SHARED_PROGRAMMES and 10 * found.agreeing <= found.compared)
    return result
