"""Find the programmes that a guide lists twice.

Some listings hold two copies of a channel's day: one with descriptions and one
without, one in capitals, or one per language ("Tuzlu Kahve" beside "Dizi").
Others put a block over its parts: "PARTNERS IN PLAY, ANIMAL WORLD" from 6:00 to
6:12 and each short film again on its own. The app and TiviMate then show the
same hour twice. The module is pure: no database, no clock.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

# Two entries that share this much of each other are the same slot.
SAME_SLOT = 0.8
# The parts of a block may end this much later than the block.
ROUNDING_SECONDS = 5 * 60


class Entry(NamedTuple):
    start: int
    stop: int
    title: str
    described: bool

    @property
    def length(self) -> int:
        return self.stop - self.start


def _better(first: Entry, second: Entry) -> bool:
    """Keep the entry with a description, then the one not in capitals, then the first."""
    return (first.described, not first.title.isupper()) >= (second.described, not second.title.isupper())


def _covered(entries: Iterable[Entry]) -> int:
    total = end = 0
    for entry in entries:
        total += max(0, entry.stop - max(end, entry.start))
        end = max(end, entry.stop)
    return total


def doubled(entries: Iterable[Entry]) -> list[Entry]:
    """The entries of one guide that show again what another one shows."""
    ordered = sorted(set(entries), key=lambda entry: (entry.start, -entry.stop, entry.title, not entry.described))
    dropped: set[int] = set()
    for index, entry in enumerate(ordered):
        if index in dropped:
            continue
        parts = []
        for place in range(index + 1, len(ordered)):
            other = ordered[place]
            if other.start >= entry.stop:
                break
            if place in dropped:
                continue
            shared = min(entry.stop, other.stop) - other.start
            if shared >= SAME_SLOT * max(entry.length, other.length):
                if _better(entry, other):
                    dropped.add(place)
                else:
                    dropped.add(index)
                    break
            elif other.stop <= entry.stop + ROUNDING_SECONDS:
                parts.append(other)
        if index not in dropped and len(parts) > 1 and _covered(parts) >= SAME_SLOT * entry.length:
            dropped.add(index)
    return [ordered[index] for index in sorted(dropped)]
