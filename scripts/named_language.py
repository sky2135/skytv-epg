"""Tell channels apart that share a name but not the language.

India's networks have a channel for each language, and only one word of the name
says which: Republic TV, Republic Bangla, Republic Kannada. When that word is
missing in a guide's name, the guide may still be right, because Nick or National
Geographic is one channel in all languages, but it can also be a neighbour's. So
the name is split here into its language and the rest, and both are compared.

Bangladesh's stations stand in the same folders as the channels of Indian Bengal.
No guide source lists them, and some have a namesake in India: NTV is a Telugu
channel there and News 24 a Hindi one.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence

if __package__:
    from . import shortened_names
else:
    import shortened_names

# The words that say a channel's language. "Global Punjab" is a Punjabi channel.
# English isn't here: a network's channel without a language in its name is often
# the English one ("Republic TV", "Star Sports 1").
_WORDS: Mapping[str, Mapping[str, str]] = {"in": {
    **{language: language for language in "hindi tamil telugu malayalam kannada marathi bhojpuri urdu".split()},
    "bangla": "bengali", "bengali": "bengali", "gujarati": "gujarati", "gujrati": "gujarati", "gujarat": "gujarati",
    "punjabi": "punjabi", "punjab": "punjabi", "odia": "odia", "oriya": "odia",
    "assam": "assamese", "assamese": "assamese",
}}
_LONG_ENOUGH = 5  # to be read inside a longer word: "JUSPunjabi", "Marathibana"

# Every station with a licence in Bangladesh that is or was on air, without TV or
# Television behind the name (Wikipedia, "List of television stations in
# Bangladesh", December 2026), and how lists shorten a few of them.
_BANGLADESH = frozenset(label.replace(" ", "") for label in (
    "btv|btv news|btv world|btv chittagong|btv chattogram|btv national|sangsad|songsad|sangsad bangladesh|atn bangla|"
    "atn news|channel i|ekushey|etv|ntv|rtv|boishakhi|boisakhi|bangla vision|my|mohona|maasranga|channel 9|channel nine|"
    "gtv|gazi|asian|sa|bijoy|deepto|bangla|nagorik|ananda|global|green|channel s|channel 1|channel one|desh|somoy|"
    "somoy news|independent|channel 24|ekattor|jamuna|news 24|dbc|dbc news|star news|nexus|ekhon|islamic|gaan bangla|"
    "duronto|t sports|diganta|csb news|channel 16"
).split("|"))
_TELEVISION = re.compile(r"(?<=\w{4})tv\Z")  # "GlobalTv", but not "NTV"


def languages(market: str, words: Sequence[str], *, joined: bool = False) -> frozenset[str]:
    """The languages that a channel's name says; ``joined`` also reads them inside a longer word."""
    known = _WORDS.get(market, {})
    return frozenset(known[form] for word in words if (form := _form(word, known, joined)))


def without_language(market: str, words: Sequence[str], *, joined: bool = False) -> tuple[str, ...]:
    """The rest of the name. A longer word that holds the language goes whole."""
    known = _WORDS.get(market, {})
    return tuple(word for word in words if not _form(word, known, joined))


def _form(word: str, known: Collection[str], joined: bool) -> str:
    if word in known:
        return word
    return next((form for form in known if joined and _LONG_ENOUGH <= len(form) < len(word)
                 and (word.startswith(form) or word.endswith(form))), "")


def same_network(name: Sequence[str], guide: Sequence[str], *, spare: Collection[str] = ("tv",)) -> bool:
    """Whether two names without their languages are the same.

    "R. Bangla" is Republic Bangla's listing. "Channel" is part of a name when it
    stands in front ("Channel Vision") and says nothing behind it.
    """
    name, guide = (_without_ending(shortened_names.tokens(words)) for words in (name, guide))
    if not name or not guide:
        return name == guide
    if len(guide) == len(name) == 1 and len(guide[0]) == 1 < 4 <= len(name[0]):
        return name[0][0] == guide[0]
    return "".join(name) == "".join(guide) or shortened_names.same_channel(
        name, guide, generic=(), spare=spare, slack=2)


def _without_ending(words: tuple[str, ...]) -> tuple[str, ...]:
    return words[:-1] if len(words) > 1 and words[-1] == "channel" else words


def bangladeshi(words: Sequence[str]) -> bool:
    """Whether a name from a folder of Bengali channels is one of Bangladesh's stations: "NTV", "NTV Bangla", "NTV News"."""
    names = [[word for word in words if word not in said] or words for said in (
        {"bd", "tv", "television"}, {"bd", "tv", "television", "bangla", "news"})]
    return any(name in _BANGLADESH for joined in map("".join, names) for name in (joined, _TELEVISION.sub("", joined)))
