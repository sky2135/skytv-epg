"""Make a short guide longer with the guide of the same channel from another source.

Some providers send only the next 12 to 18 hours of their guide, so a channel is
without programmes in the evening until the next refresh. Another source often
lists the same channel for days. Two guides are of the same channel, and by the
same clock, when they show the same programmes in the hours that both cover;
the name alone is not enough, because "NBC 25 (WXXV)" is the station's second
channel and its main guide is Fox.

The same comparison shows a guide with a wrong clock: every programme stands at
the other guide too, but always an hour later.

A programme is any sequence that starts with (start, stop, title). The module
is pure: no database, no network, no clock.
"""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

HOUR = 3600
HALF_HOUR = HOUR // 2
# Two listings of one programme may start this far apart.
ROUNDING_SECONDS = 10 * 60
MAXIMUM_CLOCK_ERROR = 14 * HOUR
# So many shared programmes prove the same clock, and so many and this share a wrong one.
SAME_CLOCK_PROGRAMMES = 3
WRONG_CLOCK_PROGRAMMES, WRONG_CLOCK_SHARE = 6, 0.7
# A remainder shorter than this is the same programme, listed a little longer.
SHORT_REMAINDER = 15 * 60
# A listing under another name is the same channel when both guides show at least
# this share of each other, with so many programmes and different titles.
TWIN_SHARE = 0.8
TWIN_PROGRAMMES = 5
TWIN_TITLES = 3
# A listing with fewer titles, "Botched" for two days, repeats another after so many programmes.
REPEATED_PROGRAMMES = 20
# An hour stands out when it has so many programmes that another hour lacks, and so many times more than the other way round.
MORE_PROGRAMMES, MORE_TIMES, ENOUGH_PROGRAMMES = 3, 3, 10
# Starts alone prove no clock when this share of them fits at one of these other hours as well.
OTHER_HOURS_SHARE, OTHER_HOURS = 0.8, tuple(half * HALF_HOUR for half in (-4, -2, -1, 1, 2, 4))

Programme = Sequence[Any]


@dataclass(frozen=True)
class Agreement:
    """How far two guides show the same."""

    compared: int      # own programmes in the hours that both guides cover
    agreeing: int      # of these, shown by the other guide at the same time
    clock_error: int = 0   # seconds to add to the own guide, when that is proven

    @property
    def same_clock(self) -> bool:
        return self.agreeing >= SAME_CLOCK_PROGRAMMES and 2 * self.agreeing >= self.compared


@lru_cache(maxsize=200_000)
def _title_words(title: str) -> frozenset[str]:
    text = "".join(c for c in unicodedata.normalize("NFKD", title).casefold() if not unicodedata.combining(c))
    return frozenset(word for word in re.findall(r"[^\W_]+", text) if len(word) > 2)


def same_title(first: str, second: str) -> bool:
    """"Live: NBA Basketball" and "NBA Basketball"; half of the shorter title's words."""
    if first.casefold() == second.casefold():
        return True
    words, others = _title_words(first), _title_words(second)
    shorter = min(len(words), len(others))
    return bool(shorter) and 2 * len(words & others) >= shorter


def _shared_hours(own: Iterable[Programme], other: Sequence[Programme]) -> list[Programme]:
    """The own programmes that start while the other guide runs."""
    first, last = min(item[0] for item in other), max(item[1] for item in other)
    return [item for item in own if first <= item[0] < last]


def _shown(own: Iterable[Programme], other: Iterable[Programme]) -> list[Programme]:
    """The own programmes that the other guide shows at the same time."""
    other = sorted(other, key=lambda item: item[:3])
    starts = [item[0] for item in other]

    def shown(programme: Programme) -> bool:
        index = bisect_left(starts, programme[0] - ROUNDING_SECONDS)
        while index < len(other) and starts[index] <= programme[0] + ROUNDING_SECONDS:
            if same_title(programme[2], other[index][2]):
                return True
            index += 1
        return False

    return [item for item in own if shown(item)]


def compare(own: Iterable[Programme], other: Iterable[Programme]) -> Agreement:
    """Compare the hours that both guides cover."""
    other = sorted(other, key=lambda item: item[:3])
    if not other:
        return Agreement(0, 0)
    own = _shared_hours(own, other)
    starts = [item[0] for item in other]

    result = Agreement(len(own), len(_shown(own, other)))
    if result.same_clock or len(own) < WRONG_CLOCK_PROGRAMMES:
        return result
    by_word: dict[str, set[int]] = defaultdict(set)
    for index, item in enumerate(other):
        for word in _title_words(item[2]):
            by_word[word].add(index)
    votes: Counter[int] = Counter()
    for programme in own:
        errors = set()
        for index in set().union(*(by_word[word] for word in _title_words(programme[2]) if word in by_word)):
            difference = starts[index] - programme[0]
            error = round(difference / HALF_HOUR) * HALF_HOUR
            if (error and abs(error) <= MAXIMUM_CLOCK_ERROR and abs(difference - error) <= ROUNDING_SECONDS
                    and same_title(programme[2], other[index][2])):
                errors.add(error)
        votes.update(errors)
    if votes:
        error = min(votes, key=lambda item: (-votes[item], abs(item), item))
        # Repeats fit at other hours too; then no hour stands out.
        runner_up = max((count for other_error, count in votes.items() if other_error != error), default=0)
        if (votes[error] >= max(WRONG_CLOCK_PROGRAMMES, WRONG_CLOCK_SHARE * len(own))
                and votes[error] >= 2 * result.agreeing and 2 * votes[error] >= 3 * runner_up):
            return Agreement(len(own), result.agreeing, error)
    return result


