"""The movies and shows of our own lists that no other step finds, looked for as in anybody's list.

Each step before this one knows one reason why a lookup fails. What is still open then is read like a title of a list
that nobody has seen (``title_reading``), and ``title_search`` weighs the works that TMDB has under its name by all that
the list tells: the year, the languages of its folder, how many episodes there are. On 2 January 2027 some 13,000 titles
of our three lists were open, and about one of 15 has a work at TMDB.

The other steps have found nearly all that TMDB has. So a work that only the name speaks for is a namesake more often here
than in anybody's list, and one in a language that is strange in the folder is left out: "Por (2024)" between Albanian
films is not the Tamil one.

The questions have a pace and a time of their own. What they don't get to waits for the next build, and TMDB's answers
are kept, so a few builds go through all of them once.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
import time
from typing import Any, NamedTuple

from title_reading import Habits, Place, read
import title_search
from title_store import KNOWN_VOTES, LONG, SHORT, USUAL, Title, Usual, Work, groups, key, work_of
from vod_copies import identified

PER_SECOND, MINUTES = 30, 6  # for one kind


class _NoStore:
    """Instead of a ``title_store``: a title whose work stands elsewhere in our lists was found before (see vod_copies)."""

    def named(self, _kind: str, _keys: Iterable[str]) -> Mapping[str, Any]:
        return {}

    def works(self, _kind: str) -> Mapping[str, Any]:
        return {}


class Found(NamedTuple):
    title: Any
    details: dict[str, Any]  # of its work
    is_part: bool  # of that: a season or an episode


def _is_expected(title: Title, work: Work, usual: Usual) -> bool:
    """Whether a work can stand in the folder of a title."""
    letters = len(key(title.reading.name))
    return usual.allows(groups(title), work, 0 if letters >= LONG else USUAL[letters < SHORT, work.votes >= KNOWN_VOTES])


def find(kind: str, titles: Iterable[Any], unknown: Mapping[str, Any], client: Any) -> list[Found]:
    """Those of the ``unknown`` titles, by content ID, of which TMDB has a work that is nearly certain.

    ``titles`` are all of a kind (see vod_title_names.Title), from which the habits of each list are learned.
    """
    if not unknown or not (getattr(client, "token", "") or getattr(client, "api_key", "")):
        return []
    started = time.monotonic()
    of_server: dict[str, list[Any]] = defaultdict(list)
    for title in titles:
        of_server[title.server].append(title)
    tmdb = title_search.Clients(client.cache_dir.parent, client.token, client.api_key, per_second=PER_SECOND, minutes=MINUTES)
    found = []
    try:
        for listed in of_server.values():
            habits, usual, asked = Habits([title.title for title in listed]), Usual(), []
            for title in listed:
                if identified(title.details):
                    usual.add(groups(Title(read(title.title, habits, kind=kind), title.folder)), work_of(title.details))
                elif title := unknown.get(title.content_id):
                    reading = read(title.title, habits, kind=kind)
                    number = None if title.details.get("rejectedIdentity") else title.tmdb_id
                    if not reading.is_part:
                        asked.append((title, Title(reading, title.folder, title.picture, number,
                                                   title.episodes.total if title.episodes else 0)))
            answers = title_search.search([(entry, title.language) for title, entry in asked], kind, _NoStore(), usual, tmdb)
            found.extend(Found(title, answer.facts, entry.reading.place != Place())
                         for (title, entry), answer in zip(asked, answers, strict=True)
                         if answer and _is_expected(entry, answer.found.work, usual))
    finally:
        client.stats["requests"] += (questions := tmdb.questions())
        client.max_requests += questions  # and what the other steps may ask is as before.
        client.max_elapsed_seconds += time.monotonic() - started
        tmdb.close()
    return found
