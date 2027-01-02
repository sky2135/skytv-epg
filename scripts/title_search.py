#!/usr/bin/env python3
"""Asks TMDB for the titles of a list that ``title_store`` doesn't know.

To find works is easy: a search gives all that look like a name. Which of them a title means, if any, is weighed here.
Everything that speaks for a work or against it has a number: its year, the language that is usual in the folder, how many
episodes the list has. They were learned from 3,200 titles of our own lists that a store without them did not know
(docs/ANY_PLAYLIST_TITLES.md). That nothing is meant weighs 0, and a work is taken if it is nearly certain.

A list can need tens of thousands of questions. So several are asked at a time, at one pace for all, and no question more
than the doubt needs. TMDB wants no more than about 40 in a second from one key.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import math
from pathlib import Path
import re
import sys
import threading
import time
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_skytvplayer_catalog as app_catalog
from category_language import _script_language
import title_store
from title_store import Found, Named, Title, Usual, Work, article, groups, key
import vod_tmdb

# How much each sign speaks for a work: 2.3 makes it ten times as likely. "in brackets" is a guess, because few titles have that.
WEIGHTS = {
    "movie": {"a name": -0.1, "votes": 0.5, "language": 0.7, "same year": 5.9, "near year": 3.3, "no year": 2.3, "other article": -3.4,
              "a piece": -4.4, "in brackets": -2.3, "short film": -4, "far better known": 2, "poster": 6},
    "series": {"a name": 1.8, "long name": 1.8, "language": 0.6, "same year": 1.7, "other year": -2.5, "other article": -3.1,
               "a piece": -4.4, "in brackets": -2.3, "same episodes": 2.4, "episodes fit": 1.4, "too many episodes": -0.9, "station": 0.6, "poster": 6},
}
SURE, SURE_EARLY = 0.9, 0.97  # enough when nothing is left to ask, and before that
SHORT_FILM, HARDLY_SEEN = 45, 10  # minutes and votes; lists have few that are both
FAR_BETTER = 30  # times the votes
LOOKS, NEAR_LOOKS = 3, 1  # so many works are looked at closely for one title: those of its name, and those that only look like it
WORTH_A_LOOK = 0.05  # chance of a work
TOGETHER = 8  # titles
SILENT = 40  # titles without an answer, one after the other: then TMDB can't be reached, or the time is over

_LETTERS_OF_THEIR_OWN = frozenset(
    "am ar be bg bn el fa gu he hi hy ja ka kk km kn ko lo mk ml mn mr my ne pa ps ru sd si sr ta te th ti uk ur zh".split())
_SAME_LETTERS = ((re.compile("[\u0900-\u097f]"), ("hi", "mr", "ne")),
                 (re.compile("[\u0400-\u04ff]"), ("ru", "uk", "bg", "sr", "mk", "be", "kk", "mn")))  # the usual one first


class Answer(NamedTuple):
    found: Found
    facts: dict[str, Any] | None  # as ``vod_tmdb`` gives them, or nothing if the store has them


@dataclass
class _Candidate:
    """A work that a title can mean, and what is known of it so far."""
    work: Work
    names: defaultdict[str, set[str]] = field(default_factory=lambda: defaultdict(set))  # articles in front of each, by key
    is_known: bool = False  # Everything is known that will be: it stands in the store, or somebody looked at it.
    poster: str = ""
    minutes: int = 0
    facts: dict[str, Any] | None = None
    is_gone: bool = False  # from TMDB

    def add_names(self, names: Iterable[str]) -> None:
        for name in names:
            if spelled := key(name):
                self.names[spelled].add(article(name))


class Clients:
    """A client of TMDB for each thread. They share the pace, the time and the answers of earlier runs."""

    def __init__(self, cache: Path, token: str, api_key: str, *, per_second: float = 20, minutes: float = 60):
        self._pacer = app_catalog._TmdbPacer(per_second)
        self._seconds = 60 * minutes
        self._deadline = time.monotonic() + self._seconds
        self._about = cache, token, api_key
        self._local = threading.local()
        self._lock = threading.Lock()
        self._all: list[vod_tmdb.TmdbClient] = []
        self.without_answer = 0  # titles for which TMDB could not be asked

    def mine(self) -> vod_tmdb.TmdbClient:
        client = getattr(self._local, "client", None)
        if client is None:
            session = app_catalog._PacedTmdbSession(self._pacer, self._deadline)
            client = self._local.client = vod_tmdb.TmdbClient(
                *self._about, max_requests=None, session=session, max_elapsed_seconds=self._seconds)
            with self._lock:
                self._all.append(client)
        return client

    def questions(self) -> int:
        return sum(client.stats["requests"] for client in self._all)

    def close(self) -> None:
        for client in self._all:
            client.session.close()


class Unanswered(Exception):
    """TMDB could not be asked."""


def language_to_ask(name: str, spoken: str | None) -> str:
    """The language in which TMDB shall name the works, so that the one that is meant has the name of the title."""
    letters = _script_language(name)
    if letters:
        return letters
    for letter, languages in _SAME_LETTERS:
        if letter.search(name):
            return spoken if spoken in languages else languages[0]
    return spoken if spoken and spoken not in _LETTERS_OF_THEIR_OWN else "en"  # "Hey Ram" is no name in Tamil letters.


class _Search:
    """The questions for one title."""

    def __init__(self, title: Title, kind: str, spoken: str | None, named: Mapping[str, Sequence[Named]],
                 works: Mapping[str, Work], usual: Usual, client: Any):
        self.title, self.kind, self.spoken, self.works, self.usual, self.client = title, kind, spoken, works, usual, client
        about = title.reading
        self.readings = (about.name, about.year), *about.others, *(((about.second, about.year),) if about.second else ())
        self.where = groups(title)
        self.looks, self.near_looks = LOOKS, NEAR_LOOKS
        self.candidates: dict[str, _Candidate] = {}
        self.order: dict[str, None] = {}  # of the works, as TMDB lists them
        for name, _year in self.readings:
            for known in named.get(key(name), ()):
                candidate = self.candidates.setdefault(known.work.tmdb_id, _Candidate(known.work, is_known=True))
                candidate.names[key(name)].update(known.written)

    def answer(self, sure: float = SURE) -> Answer | None:
        number = self.title.tmdb_id or self.title.reading.tmdb_id
        if number and number not in self.works and (found := self._by_number(number)):
            return found
        questions = self._questions()
        while questions:
            name, year = questions.pop(0)
            self._add(self._asked(self.client.works_named(self.kind, name, year, language_to_ask(name, self.spoken))))
            if found := self._decide(SURE_EARLY if questions else sure):
                return found
        return None

    def _questions(self) -> list[tuple[str, str | None]]:
        """The names to ask for. Of each answer only 20 works come, so the year stands in the first."""
        name, _year = self.readings[0]
        return list(dict.fromkeys((self.readings[0], (name, None), *self.readings[1:])))

    @staticmethod
    def _asked(answer: Any) -> Any:
        if answer is None:
            raise Unanswered
        return answer

    def _by_number(self, number: str) -> Answer | None:
        """The work whose number a list gives a title, if the name or the year agree."""
        candidate = _Candidate(Work(number, None, 0, None))
        self._look(candidate)
        if candidate.facts and (any(key(name) in candidate.names for name, _year in self.readings)
                                or candidate.work.year and candidate.work.year == self.title.reading.year):
            return Answer(Found(candidate.work, "number"), candidate.facts)
        return None

    def _add(self, rows: Sequence[Sequence[Any]]) -> None:
        for number, name, original_name, date, votes, language, *_rest, poster in rows:
            candidate = self.candidates.get(number)
            if candidate is None:
                work = self.works.get(number)
                candidate = self.candidates[number] = _Candidate(
                    work or Work(number, date[:4] or None, votes, language), is_known=work is not None)
            self.order.setdefault(number)
            candidate.poster = poster
            candidate.add_names((name, original_name))

    def _look(self, candidate: _Candidate) -> None:
        """Ask for everything about a work."""
        about = self._asked(self.client.work(self.kind, candidate.work.tmdb_id))
        candidate.is_known = True
        if not about:
            candidate.is_gone = True
            return
        candidate.facts = facts = about["details"]
        candidate.work = title_store.work_of(facts)
        candidate.minutes = facts["runtimeMinutes"] or 0
        candidate.add_names(about["names"])

    def _decide(self, sure: float) -> Answer | None:
        """The work that is nearly certain, after a closer look at as many as it takes."""
        while True:
            chances = self._chances()
            if chances and chances[0][0] >= sure and chances[0][1].is_known:
                return Answer(Found(chances[0][1].work, "search"), chances[0][1].facts)
            likely = next((known for chance, known in chances if chance >= WORTH_A_LOOK and not known.is_known), None)
            if likely and self.looks:
                self.looks -= 1
            elif self.near_looks and (likely := self._near()):
                self.near_looks -= 1
            else:
                return None
            self._look(likely)

    def _near(self) -> _Candidate | None:
        """The next work of about the same year that only looks like the title. It can have the name in another language."""
        year = self.title.reading.year
        return next((candidate for number in self.order if (candidate := self.candidates[number]).facts is None
                     and not self._reading(candidate) and not candidate.is_gone and (
                         not year or candidate.work.year and abs(int(candidate.work.year) - int(year)) <= 1)), None)

    def _reading(self, candidate: _Candidate) -> tuple[str, str | None] | None:
        """The name and the year of a title by which it can mean a work."""
        return next(((name, year) for name, year in self.readings if key(name) in candidate.names), None)

    def _chances(self) -> list[tuple[float, _Candidate]]:
        """How likely the title means each work of its name, the likeliest first."""
        signs = {number: told for number, candidate in self.candidates.items() if (told := self._signs(candidate))}
        if number := self._far_better_known(signs):
            signs[number]["far better known"] = 1
        weights = WEIGHTS[self.kind]
        weighed = [(math.exp(sum(weights[sign] * value for sign, value in told.items())), number) for number, told in signs.items()]
        total = 1 + sum(weight for weight, _number in weighed)
        return [(weight / total, self.candidates[number]) for weight, number in sorted(
            weighed, key=lambda one: (-one[0], int(one[1])))]

    def _far_better_known(self, signs: Mapping[str, Mapping[str, float]]) -> str | None:
        """Of several films of one name and year the one that nearly everybody means: "Trap (2024)" is the one of 3,000 votes."""
        votes = sorted(((self.candidates[number].work.votes, number) for number, told in signs.items() if told["same year"]), reverse=True)
        if self.kind == "movie" and len(votes) > 1 and votes[0][0] >= max(title_store.KNOWN_VOTES, FAR_BETTER * (votes[1][0] + 1)):
            return votes[0][1]
        return None

    def _signs(self, candidate: _Candidate) -> dict[str, float]:
        """What speaks for a work and against it, or nothing if it has no name of the title."""
        if not (reading := self._reading(candidate)):
            return {}
        (name, year), work, title = reading, candidate.work, self.title
        spelled = key(name)
        apart = abs(int(work.year) - int(year)) if year and work.year else None
        signs: dict[str, float] = {
            "a name": 1, "same year": apart == 0, "a piece": spelled != (whole := key(title.reading.name)) and spelled in whole,
            "in brackets": spelled not in whole and spelled == key(title.reading.second),  # It can be a station or an actor.
            "other article": len(spelled) < title_store.LONG and article(name) not in candidate.names[spelled],
            "language": _times(self.usual.share(self.where, work.language), -3, 1),
            "poster": bool(title.picture) and candidate.poster == title.picture}
        if self.kind == "movie":
            return {**signs, "near year": apart in (1, 2), "no year": not year, "votes": math.log10(work.votes + 1),
                    "short film": 0 < candidate.minutes < SHORT_FILM and work.votes < HARDLY_SEEN}
        has, there_are = title.episodes, work.episodes
        is_same = has == there_are >= title_store.FEW_EPISODES
        return {**signs, "other year": bool(year) and apart not in (0, 1), "long name": min(len(spelled), 20) / 10,
                "same episodes": is_same, "episodes fit": not is_same and 0 < 0.3 * there_are <= has <= 1.1 * there_are,
                "too many episodes": has > 1.5 * there_are >= 1.5 * title_store.FEW_EPISODES,
                "station": _times(self.usual.at_home(self.where, work), -2, 2)}


def _times(share: float, least: float, most: float) -> float:
    """1 for ten times as usual, -1 for a tenth of it, and nothing beyond ``least`` and ``most``."""
    return min(most, max(least, math.log10(share or 1e-9)))


def search(titles: Sequence[tuple[Title, str | None]], kind: str, store: title_store.Store, usual: Usual, tmdb: Clients,
           sure: float = SURE) -> list[Answer | None]:
    """What TMDB says about each title. With it stands the language of the copy, if the list tells one.

    ``usual`` is what ``title_store.identify`` learned about the folders. Who knows more about the titles can take a work
    that is less ``sure``.
    """
    named = store.named(kind, {key(name) for title, _spoken in titles for name in title_store._names(title)})
    works = store.works(kind)
    answers: list[Answer | None] = [None] * len(titles)
    alike: defaultdict[str, list[int]] = defaultdict(list)  # They need the same answers, so one thread asks for them.
    for position, (title, _spoken) in enumerate(titles):
        alike[key(title.reading.name)].append(position)
    silent = 0  # so many titles in a row

    def ask(positions: Sequence[int]) -> int:
        nonlocal silent
        without = 0
        for position in positions:
            title, spoken = titles[position]
            try:
                if silent >= SILENT:
                    raise Unanswered
                answers[position] = _Search(title, kind, spoken, named, works, usual, tmdb.mine()).answer(sure)
                silent = 0
            except Unanswered:
                silent += 1
                without += 1
        return without

    with ThreadPoolExecutor(TOGETHER) as pool:
        tmdb.without_answer += sum(pool.map(ask, alike.values()))
    return answers