def _fitting(own: Sequence[Programme], other: Sequence[Programme]) -> dict[int, tuple[set[int], set[int]]]:
    """{seconds to add to the own guide: (its programmes that the other one then shows, those that begin in its hours)}"""
    first, last = min(item[0] for item in other), max(item[1] for item in other)
    by_word: dict[str, set[int]] = defaultdict(set)
    for index, item in enumerate(other):
        for word in (item[2].casefold(), *_title_words(item[2])):
            by_word[word].add(index)
    shown: dict[int, set[int]] = defaultdict(set)
    for number, item in enumerate(own):
        for index in set().union(*(by_word[word] for word in (item[2].casefold(), *_title_words(item[2])) if word in by_word)):
            difference = other[index][0] - item[0]
            seconds = round(difference / HALF_HOUR) * HALF_HOUR
            if (abs(seconds) <= MAXIMUM_CLOCK_ERROR and abs(difference - seconds) <= ROUNDING_SECONDS
                    and first <= item[0] + seconds < last and same_title(item[2], other[index][2])):
                shown[seconds].add(number)
    return {seconds: (numbers, {number for number, item in enumerate(own) if first <= item[0] + seconds < last})
            for seconds, numbers in shown.items()}


def hours_that_fit(own: Sequence[Programme], other: Sequence[Programme]) -> tuple[int, ...]:
    """Seconds to add to the own guide so that the other one shows the same at the same time, the best first.

    There are none if the two show something else, and several if they can't tell, as on a news channel that repeats
    its programmes all day. ``compare`` is content with half of them: on 1 January 2027 8 of 14 programmes of 24 Horas
    stood at the same time in two guides, but an hour later all of them did.
    """
    if not own or not other:
        return ()
    fitting = {seconds: found for seconds, found in _fitting(own, other).items()
               if len(found[0]) >= SAME_CLOCK_PROGRAMMES and 2 * len(found[0]) >= len(found[1])}

    def share(seconds: int) -> tuple[float, int]:
        shown, compared = fitting[seconds]
        return len(shown) / max(len(compared), ENOUGH_PROGRAMMES), -abs(seconds)

    best = max((seconds for seconds, (shown, compared) in fitting.items() if not seconds or len(shown) >= max(
        WRONG_CLOCK_PROGRAMMES, WRONG_CLOCK_SHARE * len(compared))), key=share, default=None)
    if best is None:
        return ()
    shown, compared = fitting[best]

    def fits_as_well(seconds: int) -> bool:
        also, others = fitting[seconds]
        only_here, only_there = len((shown - also) & others), len((also - shown) & compared)
        return only_here < max(MORE_PROGRAMMES, MORE_TIMES * only_there)

    return best, *sorted((seconds for seconds in fitting if seconds != best and fits_as_well(seconds)), key=share, reverse=True)


@lru_cache(maxsize=200_000)
def _script(title: str) -> str:
    """The letters a title is written in, "LATIN" or "TAMIL"; "வர்ல்ட் வார் II" is Tamil."""
    letters = Counter(unicodedata.name(letter, "").partition(" ")[0] for letter in title if letter.isalpha())
    return max(letters, key=lambda script: letters[script], default="")


def in_latin_letters(programmes: Iterable[Programme]) -> bool:
    """Whether most titles are; India's listings come in Latin letters and in the language's own."""
    titles = [_script(str(item[2])) == "LATIN" for item in programmes]
    return 2 * sum(titles) > len(titles)


def same_broadcast(own: Iterable[Programme], other: Iterable[Programme]) -> bool:
    """Whether two listings are one channel's, though one may be written in another script.

    India's listings for Discovery and for Discovery Telugu start every
    programme at the same minute, those of Colors and Colors Marathi don't.
    Titles count where both have the same letters.
    """
    own, other = sorted(own, key=lambda item: item[:2]), sorted(other, key=lambda item: item[:2])
    if not own or not other:
        return False
    first = max(own[0][0], other[0][0])
    last = min(max(item[1] for item in own), max(item[1] for item in other))
    shown, listed = ({item[0]: str(item[2]) for item in found if first <= item[0] < last} for found in (own, other))
    together = shown.keys() & listed.keys()
    if len(together) < WRONG_CLOCK_PROGRAMMES or 10 * len(together) < 9 * max(len(shown), len(listed)):
        return False
    titles = [(shown[start], listed[start]) for start in together]
    comparable = [pair for pair in titles if len(set(map(_script, pair))) == 1]
    return 3 * sum(same_title(*pair) for pair in comparable) >= 2 * len(comparable)


