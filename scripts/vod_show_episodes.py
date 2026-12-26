"""Which show a title is, by the episodes that the server holds of it.

A provider looks up its shows by name alone, and the first day that it sends with them
comes from the same lookup. So a wrong show confirms itself: on 25 December 2026 "Suits"
on server 1 had the details of the Japanese remake with 26 episodes, but the server held
all nine seasons of the American show. "Homeland", "Shameless" and "The Office" were
other shows too.

The files know better. How many episodes there are of each season tells which show of a
name they are, then the days that the provider gives for them, and how long they run can
speak against it. This is asked for shows that hold more episodes than theirs has or ran
on other days, for shows without details, and for shows in the folder of a network that is
not theirs, with a later season than theirs has or with files that came while theirs was
not running, a part at a time.

A running show gets its files one by one, each a day or two after the episode was shown. So
the days on which they came tell which show it is, and no provider's lookup can spoil them:
"Password" on server 1 was a Spanish show of 2023, with new files every week in 2026.

The title can come from the wrong lookup too: "The Boys" stood in the list as "The Hunt".
Its files kept the name that the provider gave them, "The Boys - S01E01". So where the files
name another show than the title, they are looked up under that name, which becomes the title.
"""
from __future__ import annotations

import html
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from difflib import SequenceMatcher
from functools import lru_cache
from operator import le
from statistics import median
from typing import Any, NamedTuple

try:
    from .category_language import title_code
    from .folder_networks import FOLDER_SHARE, LABEL, NETWORK_SHARE, Folder
    from .vod_copies import HOME_SHARE, HOME_TITLES, identified
    from .vod_file_lengths import LONG_NAME, _letters, _NoAnswer, _year
    from .vod_series_language import language_word
    from .vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, _empty, _title_and_year
except ImportError:
    from category_language import title_code
    from folder_networks import FOLDER_SHARE, LABEL, NETWORK_SHARE, Folder
    from vod_copies import HOME_SHARE, HOME_TITLES, identified
    from vod_file_lengths import LONG_NAME, _letters, _NoAnswer, _year
    from vod_series_language import language_word
    from vod_tmdb import DOMINANT_MATCH_MIN_VOTES, DOMINANT_MATCH_RATIO, _empty, _title_and_year

# Seasons that are counted in years, "2019" for one, are numbered in another way on TMDB.
LEAST_YEAR = 1900
# The first day of a show differs by a day or two between countries.
NEAR_DAYS = 3
# A show whose first day is this far off is another one, or its details are.
OTHER_DAYS, OTHER_YEARS = 60, 2
# So is one when nearly all episodes on the server were shown so many days before it began or after it ended.
OUTSIDE_DAYS, NEARLY_ALL = 30, 0.8
# Files that were there a year before a show began are those of another one, even when nobody knows which.
YEAR_BEFORE = 365
# Shares of the episodes that a server and TMDB have in common, season by season. They
# count some shows differently: a long episode as two, a special as an episode.
ALIKE, MOSTLY, CLOSE = 0.9, 0.6, 0.05
# A show with no more in common is hardly the right one, and one that has so much more than another is.
HARDLY, FAR_AHEAD = 0.1, 0.2
# So many episodes in one season are hardly the same for two shows of one name by chance.
ENOUGH_EPISODES, MANY_EPISODES = 12, 60
# TMDB has some shows with hardly any of their episodes.
FEW_EPISODES = 5
# A file is as long as its episode when it runs within two minutes or 5% of it. No server
# cuts all episodes of a season by 30%, unless it cuts them into other pieces.
LOOSE_MINUTES, LOOSE_SHARE, CUT = 2, 0.05, 0.7
# Fewer different lengths than this are the time that a channel gives a show, advertising included.
REAL_LENGTHS = 3
# TMDB sends a season with everybody who is in it, so a longer one is not asked for.
LONGEST_SEASON = 1500
# The files of a running show come one by one, on so many days at least, and a week or more from the first to the last.
RUNNING_DAYS, WEEK = 3, 7
# "The Boys - S01E01 - The Name of the Game": what stands before the number is the show.
FILE = re.compile(r"(.*?)\s*[-–:.]?\s*\(?S\s?\d{1,4}\s?[. ]?E\s?\d{1,4}\b", re.I)
AND = re.compile(r"\s+(?:&|and)\s+", re.I)
ARTICLE = re.compile(r"the\s+", re.I)
COUNTRY = re.compile(r"\s+(?:UK|USA?|AUS?|NZ|CA|Australia|Canada|India)$")
# Two names are no spellings of one with fewer letters in common, in order, or with a word that the other
# has nothing like, unless they begin alike.
SPELLED_ALIKE, WORD_ALIKE, SAME_START = 0.65, 0.7, 10
# A name with fewer letters is anybody's, and with no more than these it is none.
SHORT_NAME, NO_NAME = 4, 2


def _whole_day(day: str | None) -> str | None:
    """A day, unless it only stands for a year."""
    return None if day and day.endswith("-01-01") else day


