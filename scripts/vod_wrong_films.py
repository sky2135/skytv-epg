"""Movies whose file holds another film than the one that they show.

A provider looks its movies up by name, and of two films with one name it takes the wrong one now
and then. It writes the year of that one behind the title and its ID beside it, so our own lookup can
only agree. On 26 December 2026 the "Parasite (2004)" of one server showed a horror film of 93 minutes,
while its file runs for 132, like the Korean film of 2019. "The Odyssey (2026)" of another showed the
film with Matt Damon. Its file runs for 86 minutes, like a cheap one of that name.

It also takes a better known film whose name only holds the one that it looks for, and calls the title after
that one. On 27 December 2026 "Avengers: Doomsday (2024)" of one server held "Doomsday" of 2008, and its "Doctor
Strange (2016)" the Tamil film "Doctor". An app shows all titles of a film on one card, so such a file stood among
the copies of the other film.

Most files that are longer or shorter than their film are another cut of it, so the length alone proves
nothing. A shorter file needs more proof than a longer one. Five things do:

- Servers have many files in common, equal to a few seconds. When another title has the same name and the
  same file, and shows a film of that length, both hold that film.
- The same goes for another title whose name stands within this one, or begins with it: "Mission: Impossible"
  and "Mission: Impossible - Fallout". The title takes the name of that film as well. When the file is not far
  from the film that is shown, the other one must also be from the time of the title or of the file, and the
  title must have no word that the other name lacks.
- In a folder of Indian films one from elsewhere is in doubt from the start: "TM - Black" is no French film.
  An Indian film of that name replaces it when it is about as long as the file.
- Elsewhere another film needs the very same name and the same length to the minute. By chance that is so for
  one title in thirty, mostly with a film that nobody knows. So it must be of about the title's year, or be
  known well enough.
- Our lookup can be wrong and the server right. "The Witch (2015)" of one server is the known film, which TMDB
  dates 2016, and the lookup took a Russian one from 2015. The server's own ID and the length say so.

A film that came out after the server got the file can't be in it. When the length doesn't fit either, the title
loses the details of that film, even if nothing tells which one it holds.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from datetime import date, timedelta
from functools import lru_cache
from itertools import combinations
from typing import Any, NamedTuple

try:
    from .category_language import title_code
    from .vod_copies import HOME_SHARE, HOME_TITLES, identified
    from .vod_file_lengths import LOOSE_MINUTES, File, _fits, _is_exact, _letters, _NoAnswer
    from .vod_first_days import _words
    from .vod_indian_films import _SUBTITLE, COUNTRIES, INDIAN, Film, Films, IndianFolders, Title, _existed, _only, listed
    from .vod_tmdb import _empty, _loose_title_key, _title_and_year
    from .vod_versions import picture
except ImportError:
    from category_language import title_code
    from vod_copies import HOME_SHARE, HOME_TITLES, identified
    from vod_file_lengths import LOOSE_MINUTES, File, _fits, _is_exact, _letters, _NoAnswer
    from vod_first_days import _words
    from vod_indian_films import _SUBTITLE, COUNTRIES, INDIAN, Film, Films, IndianFolders, Title, _existed, _only, listed
    from vod_tmdb import _empty, _loose_title_key, _title_and_year
    from vod_versions import picture

# A file that is nearer than this to the running time of its film, in minutes or as a share of it, says
# nothing: TMDB is often a few minutes off. Up to the second distance most files are another cut.
OFF, FAR = (6, 0.08), (8, 0.12)
# A cut of a film, a television film without its breaks or a copy that runs faster can be so much shorter than TMDB says.
SHORTER = (8, 0.2)
# Another film must be so much nearer to the length of the file, and less so when it is in the language of an
# Indian folder and the one that is shown is not.
NEARER, NEARER_AT_HOME = 1 / 3, 2 / 3
# Votes of films that people know. One with fewer than the first number has the name and the length by
# chance, one with the second can stand against a film that is nearly as long as the file, and TMDB has its
# first day right. One with the third is on every server.
SOME_VOTES, MORE_VOTES, MANY_VOTES = 10, 50, 100
# A server gets most films within so many days of their first showing, others within a year, and a film is recorded in a
# cinema within so many.
NEW_FILM, RECENT_FILM, IN_CINEMAS = timedelta(days=180), timedelta(days=365), timedelta(days=365)
# The file of an Indian film can be so much shorter than TMDB says, when no other one has the name.
CUT_SHARE = 0.1
# In "Choose Love" the viewer chooses what happens. TMDB counts 130 minutes, and one viewing takes about 77.
INTERACTIVE = frozenset({"956502"})
# Words and numbers that are no name when nothing else stands beside them.
NO_NAME = frozenset(
    "a an and das de del der die el et ii iii il in la las le les los of on the to und y chapter film movie part".split())


class _Film(NamedTuple):
    tmdb_id: str
    language: str | None
    released: str | None
    minutes: int | None
    votes: int

    @classmethod
    def of(cls, details: Mapping[str, Any]) -> _Film:
        return cls(details["tmdbId"], details.get("originalLanguage"), details.get("releaseDate"),
                   details.get("runtimeMinutes"), details.get("voteCount") or 0)

    def is_off(self, length: float, limits: tuple[float, float]) -> bool:
        """Whether a file is further from the running time than these minutes and this share of it."""
        return not self.minutes or abs(length - self.minutes) > max(limits[0], limits[1] * self.minutes)

    def is_nearer(self, length: float, shown: _Film, share: float) -> bool:
        """Whether a file goes with this film much better than with the one that is shown."""
        return bool(self.minutes) and (
            not shown.minutes or abs(length - self.minutes) <= share * abs(length - shown.minutes))


def _is_from(film: Film | _Film, title: Title, years: int = 0) -> bool:
    """Whether a film came out in the title's year, or so many years before or after it."""
    return bool(film.released and title.year) and abs(int(film.released[:4]) - int(title.year)) <= years