def fits_at_other_hours(own: Iterable[Programme], other: Iterable[Programme]) -> bool:
    """Whether the starts of two listings fit almost as well when one of them is moved.

    Egypt's drama channels begin a programme on every hour, so in another script
    their listings fit at the right hour, and an hour and two hours off it.
    """
    shown, listed = {item[0] for item in own}, {item[0] for item in other}
    for seconds in OTHER_HOURS:
        there = {start + seconds for start in shown}
        first, last = max(min(there), min(listed)), min(max(there), max(listed))
        mine, theirs = ({start for start in starts if first <= start <= last} for starts in (there, listed))
        if mine and len(mine & theirs) >= OTHER_HOURS_SHARE * max(len(mine), len(theirs)):
            return True
    return False


def later_programmes(own: Iterable[Programme], other: Iterable[Programme]) -> list[tuple[Any, ...]]:
    """The other guide's programmes from where the own guide ends.

    The one that is on at that moment starts where the own guide stops.
    """
    own = sorted(own, key=lambda item: item[:3])
    if not own:
        return [tuple(item) for item in other]
    end = max(item[1] for item in own)
    result = []
    for item in sorted(other, key=lambda item: item[:3]):
        if item[1] <= end:
            continue
        if item[0] < end:
            if item[1] - end < SHORT_REMAINDER and same_title(item[2], own[-1][2]):
                continue
            item = (end, *item[1:])
        result.append(tuple(item))
    return result


def _twin_proof(own: Sequence[Programme], other: Sequence[Programme]) -> tuple[int, float]:
    """(programmes in common, share of each other that two guides show); nothing when it proves too little."""
    mine, theirs = _shared_hours(own, other), _shared_hours(other, own)
    same = _shown(mine, theirs)
    if len(same) < TWIN_PROGRAMMES or len({str(item[2]).casefold() for item in same}) < TWIN_TITLES:
        return 0, 0
    share = min(len(same) / len(mine), len(_shown(theirs, mine)) / len(theirs))
    return (len(same), share) if share >= TWIN_SHARE else (0, 0)


def repeats(own: Sequence[Programme], other: Sequence[Programme]) -> bool:
    """Whether both listings show the same all the time, so that they are one channel's."""
    if not own or not other:
        return False
    mine, theirs = _shared_hours(own, other), _shared_hours(other, own)
    same = _shown(mine, theirs)
    few = len({str(item[2]).casefold() for item in same}) < TWIN_TITLES
    return len(same) >= max(REPEATED_PROGRAMMES if few else TWIN_PROGRAMMES, TWIN_SHARE * len(mine)) and (
        len(_shown(theirs, mine)) >= TWIN_SHARE * len(theirs))


def twin(own: Sequence[Programme], listings: Mapping[str, Sequence[Programme]]) -> str:
    """The listing that is this channel whatever its name says, or "".

    "TV 2 Østjylland" shows TV 2's programmes most of the day, so most is not
    enough. When several listings fit equally well, they must also go on in the
    same way.
    """
    proofs = {epg_id: _twin_proof(own, other) for epg_id, other in listings.items() if other}
    best = max(proofs.values(), default=(0, 0))
    if not best[0]:
        return ""
    later = {epg_id: later_programmes(own, listings[epg_id]) for epg_id, proof in proofs.items() if proof == best}
    chosen = max(later, key=lambda epg_id: (max((item[1] for item in later[epg_id]), default=0), epg_id))
    for other in later.values():
        found = compare(other, later[chosen])
        if found.agreeing < TWIN_SHARE * found.compared:
            return ""
    return chosen


def another_channel(own: Sequence[Programme], named: Iterable[Sequence[Programme]]) -> bool:
    """Whether the listings with the channel's own name all show something else than its guide."""
    found = [(compare(own, other), other) for other in named]
    return any(item.compared >= TWIN_PROGRAMMES for item, _ in found) and not any(
        item.same_clock or same_broadcast(own, other) for item, other in found)


def before_a_break(programmes: Iterable[Programme], length: int) -> list[Programme]:
    """The programmes up to the first that is ``length`` seconds away from the next.

    A listing that breaks off for half a day may go on with the wrong day.
    """
    programmes = list(programmes)
    for index, item in enumerate(programmes):
        following = programmes[index + 1][0] if index + 1 < len(programmes) else item[1]
        if max(item[1], following) - item[0] >= length:
            return programmes[:index]
    return programmes


def lengthen(own: Iterable[Programme], other: Iterable[Programme]) -> list[tuple[Any, ...]]:
    """The own guide, longer when the other one proves to be the same channel."""
    own, other = [tuple(item) for item in own], list(other)
    return [*own, *later_programmes(own, other)] if compare(own, other).same_clock else own
