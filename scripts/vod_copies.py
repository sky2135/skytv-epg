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
"""
from __future__ import annotations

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


class Title(NamedTuple):
    content_id: str
    category: str  # of one server
    name: str  # as it is looked up
    year: str | None
    picture: str | None  # the provider's own, when it is an official one
    details: Mapping[str, Any]


def identified(details: Mapping[str, Any]) -> bool:
    return str(details.get("matchStatus") or "").startswith("matched_") and bool(details.get("tmdbId"))


def _at_home(details: Mapping[str, Any], languages: Counter[str]) -> bool:
    count = languages[details.get("originalLanguage") or ""]
    return count >= HOME_TITLES and count >= HOME_SHARE * languages.total()


def _name_is_enough(name: str, details: Mapping[str, Any], languages: Counter[str]) -> bool:
    letters = len(name.replace(" ", ""))
    if letters >= LONG_NAME:
        return True
    known = (letters >= SHORT_NAME and " " in name) or int(details.get("voteCount") or 0) >= KNOWN_VOTES
    return known and _at_home(details, languages)


def settle(titles: Iterable[Title]) -> dict[str, dict[str, Any]]:
    """The details to use, by content ID, for titles of one kind from all lists."""
    works: dict[tuple[str, str], dict[str, Mapping[str, Any]]] = defaultdict(dict)
    pictures: dict[str, set[str]] = defaultdict(set)
    languages: dict[str, Counter[str]] = defaultdict(Counter)
    waiting = []
    for title in titles:
        if not identified(title.details):
            if title.name and title.year and not title.details.get("rejectedIdentity"):
                waiting.append(title)
            continue
        work = title.details["tmdbId"]
        if title.name and title.year:
            works[title.name, title.year].setdefault(work, title.details)
        if title.picture and not title.details.get("rejectedIdentity"):  # The picture came with the refused work.
            pictures[title.picture].add(work)
        languages[title.category][title.details.get("originalLanguage") or ""] += 1
    settled = {}
    for title in waiting:
        found = works.get((title.name, title.year), {})
        if len(found) != 1:
            continue
        (work, details), = found.items()
        shown = pictures.get(title.picture or "", set())
        if work in shown or not shown and _name_is_enough(title.name, details, languages[title.category]):
            settled[title.content_id] = dict(details, matchStatus="matched_search", rejectedIdentity=False)
            settled[title.content_id].pop("title", None)  # That is the other copy's (see vod_show_episodes).
    return settled