def _was_new(film: _Film, title: Title, limit: timedelta = NEW_FILM) -> bool:
    """Whether a film was new when the server got the title."""
    return bool(film.released and title.added) and (
        date.fromisoformat(title.added[:10]) - date.fromisoformat(film.released) <= limit)


def _was_out(film: Film | _Film, title: Title) -> bool:
    """Whether a film can be in the file of a title by the day on which it came out."""
    if not film.released or not title.added:
        return True
    age = date.fromisoformat(title.added[:10]) - date.fromisoformat(film.released)
    # What was recorded in a cinema is new: "Hexed (2026) [CAM]" is not the film of 1993.
    return _existed(film, title) and (age <= IN_CINEMAS or picture(title.title, None) != "cam")


def _out_by_then(title: Title, others: Iterable[Title]) -> dict[_Film, Title]:
    """Other titles by the film that they show, as far as it was out when the server got this title."""
    films = {other.details["tmdbId"]: other for other in others}
    return {film: other for other in films.values() if _was_out(film := _Film.of(other.details), title)}


def _is_stranger(language: str | None, languages: Collection[str] | None) -> bool:
    """Whether a film is in none of the languages of an Indian folder. Other folders have no ``languages``."""
    return bool(languages) and language not in languages


def _names_within(name: str) -> Iterator[str]:
    """The names that stand within this one: "Avengers" and "Doomsday" within "Avengers: Doomsday"."""
    words = _words(name)
    for first, last in combinations(range(len(words) + 1), 2):
        if last - first < len(words) and not all(word in NO_NAME or word.isdigit() for word in words[first:last]):
            yield "".join(words[first:last])


def _beginnings(name: str) -> Iterator[str]:
    """The names with which this one begins: "Mission: Impossible" for "Mission: Impossible - Fallout"."""
    return (_letters(name[:found.start()]) for found in _SUBTITLE.finditer(name))


def _says_more(title: Title, other: Title) -> bool:
    """Whether a title has words that the name of the other one lacks, apart from an article: the "2" of "Baaghi 2"."""
    return (_loose_title_key(title.name) != _loose_title_key(other.name)
            and not _letters(other.name).startswith(_letters(title.name)))


def _renamed(title: Title, other: Title) -> str:
    """A title under the name of the film that another one shows: "EN - Doomsday (2008)"."""
    year = (other.details.get("releaseDate") or "")[:4] or other.year
    own = re.search(rf"\b{re.escape(other.name)}\b", title.name, re.IGNORECASE)  # The other one can be in capitals.
    called = own[0] if own else other.name
    front, name, behind = title.title.partition(title.name)
    if not name:
        return f"{called} ({year})" if year else called
    return f"{front}{called}{behind.replace(title.year, year, 1) if title.year and year else behind}"


