"""Find listings of the guide source that show another channel's programmes.

One website that EPGShare reads knows the programmes of a third of its Arabic
channels and gives each of the others those of some channel it does know. On 25
December 2026 the children's channel Sat-7 Kids showed Zad TV's Koran lessons,
Rotana Clip the BBC's news, and 55 channels the same day of one in Abu Dhabi.
The names of these listings are right, so comparing names can't show it.

What shows it: channels that have nothing to do with each other have the same
programmes at the same minutes. Sister stations have that too, but nowhere else
in half of a feed. In such a feed, programmes that unrelated channels share are
believed only for the channel they belong to: another feed lists them under its
name, or they name it themselves ("Zad Academy"). When that shows nobody, all of
these channels go without, because no guide is better than a wrong one.

A programme is any sequence that starts with (start, stop, title, description).
The module is pure: no database, no network, no clock.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

if __package__:
    from . import guide_lengthening
    from .provider_list_profile import GENERIC_WORDS, known_markets, parse_guide_id
else:
    import guide_lengthening
    from provider_list_profile import GENERIC_WORDS, known_markets, parse_guide_id

# Fewer programmes than this could be the same by chance.
SHARED_PROGRAMMES = 6
# So many listings, and this share of a feed's, must show an unrelated channel's programmes.
BORROWING_LISTINGS, BORROWING_SHARE = 12, 0.5
# So many programmes must name their channel, and twice as many as name any other.
NAMING_PROGRAMMES = 3

Programme = Sequence[Any]


def _name(epg_id: str) -> tuple[str, ...]:
    parsed = parse_guide_id(epg_id, by_capitals=True)
    return tuple(word for word in parsed[1] if word not in {"tv", "channel"}) if parsed else ()


def _own_words(epg_id: str) -> frozenset[str]:
    """What tells a channel from others: "jazeera" in Al Jazeera News."""
    return frozenset(word for word in _name(epg_id) if len(word) > 2 and word not in GENERIC_WORDS)


def _unrelated(group: Iterable[str]) -> bool:
    """Whether two of these channels have names with nothing in common."""
    names = {words for epg_id in group if (words := _own_words(epg_id))}
    return any(first.isdisjoint(second) for first in names for second in names)


def shared_by_strangers(listings: Mapping[str, Sequence[Programme]]) -> dict[str, list[tuple[str, ...]]]:
    """The groups of unrelated channels with the same programmes, for each feed that borrows.

    ``listings`` holds the programmes still to come for every ID of the source, in order.
    """
    feeds: dict[str, int] = defaultdict(int)
    same: dict[tuple[str, tuple[Any, ...]], list[str]] = defaultdict(list)
    for epg_id, programmes in listings.items():
        if len(programmes) >= SHARED_PROGRAMMES:
            feed = epg_id.rpartition(".")[2].casefold()
            feeds[feed] += 1
            same[feed, tuple((item[0], str(item[2]).casefold()) for item in programmes)].append(epg_id)
    groups: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    for (feed, _), group in same.items():
        if len(group) > 1 and _unrelated(group):
            groups[feed].append(tuple(sorted(group)))
    return {
        feed: sorted(found) for feed, found in groups.items()
        if (count := sum(map(len, found))) >= BORROWING_LISTINGS and count >= BORROWING_SHARE * feeds[feed]
    }


def _naming(epg_id: str, texts: Sequence[str]) -> int:
    """How many programmes name the channel, 0 when that could be chance."""
    own = _own_words(epg_id)
    if not own:
        return 0
    found = sum(f" {' '.join(_name(epg_id))} " in text for text in texts)
    # News mentions countries, so Palestine TV needs more than a report about Palestine.
    return found if found >= max(NAMING_PROGRAMMES, len(texts) / 10 if known_markets(" ".join(own)) else 0) else 0


def _owners(group: Sequence[str], listings: Mapping[str, Sequence[Programme]],
            by_word: Mapping[str, set[str]]) -> set[str]:
    """The channels of a group whose programmes these really are."""
    programmes = listings[group[0]]
    feed = group[0].rpartition(".")[2]
    owners = {
        epg_id for epg_id in group
        if any(guide_lengthening.compare(programmes, listings[other]).same_clock
               for other in sorted(set().union(*(by_word[word] for word in _own_words(epg_id))))
               if other.rpartition(".")[2] != feed)}
    if not owners:
        texts = [f" {' '.join(re.findall(r'[^\W_]+', f'{title} {text}'.casefold()))} "
                 for _, _, title, text, *_ in programmes]
        naming = sorted(((_naming(epg_id, texts), epg_id) for epg_id in group), reverse=True)
        if naming[0][0] >= 2 * naming[1][0] and naming[0][0]:
            owners = {naming[0][1]}
    names = {_name(epg_id) for epg_id in owners}
    return {epg_id for epg_id in group if _name(epg_id) in names}


def borrowed(listings: Mapping[str, Sequence[Programme]]) -> dict[str, str]:
    """IDs whose programmes are another channel's, each with whose they are ("" when unknown)."""
    groups = shared_by_strangers(listings)
    if not groups:
        return {}
    by_word: dict[str, set[str]] = defaultdict(set)
    for epg_id, programmes in listings.items():
        if programmes:
            for word in _own_words(epg_id):
                by_word[word].add(epg_id)
    result = {}
    for group in (group for found in groups.values() for group in found):
        owners = _owners(group, listings, by_word)
        result.update((epg_id, min(owners, default="")) for epg_id in group if epg_id not in owners)
    return result
