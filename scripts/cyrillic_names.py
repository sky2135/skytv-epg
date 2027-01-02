"""Tell that "PERVIY KANAL" is "Первый канал".

Guides for Russia, Belarus and Ukraine write names in Cyrillic letters. Lists
write the same names in Latin ones, each in its own way: ``KINOSERIJA``,
``KINOSERIYA``, ``RIJIY`` for "Рыжий", or with letters that only look alike,
``HTB`` for "НТВ" and ``PEH TB`` for "РЕН ТВ". So both sides are reduced to how
they sound, without what every spelling does differently: double letters, the
signs that make a consonant soft, and the short "i" in front of a vowel.

Two names that sound alike are the same channel only within one country, and
only when no other channel there sounds like them; that is for the caller to
check. The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from functools import lru_cache
from itertools import product, zip_longest

_SOUNDS = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "ґ": "g", "д": "d", "е": "e", "ё": "e", "є": "ie", "ж": "z", "з": "z",
    "и": "i", "і": "i", "ї": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ў": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "",
    "ы": "i", "ь": "", "э": "e", "ю": "iu", "я": "ia", "ј": "i", "љ": "l", "њ": "n", "ћ": "ch", "ђ": "d", "џ": "dz",
})
# Macedonia, Serbia and Bulgaria in Latin letters: as they write them themselves, without marks, and as English does.
_IN_LATIN = tuple(str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "з": "z", "и": "i", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ъ": "a", "ь": "",
    "ј": "j", "љ": "lj", "њ": "nj", "џ": "dz", "ѓ": "gj", "ќ": "kj", "ђ": "dj", "ѕ": "dz", **others})
    for others in (
        {"ж": "z", "ч": "c", "ш": "s", "ц": "c", "ћ": "c", "й": "i", "щ": "st", "ю": "iu", "я": "ia"},
        {"ж": "zh", "ч": "ch", "ш": "sh", "ц": "ts", "ћ": "ch", "й": "y", "щ": "sht", "ю": "yu", "я": "ya"}))
_ALSO_WRITTEN = {"телевизия": "tv", "телевизија": "tv", "фемили": "family"}
_LOOK_ALIKE = str.maketrans("abcehkmoptxy", "авсенкмортху")
_ONLY_LOOK_ALIKE = re.compile(r"\d*[abcehkmoptxy][abcehkmoptxy\d]*")
_CYRILLIC = re.compile("[\u0400-\u04ff]")
# How Latin letters are read. Several readings are all tried, each for the whole name.
_LETTERS = (("shch", "sh"), ("sch", "sh"), ("kh", "h"), ("zh", "z"), ("ph", "f"), ("ck", "k"), ("tz", "ts"),
            ("w", "v"), ("q", "k"), ("x", "ks"), ("y", "i"))
_CH = ("ch", "h")                # "KUHNYA", "KUCHNIA": "Кухня"
_C = ("ts", "k", "s")            # "PYATNICA", "MATCHBOEC"
_J = ("i", "z")                  # "MOJA", "JIVI TV": "Моя", "Живи"
# Words that lists translate.
_TRANSLATED = {"channel": "kanal", "football": "futbol", "russia": "rossia", "russian": "ruski", "saint": "sankt"}
# What lists write, and what the guides call the channel.
_CALLED_TODAY = (
    # Viasat's channels in Russia were TV1000, ViP and Viasat; all are viju since March 2023.
    (r"(?:viasat )?(?:tv|тв) ?1000", "viju tv1000"),
    (r"(?:viasat )?(?:tv|тв) ?1000 (?:action|экшн)", "viju tv1000 action"),
    (r"(?:viasat )?(?:tv|тв) ?1000 (?:russkoe|russkoje|russkoye|русское)(?: ?(?:kino|кино))?", "viju tv1000 русское"),
    (r"viasat (explore|history|nature)", r"viju \1"),
    (r"viasat sport", "viju plus sport"),
    (r"(?:tv ?1000|vip|viju) (comedy|megahit|serial)", r"viju plus \1"),
    (r"(?:tv ?1000|vip|viju) (?:premiere|premium)", "viju plus premiere"),
    # Channels with two names
    (r"(?:rossi[jy]?a|russia|россия) ?[kк]", "культура"),
    (r"твц|tvc", "тв центр"),
    (r"tvci", "тв центр международный"),
    (r"russian music ?box", "music box russia"),
    (r"channel one", "первый канал"),
    (r"(?:channel one|первый канал) (?:eurasia|evraziya|евразия)", "первый канал евразия"),
    (r"rt", "russia today"),
    (r"rt doc", "rt д"),
    (r"da ?vinci", "da vinci learning"),
)


# Behind the name of what Ukraine gets from elsewhere: "FX.Украина,.Литва,.СНГ.[EU].ua", "HGTV.Pan.Regional.[EU].ua".
_MADE_FOR = frozenset(
    "европа europe восточная cee украина ukraine литва снг балтия и pan regional global north".split())
_LATER = re.compile(r"\([+-]\d+\)")  # "TLC.Pan.Regional.(-2).[EU].ua"
_IN_UKRAINIAN = re.compile(r"\((?:на\.укр\.|для\.Украины)\)")


def without_region(words: Sequence[str]) -> tuple[str, ...]:
    """"Discovery Восточная Европа" without whom it is made for."""
    kept = len(words)
    while kept > 1 and words[kept - 1] in _MADE_FOR:
        kept -= 1
    return tuple(words[:kept])


def comes_later(epg_id: str) -> bool:
    return bool(_LATER.search(epg_id))


def says_ukrainian(epg_id: str) -> bool:
    return bool(_IN_UKRAINIAN.search(epg_id))


def in_cyrillic(text: str) -> bool:
    return bool(_CYRILLIC.search(text))


def in_latin(words: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """A name of the Balkans in Latin letters: "Наша ТВ" is "Nasa TV" and "Nasha TV"; () for one without Cyrillic ones."""
    if not any(map(in_cyrillic, words)):
        return ()
    return tuple(dict.fromkeys(
        tuple(_ALSO_WRITTEN.get(word, word.translate(letters)) for word in words) for letters in _IN_LATIN))


def _folded(text: str) -> str:
    """What is left when each spelling's own habits are taken away."""
    text = re.sub(r"(\D)\1+", r"\1", text)
    text = re.sub(r"i(?=[aeou])", "", text)
    text = re.sub(r"(?<=[ae])u", "v", text)  # "AUTO", "EUROKINO"
    return re.sub(r"(\D)\1+", r"\1", text)