class _SameFiles:
    """The titles whose file is as long as the film that they show, by their name and that length.

    Lengths are kept in tenths of a minute. Those of one file can differ by one.
    """

    def __init__(self):
        self.films: set[str] = set()
        self._called: dict[tuple[str, int], dict[str, Title]] = defaultdict(dict)
        self._beginning: dict[tuple[str, int], dict[str, Title]] = defaultdict(dict)

    def add(self, title: Title, length: float) -> None:
        film, tenths = title.details["tmdbId"], round(10 * length)
        self.films.add(film)
        self._called[_letters(title.name), tenths].setdefault(film, title)
        for name in _beginnings(title.name):
            self._beginning[name, tenths].setdefault(film, title)

    def called(self, title: Title, length: float) -> list[Title]:
        """One title for each film that this file has under the same name."""
        return self._found(self._called, [_letters(title.name)], length, 1)

    def called_in_part(self, title: Title, length: float, apart: int) -> list[Title]:
        """The same for the names that stand within that of the title, and for those that begin with it."""
        return [*self._found(self._called, _names_within(title.name), length, apart),
                *self._found(self._beginning, [_letters(title.name)], length, apart)]

    @staticmethod
    def _found(titles: Mapping[tuple[str, int], Mapping[str, Title]], names: Iterable[str], length: float,
               apart: int) -> list[Title]:
        tenths = round(10 * length)
        return [title for name in names if name for near in range(tenths - apart, tenths + apart + 1)
                for title in titles.get((name, near), {}).values()]


