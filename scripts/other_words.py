"""The name of a channel with a word that its country's guide writes another way.

Three habits of provider lists: "TRING HISTORI" in Albania is "Tring.History.al"
in the guide source, "AXN ADRIA" in Serbia is "AXN.rs" there, because a
country's guide lists the edition that it gets, and "CANAL DECASA" is
"Decasa.es".

A word is translated between English and the country's own language only.
"Discovery Familia" and "Spectrum Noticias" are channels of their own in the
United States, next to the English ones.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence

_SPANISH = {"y": "and", "historia": "history", "accion": "action", "comedia": "comedy", "familia": "family", "musica": "music"}
_LATIN = ("es", "mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do")
_IN_ENGLISH: Mapping[str, Mapping[str, str]] = {
    "al": {"histori": "history", "aksion": "action", "komedi": "comedy", "familja": "family", "muzik": "music"},
    "de": {"und": "and", "geschichte": "history", "musik": "music"},
    "dk": {"og": "and", "historie": "history", "musik": "music"},
    "fr": {"et": "and", "histoire": "history", "famille": "family", "musique": "music"},
    "hr": {"i": "and", "historija": "history", "akcija": "action", "komedija": "comedy", "muzika": "music"},
    "it": {"e": "and", "storia": "history", "azione": "action", "commedia": "comedy", "musica": "music"},
    "nl": {"en": "and", "geschiedenis": "history", "muziek": "music"},
    "no": {"og": "and", "historie": "history", "musikk": "music"},
    "pl": {"i": "and", "historia": "history", "akcja": "action", "komedia": "comedy", "rodzina": "family", "muzyka": "music"},
    "pt": {"e": "and", "historia": "history", "acao": "action", "comedia": "comedy", "familia": "family", "musica": "music"},
    "se": {"och": "and", "historia": "history", "musik": "music"},
    "tr": {"ve": "and", "tarih": "history", "aksiyon": "action", "komedi": "comedy", "aile": "family", "muzik": "music",
           "spor": "sport", "haber": "news"},
    **dict.fromkeys(_LATIN, _SPANISH),
}
_IN_ENGLISH = {**_IN_ENGLISH, "at": _IN_ENGLISH["de"], "ch": _IN_ENGLISH["de"], "be": _IN_ENGLISH["fr"],
               "br": _IN_ENGLISH["pt"], "rs": _IN_ENGLISH["hr"], "ba": _IN_ENGLISH["hr"]}
_INTERNATIONAL = frozenset({"international", "internacional", "internationale", "internazionale", "internasional"})

# Without Turkey, whose networks have channels of their own for Europe: "KANAL D EU" is Euro D.
_EUROPE = frozenset(
    "al at ba be bg by ch cis cy cz de dk ee es fi fr ge gr hr hu ie is it lt lu lv md me mk mt nl no pl pt ro rs ru se "
    "si sk ua uk".split())
_LATIN_AMERICA = frozenset((*_LATIN[1:], "bo", "gt", "hn", "py", "ve"))
REGIONS: Mapping[str, frozenset[str]] = {
    **dict.fromkeys(("europe", "european", "eu", "europa"), _EUROPE),
    **dict.fromkeys(("ce", "cee"), frozenset("al ba bg cis cz ee hr hu lt lv md me mk pl ro rs ru si sk ua".split())),
    "adria": frozenset({"rs", "hr", "ba", "si", "mk", "me"}),
    **dict.fromkeys(("nordic", "nordics", "scandinavia", "scandinavian"), frozenset({"se", "no", "dk", "fi", "is"})),
    **dict.fromkeys(("baltic", "baltics"), frozenset({"lt", "lv", "ee"})),
    "benelux": frozenset({"be", "nl", "lu"}),
    **dict.fromkeys(("asia", "asie", "apac"), frozenset("cn hk id jp kr mn my ph sg th tw vn".split())),
    **dict.fromkeys(("latam", "latinoamerica"), _LATIN_AMERICA),
    "panregional": _LATIN_AMERICA | _EUROPE,
    **dict.fromkeys(("mena", "arabia"), frozenset({"ae"})),
    **dict.fromkeys(("africa", "afrique"), frozenset("ci gh ke mg mu mw mz ng re sn tz ug za zm zw".split())),
}
# One word in several spellings: "DD ODIYA" is "DD.ODIA.in", and "CNBC BAZAR" "CNBC.Bajar.in".
_SPELLINGS: Mapping[str, tuple[frozenset[str], ...]] = {"in": (
    frozenset({"odia", "odiya", "oriya", "odisha", "orissa"}), frozenset({"bangla", "bengali"}),
    frozenset({"gujarati", "gujrati", "gujarat", "gujrat"}), frozenset({"bazaar", "bazar", "bajar"}))}
_ALL_OVER_EUROPE = frozenset({"mtv"})  # also a channel of its own there, beside the country's
_NO_NAME = frozenset({"channel", "canal", "kanal", "network"})
_CHANNEL = {"canal": frozenset((*_LATIN, "pt", "br", "us", "ca")), "kanal": frozenset({"tr", "de", "se", "dk", "no"})}


def variants(market: str, words: Sequence[str]) -> Iterator[tuple[str, ...]]:
    """What the country's guide may call the channel instead, most likely first."""
    words = tuple(words)
    spoken = _IN_ENGLISH.get(market, {})
    for at, word in enumerate(words):
        if market in REGIONS.get(word, ()) and len(words) > 1 and not (
                REGIONS[word] is _EUROPE and _ALL_OVER_EUROPE.issuperset(words[:at] + words[at + 1:])):
            yield words[:at] + words[at + 1:]
        for spellings in _SPELLINGS.get(market, ()):
            if word in spellings and len(words) > 1:
                yield from ((*words[:at], other, *words[at + 1:]) for other in sorted(spellings - {word}))
        if not any(len(other) > 2 and other.isalpha() and other not in _NO_NAME for other in words[:at] + words[at + 1:]):
            continue  # "HISTORY CHANNEL" isn't Turkey's Tarih TV
        others = _INTERNATIONAL - {word} if word in _INTERNATIONAL else (
            *filter(None, (spoken.get(word),)), *(own for own, english in spoken.items() if english == word))
        for other in others:
            yield (*words[:at], other, *words[at + 1:])
    if market in _CHANNEL.get(words[0] if words else "", ()) and len("".join(words[1:])) > 3:
        yield words[1:]