@lru_cache(maxsize=None)
def _readings(word: str) -> tuple[str, ...]:
    """The word for each way to read c, ch and j; always in the same order."""
    if _CYRILLIC.search(word):
        return (word.translate(_SOUNDS),) * (len(_CH) * len(_C) * len(_J))
    word = _TRANSLATED.get(word, word)
    for letters, sound in _LETTERS:
        word = word.replace(letters, sound)
    return tuple(
        re.sub("ch|c|j", lambda found: {"ch": ch, "c": c, "j": j}[found.group()], word)
        for ch, c, j in product(_CH, _C, _J))


def sounds(words: Sequence[str]) -> frozenset[str]:
    """How a name in lower-case words may sound, written together: "RUSSKIJROMAN" is "Русский роман"."""
    found = set()
    for spelled in {tuple(words), tuple(
            word.translate(_LOOK_ALIKE) if _ONLY_LOOK_ALIKE.fullmatch(word) else word for word in words)}:
        found.update(_folded("".join(parts)) for parts in zip(*map(_readings, spelled)))
    return frozenset(found)


def one_letter_off(sound: str, other: str) -> bool:
    """Whether two long names differ by one letter: added, left out or another one. A number must be the same."""
    if min(len(sound), len(other)) < 9 or abs(len(sound) - len(other)) > 1:
        return False
    start = next((at for at, (one, two) in enumerate(zip_longest(sound, other)) if one != two), None)
    if start is None:
        return False
    rests = (sound[start:], other[start:])
    return (rests[0][len(rests[0]) >= len(rests[1]):] == rests[1][len(rests[1]) >= len(rests[0]):]
            and not any(rest[:1].isdigit() for rest in rests))


def present_name(words: Sequence[str]) -> tuple[str, ...]:
    """The name in the guides of a channel that lists call by its old or its second name, or ()."""
    said = " ".join(words)
    for pattern, name in _CALLED_TODAY:
        if match := re.fullmatch(pattern, said):
            return tuple(match.expand(name).split())
    return ()