class Episodes(NamedTuple):
    """The episodes that a server holds of a show."""
    seasons: Mapping[int, int]  # how many there are of each season
    first_day: str | None  # when the first of all was shown, as the provider says
    minutes: Mapping[tuple[int, int], float] = {}  # how long the files run, by season and number
    name: str | None = None  # what the files call the show
    came: str | None = None  # when the server got the first of them
    days: Mapping[int, Mapping[int, str]] = {}  # when they were shown, as the provider says, by season and number
    running: tuple[int, Mapping[int, str]] | None = None  # a season that came one by one, and when each number did

    @property
    def total(self) -> int:
        return sum(self.seasons.values())

    @property
    def whole_day(self) -> str | None:
        """The first day, unless it only stands for a year."""
        return _whole_day(self.first_day)


class Title(NamedTuple):
    content_id: str
    folder: str  # of one server
    title: str
    name: str  # as it is looked up
    year: str | None
    details: Mapping[str, Any]
    tmdb_id: str | None  # the provider's own
    episodes: Episodes

    @property
    def plain_name(self) -> str:
        """The name without a language or a country in brackets."""
        return " ".join(LABEL.sub(" ", self.name).split()) or self.name

    @property
    def languages(self) -> set[str]:
        """The languages that stand in brackets, written out: "(UK)" is no Ukrainian."""
        return {language_word(label) for label in LABEL.findall(self.title) if len(label) > 2} - {None}

    @property
    def own_year(self) -> int | None:
        """The year in the title itself: ``year`` can be that of the provider's lookup."""
        year = _title_and_year({"title": self.title}, cleanup=True, kind="series")[1]
        return int(year) if year else None

    @property
    def has_no_name(self) -> bool:
        """Whether a title holds nothing but a code and labels, like "PK - C"."""
        return len(_letters(LABEL.sub(" ", self.name))) <= NO_NAME

    @property
    def by_its_files(self) -> Title | None:
        """The same show under the name on its files, when that is another one."""
        called = self.episodes.name
        if not called or called.casefold() == self.title.casefold():
            return None
        named = self._replace(title=called, name=_title_and_year({"title": called}, cleanup=True, kind="series")[0])
        return named if _spelled(named.plain_name) not in ("", _spelled(self.plain_name)) else None


def _spelled(name: str) -> str:
    """The letters of a name: "Harry & Meghan" is "Harry and Meghan"."""
    return _letters(name.replace("&", " and "))


def _called_on_files(names: Mapping[tuple[int, int], str]) -> str | None:
    """What the files call their show: the first and most of them, or nearly all."""
    spellings = defaultdict(Counter)
    for name in names.values():
        spellings[_letters(name)][name] += 1
    spellings.pop("", None)
    if not spellings:
        return None
    letters, spelled = max(spellings.items(), key=lambda entry: entry[1].total())
    share = spelled.total() / len(names)
    is_first = _letters(names[min(names)]) == letters
    return spelled.most_common(1)[0][0] if share > 0.5 and is_first or share >= ALIKE else None


def _one_by_one(came: Mapping[tuple[int, int], str]) -> tuple[int, dict[int, str]] | None:
    """The season whose files came on the most days, when they came one after the other as those of a running show do."""
    seasons = defaultdict(dict)
    for (season, number), day in sorted(came.items()):
        if 1 <= season < LEAST_YEAR:
            seasons[season][number] = day
    if not seasons:
        return None
    season, days = max(seasons.items(), key=lambda entry: (len(set(entry[1].values())), entry[0]))
    row = list(days.values())
    if len(set(row)) < RUNNING_DAYS or _days_apart(min(row), max(row)) < WEEK:
        return None
    return (season, days) if sum(map(le, row, row[1:])) >= ALIKE * (len(row) - 1) else None


def read(rows: Iterable[Mapping[str, Any]]) -> Episodes:
    """What a server's list of episodes says about its show."""
    days: dict[tuple[int, int], str | None] = {}
    minutes, names, came = {}, {}, {}
    for row in rows:
        episode = row["seasonNumber"], row["episodeNumber"]
        days[episode] = days.get(episode) or row.get("airDate")
        if row.get("addedAt"):
            came[episode] = min(came.get(episode, row["addedAt"]), row["addedAt"])
        file = FILE.match(html.unescape(row.get("title") or ""))
        names.setdefault(episode, file[1].strip() if file else "")
        if (row.get("durationSeconds") or 0) >= 60:
            minutes.setdefault(episode, row["durationSeconds"] / 60)
    seasons = Counter(season for season, _number in days if 1 <= season < LEAST_YEAR)
    whole = defaultdict(dict)
    for (season, number), day in days.items():
        if season in seasons and _whole_day(day):
            whole[season][number] = day
    came = {episode: moment[:10] for episode, moment in came.items()}
    return Episodes(dict(sorted(seasons.items())), days.get((1, 1)), minutes, _called_on_files(names),
                    min(came.values(), default=None), dict(whole), _one_by_one(came))


class _Show(NamedTuple):
    tmdb_id: str
    details: Mapping[str, Any]
    seasons: Mapping[int, int]

    @property
    def first_day(self) -> str | None:
        return self.details.get("releaseDate")

    @property
    def language(self) -> str | None:
        return self.details.get("originalLanguage")

    @property
    def votes(self) -> int:
        return self.details.get("voteCount") or 0

    @property
    def is_known(self) -> bool:
        return self.votes >= DOMINANT_MATCH_MIN_VOTES


def _days_apart(day: str | None, other: str | None) -> int | None:
    return abs((date.fromisoformat(day) - date.fromisoformat(other)).days) if day and other else None


