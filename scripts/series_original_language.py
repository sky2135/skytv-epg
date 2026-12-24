"""Shows made in English that a provider list gives no language for.

A show without a language label is taken to be in the language it was made in.
TMDB says which one, but only for a show it could identify. For the rest this
module looks for proof that a show was made in English, in what the lists say
about themselves:

* **Its country label.** "The Office (UK)", "She-Hulk (US)", "The Traitors US".
* **Its name.** Every identified show of that name was made in English:
  "NF - Stranger Things" beside "EN - Stranger Things".
* **Its folder.** Most of the folder's unlabelled shows are identified, and
  nearly all of those were made in English: "ENGLISH | BBC", "BBC iPlayer".

Nothing counts as proof for a show whose title, title code or folder names
another language. Whatever is left stays unknown. Most shows without a language
are Indian, Pakistani, African or Balkan ones TMDB does not know, so unknown on
its own never means English, and neither does an "ENGLISH | NETFLIX" folder:
providers file Korean, Turkish and Hindi shows there too.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from build_vod_catalogs import LANGUAGE_NAMES
from category_language import _COUNTRY_LANGUAGE, _MARKET_TAGS, _fold, _tag_kind, _tokens
from vod_tmdb import _loose_title_key, _title_and_year

# A folder TMDB hardly knows ("SRS - AFRICA [AF]", "EXPRESS TV") holds local
# shows, however English the few identified ones or their namesakes are.
FOLDER_IDENTIFIED_SHARE = 0.75
# Shares are counted as (English + 1) / (identified + 2), so three English shows
# do not make an English folder but nine do.
FOLDER_ENGLISH_SHARE = 0.9
# A name is no proof among shows that are rarely English: an Urdu "Gentleman"
# must not take the language of the English one.
NAMESAKE_ENGLISH_SHARE = 0.3

_ENGLISH_COUNTRY = re.compile(r"U\.?S\.?A?\.?|U\.?K\.?|GB|AUS?|NZ")
_WRAPPED_COUNTRY = re.compile(r"[(\[{]\s*([A-Za-z.]{2,6})\s*[)\]}]")
_BARE_COUNTRY = re.compile(rf"\s({_ENGLISH_COUNTRY.pattern})\s*$")
_BRACKETS = re.compile(r"\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}")
_SEASON = re.compile(r"\b(?:season\s*\d{1,3}|s\d{1,3})\b", re.I)


def _countries(title: str) -> list[str]:
    """Country labels of a title: every bracketed one, or capitals at its end."""
    labels = _WRAPPED_COUNTRY.findall(title)
    bare = _BARE_COUNTRY.search(_BRACKETS.sub(" ", title))
    if bare and title != title.upper():
        labels.append(bare.group(1))
    return labels


def _is_english_tag(token: str) -> bool | None:
    """Whether a folder tag means English; None when it names no language or country."""
    if token in _MARKET_TAGS:
        return None if _MARKET_TAGS[token] is None else _MARKET_TAGS[token] == "en"
    if token in {"en", "eng"} or _COUNTRY_LANGUAGE.get(token) == "en":
        return True
    return None if _tag_kind(token) == "other" else False


def names_another_language(title: str, folder: str) -> bool:
    """Whether the provider says anything that points away from English."""
    if any(char.isalpha() and "LATIN" not in unicodedata.name(char, "") for char in title):
        return True
    words = _fold(folder)
    if any(code != "en" and re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", words)
           for name, code in LANGUAGE_NAMES.items()):
        return True
    if any(_is_english_tag(token) is False for token, _where in _tokens(folder)):
        return True
    return any(_COUNTRY_LANGUAGE.get(label.casefold(), "en") != "en" for label in _countries(title))


def _name(title: str) -> tuple[str, str | None]:
    """A title without its code, labels, season or articles, and the year it shows."""
    cleaned, year = _title_and_year({"title": title}, cleanup=True, kind="series")
    return _loose_title_key(_SEASON.sub(" ", _BRACKETS.sub(" ", cleaned))), year


class EnglishOriginals:
    """The proof provider lists hold, gathered in one pass."""

    def __init__(self, unlabelled: Iterable[tuple[str, str, str | None]],
                 identified: Iterable[tuple[str, str, str | None]]):
        """``unlabelled``: title, folder and verified original language (None when
        nobody could identify the show) of each show without a language label.
        ``identified``: title, original language and release date of each
        identified show, with or without a label, from any list."""
        self.folders: dict[str, list[int]] = {}
        for _title, folder, original in unlabelled:
            counts = self.folders.setdefault(folder, [0, 0, 0])
            counts[0] += original == "en"
            counts[1] += original is not None
            counts[2] += 1
        self.names: dict[str, set[tuple[str, str]]] = {}
        for title, original, released in identified:
            self.names.setdefault(_name(title)[0], set()).add((original, (released or "")[:4]))

    def proof(self, title: str, folder: str, released: str | None = None) -> str | None:
        """"country", "folder" or "name" when the show was made in English."""
        if names_another_language(title, folder):
            return None
        if any(_ENGLISH_COUNTRY.fullmatch(label.upper()) for label in _countries(title)):
            return "country"
        english, identified, total = self.folders.get(folder, (0, 0, 0))
        share = (english + 1) / (identified + 2)
        if identified < FOLDER_IDENTIFIED_SHARE * total or share < NAMESAKE_ENGLISH_SHARE:
            return None
        if share >= FOLDER_ENGLISH_SHARE:
            return "folder"
        name, year = _name(title)
        works = self.names.get(name, set())
        if not works or any(original != "en" for original, _year in works):
            return None
        year = year or (released or "")[:4]
        if year:  # Another year is another show, unless release dates differ by one.
            return "name" if any(known and abs(int(known) - int(year)) <= 1 for _original, known in works) else None
        return "name" if len(name) >= 4 else None
