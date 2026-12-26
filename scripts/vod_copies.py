"""Copies of a movie or show that is already identified elsewhere in the lists.

A provider lists one movie many times: once for every language, picture quality
and streaming service, and every server has its own copies. Each copy is looked
up on its own, and some fail or wait for weeks: "PL - Kung Fu Panda 4 (2024) AI"
had no picture and no description beside twenty copies that had both.

The same name and the same year as an identified title settle most of them, and
nothing is looked up. A name alone can be another work ("Gold (2022)" is a
Tamil film and an American one), so three more things must agree:

* all identified titles of that name and year are the same work;
* the copy doesn't carry the picture of another work;
* works in that language are at home in the copy's category, which is learned
  from what is identified in it, never from its name.

A short name also needs a work that enough people know, and a long one says
enough without the category. The work's own picture settles it alone. Where
something doesn't agree the copy waits for its own lookup, as before.

Providers also write a name in their own way: "Gods Crooked Lines", "Ironman",
"مسلسل القبضاي مدبلج" for a show that TMDB calls "القبضاي", or the year in which
a film reached their country. A title that has no copy of its own name and year is
compared once more by the letters of its name. A year that is one off, or none at
all, only counts when the lists know a single work of that name in any year.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

# A language is at home in a category when so many of its identified titles, and
# at least so large a share of them, are works made in it.
HOME_TITLES = 3
HOME_SHARE = 0.05
# Letters of a name that is anybody's ("Blue", "Our Law") and of one that is hardly used twice.
SHORT_NAME = 9
LONG_NAME = 15
# So many voters must know the work with a short name.
KNOWN_VOTES = 50
# A folder speaks one language when so large a share of its identified titles is in it.
ONE_LANGUAGE = 0.6
# Arabic and Hebrew write few vowels, so a name of six letters says as much as one of nine.
ABJAD, WITHOUT_VOWELS = re.compile("[\u0590-\u06ff]"), 1.5


class Title(NamedTuple):
    content_id: str
    category: str  # of one server
    name: str  # as it is looked up
    year: str | None
    picture: str | None  # the provider's own, when it is an official one
    details: Mapping[str, Any]
    spelled: frozenset[tuple[str, ...]] = frozenset()  # the words of its names, the same however they are written


def identified(details: Mapping[str, Any]) -> bool:
    return str(details.get("matchStatus") or "").startswith("matched_") and bool(details.get("tmdbId"))


def _at_home(details: Mapping[str, Any], languages: Counter[str]) -> bool:
    count = languages[details.get("originalLanguage") or ""]
    return count >= HOME_TITLES and count >= HOME_SHARE * languages.total()


def name_is_enough(names: Iterable[tuple[str, ...]], year: str | None, details: Mapping[str, Any], languages: Counter[str],
                   is_of_year: bool) -> bool:
    """Whether a name says enough for a work that nothing else proves.

    ``names`` are the words of the name as it can be written, and ``languages`` what the folder's titles are in.
    """
    words = min(names, key=lambda words: len("".join(words)), default=("",))
    letters = len("".join(words)) * (WITHOUT_VOWELS if ABJAD.search(words[0]) else 1)
    is_long, is_short = letters >= LONG_NAME, letters < SHORT_NAME or len(words) < 2
    is_known = int(details.get("voteCount") or 0) >= KNOWN_VOTES
    speaks_only = _speaks_only(details.get("originalLanguage"), languages)
    if is_of_year:
        return is_long or speaks_only or (is_known or not is_short) and _at_home(details, languages)
    # In another year any work of that name can be meant, also one that no list has.
    if not year and letters < SHORT_NAME:
        return False
    return (is_known or is_long) and (bool(year) and is_long or _at_home(details, languages)) or (
        speaks_only and not is_short)


def _speaks_only(language: str | None, languages: Counter[str]) -> bool:
    """Whether a folder holds little but works in one language. English is no sign, as every folder has English works."""
    return language not in (None, "en") and languages[language] >= max(HOME_TITLES, ONE_LANGUAGE * languages.total())


def settle(titles: Iterable[Title]) -> dict[str, dict[str, Any]]:
    """The details to use, by content ID, for titles of one kind from all lists."""
    works: dict[tuple[str, str], dict[str, Mapping[str, Any]]] = defaultdict(dict)
    spelled: dict[str, dict[str, Mapping[str, Any]]] = defaultdict(dict)
    pictures: dict[str, set[str]] = defaultdict(set)
    languages: dict[str, Counter[str]] = defaultdict(Counter)
    waiting = []
    for title in titles:
        if not identified(title.details):
            if title.name and not title.details.get("rejectedIdentity"):
                waiting.append(title)
            continue
        work = title.details["tmdbId"]
        if title.name and title.year:
            works[title.name, title.year].setdefault(work, title.details)
        if not title.details.get("adult"):  # Nothing gets behind the parental lock by a freer reading.
            for words in title.spelled:
                spelled["".join(words)].setdefault(work, title.details)
        if title.picture and not title.details.get("rejectedIdentity"):  # The picture came with the refused work.
            pictures[title.picture].add(work)
        languages[title.category][title.details.get("originalLanguage") or ""] += 1
    settled = {}
    for title in waiting:
        of_year = title.year and works.get((title.name, title.year))
        found = of_year or _spelled_otherwise(
            {work: details for words in title.spelled for work, details in spelled.get("".join(words), {}).items()}, title.year)
        if len(found) != 1:
            continue
        (work, details), = found.items()
        shown = pictures.get(title.picture or "", set())
        is_of_year = bool(of_year) or title.year == str(details.get("releaseDate") or "")[:4]
        if work in shown or not shown and name_is_enough(
                title.spelled or [tuple(title.name.split())], title.year, details, languages[title.category], is_of_year):
            settled[title.content_id] = dict(details, matchStatus="matched_search", rejectedIdentity=False)
            settled[title.content_id].pop("title", None)  # That is the other copy's (see vod_show_episodes).
    return settled


def _spelled_otherwise(named: Mapping[str, Mapping[str, Any]], year: str | None) -> Mapping[str, Mapping[str, Any]]:
    """Those of the works of one name that a title can be: of its year, or the only one if that is unknown or one off."""
    if not year:
        return named
    released = {work: str(details.get("releaseDate") or "")[:4] for work, details in named.items()}
    of_year = {work: named[work] for work, came_out in released.items() if came_out == year}
    if of_year or len(named) != 1:
        return of_year
    (came_out,) = released.values()
    return named if came_out.isdigit() and abs(int(came_out) - int(year)) == 1 else {}
