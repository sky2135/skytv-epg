"""What a title is about, in its own language, where TMDB has no text in English.

The details of movies and shows are asked for in English. Of works that were
hardly seen abroad TMDB often has no English text: a French documentary, a Danish
comedy, a German thriller made for television. Their pages in the app were empty,
although TMDB has a text in the language of the country.

Whoever watches such a title reads that language. A text in any other language
would tell them nothing, so the page stays without one then. What the server
itself says about a show goes first.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

UNKNOWN = {None, "", "und", "mul"}


def find(works: Iterable[tuple[str, str]], client: Any) -> dict[tuple[str, str], dict[str, str]]:
    """The texts of works by kind and ID. A work with many titles in the lists is asked for before one with few."""
    asked = sorted(Counter(works).items(), key=lambda entry: (-entry[1], entry[0]))
    return {work: texts for work, _titles in asked if (texts := client.texts(*work))}


def choose(texts: Mapping[str, str], languages: Iterable[str | None], original: str | None) -> str | None:
    """The text for one title: in English if there is one after all, else in the language that its viewers read.

    A title in two languages was made in one and brought into the other, with a dub or subtitles. The second is the one
    that counts: a Chinese text about a film with Dutch subtitles is no help. Of a title whose language nobody knows,
    the language of the work is the best guess.
    """
    known = [code for code in languages if code not in UNKNOWN]
    read = [code for code in known if code != original] or [original]
    return next((texts[code] for code in ("en", *read) if code in texts), None)