def _is_same_day(day: str | None, other: str | None) -> bool:
    apart = _days_apart(day, other)
    return apart is not None and apart <= NEAR_DAYS


def _ran_at_other_times(held: Episodes, details: Mapping[str, Any]) -> bool:
    """Whether nearly all episodes on the server were shown long before a show began or after it ended."""
    days = [date.fromisoformat(day) for season in held.days.values() for day in season.values()]
    if not days or not details.get("releaseDate"):
        return False
    began = date.fromisoformat(details["releaseDate"]) - timedelta(OUTSIDE_DAYS)
    ended = date.fromisoformat(details.get("lastAirDate") or details["releaseDate"]) + timedelta(OUTSIDE_DAYS)
    return sum(not began <= day <= ended for day in days) >= NEARLY_ALL * len(days)


def _began_later(held: Episodes, details: Mapping[str, Any], days: int = OUTSIDE_DAYS) -> bool:
    """Whether a show began long after the server had got its first file."""
    return bool(held.came and details.get("releaseDate")) and (
        date.fromisoformat(details["releaseDate"]) - date.fromisoformat(held.came)).days > days


def _came_at_other_times(held: Episodes, details: Mapping[str, Any]) -> bool:
    """Whether the first of the files that came one by one did so long before a show began or after it ended."""
    if not held.running:
        return False
    first = date.fromisoformat(min(held.running[1].values()))
    began, ended = details.get("releaseDate"), details.get("lastAirDate") or details.get("releaseDate")
    return bool(began and first < date.fromisoformat(began) - timedelta(OUTSIDE_DAYS)
                or ended and first > date.fromisoformat(ended) + timedelta(OUTSIDE_DAYS))


def _was_running(held: Episodes, details: Mapping[str, Any]) -> bool:
    """Whether a show was running when the server got the first of its files."""
    began, ended = details.get("releaseDate"), details.get("lastAirDate")
    return bool(held.came and began and ended) and began <= held.came <= ended


def _alike(held: Episodes, show: _Show) -> float:
    """How far the seasons on the server are those of a show: 1 when each has as many episodes."""
    pairs = [(count, show.seasons.get(season, 0)) for season, count in held.seasons.items()]
    return sum(map(min, pairs)) / sum(map(max, pairs))


def _in_other_seasons(held: Episodes, show: _Show) -> int:
    """How many episodes a server and a show have in common, without the season that came one by one."""
    return sum(min(count, show.seasons.get(season, 0)) for season, count in held.seasons.items() if season != held.running[0])


def _strange(held: Episodes, show: _Show) -> int:
    """How many episodes the server holds of each season beyond those of a show."""
    return sum(max(0, count - show.seasons.get(season, 0)) for season, count in held.seasons.items())


def _has_no_room(held: Episodes, show: _Show) -> bool:
    """Whether a show has too few episodes to be the one on the server."""
    return bool(show.seasons) and held.total > sum(show.seasons.values()) and _strange(held, show) > held.total / 3


def _cannot_be(held: Episodes, show: _Show) -> bool:
    """Whether the episodes on the server speak against a show: they are too many, or were there or shown without it."""
    return _has_no_room(held, show) or _began_later(held, show.details) or _ran_at_other_times(held, show.details)


def _is_in_parts(held: Episodes, show: _Show) -> bool:
    """Whether the server holds every episode in two, three or four parts."""
    return any(all(show.seasons.get(season, 0) * parts == count for season, count in held.seasons.items())
               for parts in (2, 3, 4))


def _is_counted_otherwise(held: Episodes, show: _Show) -> bool:
    """Whether a show that has other seasons can still be the one on the server."""
    total = sum(show.seasons.values())
    return (total <= FEW_EPISODES or _strange(held, show) <= (1 - ALIKE) * held.total
            or abs(total - held.total) <= (1 - ALIKE) * max(total, held.total))


def _is_other_name(title: Title, named: Title) -> bool:
    """Whether the files name another show than the title, and not the same one in another spelling."""
    one, two = _spelled(title.plain_name), _spelled(named.plain_name)
    if title.has_no_name:
        return True
    if one in two or two in one or one[:SAME_START] == two[:SAME_START] or _is_latin(one) != _is_latin(two):
        return False
    words, others = sorted((_words(title.plain_name), _words(named.plain_name)), key=len)
    return _likeness(one, two) < SPELLED_ALIKE or any(
        all(_likeness(word, other) < WORD_ALIKE for other in others) for word in words)


def _words(name: str) -> list[str]:
    return [letters for word in name.split() if len(letters := _letters(word)) > NO_NAME and not letters.isdecimal()]


def _likeness(name: str, other: str) -> float:
    return SequenceMatcher(None, name, other).ratio()


def _is_latin(name: str) -> bool:
    return any("a" <= letter <= "z" for letter in name.casefold())


def _as_long(lengths: list[tuple[float, int | None]]) -> float:
    """The share of the files that run as long as their episodes."""
    return sum(bool(episode) and abs(file - episode) <= max(LOOSE_MINUTES, LOOSE_SHARE * episode)
               for file, episode in lengths) / len(lengths)


class _Found(NamedTuple):
    show: _Show | None  # None when the title names another show than the files, and nobody knows theirs
    title: str | None = None  # the one to show instead
    is_wrong: bool = False  # whether the title was another show's name