class _Finder:
    """Finds the film that a file holds among those with the name of its title."""

    def __init__(self, titles: Sequence[Title], files: Mapping[str, File], client: Any):
        self._client, self._folders, self._same = client, IndianFolders(titles), _SameFiles()
        films = listed(client, self._folders.languages)
        self._indian = None if films is None else Films(films)
        self._languages: dict[str, Counter[str]] = defaultdict(Counter)
        for title in titles:
            if identified(title.details):
                self._languages[title.folder][title.details.get("originalLanguage")] += 1
        for title in titles:
            length = files[title.content_id].minutes if title.content_id in files else None
            if length and identified(title.details) and not title.details.get("adult") and self._is_proof(title, length):
                self._same.add(title, length)
        self._answer = lru_cache(maxsize=None)(self._ask)

    def _is_proof(self, title: Title, length: float) -> bool:
        """Whether a title surely shows the film in its file."""
        minutes, language = title.details.get("runtimeMinutes"), title.details.get("originalLanguage")
        # A film from elsewhere in an Indian folder has that length by chance now and then.
        is_doubtful = self._folders.languages_of(title) and language not in INDIAN
        return _fits(length, minutes) and (not is_doubtful or _is_exact(length, minutes))

    def _ask(self, tmdb_id: str) -> Mapping[str, Any]:
        """What TMDB says about a film: nothing when it has deleted it."""
        answer = self._client.film(tmdb_id)
        if answer is None:
            raise _NoAnswer
        return answer

    def find(self, title: Title, length: float, own: str | None = None) -> Mapping[str, Any] | None:
        """The details of the film in the file of a title, or None when it can be the one that the title shows.

        ``own`` is the ID that the server sends with it.
        """
        if not identified(title.details):
            same = _out_by_then(title, self._same.called(title, length))
            film, *others = same or [None]
            if not film:
                # While its lookup waits, the film that the server names stands for the one that it would show.
                named = own and self._same.called_in_part(title, length, 1) and self._answer(own).get("details")
                if not named or named.get("adult") or _fits(length, named.get("runtimeMinutes")):
                    return None
                return self._called_in_part(title, _Film.of(named), length)
            # "Laila-Majnu (1979)" can be the film of 1976, and that of 2018 is seven minutes longer than the file.
            is_later = film.released and title.year and film.released[:4] > title.year
            is_unclear = others or is_later and abs(length - film.minutes) > LOOSE_MINUTES
            return None if is_unclear else same[film].details
        shown = _Film.of(title.details)
        if own not in (None, shown.tmdb_id) and (film := self._own_film(title, shown, length, own)):
            return film
        if title.details.get("adult") or _fits(length, shown.minutes) or shown.tmdb_id in INTERACTIVE:
            return None
        same = self._in_same_file(title, shown, length, self._same.called(title, length))
        if not same and (details := self._called_in_part(title, shown, length)):
            return details
        film, languages = None, self._folders.languages_of(title)
        if _is_stranger(shown.language, languages):
            if same and self._is_at_home(_Film.of(same.details), title):
                return same.details
            film = self._indian_film(title, shown, length, languages)
        film = film or self._known_film(title, shown, length)
        return self._answer(film.tmdb_id)["details"] if film else same and same.details

    def _in_same_file(self, title: Title, shown: _Film, length: float, others: Iterable[Title]) -> Title | None:
        """The one of these titles with the same file that shows the film in it."""
        same, is_shown_at_home = _out_by_then(title, others), self._is_at_home(shown, title)
        films = []
        for film in same:
            is_at_home = self._is_at_home(film, title)
            # A Tamil film in a Tamil folder is right, and the French one that the other title shows is not.
            if (is_at_home or self._is_english(title) or not is_shown_at_home) and film.is_nearer(
                    length, shown, NEARER_AT_HOME if is_at_home and not is_shown_at_home else NEARER):
                films.append(film)
        exact = [film for film in films if _is_exact(length, film.minutes)]
        film, *others = (films if len(films) == 1 else exact) or [None]
        return same[film] if film and not others else None

    def _called_in_part(self, title: Title, shown: _Film, length: float) -> Mapping[str, Any] | None:
        """The details and the name of a title with the same file, whose name stands within that of this one or begins with it.

        Names of one or two words stand within many others, so this needs more than the same name does.
        """
        languages, was_out = self._folders.languages_of(title), _was_out(shown, title)
        if was_out and not shown.minutes and (not languages or shown.language in INDIAN):
            return None  # Nothing speaks against the film that is shown.
        other = self._in_same_file(title, shown, length, self._same.called_in_part(title, length, apart=0 if was_out else 1))
        if not other:
            return None
        film = _Film.of(other.details)
        is_at_home, is_indian = self._is_at_home(film, title), bool(languages) and film.language in INDIAN
        # By chance it is mostly a film that nobody knows.
        is_due = film.votes >= SOME_VOTES or _is_from(film, title, 1) or _was_new(film, title) or is_at_home or is_indian
        if was_out and not (is_indian and shown.language not in INDIAN):
            is_new = _was_new(film, title, RECENT_FILM)
            if not shown.is_off(length, FAR):
                # TMDB is a little wrong about many films: "Dream House (2011)" runs for 92 minutes, like "House" of 1985,
                # and not for 84. So there an equal length is mostly chance, and the words of the title count.
                is_due = (_is_from(film, title, 2) or is_new) and not _says_more(title, other)
            if self._can_be_cut(shown, length):
                is_due = is_due and (is_new or _is_from(film, title, 1))
        return dict(other.details, title=_renamed(title, other)) if is_due else None

    def _can_be_cut(self, shown: _Film, length: float) -> bool:
        """Whether a file can hold the film that is shown although it is shorter.

        A longer one can't, and neither can one of a film that another file has at the length that TMDB says.
        """
        return not shown.is_off(length, SHORTER) and length < shown.minutes and shown.tmdb_id not in self._same.films

    def _own_film(self, title: Title, shown: _Film, length: float, own: str) -> Mapping[str, Any] | None:
        """The film of this name that the server means, where our lookup took another one.

        Either hardly anybody knows that one, or it doesn't go with the file and the server's does.
        """
        is_misfit = not _fits(length, shown.minutes)
        details = self._answer(own).get("details") if is_misfit or shown.votes <= SOME_VOTES else None
        film = _Film.of(details) if details else None
        if not film or not film.minutes or not _is_exact(length, film.minutes) or not _was_out(film, title):
            return None
        languages, indian = self._languages[title.folder], self._folders.languages_of(title) or ()
        if shown.language in indian and film.language not in indian:
            return None  # An Indian film in its own folder is right.
        if is_misfit:
            is_due = (not (film.released and title.year) or _is_from(film, title, 2)) and (
                # One that nobody knows has the name and the length by chance now and then.
                film.votes >= SOME_VOTES or _is_from(film, title) or film.language in indian)
        else:
            # A film in a language that is more usual in the folder than that of the other one is right, too.
            is_due = film.votes >= MANY_VOTES and _is_from(film, title, 1) and (
                languages[film.language] >= languages[shown.language])
        return details if is_due and self._is_called(title, film, details.get("originalTitle") or "") else None

    def _is_called(self, title: Title, film: _Film, original: str) -> bool:
        """Whether a film has the name of the title in any language."""
        name = _letters(title.name)
        if _letters(original) == name:
            return True
        if (work := self._client.work("movie", film.tmdb_id)) is None:
            raise _NoAnswer
        return name in map(_letters, work.get("names", ()))

    def _films(self, tmdb_ids: Iterable[str]) -> list[_Film]:
        return [_Film.of(answer["details"]) for tmdb_id in tmdb_ids if (answer := self._answer(tmdb_id))]

    def _indian_film(self, title: Title, shown: _Film, length: float, languages: Collection[str]) -> _Film | None:
        """The film in an Indian folder that was taken for one from elsewhere."""
        if self._indian is None:
            raise _NoAnswer
        named = self._films(dict.fromkeys(
            film.tmdb_id for film in self._indian.named(title.name)
            if film.tmdb_id != shown.tmdb_id and _existed(film, title)))
        if not named:
            return None
        is_neighbour = shown.language in INDIAN or not COUNTRIES.isdisjoint(
            self._answer(shown.tmdb_id).get("countries", ()))
        ranked = defaultdict(list)
        for film in named:
            ranked[_rank(film, title, shown, length, film.language in languages, is_neighbour)].append(film)
        ranked.pop(None, None)
        film, *others = ranked[min(ranked)] if ranked else [None]
        if film is None and not is_neighbour and shown.minutes and shown.is_off(length, FAR):
            # Another cut of the only film that has the name in a language of the folder.
            film, *others = [film for film in named if film.language in languages] or [None]
            if film and (not film.minutes or film.is_off(length, (LOOSE_MINUTES, CUT_SHARE))):
                return None
        return None if others else film

    def _known_film(self, title: Title, shown: _Film, length: float) -> _Film | None:
        """The one film of exactly this name that runs as long as the file to the minute."""
        if not shown.minutes or not shown.is_off(length, OFF):
            return None
        rows = self._client.films_called(title.name, title.year)
        if rows is None:
            raise _NoAnswer
        name = _letters(title.name)
        least = max(SOME_VOTES, min(shown.votes + 1, MANY_VOTES))
        named = self._films(film.tmdb_id for film in (Film(*row, language="") for row in rows)
                            if film.tmdb_id != shown.tmdb_id and name in (_letters(film.title), _letters(film.original))
                            and film.released and _was_out(film, title)
                            and (film.votes >= least or _is_from(film, title, 1)))
        if not shown.is_off(length, FAR):
            named = [film for film in named if film.votes >= max(MORE_VOTES, shown.votes)]
        fitting = [film for film in named if _fits(length, film.minutes) and (self._is_at_home(film, title) or (
            film.votes >= least and (self._is_english(title) or length > shown.minutes)))]
        exact = _only(film for film in fitting if _is_exact(length, film.minutes))
        # The file can be a cut of the film that is shown. Then one from another year that nobody knows is there by chance,
        # unless its language goes better with the folder.
        if not exact or (exact.votes < SOME_VOTES and exact.language == shown.language and not _is_from(exact, title)
                         and self._can_be_cut(shown, length)):
            return None
        # A better known film can be in the file just as well when it is nearly as long. One from the title's year
        # can also be there in another cut.
        near = [film for film in named if _is_from(film, title, 1)]
        rivals = [film for film in fitting if film in near] if exact in near else [
            film for film in named if film in fitting or film in near and not film.is_off(length, FAR)]
        rivals = [film for film in rivals if film.votes > exact.votes]
        return _only(film for film in rivals if film in near and film in fitting) if rivals else exact

    def _is_english(self, title: Title) -> bool:
        """Whether a folder is mostly English. Then it can hold dubs of all films."""
        languages = self._languages[title.folder]
        return 2 * languages["en"] >= languages.total()

    def _is_at_home(self, film: _Film, title: Title) -> bool:
        """Whether a folder has films in this language."""
        if own := self._folders.languages_of(title):
            return film.language in own
        languages = self._languages[title.folder]
        return languages[film.language] >= max(HOME_TITLES, HOME_SHARE * languages.total())


