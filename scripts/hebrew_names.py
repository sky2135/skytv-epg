"""Tell that "KESHET 12" is "קשת".

Israel's guide names most channels in Hebrew letters. Lists name them in Latin
ones (``HIDABROOT``, ``YAM TIHONI``, ``KNESET``) or translate them (``HOME
PLUS``). Hebrew leaves out most vowels, so its names can't be turned into one
Latin spelling, but into a pattern of all of them: each letter as the Latin
letters for its sound, and any vowels in between.

Words that say what a channel shows are translated (``TURKISH DRAMA 2``). The
word for "channel" and the note "live broadcast" are no part of a name. The
public channels are known by their number too: 12 is Keshet.

A name fits one channel only within Israel; that no second one fits is for the
caller to check. The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from functools import lru_cache

MARKET = "il"
_HEBREW = re.compile("[\u05d0-\u05ea]")
_LAST_FORMS = str.maketrans("ךםןףץ", "כמנפצ")
# How lists write a letter. Alef and Ayin only carry a vowel, unless one stands beside them.
_LETTERS = {
    "א": "[aeiou]+", "ב": "(?:b+|v+|w)", "ג": "(?:g+|dj|j)", "ד": "d+", "ה": "(?:[aeo]?h)?", "ו": "(?:v+|w|[ou]+)",
    "ז": "(?:z+|s)", "ח": "(?:ch|kh|h)", "ט": "tt?h?", "י": "[aeijy]*", "כ": "(?:ck|[ck]h?|k+|q|h)", "ל": "l+", "מ": "m+",
    "נ": "n+", "ס": "(?:s+|c)", "ע": "[aeiou]+", "פ": "(?:ph|p+|f+)", "צ": "(?:t?s|t?z+|c)", "ק": "(?:ck|k+|c+|q)",
    "ר": "r+", "ש": "(?:s[ch]*h?|ch|[tsc]i)", "ת": "tt?h?",
}
_FIRST = {"ב": "b+", "כ": "(?:k+h?|c)", "י": "[eijy]+"}  # "VIVA" isn't "בייבי" (Baby)
_LAST = {"י": "[aeijy]+"}                                    # "YALDUT" isn't "ילדותי" (Yalduti)
_ANY_VOWELS = "[aeiou]*"
# What lists translate; also behind "ה", which is "the".
_MEANS = {
    "בית": "home", "דרמה": "drama", "דרמות": "dramas?", "הודיות": "indian?", "הומור": "humou?r",
    "חינוכית": "edu(?:cation(?:al)?)?", "טורקיות": "turk(?:ish|ey)", "טיולים": "travel", "ילדים": "(?:children|kids)",
    "כוכבים": "stars?", "כלכלה": "(?:economy|business)", "נופש": "(?:leisure|vacation)",
    "ספרדיות": "span(?:ish|ain)", "עולמי": "world(?:wide)?", "קולנוע": "cinema", "קומדיות": "comed(?:y|ies)",
    "קלאסיות": "classics?", "שעשועונים": "game ?shows?",
}
_CHANNEL = frozenset({"ערוץ", "channel", "channell", "ch", "tv", "arutz"})
_LIVE = "שידור.חי"                             # "live broadcast"
_NO_NAME = _CHANNEL | {"שידור", "בשידור", "חי"}
_NUMBER_OF = {"11": "כאן", "12": "קשת", "13": "רשת", "24": "מוסיקה", "33": "מכאן", "99": "כנסת"}
_SPORT = frozenset({"sport", "ספורט"})
_CALLED = {
    ("good", "life", "plus"): ("good", "life"), ("jr",): ("junior",),
    ("nat", "geo"): ("national", "geographic"), ("ng", "wild"): ("national", "geographic", "wild"),
    ("נ", "גיאוגרפיק"): ("נשיונל", "גיאוגרפיק"),
}
_COMPANIES = frozenset({"yes", "hot"})        # sell the channels, and stand in front of some of the names
_COUNTRY = frozenset({"il", "israel"})        # behind some others


def in_hebrew(text: str) -> bool:
    return bool(_HEBREW.search(text))


@lru_cache(maxsize=None)
def _spellings(word: str) -> str:
    """A pattern of how lists may write a word of the guide."""
    if not in_hebrew(word):
        return re.escape(word)
    ways = []
    for form in (word, word[1:]) if word[0] == "ה" and len(word) > 3 else (word,):
        if form in _MEANS:
            ways.append(_MEANS[form])
        letters = form.translate(_LAST_FORMS)
        sounds = []
        for at, letter in enumerate(letters):
            sound = (_FIRST if not at else _LAST if at == len(letters) - 1 else {}).get(letter) or _LETTERS[letter]
            if letter in "אע" and {"י", "ו"} & {*letters[max(at - 1, 0):at + 2]}:
                sound = ""
            sounds.append(sound + _ANY_VOWELS)
        ways.append("".join(sounds) + "h?")
    return f"(?:{'|'.join(ways)})"


def rank(epg_id: str) -> int:
    """Which of a channel's listings to prefer: those with the note "live broadcast" have rounded times."""
    return (_LIVE in epg_id) + in_hebrew(epg_id)


def _name(words: Sequence[str]) -> tuple[str, ...]:
    """A name's own words, with the numbers apart and every channel by one name."""
    name = [part for word in words for part in re.findall(r"\d+|[^\W\d_]+", word) if part not in _NO_NAME]
    for said, called in _CALLED.items():
        for at in range(len(name) - len(said) + 1):
            if tuple(name[at:at + len(said)]) == said:
                name[at:at + len(said)] = called
    if "5" in name and len(name) > 2:
        name = [word for word in name if word not in _SPORT]  # "5LIVE.il", "SPORT 5 LIVE"
    for number, network in _NUMBER_OF.items():
        if name == [number]:
            return (network,)
        if number in name and any(re.fullmatch(_spellings(network), word) or word == network for word in name):
            name.remove(number)
    return tuple(name)


@lru_cache(maxsize=None)
def listed_name(words: tuple[str, ...]) -> tuple[str, ...]:
    """The name of a listing, ready for ``fits``."""
    return _name(words)


@lru_cache(maxsize=None)
def asked_names(words: tuple[str, ...], general: frozenset[str]) -> tuple[tuple[str, ...], ...]:
    """What to look for: a list's name as it stands, then without the company and the country.

    ``general`` are words that are no name alone: "YES KIDS" isn't the
    children's channel. A number needs the word "channel": "YES 3" isn't "ערוץ 3".
    """
    start, end = words[:1] and words[0] in _COMPANIES, words[-1:] and words[-1] in _COUNTRY
    forms = [words, words[1:] if start else (), words[:-1] if end else (), words[1:-1] if start and end else ()]
    return tuple(dict.fromkeys(
        _name(form) for form in forms
        if (own := {*form} - _CHANNEL) and not own <= general
        and (len(own) < len({*form}) or not all(map(str.isdigit, own)))))


def fits(name: Sequence[str], listed: Sequence[str]) -> bool:
    """Whether two names, from ``asked_names`` and ``listed_name``, are the same. The order of the words may differ."""
    if re.fullmatch("".join(map(_spellings, listed)), "".join(name)):
        return bool(name)
    rest = list(listed)
    for word in name:
        match = next((other for other in rest if word == other or re.fullmatch(_spellings(other), word)), None)
        if match is None:
            return False
        rest.remove(match)
    return bool(name) and not rest