def _is_translation(title: Title) -> bool:
    """Whether a title can be a name in another language: "PL - Wiedźmin" is The Witcher.

    A code in front says so, unless it belongs to the name: "IT: Welcome to Derry".
    """
    return title_code(title.title) is not None and title_code(title.name) is None and not title.has_no_name


def _is_whole_name(named: Title, show: _Show, found: list[list[Any]]) -> bool:
    return any(_spelled(named.plain_name) in map(_spelled, called)
               for tmdb_id, *called, _first_day, _votes in found if tmdb_id == show.tmdb_id)


def _shown_name(named: Title, show: _Show, found: list[list[Any]]) -> str:
    """The name on the files as TMDB spells it, or TMDB's when they have only a part of it or another script."""
    names = [name for name in next(work[1:3] for work in found if work[0] == show.tmdb_id) if _is_latin(name)]
    return next((name for name in names if _spelled(name) == _spelled(named.plain_name)),
                names[0] if names else named.plain_name)


def _other_spelling(name: str) -> str | None:
    """How TMDB may write a name that it doesn't find: "&" for "and", or "Snowfall" for "Snow Fall"."""
    if AND.search(name):
        return AND.sub(lambda word: " and " if "&" in word[0] else " & ", name)
    return "".join(name.split()) if name.count(" ") == 1 else None


def _endings(name: str) -> set[str]:
    """What follows each comma and colon of a name."""
    return {_spelled(name[mark.end():]) for mark in re.finditer("[,:]", name)}


def _goes_on(name: str, *starts: str) -> bool:
    """Whether a name has more behind one of others and a colon: "Mira: Her Şey Yolundaymış Gibi"."""
    start, colon, _rest = name.partition(":")
    return bool(colon) and _spelled(start) in map(_spelled, starts)


