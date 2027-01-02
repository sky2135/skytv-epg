"""Names and the letters that stand for them: "OWN" and Oprah Winfrey Network.

Lists and guides write a channel's letters, its whole name or both: "US OWN -
Oprah Winfrey Network", "SportsNet New York (SNY)", "JLTV Jewish Life",
``FS1.Fox.Sports.1.HD.us2``. Other letters in brackets only repeat a word of
the name: "NBA (ATL) Atlanta Hawks".

All names here are tuples of lower-case words. The module is pure: no network,
no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections.abc import Sequence

_PIECES = re.compile(r"\d+|[^\W\d_]")
# They may stand in a name without a letter of their own: "One America News Network" is OAN.
_SILENT = frozenset({"network", "channel", "tv", "television", "the", "and", "of", "de", "des", "la"})
_SPOKEN = {"1": "1o", "2": "2t"}  # "One America News Network" is OAN


def _through(letters: Sequence[str], words: Sequence[str], inside: int) -> bool:
    """Whether the letters go through all words in order, with at most ``inside`` of them not at a word's beginning."""
    if not words:
        return not letters
    word = words[0]
    if letters and letters[0] in _SPOKEN.get(word, word if word.isdigit() else word[0]):
        used, place = 1, 1
        while True:
            if _through(letters[used:], words[1:], inside + 1 - used):
                return True
            place = word.find(letters[used], place) + 1 if used <= inside and used < len(letters) else 0
            if not place:
                break
            used += 1
    return word in _SILENT and _through(letters, words[1:], inside)


def may_begin(short: str, word: str) -> bool:
    """Whether letters that stand for a name can begin with this word of it."""
    return short[:1] in _SPOKEN.get(word, word[:1])


def stand_for(short: str, words: Sequence[str], *, inside: int = 1) -> bool:
    """Whether letters go through the whole name: "fs1" for "fox sports 1", "jltv" for "jewish life", "chsn" for "chicago
    sports network". ``inside`` of them may stand within a word. A network has its N: "mastv" isn't Mid-Atlantic Sports
    Network."""
    return len(words) > 1 and short[:1].isalpha() and any(
        _through(_PIECES.findall(letters), words, inside)
        for letters in {short, short if words[-1] == "network" else short.removesuffix("tv")} if len(letters) > 1)


def spelled_out(short: str, words: Sequence[str]) -> tuple[int, int] | None:
    """Where the words begin and end that letters stand for: ``(1, 5)`` for "necn" in "nbc new england cable news"."""
    return next((
        (start, stop) for start in range(len(words)) for stop in range(len(words), start + 1, -1)
        if stand_for(short, words[start:stop])), None)


def both_names(words: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """(letters, whole name) when a name holds both: "own oprah winfrey network", "nesn plus new england sports network plus"."""
    words = tuple(words)
    if len(words) < 3:
        return ()
    for at in (0, len(words) - 1):
        short, rest = words[at], words[1:] if at == 0 else words[:-1]
        if 3 <= len(short) <= 6 and stand_for(short, rest):
            return (short,), rest
    for cut in range(2, len(words) - 2):  # a word behind both: "nesn plus", "new england sports network plus"
        first, second = words[:cut], words[cut:]
        behind = first[1:]
        if second[-len(behind):] == behind and len(first[0]) >= 3 and stand_for(first[0], second[:-len(behind)]):
            return first, second
    half = len(words) // 2
    return (words[:half],) if len(words) % 2 == 0 and words[:half] == words[half:] else ()


def repeat(short: str, words: Sequence[str]) -> bool:
    """Whether a note in brackets only abbreviates the name: "ATL" in "Atlanta Hawks", "GSW" in "Golden State Warriors".

    Its first letter begins a word, and every other one begins a later word or
    follows inside the same one; two letters have to begin two words.
    """
    if not short.isalpha() or not 2 <= len(short) <= 5:
        return False

    def fits(rest: str, at: int) -> bool:
        if not rest:
            return True
        for index in range(at, len(words)):
            word = words[index]
            if word[0] != rest[0]:
                continue
            used, place = 1, 1
            while True:
                if fits(rest[used:], index + 1):
                    return True
                place = word.find(rest[used], place) + 1 if len(short) > 2 else 0
                if not place:
                    break
                used += 1
        return False

    return fits(short, 0)