def _rank(film: _Film, title: Title, shown: _Film, length: float, is_own: bool, is_neighbour: bool) -> int | None:
    """How well an Indian film goes with a title in an Indian folder that shows a stranger: 0 is the best.

    ``is_own`` says that the folder has films in its language, and ``is_neighbour`` that the stranger is from India,
    too, or from a country next to it. Then the folder says less.
    """
    if not film.is_nearer(length, shown, NEARER_AT_HOME) or is_neighbour and not shown.minutes and film.votes <= shown.votes:
        return None
    is_due = _is_from(film, title) or _was_new(film, title)
    if is_due and (_fits(length, film.minutes) if is_own else abs(length - film.minutes) <= LOOSE_MINUTES):
        return 0
    if _is_exact(length, film.minutes) and (is_own or film.votes >= SOME_VOTES):
        return 1 if is_own else 2
    if not is_own:
        return None
    if _fits(length, film.minutes) and (not is_neighbour or film.votes > shown.votes and (
            not shown.minutes or film.votes >= SOME_VOTES)):
        return 3
    return 4 if is_due and not is_neighbour and not film.is_off(length, FAR) else None


def worth_asking(published: Iterable[Mapping[str, Any]]) -> dict[str, list[str]]:
    """The published movies of all servers whose file can tell which film they hold, by server, in the order to ask.

    First come those that show a film from after their own day, and the titles whose names stand within theirs: one of
    them can have the same file. Next are movies whose name several films in the lists have, and strangers in an Indian
    folder, and then all the others. In each of these the newest go first.
    """
    titles, films = [], defaultdict(set)
    for item in published:
        if item.get("adult") is True:
            continue
        # Two hundred thousand movies: only what is needed of each one is kept.
        details = {field: item.get(field) for field in ("tmdbId", "originalLanguage", "releaseDate")}
        details["matchStatus"] = item.get("metadataMatch")
        server_id, _kind, _identifier = item["contentId"].split(":", 2)
        name, year = _title_and_year({"title": item["title"]}, cleanup=True, kind="movie", movie_query=True)
        titles.append(Title(item["contentId"], f"{server_id}:{(item.get('category') or {}).get('id')}", name, year, details,
                            added=item.get("addedAt"), code=title_code(item["title"])))
        if identified(details):
            films[_letters(name)].add(details["tmdbId"])
    folders, wanted = IndianFolders(titles), defaultdict(list)
    titles = [title for title in titles if identified(title.details)]
    names = {name for title in titles if not _was_out(_Film.of(title.details), title)
             for name in (_letters(title.name), *_names_within(title.name))}

    def turn(title: Title) -> int:
        name = _letters(title.name)
        if name in names:
            return 0
        is_stranger = _is_stranger(title.details.get("originalLanguage"), folders.languages_of(title))
        return 1 if is_stranger or len(films[name]) > 1 else 2

    titles.sort(key=lambda title: title.added or "", reverse=True)
    for title in sorted(titles, key=turn):
        server_id, _kind, identifier = title.content_id.split(":", 2)
        wanted[server_id].append(identifier)
    return wanted