class _Finder:
    """Finds the show of a title among those with its name."""

    def __init__(self, client: Any, folders: Mapping[str, Folder]):
        self._client, self._folders = client, folders
        self.show = lru_cache(maxsize=None)(self._ask)
        self._minutes = lru_cache(maxsize=None)(self._ask_minutes)
        self._days = lru_cache(maxsize=None)(self._ask_days)

    def _ask(self, tmdb_id: str) -> _Show | None:
        answer = self._client.show(tmdb_id)
        if answer is None:
            raise _NoAnswer
        return _Show(tmdb_id, answer["details"], answer["seasons"]) if answer else None  # TMDB may have deleted it.

    def _ask_minutes(self, tmdb_id: str, season: int) -> Mapping[int, int]:
        minutes = self._client.episode_minutes(tmdb_id, season)
        if minutes is None:
            raise _NoAnswer
        return minutes

    def _ask_days(self, tmdb_id: str, season: int) -> Mapping[int, str]:
        days = self._client.episode_days(tmdb_id, season)
        if days is None:
            raise _NoAnswer
        return days

    def _search(self, title: Title) -> list[list[Any]]:
        """What TMDB finds under the name of a title.

        It is asked for the other spelling, too, when that brings no show of the name, or only the one that the title
        has while its episodes speak against that.
        """
        name, year, shown = title.plain_name, (title.episodes.first_day or title.year or "")[:4] or None, self._shown(title)
        found = self._client.shows_called(name, year) if _letters(name) else []
        same = [tmdb_id for tmdb_id, *called, _first_day, _votes in found or () if _spelled(name) in map(_spelled, called)]
        other = _other_spelling(name)
        if found is not None and other and (not same or shown and same == [shown.tmdb_id] and _cannot_be(title.episodes, shown)):
            more = self._client.shows_called(other, year)
            found = None if more is None else [*found, *(work for work in more if work not in found)]
        if found is None:
            raise _NoAnswer
        return found

    def _called(self, title: Title, found: list[list[Any]], is_cut: bool = False) -> tuple[list[_Show], list[_Show]]:
        """The shows with the name of a title, and those with another one that began on its first day.

        One server cuts names at their last comma. Where that can be, a name may also be the end of a longer one.
        """
        names = {tmdb_id: set(map(_spelled, called)) for tmdb_id, *called, _first_day, _votes in found}
        if is_cut:
            for tmdb_id, *called, _first_day, _votes in found:
                names[tmdb_id].update(*map(_endings, called))
        # "Bigg Boss (Telugu)" is the "Bigg Boss Telugu", when there is one, and not the Tamil "Bigg Boss".
        same = next(filter(None, ([tmdb_id for tmdb_id, called in names.items() if _spelled(name) in called]
                                  for name in (title.title, title.plain_name))), [])
        others = [tmdb_id for tmdb_id, *_names, first_day, _votes in found
                  if tmdb_id not in same and _is_same_day(title.episodes.whole_day, first_day or None)]
        return ([show for tmdb_id in same if (show := self.show(tmdb_id))],
                [show for tmdb_id in others if (show := self.show(tmdb_id))])

    def _shown(self, title: Title) -> _Show | None:
        return self.show(title.details["tmdbId"]) if identified(title.details) else None

    def find(self, title: Title) -> _Found | None:
        """The show that the server holds, unless it is the one that the title has or nothing proves it."""
        shown = self._shown(title)
        is_other = shown is not None and _cannot_be(title.episodes, shown)
        show = self._proven(title, shown, self._search(title), is_cut=is_other)
        if show is None and is_other:
            # "Piano" is "The Piano", and the other way round.
            name = title.plain_name
            other = ARTICLE.sub("", name, 1) if ARTICLE.match(name) else f"The {name}"
            whole = title._replace(title=title.title.replace(name, other, 1), name=other)
            show = self._proven(whole, shown, self._search(whole))
        if show is None and COUNTRY.search(title.plain_name):
            # "Paramedics AU" is the "Paramedics" that ran on its days.
            bare = title._replace(name=COUNTRY.sub("", title.plain_name))
            found = self._search(bare)
            same, others = self._called(bare, found)
            show = self._by_days(bare, shown, same, others) or self._by_arrival(bare, shown, same, found)
        return _Found(show) if show else None

    def by_files(self, title: Title) -> _Found | None:
        """The show that the files name, when they name another one than the title."""
        named = title.by_its_files
        if named is None:
            return None
        shown, found = self._shown(title), self._search(named)
        same = self._called(named, found, is_cut=True)[0]
        is_other = _is_other_name(title, named)
        # TMDB can know the show of the title by both names. If not, it counts, and its year, while nothing speaks against it.
        is_later = shown is not None and _began_later(title.episodes, shown.details)
        is_known = shown is not None and not is_later and any(shown.tmdb_id == work[0] for work in found)
        if not is_known and (is_other or is_later or shown and title.episodes.total > sum(shown.seasons.values())):
            shown, named = None, named._replace(year=None)
        show = self._proven(named, shown, found, is_cut=True)
        if show is None and not is_known and len(same) == 1 and self._is_named(named, shown, same[0], found):
            show = same[0]
        if _is_translation(title) or _spelled(COUNTRY.sub("", title.plain_name)) == _spelled(named.plain_name):
            return _Found(show) if show else None  # "Big Brother UK" says more than its files, "Big Brother".
        if show is None:
            return _Found(None, named.title, True) if is_other and not is_known else None
        # The files keep their code and labels: "कालकूट (Kannada)" becomes "Kaalkoot (Kannada)".
        name = _shown_name(named, show, found)
        return _Found(show, named.title.replace(named.plain_name, name, 1), _is_other_name(title, named._replace(name=name)))

    def _is_named(self, named: Title, shown: _Show | None, show: _Show, found: list[list[Any]]) -> bool:
        """Whether the only show with the name on the files is theirs, because nothing speaks against it."""
        held, languages = named.episodes, self._folders[named.folder].languages
        return bool(
            _is_whole_name(named, show, found) and len(_letters(named.plain_name)) >= SHORT_NAME and show.first_day
            and (shown is None or languages[show.language] > languages[shown.language])
            and (shown or named.year is None or self._is_near(named, show))
            and (sum(show.seasons.values()) <= FEW_EPISODES or not _has_no_room(held, show))
            and not self._is_refuted(named, show, shown))

    def _proven(self, title: Title, shown: _Show | None, found: list[list[Any]], is_cut: bool = False) -> _Show | None:
        """The show with the name of a title whose episodes are those on the server."""
        same, others = self._called(title, found, is_cut)
        if shown:
            # TMDB has some shows twice. The one that began with the show of the title is the same.
            same = [show for show in same if show.tmdb_id != shown.tmdb_id
                    and not _is_same_day(show.first_day, shown.first_day)]
        return (self._by_count(title, shown, same, others) or self._by_days(title, shown, same, others)
                or self._by_arrival(title, shown, same, found) or shown and self._far_ahead(title, shown, same))

    def _by_count(self, title: Title, shown: _Show | None, same: list[_Show], others: list[_Show]) -> _Show | None:
        """The show whose seasons are those on the server."""
        while show := self._instead(title, shown, same) if shown else self._unknown(title, same, others):
            if not self._is_refuted(title, show, shown):
                return show
            same, others = ([other for other in shows if other is not show] for shows in (same, others))
        return None

    def _by_days(self, title: Title, shown: _Show | None, same: list[_Show], others: list[_Show]) -> _Show | None:
        """The show whose episodes were shown on the days that the server gives for its own.

        A provider looks up the episodes, too. That lookup often found the right show where the title has a
        namesake: "The Good Fight" on server 1 was a Chinese series, with the days of the American one. It goes
        wrong as well, so nothing else may speak against it.
        """
        held, name = title.episodes, _spelled(title.plain_name)
        if not held.days or shown and not _ran_at_other_times(held, shown.details):
            return None
        longer = [show for show in others if _spelled(show.details.get("title") or "").startswith(name)]
        show = next(filter(None, (self._only(title, [show for show in shows if self._ran_then(held, show)])
                                  for shows in (same, longer))), None)
        if show is None or not self._can_be(title, show, shown, same):
            return None
        is_of_network, alike = self._is_of_network(title, show), _alike(held, show)
        if shown and not (_has_no_room(held, shown) or _began_later(held, shown.details) or self._is_refuted(title, shown, show)):
            before = _alike(held, shown)
            if self._is_of_network(title, shown) or alike < before and (not is_of_network or before >= ALIKE):
                return None
        return show if is_of_network or all(_alike(held, other) < alike + FAR_AHEAD for other in same) else None

    def _ran_then(self, held: Episodes, show: _Show) -> bool:
        """Whether a show's episodes were shown on the days that the server gives, by the season with most of them."""
        season = max((season for season in held.days if show.seasons.get(season, LONGEST_SEASON + 1) <= LONGEST_SEASON),
                     key=lambda season: len(held.days[season]), default=None)
        if season is None or _ran_at_other_times(held, show.details):
            return False
        days = self._days(show.tmdb_id, season)
        same = sum(_is_same_day(day, days.get(number)) for number, day in held.days[season].items())
        return same >= MOSTLY * len(held.days[season])

    def _by_arrival(self, title: Title, shown: _Show | None, same: list[_Show], found: list[list[Any]]) -> _Show | None:
        """The show whose episodes were shown just before the server got its files of them, one by one.

        No lookup of a provider stands between these days and the show. A title can hold seasons of two shows: "Dark
        Matter" has the first of one and the second of another. It keeps its show when that has many of the others.
        """
        held = title.episodes
        if held.running is None:
            return None
        season, came = held.running
        kept = _in_other_seasons(held, shown) if shown else 0
        if shown and (season in shown.seasons and not _came_at_other_times(held, shown.details)
                      or kept > held.total / 3 or self._ran_before(held, shown)):
            return None
        fitting = [show for show in same if self._ran_before(held, show, strictly=season not in show.seasons)]
        if not fitting:
            longer = [work[0] for work in found if any(_goes_on(name, title.title, title.plain_name) for name in work[1:3])]
            fitting = [show for tmdb_id in longer if (show := self.show(tmdb_id)) and show not in same
                       and season in show.seasons and self._ran_before(held, show, strictly=True)]
        of_network = kept and self._is_of_network(title, shown)
        return self._only(title, [
            show for show in fitting if self._can_be(title, show, shown, same, season)
            and (not of_network or self._is_of_network(title, show))
            and (season not in show.seasons or len(came) + _in_other_seasons(held, show) >= held.total / 2)])

    def _ran_before(self, held: Episodes, show: _Show, strictly: bool = False) -> bool:
        """Whether the files that came one by one did so just after the episodes of a show were shown.

        The season can have another number there: the 24th of "American Idol" is the ninth of a show on TMDB. Where
        the number or the name is not the same, the files must have come after about as many days each time.
        """
        season, came = held.running
        if _came_at_other_times(held, show.details):
            return False
        parts = [season] if season in show.seasons else sorted(show.seasons, reverse=True)[:3]
        shown = next((days for part in parts if show.seasons[part] <= LONGEST_SEASON
                      and (days := self._days(show.tmdb_id, part)) and min(days.values()) <= max(came.values())), {})
        late = {number: (date.fromisoformat(day) - date.fromisoformat(shown[number])).days
                for number, day in came.items() if number in shown}
        near = [days for days in late.values() if -NEAR_DAYS <= days <= OUTSIDE_DAYS]
        if len({shown[number] for number in late}) < RUNNING_DAYS or len(near) < max(RUNNING_DAYS, NEARLY_ALL * len(late)):
            return False
        usual = median(near)
        return not strictly or usual <= WEEK and sum(abs(days - usual) <= 1 for days in near) >= MOSTLY * len(late)

    def _far_ahead(self, title: Title, shown: _Show, same: list[_Show]) -> _Show | None:
        """The show that has most of the episodes on the server, where the show of the title lacks many.

        That one is not of the folder's network, and speaks another language than the folder and the other show, or
        it has hardly any of the episodes and was not running when the server got them. A new season can have another
        number on TMDB: "Big Brother" of 2023 is the 20th series, and the first of a show there.
        """
        held, before = title.episodes, _alike(title.episodes, shown)
        if _strange(held, shown) <= held.total / 3 or _is_in_parts(held, shown) or self._is_of_network(title, shown):
            return None
        show = self._only(title, [show for show in same if _alike(held, show) >= (0.5 if show.is_known else MOSTLY)])
        if show is None or _alike(held, show) < before + 2 * FAR_AHEAD or not self._can_be(title, show, shown, same):
            return None
        is_foreign = shown.language != show.language and not self._is_at_home(title, shown)
        if not is_foreign and (before > HARDLY or _was_running(held, shown.details)):
            return None
        is_sure = _alike(held, show) == 1 and show.is_known and show.votes >= DOMINANT_MATCH_RATIO * shown.votes
        return show if is_sure or not _is_counted_otherwise(held, shown) else None

    def _can_be(self, title: Title, show: _Show, shown: _Show | None, same: list[_Show], season: int | None = None) -> bool:
        """Whether nothing speaks against a show that the days or the number of its episodes name.

        A ``season`` that came while it ran is proof enough that it has room for the episodes, and its files count.
        """
        if title.languages and show.language not in title.languages:
            return False
        held, is_sure = title.episodes, self._is_of_network(title, show) or shown is None and show.is_known and same == [show]
        if not (is_sure or shown and show.language == shown.language or self._is_at_home(title, show)
                or show.language in map(language_word, title.title.split())):
            return False
        year, began = title.own_year, show.first_day
        if year and began and not _year(began) - 1 <= year <= _year(show.details.get("lastAirDate") or began) + 1:
            return False
        if season is None and _has_no_room(held, show) and not (
                _has_no_room(held, shown) and _alike(held, show) > _alike(held, shown) if shown else is_sure):
            return False
        return not _began_later(held, show.details) and not self._is_refuted(title, show, shown, season)

    def _is_of_network(self, title: Title, show: _Show) -> bool:
        return self._folders[title.folder].share(show.details) >= NETWORK_SHARE

    def _is_at_home(self, title: Title, show: _Show) -> bool:
        """Whether a folder has more shows in the language of this one."""
        languages = self._folders[title.folder].languages
        return languages[show.language] >= max(HOME_TITLES, HOME_SHARE * languages.total())

    def _unknown(self, title: Title, same: list[_Show], others: list[_Show]) -> _Show | None:
        """The show of a title without details."""
        held = title.episodes
        fitting = [show for show in same if self._fits(title, show) or self._is_short_but_right(title, show)]
        if fitting:
            return self._only(title, fitting)
        begun = [show for show in same if _is_same_day(held.whole_day, show.first_day)]
        if begun:
            show, *more = begun
            near = title.year is None or self._is_near(title, show)
            return show if near and not more and _is_counted_otherwise(held, show) else None
        return self._only(title, [show for show in others if _alike(held, show) >= (MOSTLY if show.is_known else 0.8)])

    def _instead(self, title: Title, shown: _Show, same: list[_Show]) -> _Show | None:
        """The show that the server holds instead of the one that the title has."""
        held = title.episodes
        fitting = [show for show in same if self._fits(title, show, shown)]
        if _has_no_room(held, shown):
            if _is_in_parts(held, shown):
                return self._only(title, [show for show in fitting
                                          if self._backing(title, show) and _alike(held, show) == 1])
            return self._only(title, [show for show in fitting if self._backing(title, show)
                                      or show.votes * (10 if len(held.seasons) > 1 else 2) >= shown.votes])
        show = self._only(title, fitting)
        if show is None or self._folders[title.folder].share(shown.details) >= NETWORK_SHARE:
            return None
        backing, alike, before = self._backing(title, show), _alike(held, show), _alike(held, shown)
        if backing and (alike >= ALIKE or show.is_known) and (
                alike >= before + CLOSE or alike == 1 > before
                or alike >= before - CLOSE and backing > self._backing(title, shown)):
            return show
        return show if len(held.seasons) > 2 and alike >= 0.95 and before <= MOSTLY else None

    def _backing(self, title: Title, show: _Show) -> int:
        """What speaks for a show besides its episodes: its first day, and the network of the folder.

        The first day counts less, because it comes from the provider's own lookup.
        """
        share = self._folders[title.folder].share(show.details)
        return (_is_same_day(title.episodes.whole_day, show.first_day)
                + (share >= NETWORK_SHARE) + (share >= FOLDER_SHARE))

    def _fits(self, title: Title, show: _Show, shown: _Show | None = None) -> bool:
        """Whether the episodes on the server are those of a show with the same name.

        ``shown`` is the one that the title has, if any.
        """
        held, alike = title.episodes, _alike(title.episodes, show)
        if self._backing(title, show):
            if _is_same_day(held.whole_day, show.first_day) and alike >= MOSTLY or alike == 1 and held.total > 1:
                return True
        elif not self._is_plausible(title, show, alike, shown):
            return False
        if alike < ALIKE or len(held.seasons) == 1 and held.total < ENOUGH_EPISODES:
            return False
        return (alike == 1 or len(held.seasons) > 1 or held.total >= MANY_EPISODES
                or self._folders[title.folder].share(show.details) >= NETWORK_SHARE
                or self._folders[title.folder].language == show.language)

    def _is_plausible(self, title: Title, show: _Show, alike: float, shown: _Show | None = None) -> bool:
        """Whether nothing speaks against a show that has only the name and the episodes of the title."""
        held = title.episodes
        if not show.first_day:
            return False
        if show.is_known or len(_letters(title.plain_name)) >= LONG_NAME:
            return True
        if len(set(held.seasons.values())) > 2 and alike >= 0.95:
            return True  # Seasons of all lengths are never the same by chance.
        if title.languages and show.language not in title.languages:
            return False
        if len(held.seasons) > 1 and alike == 1:
            return True
        # A first day that came with a show which can't be right says nothing.
        is_refuted = shown and _is_same_day(held.whole_day, shown.first_day) and _has_no_room(held, shown)
        apart = None if is_refuted else _days_apart(held.first_day, show.first_day)
        if apart is not None and apart > OTHER_YEARS * 366 and not self._is_near(title, show):
            return False
        return bool(shown) and show.language == shown.language or self._is_at_home(title, show)

    def _is_refuted(self, title: Title, show: _Show, shown: _Show | None, season: int | None = None) -> bool:
        """Whether the files run otherwise than the episodes of a show, by one season or the first that both have.

        They are as long as those of the show that the title has, or all far too short or too long.
        """
        held = title.episodes
        season = next((part for part in ([season] if season else held.seasons) if part in show.seasons), None)
        lengths = self._lengths(title, show, season)
        known = [(file, episode) for file, episode in lengths if episode]
        if not known:
            return False
        cut = median(file / episode for file, episode in known)
        differ = len({episode for _file, episode in known}) >= REAL_LENGTHS
        # Files that are a little shorter than the time a channel gives the show can well be its episodes.
        if shown and season in shown.seasons and not _began_later(held, shown.details) and (
                differ or len(known) < REAL_LENGTHS or not CUT <= cut <= 1):
            share = _as_long(self._lengths(title, shown, season))
            if share >= MOSTLY and share >= 2 * _as_long(lengths):
                return True
        return differ and held.seasons[season] == show.seasons[season] and min(cut, 1 / cut) < CUT

    def _lengths(self, title: Title, show: _Show, season: int | None) -> list[tuple[float, int | None]]:
        """How long the files of a season run, each with the length of the episode that has its number."""
        files = {number: minutes for (part, number), minutes in title.episodes.minutes.items() if part == season}
        episodes = self._minutes(show.tmdb_id, season) if files and show.seasons[season] <= LONGEST_SEASON else {}
        return [(minutes, episodes.get(number)) for number, minutes in files.items()]

    @staticmethod
    def _is_near(title: Title, show: _Show) -> bool:
        return title.year is not None and abs(_year(show.first_day) - int(title.year)) <= 1

    def _is_short_but_right(self, title: Title, show: _Show) -> bool:
        """Whether a few episodes are enough, because all the rest agrees."""
        held = title.episodes
        return (held.total > 1 and _alike(held, show) == 1 and self._is_plausible(title, show, 1) and (
            show.is_known or len(_letters(title.plain_name)) >= LONG_NAME or self._is_near(title, show)
            or self._folders[title.folder].language == show.language))

    def _only(self, title: Title, shows: list[_Show]) -> _Show | None:
        """The one of several shows whose seasons are most alike and for which most speaks, or that people know."""
        if not shows:
            return None
        best = max(_alike(title.episodes, show) for show in shows)
        shows = [show for show in shows if _alike(title.episodes, show) >= (1 if best == 1 else best - CLOSE)]
        backing = max(self._backing(title, show) for show in shows)
        first, *more = sorted((show for show in shows if self._backing(title, show) == backing),
                              key=lambda show: show.votes, reverse=True)
        return first if not more or first.is_known and first.votes >= DOMINANT_MATCH_RATIO * more[0].votes else None


