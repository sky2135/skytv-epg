"""Tell that "EPT 1" and "ERT 1" are "ΕΡΤ1".

Greece's guide writes many channels in Greek letters. Lists write them by
their sound ("VERGINA TV" for "Βεργίνα TV", "VOULI" for "ΒΟΥΛΗ") or by their
look: the capitals of ΕΡΤ look like E, P and T. The guide itself mixes both
alphabets in some words ("BOYΛΗ" with a Latin B, O and Y).

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections.abc import Sequence

_GREEK = re.compile("[α-ω]")
_SOUNDS = str.maketrans({
    "α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th", "ι": "i", "κ": "k", "λ": "l",
    "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y", "φ": "f",
    "χ": "ch", "ψ": "ps", "ω": "o",
})
_PAIRS = (("ου", "ou"), ("αυ", "av"), ("ευ", "ev"))
_LOOKS = dict(zip("αβεζηικμνορτυχ", "abezhikmnoptyx"))   # as capitals
_LATIN_LOOKS = str.maketrans({latin: greek for greek, latin in _LOOKS.items()})
_TELEVISION = {"τηλεοραση": "tv"}


def in_latin(words: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """A Greek name in Latin letters, by its sound and by its look; () for any other name."""
    if not any(map(_GREEK.search, words)):
        return ()
    ways = (tuple(map(_sound, words)), tuple(map(_look, words)))
    return tuple(dict.fromkeys(name for name in ways if all(name)))


def _sound(word: str) -> str:
    if not _GREEK.search(word):
        return word
    if word in _TELEVISION:
        return _TELEVISION[word]
    greek = word.translate(_LATIN_LOOKS)
    if re.search("[a-z]", greek):
        return _look(word)  # "ΤV" with a Greek T is a Latin word
    for pair, sound in _PAIRS:
        greek = greek.replace(pair, sound)
    return greek.translate(_SOUNDS)


def _look(word: str) -> str:
    """"ept" for "ερτ"; "" when a letter has no Latin twin."""
    drawn = "".join(_LOOKS.get(letter, letter) for letter in word)
    return "" if _GREEK.search(drawn) else drawn