def settle(titles: Iterable[Title], files: Mapping[str, File], client: Any) -> dict[str, dict[str, Any]]:
    """The details to use instead, by content ID, for the movies of all lists.

    ``files`` is what the files say, by content ID. ``client`` asks TMDB as far as its allowance goes.
    """
    titles = list(titles)
    finder, settled, counts = _Finder(titles, files, client), {}, Counter()
    measured = [title for title in titles if title.content_id in files and files[title.content_id].minutes]
    for title in sorted(measured, key=lambda title: title.added or "", reverse=True):
        file = files[title.content_id]
        try:
            details = finder.find(title, file.minutes, file.tmdb_id or title.tmdb_id)
        except _NoAnswer:
            counts["waiting"] += 1
            continue
        if details:
            # What a provider has with the ID or the name of another film, its picture for one, is about that film.
            others = {title.tmdb_id, file.tmdb_id} - {None, details["tmdbId"]}
            settled[title.content_id] = dict(
                details, matchStatus="matched_search", rejectedIdentity=bool(others or details.get("title")))
            counts[identified(title.details)] += 1
            counts["renamed"] += bool(details.get("title"))
    print(f"movie: {counts[True]:,} titles took the details of another film, because it is in their file and not the one "
          f"that they showed, {counts['renamed']:,} of them with its name; {counts[False]:,} without details took those of "
          f"the same file; {counts['waiting']:,} wait for TMDB.")
    return settled


def refuse(titles: Iterable[Title], files: Mapping[str, File]) -> dict[str, dict[str, Any]]:
    """Empty details, by content ID, for movies that show a film which by its first day can't be in their file.

    TMDB has a late day for some films that hardly anybody knows. So the film has to be a known one, and the file must
    be far shorter or longer.
    """
    refused = {}
    for title in titles:
        length = files[title.content_id].minutes if title.content_id in files else None
        if not length or not identified(title.details):
            continue
        film = _Film.of(title.details)
        if film.minutes and film.votes >= MORE_VOTES and film.is_off(length, FAR) and not _was_out(film, title):
            refused[title.content_id] = dict(_empty(None, "no_match"), rejectedIdentity=True)
    print(f"movie: {len(refused):,} titles lost the details of a film that came out after the server got their file, "
          "or long before it was recorded in a cinema.")
    return refused
