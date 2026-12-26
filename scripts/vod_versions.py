"""Which copy of a movie or show stands for it (docs/VOD_VERSIONS.md).

Providers list a work once per language, picture and upload. A Home row has room
for a dozen or two, so it names every work once.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any

# These mean a cinema recording wherever they stand.
_RECORDED = r"HD[- ]?(?:CAM|TS|TC)|HDAM|CAM[- ]?RIP|TS[- ]?RIP|TELESYNC|TELECINE|PRE[- ]?DVD(?:[- ]?RIP)?"
# These are ordinary words too ("Court Cam" is a show), so a title has to use them as a label.
_RECORDED_LABEL = "CAM|TS|TC"
_YEAR = r"(?:\((?:19|20)\d{2}\)|\s-\s+(?:19|20)\d{2}(?!\d))"


def _word(words: str) -> str:
    """Words by themselves: neither "Scam" nor "Caméra" holds a "CAM"."""
    return rf"(?<![^\W_])(?:{words})(?![^\W_])"


_RECORDED_WORD = re.compile(_word(_RECORDED), re.I)
_RECORDED_CATEGORY = re.compile(_word(f"{_RECORDED}|{_RECORDED_LABEL}"), re.I)
# "(Hindi) (CAM)", "- 2026 | TS", "(2026) CAM". Polish lists write "(2025) Dubbing Kino".
_LABELLED_RECORDED = re.compile(
    rf"(?:[\[(|][^\])|]*|{_YEAR}.*){_word(_RECORDED_LABEL)}|{_YEAR}.*{_word('KINO')}", re.I)
# "EN - CAM - Wicker (2026)", but not the film "Cam - 2018".
_CODED_RECORDED = re.compile(r"\s*(?:[A-Z]{2,4}\s*(?:-\s|\||:)\s*)?CAM\s*[-|:]\s*(?!(?:19|20)\d{2}\s*$)")
_LEADING_CODE = re.compile(r"\s*[A-Z]{2,4}\s*(?:-\s|\||:)\s*")
_PICTURES = tuple((name, re.compile(_word(words), re.I)) for name, words in (
    ("4k", "4K|UHD|2160P"), ("fhd", "FHD|FULL ?HD|1080P"), ("hd", "HD|720P"), ("sd", "SD|480P")))
# The order versions are offered in. A cinema recording always comes last.
_ORDER = {"4k": 0, "fhd": 1, "hd": 2, "sd": 3, "": 3, "cam": 4}


def picture(title: str, category: str | None) -> str:
    """"4k", "fhd", "hd", "sd", "cam", or "" when neither says. The title counts first."""
    category = category or ""
    if (_RECORDED_CATEGORY.search(category) or _RECORDED_WORD.search(title) or _CODED_RECORDED.match(title)
            or _LABELLED_RECORDED.search(_LEADING_CODE.sub("", title, count=1))):
        return "cam"
    return next((name for text in (title, category) for name, words in _PICTURES if words.search(text)), "")


def copy_order(item: Mapping[str, Any], language: str | None = None) -> tuple:
    """Lowest for the copy to show in a row of one language, or in a row for everybody.

    Everybody gets a work in its own language: "PT - Homem-Aranha: Um Novo Dia"
    counts as English too, but carries the Portuguese name. Apps leave cinema
    recordings out of these rows, so one can't stand for a work that has more.
    A copy that only says "multi audio" stands behind the plain one in its language.
    """
    shown = picture(item["title"], (item.get("category") or {}).get("name"))
    wanted, languages = language or item.get("originalLanguage"), item["languages"]
    return (shown == "cam", languages != [wanted] or item.get("moreLanguages", False), wanted not in languages,
            _ORDER[shown], item["contentId"])


def each_work_once(items: Iterable[Mapping[str, Any]],
                   order: Callable[[Mapping[str, Any]], Any] | None = None) -> list:
    """Every work in the place of its first copy, by the first copy itself or the lowest in ``order``."""
    works: dict[str, Any] = {}
    for item in items:
        work = item.get("tmdbId") or item["contentId"]
        if work not in works or order is not None and order(item) < order(works[work]):
            works[work] = item
    return list(works.values())
