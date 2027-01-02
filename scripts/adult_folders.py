"""Which folders of movies and shows say that they are for adults.

Every step that makes or checks the lists asks here. Two of them once had a rule of their own, and a title build
stopped because only one had learned what "Adult Swim" is.
"""
from __future__ import annotations

from functools import lru_cache
import re

try:
    from . import adult_channels
    from .list_language import words
except ImportError:
    import adult_channels
    from list_language import words

# "Adult Swim" is a channel of cartoons and comedies.
SAYS_ADULT = re.compile(r"(?:^|[^a-z0-9])(?:adult(?! swim\b)|xxx|18\+|porn)(?:$|[^a-z0-9])", re.IGNORECASE)

# What lists in other languages write on films for adults. Most of it also means grown-ups in general, so it proves nothing in
# the name of a TV channel (``adult_channels``), but films are sorted into "Взрослые" for one reason only.
_BEGINNINGS = tuple(words(
    "adulto adulti erwachsen volwassen vuxen vuxna voksen voksne aikuis dorosl dospěl dospel felnőtt odrasl yetişkin взросл доросл "
    "възраст одрасл ενηλικ اباحي بزرگسال מבוגר למבוגר erot эрот porno порно πορνο"))
_WHOLE = frozenset(words(
    "adult adults adulte adultes porn pornhub xxx nsfw milf milfs softcore brazzers bangbros xvideos xnxx rritur للكبار سكس سكسي "
    "dewasa वयस्क 成人 成人电影 成人影片 情色 アダルト 성인 성인영화 ผู้ใหญ่ สำหรับผู้ใหญ่ 18禁"))
_TOGETHER = frozenset((("x", "rated"), ("nguoi", "lon"), ("naughty", "america")))
_YOUNG = frozenset(words("young jeune jeunes joven jovenes jovem jovens giovane giovani junge jungen jonge unge unga nuoret młodzi "
                         "mladí genç молодые tineri"))
_FROM_AN_AGE = re.compile(r"(?<![\w+])(?:(?:18|19|20|21)\s?\+|\+\s?(?:18|19|20|21))(?![\w+])|\U0001f51e")


@lru_cache(maxsize=65536)
def says_adult(text: str) -> bool:
    """Whether a folder of movies or a label on one says in any language that they are for adults: "VOD 18+", "Взрослые"."""
    if _FROM_AN_AGE.search(text) or adult_channels.says_adult(text):
        return True
    told = words(text)
    return any(
        (word in _WHOLE or word.startswith(_BEGINNINGS)) and before not in _YOUNG and not (word == "adult" and behind == "swim")
        or (word, behind) in _TOGETHER for before, word, behind in zip(("", *told), told, (*told[1:], "")))