def _doubt(title: Title, folder: Folder) -> int | None:
    """How soon the show of a title is to be looked at, or None when nothing speaks against it."""
    details, held = title.details, title.episodes
    if not held.seasons:
        return None
    if not identified(details):
        return 1
    apart = _days_apart(held.first_day, details.get("releaseDate"))
    if (held.total > (details.get("episodeCount") or held.total) or _ran_at_other_times(held, details)
            or _began_later(held, details) or apart is not None and (apart > OTHER_DAYS if held.whole_day else apart > OTHER_YEARS * 366)):
        return 0
    is_longer = max(held.seasons) > (details.get("seasonCount") or max(held.seasons))
    return 2 if is_longer or _came_at_other_times(held, details) or (
        folder.speaks_for_networks and folder.share(details) < NETWORK_SHARE) else None


def settle(titles: Iterable[Title], client: Any) -> dict[str, dict[str, Any]]:
    """The details to use instead, by content ID, for the shows of all lists.

    ``client`` asks TMDB for shows as far as its allowance goes, and keeps the answers.
    """
    titles = list(titles)
    shown = defaultdict(list)
    for title in titles:
        shown[title.folder].append(title.details)
    folders = {folder: Folder(details) for folder, details in shown.items()}
    finder, settled, counts = _Finder(client, folders), {}, Counter()
    doubts = [(title, doubt) for title in titles if title.episodes.seasons
              and ((doubt := _doubt(title, folders[title.folder])) is not None or title.by_its_files)]
    for title, doubt in sorted(doubts, key=lambda entry: entry[1] or 0):
        try:
            found = finder.by_files(title) or (finder.find(title) if doubt is not None else None)
        except _NoAnswer:
            counts["waiting"] += 1
            continue
        if found is None:
            continue
        show, replaced = found.show, identified(title.details)
        # What the provider sends with a wrong show, its picture for one, is about that show.
        settled[title.content_id] = dict(
            show.details if show else _empty(None, "no_match"),
            rejectedIdentity=replaced or found.is_wrong or title.tmdb_id not in (None, show.tmdb_id))
        if found.title:
            settled[title.content_id]["title"] = found.title
        counts["named"] += bool(found.title)
        counts[replaced] += show is not None
    print(f"series: the episodes on the server gave {counts[False]:,} shows without details theirs and "
          f"{counts[True]:,} another show instead of a namesake; {counts['named']:,} are now called what their files say; "
          f"{counts['waiting']:,} of {len(doubts):,} wait for TMDB.")
    return settled


def refuse(titles: Iterable[Title], client: Any) -> dict[str, dict[str, Any]]:
    """Empty details, by content ID, for shows that can't be the ones in the files, because those came a year before.

    TMDB has a wrong first day for some shows that hardly anybody knows. So one with just the seasons on the server
    stays, and so does one of which it has hardly any episodes.
    """
    refused = {}
    for title in titles:
        held, details = title.episodes, title.details
        if not identified(details) or not _began_later(held, details, YEAR_BEFORE):
            continue
        answer = client.show(details["tmdbId"])
        show = _Show(details["tmdbId"], details, answer["seasons"]) if answer else None
        if show and sum(show.seasons.values()) > FEW_EPISODES and (show.is_known or _alike(held, show) < ALIKE):
            refused[title.content_id] = dict(_empty(None, "no_match"), rejectedIdentity=True)
    print(f"series: {len(refused):,} shows lost their details, because their files came a year before.")
    return refused
