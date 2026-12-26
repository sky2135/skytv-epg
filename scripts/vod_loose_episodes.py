"""Episodes that a provider sells one by one, as movies.

"The Kapil Sharma Show (2020) Season 2 - Episode 161" and "Indian Idol 12.S12E01"
stand among the movies, where no lookup can find them: 254 titles of one server on
25 December 2026. So do the weekly evenings of a show that are called by their day,
"WWE.NXT.2020.08.05". The show itself is identified in some list. Its description says
what such a title is, its adult mark whom it is for, and its picture stands where the
server has none. Nothing else of the show goes to the episode: its ID is another work's
among the movies, and its date is not the episode's.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

try:
    from .vod_copies import identified
    from .vod_official_aliases import exact_display_key
except ImportError:
    from vod_copies import identified
    from vod_official_aliases import exact_display_key

# "S12E01", "Season 2 - Episode 161" and "- Ep167". "Star Wars Episode 4" is a film.
_EPISODE = re.compile(
    r"^(.+?)[\W_]*(?:\bS\d{1,2}[\s.]*E\d{1,4}|\bseason\s*\d{1,2}\b.*?\bepisode\s*\d{1,4}|\s[-–]\s*ep\s*\d{1,4})\b", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
# "WWE.NXT.2020.08.05", "WWE SmackDown - 2025-08-01", "WWE Main Event 7th August 2025".
_DAY = re.compile(
    r"^(.+?)[\W_]+(?:(?:19|20)\d\d[\W_]\d\d?[\W_]\d\d?|\d\d?[\W_]\d\d?[\W_](?:20)?\d\d"
    rf"|\d\d?(?:st|nd|rd|th)?[\W_]+{_MONTH}(?:[\W_]+(?:19|20)\d\d)?)(?:[\W_]+yt)?[\W_]*$", re.I)
# One evening with a day can be an event of its own. So many of one name are a show's.
DAYS = 3
_YEAR = re.compile(r"\s*\((?:19|20)\d{2}\)?$")
_SEASON = re.compile(r"\s+\d{1,2}$")
OF_SHOW = ("overview", "adult", "posterUrl", "backdropUrl")


class Title(NamedTuple):
    """One title of a list, with the name to look up."""
    content_id: str
    name: str
    details: Mapping[str, Any]


def show_names(title: str) -> tuple[str, ...]:
    """What the show of an episode can be called: "Indian Idol 12.S12E01" is one of "Indian Idol"."""
    match = _EPISODE.match(title)
    if match is None:
        return ()
    name = _YEAR.sub("", match[1])
    return tuple(dict.fromkeys(key for value in (name, _SEASON.sub("", name)) if (key := exact_display_key(value))))


def _called_by_day(title: str) -> str:
    """The show of an episode that is called by its day, or nothing."""
    match = _DAY.match(title)
    return exact_display_key(match[1]) if match else ""


def settle(movies: Iterable[Title], shows: Iterable[Title]) -> dict[str, dict[str, Any]]:
    """The details of loose episodes with the description, the adult mark and the pictures of their show, by content ID.

    Both are the titles of all lists.
    """
    works: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for show in shows:
        if identified(show.details) and show.details.get("overview"):
            works[exact_display_key(show.name)][show.details["tmdbId"]] = {
                key: show.details.get(key) for key in OF_SHOW}
    movies = [movie for movie in movies if not identified(movie.details)]
    days = Counter(_called_by_day(name) for name in {movie.name for movie in movies})
    settled = {}
    for movie in movies:
        by_day = _called_by_day(movie.name)
        for name in show_names(movie.name) or ((by_day,) if days[by_day] >= DAYS else ()):
            if len(works.get(name, ())) == 1:  # Two shows of one name say nothing.
                settled[movie.content_id] = dict(movie.details, ofShow=next(iter(works[name].values())))
                break
    return settled
