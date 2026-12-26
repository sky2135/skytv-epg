"""Files that carry the names, days, texts and pictures of another show's episodes.

A server looks up the files of a show by its name, too, and can find a namesake there. "Death Note" on server 1 holds
the 37 episodes of the anime, but the first eleven came with the details of a drama of 2015; "The Family Man", an
Indian show, with those of an American one of 1990; and the American "Shark Tank" with those of the Australian one.
Which show it is, the number of its episodes tells (see vod_show_episodes). TMDB's list of its episodes (see
episode_names) tells which files say something else. Those are better off without any details: an app then shows their
number, and the name that TMDB has for it.

A strange day alone proves nothing. A service can give the day on which another country saw the show, or count the
seasons in its own way. So one of these has to be true, too:

- a file is dated long before the show began;
- one day stands in several seasons, or the first of January on several files: a service writes the first day, or the
  year, of a show on all of them, and it is not this one's;
- no file of the show fits it, and the strange ones are only the first of a longer season, or have an English text.
  English lists give the first day anywhere.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
import re
from typing import Any

try:
    from .season_numbering import episode_name
    from .vod_show_episodes import ALIKE, FILE
except ImportError:
    from season_numbering import episode_name
    from vod_show_episodes import ALIKE, FILE

# No season is shown so long before or after the others of its number.
FAR_DAYS = 400
# An episode is dated by its first day somewhere, or by the day on which a country got the whole season.
NEAR_DAYS = 30

_ENGLISH = re.compile(r"\b(?:the|and|of|with|his|her|their)\b", re.I)


def _is_english(text: Any) -> bool:
    return isinstance(text, str) and len({word.casefold() for word in _ENGLISH.findall(text)}) > 1


class _Files:
    """The files of one show beside TMDB's list of its episodes (an episode_names.ListedShow)."""

    def __init__(self, rows: Sequence[Mapping[str, Any]], show: Any):
        self.rows = rows
        self.days = [date.fromisoformat(row["airDate"]).toordinal() if row.get("airDate") else None for row in rows]
        self.numbers: dict[int, set[int]] = defaultdict(set)
        dated: dict[int, list[int]] = defaultdict(list)
        for index, row in enumerate(rows):
            self.numbers[row["seasonNumber"]].add(row["episodeNumber"])
            if self.days[index] is not None:
                dated[row["seasonNumber"]].append(index)
        self.right: set[int] = set()       # the places of the files that say what TMDB says
        self.strange: dict[int, int] = {}  # and those with a day that the show cannot have
        self.began = min((day for number, season in show.seasons.items() if number for day in season.days.values()),
                         default=None)
        if self.began is None:
            return
        for number, places in dated.items():
            season = show.seasons.get(number)
            if season is not None and season.days:
                self._read(places, season, show)
        if self.strange:
            self._keep_known_seasons(show)

    def _read(self, places: Sequence[int], season: Any, show: Any) -> None:
        first, last, names = min(season.days.values()), max(season.days.values()), None
        for index in places:
            row, day = self.rows[index], self.days[index]
            episode = row["episodeNumber"]
            if abs(day - season.days.get(episode, day + FAR_DAYS)) <= NEAR_DAYS:
                self.right.add(index)
                continue
            names = names or season.as_season().names
            if episode_name(row.get("title"), episode) in names.get(episode, ()):
                self.right.add(index)
            elif (abs(day - self.began) > FAR_DAYS and not first - FAR_DAYS <= day <= last + FAR_DAYS
                  # A season that the server counts differently has the days of another one.
                  and not any(abs(day - other.days.get(episode, day + 2)) < 2 for other in show.seasons.values())):
                self.strange[index] = day

    def _keep_known_seasons(self, show: Any) -> None:
        """Only of a season that has as many episodes as the show's is it certain what its files should say."""
        lengths = {number: (len(held), show.seasons[number].last if number in show.seasons else 0)
                   for number, held in self.numbers.items()}
        alike = {number for number, length in lengths.items() if min(length) >= ALIKE * max(length)}
        fitting = Counter(self.rows[index]["seasonNumber"] for index in self.right)
        if (sum(map(min, lengths.values())) < ALIKE * sum(map(max, lengths.values()))
                and not any(2 * count > len(self.numbers[number]) for number, count in fitting.items())):
            alike = set()  # it may be another show
        self.strange = {index: day for index, day in self.strange.items() if self.rows[index]["seasonNumber"] in alike}

    def are_another_shows(self) -> bool:
        seasons, episodes = defaultdict(set), defaultdict(set)
        for index, day in self.strange.items():
            seasons[day].add(self.rows[index]["seasonNumber"])
            episodes[self.rows[index]["seasonNumber"]].add(self.rows[index]["episodeNumber"])
        files = Counter(self.strange.values())
        if min(files) < self.began - FAR_DAYS or any(len(numbers) > 1 for numbers in seasons.values()) or any(
                count > 1 and (date.fromordinal(day).month, date.fromordinal(day).day) == (1, 1)
                for day, count in files.items()):
            return True
        return not self.right and (
            any(len(strange) > 1 and max(strange) < min(self.numbers[number] - strange, default=0)
                for number, strange in episodes.items())
            or sum(_is_english(self.rows[index].get("overview")) for index in self.strange) > 1)


def own(rows: Sequence[Mapping[str, Any]], show: Any) -> Sequence[Mapping[str, Any]]:
    """The files of a show, without the details that are another one's. ``show`` is what TMDB lists of it, or None."""
    files = _Files(rows, show) if show is not None else None
    if not files or not files.strange or not files.are_another_shows():
        return rows
    days, seasons = set(files.strange.values()), {rows[index]["seasonNumber"] for index in files.strange}
    result = []
    for index, (row, day) in enumerate(zip(rows, files.days)):
        if day is not None and index not in files.right and (day in days or row["seasonNumber"] in seasons):
            file = FILE.match(row.get("title") or "")
            row = {**row, "title": file[0] if file else f"Episode {row['episodeNumber']}",
                   "airDate": None, "overview": None, "stillUrl": None}
        result.append(row)
    return result
