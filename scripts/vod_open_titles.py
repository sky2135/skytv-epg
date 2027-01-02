"""The movies and shows of our own lists that no other step finds, looked for as in anybody's list.

Each step before this one knows one reason why a lookup fails. What is still open then is read like a title of a list
that nobody has seen (``title_reading``), and ``title_search`` weighs the works that TMDB has under its name by all that
the list tells: the year, the languages of its folder, how many episodes there are. On 2 January 2027 some 13,000 titles
of our three lists were open, and about one of 15 has a work at TMDB.

The other steps have found nearly all that TMDB has. So a work that only the name speaks for is a namesake more often here
than in anybody's list. One in a language that is strange in the folder is left out: "Por (2024)" between Albanian films is
not the Tamil one. In a language that is only rare there, a work needs more than its name.

A show that a lookup by name alone found can be a namesake, too. Some are looked at again: those that few people know and
that have another number of episodes than the server. "Chernobyl" was a Russian series of twelve, and the server has the
five of the famous one.

The questions have a pace and a time of their own. What they don't get to waits for the next build, and TMDB's answers
are kept, so a few builds go through all of them once.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
import time
from typing import Any, NamedTuple

from title_reading import Habits, Place, read
import title_search
from title_store import BARELY_BEGUN, KNOWN_VOTES, LONG, SHORT, USUAL, Title, Usual, Work, groups, key, work_of
from vod_copies import identified

PER_SECOND, MINUTES = 30, 9  # for one kind
SURE = {"movie": title_search.SURE, "series": 0.95}  # Among the less certain shows nearly half were wrong here.
# A language is rare in a folder that has the usual one more than twice as often.
RARE = 0.5
# So much of a folder has to have its work at TMDB, and the number of episodes may be so far off, where a language is rare.
MOSTLY, ABOUT = 0.6, 0.25
# A show that fewer people voted for can be a namesake, if the server has so many episodes, and by this share more or fewer.
LITTLE_KNOWN, ENOUGH_EPISODES, OTHER = 200, 4, 0.1
# The other one has as many, to this share. Then it may be less certain, but not far less known.
AS_MANY, LIKELY, TIMES_KNOWN = 0.05, 0.7, 20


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


class _Folders:
    """What a list tells of its folders: the languages that are usual there, and how many of the titles have a work."""

    def __init__(self) -> None:
        self.usual = Usual()
        self._identified: Counter[str] = Counter()
        self._titles: Counter[str] = Counter()

    def add(self, title: Title, work: Work | None) -> None:
        for folder in ("", title.folder):  # "" is the whole list.
            self._titles[folder] += 1
            self._identified[folder] += work is not None
        if work:
            self.usual.add(groups(title), work)

    def share(self, folder: str) -> float:
        """How much of a folder has its work at TMDB. The fewer titles it has, the more the whole list counts."""
        whole = self._identified[""] / self._titles[""]
        return (self._identified[folder] + Usual.WEIGHT * whole) / (self._titles[folder] + Usual.WEIGHT)

    def expect(self, kind: str, title: Title, work: Work) -> bool:
        """Whether a work that has the name of a title can stand in its folder."""
        where, letters = groups(title), len(key(title.reading.name))
        if not self.usual.allows(where, work, 0 if letters >= LONG else USUAL[letters < SHORT, work.votes >= KNOWN_VOTES]):
            return False
        most = max((self.usual.share(where, language) for language in self.usual.whole), default=0)
        if self.usual.share(where, work.language) >= RARE * most:
            return True
        if kind == "series" and title.episodes:
            there_are = work.episodes or 0
            return abs(title.episodes - there_are) <= ABOUT * there_are or (
                there_are <= BARELY_BEGUN and self.share(title.folder) >= MOSTLY)
        year = title.reading.year
        is_near = not (year and work.year) or abs(int(year) - int(work.year)) <= 1
        return is_near and self.share(title.folder) >= MOSTLY


def _can_be_another(title: Title, details: Mapping[str, Any]) -> bool:
    """Whether a show that was found by its name alone is perhaps a namesake of the one on the server."""
    there_are = details.get("episodeCount") or 0
    return (details.get("matchStatus") == "matched_search" and (details.get("voteCount") or 0) < LITTLE_KNOWN
            and not title.reading.year and title.episodes >= ENOUGH_EPISODES
            and abs(title.episodes - there_are) > max(1, OTHER * there_are))


def _is_the_other(title: Title, details: Mapping[str, Any], work: Work) -> bool:
    """Whether the server has the episodes of this show, and not those of the one that the title has."""
    return (work.tmdb_id != details["tmdbId"] and abs(title.episodes - (work.episodes or 0)) <= AS_MANY * (work.episodes or 0)
            and TIMES_KNOWN * (work.votes + 1) >= (details.get("voteCount") or 0))


def find(kind: str, titles: Iterable[Any], unknown: Mapping[str, Any], client: Any) -> list[Found]:
    """The works of ``unknown`` titles, by content ID, where TMDB has one that is nearly certain, and of shows that had a namesake.

    ``titles`` are all of a kind (see vod_title_names.Title), from which the habits of each list are learned.
    """
    if not (getattr(client, "token", "") or getattr(client, "api_key", "")):
        return []
    started = time.monotonic()
    of_server: dict[str, list[Any]] = defaultdict(list)
    for title in titles:
        of_server[title.server].append(title)
    tmdb = title_search.Clients(client.cache_dir.parent, client.token, client.api_key, per_second=PER_SECOND, minutes=MINUTES)
    found = []
    try:
        for listed in of_server.values():
            habits, folders = Habits([title.title for title in listed]), _Folders()
            opened, doubtful = [], []
            for title in listed:
                title = unknown.get(title.content_id, title)
                is_known, reading = identified(title.details), read(title.title, habits, kind=kind)
                if title.year and not reading.year and title.year not in title.title:  # The server tells it beside the name.
                    reading = reading._replace(year=title.year)
                number = None if is_known or title.details.get("rejectedIdentity") else title.tmdb_id
                entry = Title(reading, title.folder, None if is_known else title.picture, number,
                              title.episodes.total if title.episodes else 0)
                folders.add(entry, work_of(title.details) if is_known else None)
                if reading.is_part or title.is_adult:
                    continue
                if title.content_id in unknown:
                    opened.append((title, entry))
                elif is_known and kind == "series" and _can_be_another(entry, title.details):
                    doubtful.append((title, entry))
            for asked, sure in (opened, SURE[kind]), (doubtful, LIKELY):
                answers = title_search.search([(entry, title.language) for title, entry in asked], kind, _NoStore(), folders.usual,
                                              tmdb, sure)
                found.extend(
                    Found(title, answer.facts, entry.reading.place != Place())
                    for (title, entry), answer in zip(asked, answers, strict=True) if answer and (
                        _is_the_other(entry, title.details, answer.found.work) if asked is doubtful
                        else folders.expect(kind, entry, answer.found.work)))
    finally:
        client.stats["requests"] += (questions := tmdb.questions())
        client.max_requests += questions  # and what the other steps may ask is as before.
        client.max_elapsed_seconds += time.monotonic() - started
        tmdb.close()
    return found
