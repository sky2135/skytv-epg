"""Tell whether the guide ID that a provider gave a channel names that channel.

Many providers file a channel under the ID of a guide they once used: "GR - OTE
SPORT 1HD" under "CosmoteSport1.gr", "IT - SKY CIELO" under "Cielo.it". When the
provider sends no programmes for it, another source often has the same guide. A
provider's ID can be wrong, so its name has to agree with the channel's. But it
is a second witness, and the two may differ more than a name and a listing that
are found by chance. Six differences are harmless:

1. nothing but general words: "TV 2", "KANAL 5" and "MY SPORTS 1" prove nothing
   for a listing, but here both witnesses write the same. One of them may leave
   out "TV" or "channel";
2. the first channel without its number: "TVM 1" and "TVM";
3. a word that the list writes otherwise for three or more channels of the
   country, ``learn_habits``: "OTE" where its IDs say Cosmote, "V" for Viasat,
   Sky in front of what Sky sells in Italy;
4. one word that is misspelled, or that lost its beginning to the label: "SKY
   CRIM", "TRACE CARRIBEAN", "RO - MANIA TV";
5. initials: "ID" for Investigation Discovery;
6. more words in the ID, when no listing of the country has the shorter name:
   "BBC EARTH" for "SonyBBCEarth.in".

More words in the *name* are never harmless by themselves: "AAJ TAK TEZ" is not
Aaj Tak, and "ZING EU" is another edition. The country is for the caller to compare.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Sequence

if __package__:
    from . import provider_list_profile as profile
else:
    import provider_list_profile as profile

Words = tuple[str, ...]
# (country, words only the name has, words only the ID has instead)
Habit = tuple[str, Words, Words]

_TV_WORDS = profile._TV_WORDS | {"canal"}
_CHANNELS_FOR_A_HABIT = 3


def without_country(words: Sequence[str], market: str) -> Words:
    """The words without the country they are about: "SIGMA CYPRUS", "NICKTOONS SCANDINAVIA" in Sweden.

    Its languages stay, and so do names that make another channel: "COLORS
    TAMIL" is not Colors, and "REPUBLIC BHARAT" not Republic TV.
    """
    def says_nothing(word: str) -> bool:
        return market in profile._AREA_WORDS.get(word, ()) or profile.known_markets(word) == (market,) and (
            len(word) < 4 or word in profile._LANDS)
    return tuple(word for word in words if not says_nothing(word)) or tuple(words)


def _apart(name: Sequence[str], guide: Sequence[str]) -> tuple[Words, Words, int]:
    """(words only in the name, words only in the ID, how many they share)."""
    mine, listed = Counter(name), Counter(guide)
    return (tuple(sorted((mine - listed).elements())), tuple(sorted((listed - mine).elements())),
            sum((mine & listed).values()))


def _harmless(words: Iterable[str]) -> bool:
    """No number, no other edition's mark: "EU", "+", "west", a language."""
    return not any(
        word.isdigit() or word in profile._ELSEWHERE or word in {"plus", "pacific"} or profile.known_markets(word)
        for word in words)


def learn_habits(pairs: Iterable[tuple[str, Sequence[str], Sequence[str]]]) -> frozenset[Habit]:
    """What a list always writes otherwise than its IDs, from (country, name, ID) of its channels."""
    guides: dict[Habit, set[Words]] = defaultdict(set)
    for market, name, guide in pairs:
        guide = without_country(guide, market)
        mine, listed, shared = _apart(without_country(name, market), guide)
        if shared and (mine or listed) and _harmless(mine + listed):
            guides[market, mine, listed].add(guide)
    return frozenset(habit for habit, found in guides.items() if len(found) >= _CHANNELS_FOR_A_HABIT)


def _same_but_for_tv(name: Words, guide: Words) -> bool:
    """"ONE TV" and "One", but not "KANAL 5" and "TV 5"."""
    bare, listed = (tuple(word for word in words if word not in _TV_WORDS) for words in (name, guide))
    return bool(bare) and "".join(bare) == "".join(listed) and (bare == name or listed == guide)


def _single_letters(word: str) -> str:
    return "".join(letter for index, letter in enumerate(word) if word[index - 1:index] != letter)


def _misspelled(first: str, second: str) -> bool:
    """One letter wrong, missing or doubled in a longer word: "crim" and "crime", "carribean"."""
    short, long = sorted((first, second), key=len)
    if len(long) < 5 or {first, second} & profile.GENERIC_WORDS or not (first + second).isalpha():
        return False
    return _single_letters(first) == _single_letters(second) or (
        sum(a != b for a, b in zip(short, long)) == 1 if len(short) == len(long)
        else any(long[:index] + long[index + 1:] == short for index in range(len(long))))


def _initials(name: Words, guide: Words) -> bool:
    letters = [word for word in guide if word.isalpha()]
    return len(letters) > 1 and any(
        "".join(word[0] for word in letters) == word and [*filter(str.isdigit, name)] == [*filter(str.isdigit, guide)]
        and len(name) == len(guide) - len(letters) + 1 for word in name)


def _says_more(name: Words, guide: Words) -> bool:
    """"ctv prince" within "ctv prince albert", but not "abc" within "abc news live"."""
    rest = iter(guide)
    more = _apart(name, guide)[1]
    return (all(word in rest for word in name) and _harmless(more) and not profile.GENERIC_WORDS.issuperset(more)
            and any(len(word) > 2 and word.isalpha() and word not in profile.GENERIC_WORDS for word in name))


def same_channel(
    name: Sequence[str], guide: Sequence[str], market: str, *,
    label: str = "", habits: Collection[Habit] = (), listed: bool = False,
) -> bool:
    """Whether the ID's words name the channel, both split by ``shortened_names.tokens``.

    ``label`` is what stands in front of the name, and ``listed`` says that the
    country has a listing with the name's very words, so a longer one is not it.
    """
    whole = tuple(guide)
    name, guide = without_country(name, market), without_country(guide, market)
    if not name or not guide:
        return False
    if "".join(name) in {"".join(guide), "".join(whole)} or _same_but_for_tv(name, guide):
        return True
    if label and f"{label}{''.join(name)}".replace(" ", "") == "".join(whole):
        return True
    mine, theirs, shared = _apart(name, guide)
    if shared and {mine, theirs} == {(), ("1",)} or (market, mine, theirs) in habits and shared:
        return True
    if len(mine) == len(theirs) == 1 and len(name) == len(guide) and _misspelled(*mine, *theirs):
        return True
    return _initials(name, guide) or not listed and _says_more(name, guide)
