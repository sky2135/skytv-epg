"""Recognise a channel's name when a guide or a list writes it shorter.

EPGShare's British feed calls Sky Sports Main Event ``SkySpMainEvHD`` and Nick
Junior ``Nick.Jr``; provider lists write ``NAT GEO`` for National Geographic and
``BBC 1`` for BBC One. Comparing whole names misses all of these.

Two names are compared word by word, in order, and every word has to find its
partner. A word may be written shorter ("Cent", "Jr"), joined ("Alkass" for
"Al Kass") or slightly differently ("Masr" and "Maser"), but at least one real
word must be the same, and there may never be more shortened words than equal
ones. Numbers must be the same numbers. Letters that stand for a name of their
own (CTV, TRT) are never read as short for another one.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from functools import lru_cache

_NUMBER_WORDS = {word: str(number) for words in (
    "one two three four five six seven eight nine ten", "eins zwei drei") for number, word in enumerate(words.split(), 1)}
# Short forms too short to be recognised by their letters.
_SHORT_FORMS: dict[str, frozenset[str]] = {
    "sp": frozenset({"sport", "sports"}), "ev": frozenset({"event", "events"}),
    "int": frozenset({"international", "internacional", "internazionale"}),
    "en": frozenset({"english"}), "eng": frozenset({"english"}), "ar": frozenset({"arabic"}),
    "fr": frozenset({"french", "francais"}), "es": frozenset({"spanish", "espanol"}),
}
# Brands that every list writes both ways.
_BRANDS = (
    (("nat", "geo"), ("national", "geographic")), (("natgeo",), ("national", "geographic")),
    (("ng", "wild"), ("national", "geographic", "wild")), (("ngc",), ("national", "geographic")),
    (("national", "geo"), ("national", "geographic")), (("nick",), ("nickelodeon",)), (("jr",), ("junior",)),
    (("id", "investigation", "discovery"), ("investigation", "discovery")),
    (("discovery", "id"), ("investigation", "discovery")),
    (("discovery", "investigation"), ("investigation", "discovery")), (("id", "discovery"), ("investigation", "discovery")),
    (("id",), ("investigation", "discovery")), (("formula", "1"), ("f", "1")),
    (("bally", "sports"), ("fanduel", "sports")), (("fan", "duel"), ("fanduel",)),  # of October 2024
    *(((word,), ("tv",)) for word in "television televisie televisione televizia televizija televizyon telewizja".split()),
)
# "Movies & Mysteries" is "Movies Mysteries"; "Crime + Investigation" too.
_LINKS = frozenset({"and", "the", "plus"})
_VOWELS = frozenset("aeiouy")
# "SkySpMainEvHD", "TVNorge", "ScFi/HorHD": where capitals start a new word.
_CAPITALS = re.compile(r"(?<=[^\W\d_A-Z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Z]{3})(?=HD\b)")


def split_capitals(text: str) -> str:
    """``SkySpMainEvHD`` as ``Sky Sp Main Ev HD``."""
    return _CAPITALS.sub(" ", text)


def tokens(words: Sequence[str]) -> tuple[str, ...]:
    """Lower-case words with numbers apart: ("bbc", "one") and ("bbc1",) are the same."""
    return _tokens(tuple(words))


@lru_cache(200_000)
def _tokens(words: tuple[str, ...]) -> tuple[str, ...]:
    result: list[str] = []
    for word in words:
        result.extend(_NUMBER_WORDS.get(part, part) for part in re.findall(r"\d+|[^\W\d_]+", word))
    for short, long in _BRANDS:
        for start in range(len(result) - len(short) + 1):
            if tuple(result[start:start + len(short)]) == short:
                result[start:start + len(short)] = long
    return ("e", "entertainment") if result == ["e"] else tuple(result)  # "E!"


def pieces(name: Sequence[str]) -> set[str]:
    """What another way to write this name must share with it: a word, or two or three of them joined.

    ``same_channel`` is slow, and never true for two names without a piece in common.
    """
    whole = {"".join(name[at:at + count]) for count in (1, 2, 3) for at in range(len(name) - count + 1)}
    return whole | {word[:-1] for word in whole if word.endswith("s")}


def typing_mistake(word: str, other: str) -> bool:
    """Whether two words differ by one letter: added, left out, another one or swapped with the next.

    Not the first or the last: "Mexicana" and "Mexicanal" are two words.
    """
    start = next((at for at, (one, two) in enumerate(zip(word, other)) if one != two), min(len(word), len(other)))
    rest, own = word[start:], other[start:]
    return start > 0 and word != other and word[-1] == other[-1] and (
        rest[1:] == own[1:] or rest[1:] == own or rest == own[1:]
        or rest[:2] == own[:2][::-1] and rest[2:] == own[2:])


def another_vowel(word: str, other: str) -> bool:
    """Whether two words of at least four letters differ by one vowel only: "masr" and "maser", not "hayah" and "hawyah"."""
    return min(len(word), len(other)) >= 4 and typing_mistake(word, other) and (
        [letter for letter in word if letter not in _VOWELS] == [letter for letter in other if letter not in _VOWELS])


def numbers(name: Sequence[str]) -> tuple[str, ...]:
    return tuple(token for token in name if token.isdigit())


def _letters_in_order(short: str, long: str) -> bool:
    rest = iter(long)
    return all(letter in rest for letter in short)


def _same_word(first: str, second: str) -> bool:
    return first == second or (
        min(len(first), len(second)) >= 3 and (first + "s" == second or second + "s" == first))


def _spelled_alike(first: str, second: str, letters: int = 2) -> bool:
    """"saudia" and "saudi", "masr" and "maser", never "trt" and "tgrt"."""
    short, long = sorted((first, second), key=len)
    if len(short) < 4 or len(long) - len(short) > letters or not _VOWELS & set(short) or short[0] != long[0]:
        return False
    if long.startswith(short):
        return len(short) >= 5
    return short[-1] == long[-1] and _letters_in_order(short, long)


def _short_for(short: str, long: str, generic: Collection[str]) -> bool:
    """"cent" for "central", "geo" for "geographic", "sp" for "sports", but not "tele" for "telekids"."""
    if long in _SHORT_FORMS.get(short, ()):
        return True
    rest = long[len(short):]  # "Telekids" lacks its second word in "Tele"; "Citytv" is only "City"
    return (3 <= len(short) <= 4 and len(rest) >= 2 and long.startswith(short) and bool(_VOWELS & set(short))
            and short not in generic and (rest not in generic or rest in {"tv", "channel"}))


def may_stand_for(short: str, long: str, *, generic: Collection[str]) -> bool:
    """Whether one word may be another, written shorter or slightly differently."""
    return _same_word(short, long) or _spelled_alike(short, long) or _short_for(short, long, generic)


def same_channel(
    name: Sequence[str], guide: Sequence[str], *, generic: Collection[str],
    brands: Collection[str] = (), spare: Collection[str] = (), slack: int = 0,
) -> bool:
    """Whether two token lists name one channel, one of them perhaps shortened.

    ``generic`` words ("news", "sports") prove nothing by being equal.
    ``brands`` are the words of the country's guides: a list's word that is
    among them stands for itself and is not short for another. ``spare`` words
    may be missing on either side, and ``slack`` more words may be shortened;
    both are for callers who also look at what the guide shows.
    """
    name, guide = tuple(name), tuple(guide)
    if not name or not guide or numbers(name) != numbers(guide):
        return False
    size_a, size_b = len(name), len(guide)

    @lru_cache(None)
    def best(i: int, j: int) -> tuple[int, int, int] | None:
        """(equal real words, numbers, shortened words) of the best match from here."""
        if i == size_a and j == size_b:
            return (0, 0, 0)
        found: list[tuple[int, int, int]] = []

        def step(rest: tuple[int, int, int] | None, real: int = 0, number: int = 0, short: int = 0) -> None:
            if rest is not None:
                found.append((rest[0] + real, rest[1] + number, rest[2] + short))

        if i < size_a and j < size_b:
            first, second = name[i], guide[j]
            if _same_word(first, second):
                letters = len(first) + (i + 1 < size_a and name[i + 1].isdigit())  # "TF1"
                step(best(i + 1, j + 1), real=int(letters >= 3 and first not in generic and not first.isdigit()),
                     number=int(first.isdigit()))
            elif first.isalpha() and second.isalpha():
                if _spelled_alike(first, second) or _short_for(second, first, generic) or (
                        first not in brands and _short_for(first, second, generic)):
                    step(best(i + 1, j + 1), short=1)
                for count in (2, 3):
                    whole = "".join(name[i:i + count]) if i + count <= size_a else ""
                    if whole and (whole == second or _spelled_alike(whole, second, 1)):
                        step(best(i + count, j + 1), real=int(whole == second), short=int(whole != second))
                    whole = "".join(guide[j:j + count]) if j + count <= size_b else ""
                    if whole and (whole == first or _spelled_alike(whole, first, 1)):
                        step(best(i + 1, j + count), real=int(whole == first), short=int(whole != first))
                # "CI" for "Channel Island", "RT" for "Russia Today".
                if _initials(second, name[i:i + len(second)]):
                    step(best(i + len(second), j + 1), short=1)
                if first not in brands and _initials(first, guide[j:j + len(first)]):
                    step(best(i + 1, j + len(first)), short=1)
        # A link between two words may be left out, a "+" in front of a number or
        # at the end of the name may not: "Drama+" and "Drama" are two channels.
        if i < size_a and (name[i] in spare or name[i] in _LINKS and _between(name, i)):
            step(best(i + 1, j), 0, 0, 0)
        if j < size_b and (guide[j] in spare or guide[j] in _LINKS and _between(guide, j)):
            step(best(i, j + 1), 0, 0, 0)
        return max(found, key=lambda item: (item[0] + item[1] - item[2], item)) if found else None

    result = best(0, 0)
    best.cache_clear()
    return result is not None and result[0] >= 1 and result[2] <= result[0] + result[1] + slack


def _initials(short: str, words: Sequence[str]) -> bool:
    return (2 <= len(short) <= 4 and len(words) == len(short)
            and all(len(word) > 2 and word.isalpha() for word in words)
            and "".join(word[0] for word in words) == short)


def _between(words: Sequence[str], index: int) -> bool:
    """Whether the link at ``index`` only joins two words: "Crime + Investigation"."""
    if words[index] == "the":
        return True
    return 0 < index < len(words) - 1 and words[index - 1].isalpha() and words[index + 1].isalpha()
