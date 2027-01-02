"""Free streaming channels that carry their network's name.

Plex, Pluto TV and others call a channel "Modern Marvels by History", "Torque
Presented by History" or "Deal or No Deal: Powered by Banijay". Lists and guides
often leave the network out, or put it in front: "Movie Favorites by Lifetime" is
listed as "Lifetime Movie Favorites".
"""
from __future__ import annotations

from collections.abc import Collection, Sequence

_BEFORE_BY = frozenset({"presented", "powered", "hosted", "curated"})
_ARTICLES = frozenset({"the", "a", "an"})  # "Touched by an Angel" is a whole name
_LONGEST_NETWORK = 3


def parted(words: Sequence[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(the channel, its network): "torque presented by history" is History's "torque". Two empty names for any other."""
    for at in range(1, len(words) - 1):
        channel, network = tuple(words[:at]), tuple(words[at + 1:])
        if words[at] == "by" and len(network) <= _LONGEST_NETWORK and (
                network[0] not in _ARTICLES or network[1:2] == ("and",)):  # "A&E"
            channel = channel[:-1] if channel[-1] in _BEFORE_BY else channel
            return (channel, network) if channel else ((), ())
    return (), ()


def says_enough(channel: Sequence[str], general: Collection[str]) -> bool:
    """Whether a name without its network is still one: "Modern Marvels" and "Torque", but not "Horror" or "Scares"."""
    own = [word for word in channel if word not in general and not word.isdigit()]
    return len(own) > 1 or len(own) == 1 and len(own[0]) >= 6 and own[0] not in _SAYS_LITTLE


_SAYS_LITTLE = frozenset(  # kinds of programmes, and a part of the world
    "scares screams stories horror western westerns mystery mysteries thriller thrillers romance reality europe".split())


def other_names(words: Sequence[str], general: Collection[str]) -> tuple[tuple[str, ...], ...]:
    """What else a channel "X by Y" may be listed as: "Y X", and "X" where that says enough."""
    channel, network = parted(words)
    return ((*network, *channel), *((channel,) if says_enough(channel, general) else ())) if channel else ()
