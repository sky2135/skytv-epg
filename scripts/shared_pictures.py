"""One set of pictures for every entry of a movie or show.

Servers list a title once per language and upload (docs/VOD_VERSIONS.md). The
apps keep a picture by its address, so a second address for the same picture
is a second download, and a language that came without episode pictures shows
none although another language has them. Entries with the same TMDB ID
therefore get the same poster, background and episode pictures.

An episode takes the picture that most entries of its show give it, on any
server. That is only safe between entries that number the season alike:

* the air dates of the episodes they share, or their names, must agree;
* without either, both must have exactly the same episodes in that season;
* an episode whose own date says otherwise keeps its own picture.

A picture that one entry gives to three or more episodes shows the show, not
the episode. It is never passed on, and a real one takes its place.

Pictures are TMDB's own nearly everywhere, in any of its sizes. Some servers
keep a copy under TMDB's file name or under the MD5 of it. Where any list names
the original, the original is published: the same picture, at one address.
Where none does, the copy stays with the entries that name it: a server's own
address may answer nobody but that server's viewers, or nobody at all.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
import hashlib
import re
from typing import Any
import unicodedata
from urllib.parse import urlsplit

# TMDB's size for episode pictures: 300 by 169, whole. Its 600 by 900 cut-out,
# which many servers name, keeps only a tall strip from the middle of the scene.
EPISODE_PICTURE = "https://image.tmdb.org/t/p/w300/"
SHOW_PICTURE_USES = 3
# Countries can air an episode a day or two apart. A week is the next episode,
# and in a daily show a day is.
SAME_AIRING_DAYS = 3
# Of the episodes that can be compared, this share must agree.
SAME_NUMBERING_SHARE = 0.9

_TMDB_PATH = re.compile(r"/t/p/[^/]+/([^/]+)")
_NUMBERED = re.compile(r".*?\bS\d{1,4}\s*E\d{1,5}\b(?:\s*-\s*E?\d{1,5}\b)?", re.I | re.S)
_WORDS = re.compile(r"[^\W_]+")

Episode = tuple[int, int]  # season, number


def _tmdb_file(url: Any) -> str | None:
    if not isinstance(url, str) or "image.tmdb.org" not in url:
        return None
    parts = urlsplit(url)
    match = _TMDB_PATH.fullmatch(parts.path) if parts.hostname == "image.tmdb.org" else None
    return match.group(1) if match else None


def _bare_name(url: str) -> str:
    return urlsplit(url).path.rsplit("/", 1)[-1].rsplit(".", 1)[0]


def _air_day(value: Any) -> int | None:
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    # Lists write "2013-01-01" when they only know the year.
    return None if (day.month, day.day) == (1, 1) else day.toordinal()


def _episode_name(title: Any, number: int) -> str | None:
    """The episode's own name; None for "Show - S01E07 - Episode 7"."""
    if not isinstance(title, str):
        return None
    match = _NUMBERED.match(title)
    if not match:
        return None
    words = _WORDS.findall(unicodedata.normalize("NFKC", title[match.end():]).casefold())
    if not words or (len(words) <= 2 and words[-1].lstrip("0") == str(number)):
        return None
    return " ".join(words)


class _Season:
    """What entries that number a season alike know of its episodes."""

    def __init__(self, days: dict[int, int | None], names: dict[int, set[str]]):
        known = sorted({day for day in days.values() if day is not None})
        # One day for a whole season is a release day. It cannot tell its episodes apart.
        self.days = {number: day for number, day in days.items() if day is not None} if len(known) > 1 else {}
        self.first = known[0] if known else None
        self.weekly = len(known) > 1 and (known[-1] - known[0]) / (len(known) - 1) > SAME_AIRING_DAYS
        self.names = names
        self.numbers = set(days)
        self.pictures: dict[int, Counter] = {}

    def same_day(self, number: int, other: "_Season") -> bool | None:
        mine, theirs = self.days.get(number), other.days.get(number)
        if mine is None or theirs is None:
            return None
        return abs(mine - theirs) <= (SAME_AIRING_DAYS if self.weekly and other.weekly else 0)

    def _places(self) -> dict[str, int]:
        """Where each name stands. A name that several episodes have says nothing."""
        uses = Counter(name for names in self.names.values() for name in names)
        return {name: number for number, names in self.names.items() for name in names if uses[name] == 1}

    def numbered_like(self, other: "_Season") -> bool:
        if self.first is not None and other.first is not None and abs(self.first - other.first) > 366:
            return False  # A remake, or a wrong ID.
        days = {number: self.same_day(number, other) for number in self.numbers & other.numbers}
        agree, differ = sum(same is True for same in days.values()), sum(same is False for same in days.values())
        places = other._places()
        for name, number in self._places().items():
            if name in places and places[name] != number:
                differ += 1
            elif name in places and days.get(number) is None:
                agree += 1
        if agree or differ:
            return agree >= SAME_NUMBERING_SHARE * (agree + differ)
        return self.numbers == other.numbers

    def join(self, other: "_Season") -> None:
        if not self.numbers:
            self.weekly = other.weekly  # The entry with the most air dates joins first.
        if self.first is None:
            self.first = other.first
        self.numbers |= other.numbers
        for number, day in other.days.items():
            self.days.setdefault(number, day)
        for number, names in other.names.items():
            self.names.setdefault(number, set()).update(names)
        for number, pictures in other.pictures.items():
            self.pictures.setdefault(number, Counter()).update(pictures)


class SharedPictures:
    """Give this class the shows of every server before it shares any."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[str | None, Sequence[Mapping[str, Any]]]] = {}
        self._by_show: dict[str, dict[str, None]] = {}
        self._originals: dict[str, str] = {}
        self._chosen: dict[str, dict[str, dict[Episode, str]]] = {}

    def add(self, content_id: str, tmdb_id: Any, episodes: Sequence[Mapping[str, Any]]) -> None:
        """An entry with its episodes. Adding one again corrects its ID."""
        show = str(tmdb_id) if tmdb_id else None
        known = self._entries.get(content_id)
        if not episodes or (known and known[0] == show):
            return
        if known is None:
            for episode in episodes:
                name = _tmdb_file(episode.get("stillUrl"))
                if name:
                    bare = name.rsplit(".", 1)[0]
                    self._originals.setdefault(bare, name)
                    self._originals.setdefault(hashlib.md5(bare.encode(), usedforsecurity=False).hexdigest(), name)
        elif known[0]:
            self._by_show[known[0]].pop(content_id, None)
            self._chosen.pop(known[0], None)
        self._entries[content_id] = show, episodes
        if show:
            self._by_show.setdefault(show, {})[content_id] = None
            self._chosen.pop(show, None)

    def _picture(self, url: Any) -> str | None:
        """The address of the original, or the server's own where no list names it."""
        if not isinstance(url, str) or not url:
            return None
        name = _tmdb_file(url) or self._originals.get(_bare_name(url))
        return EPISODE_PICTURE + name if name else url

    def _seasons(self, episodes: Sequence[Mapping[str, Any]]) -> dict[int, _Season]:
        days: dict[int, dict[int, int | None]] = {}
        names: dict[int, dict[int, set[str]]] = {}
        uses: dict[str, set[Episode]] = {}
        for episode in episodes:
            season, number = episode["seasonNumber"], episode["episodeNumber"]
            day = _air_day(episode.get("airDate"))
            if days.setdefault(season, {}).get(number) is None:
                days[season][number] = day
            name = _episode_name(episode.get("title"), number)
            if name:
                names.setdefault(season, {}).setdefault(number, set()).add(name)
            picture = self._picture(episode.get("stillUrl"))
            if picture and picture.startswith(EPISODE_PICTURE):
                uses.setdefault(picture, set()).add((season, number))
        seasons = {season: _Season(found, names.get(season, {})) for season, found in days.items()}
        for picture, used in uses.items():
            if len(used) < SHOW_PICTURE_USES:
                for season, number in used:
                    seasons[season].pictures.setdefault(number, Counter())[picture] += 1
        return seasons

    def _choose(self, show: str) -> dict[str, dict[Episode, str]]:
        """For each entry of the show, the picture of each episode it numbers like the others do."""
        entries = {content_id: self._seasons(self._entries[content_id][1]) for content_id in self._by_show[show]}
        chosen: dict[str, dict[Episode, str]] = {content_id: {} for content_id in entries}
        for season in {number for seasons in entries.values() for number in seasons}:
            groups: list[tuple[_Season, list[tuple[str, _Season]]]] = []
            # The entry that knows most is the one the others are compared with.
            having = sorted(((content_id, seasons[season]) for content_id, seasons in entries.items() if season in seasons),
                            key=lambda entry: (-len(entry[1].days), -len(entry[1].pictures), entry[0]))
            for content_id, facts in having:
                group = next((group for group in groups if group[0].numbered_like(facts)), None)
                if group is None:
                    group = (_Season({}, {}), [])
                    groups.append(group)
                group[0].join(facts)
                group[1].append((content_id, facts))
            for together, members in groups:
                best = {number: max(pictures, key=lambda url: (pictures[url], url))
                        for number, pictures in together.pictures.items()}
                for content_id, facts in members:
                    for number in facts.numbers & best.keys():
                        if facts.same_day(number, together) is not False:
                            chosen[content_id][season, number] = best[number]
        return chosen

    def share(self, series: Iterable[dict[str, Any]]) -> dict[str, int]:
        """Settle the episode pictures of one server's shows, and count what changed."""
        counts = {"episodes": 0, "filled": 0, "original": 0, "shared": 0}
        for item in series:
            episodes = item["episodes"]
            if not episodes:
                continue
            self.add(item["contentId"], item.get("tmdbId"), episodes)
            show = self._entries[item["contentId"]][0]
            chosen: Mapping[Episode, str] = {}
            if show and len(self._by_show[show]) > 1:
                if show not in self._chosen:
                    self._chosen[show] = self._choose(show)
                chosen = self._chosen[show].get(item["contentId"], {})
            settled = []
            for episode in episodes:
                own = episode.get("stillUrl")
                original = self._picture(own)
                picture = chosen.get((episode["seasonNumber"], episode["episodeNumber"]), original)
                counts["episodes"] += 1
                if picture != own:
                    # The rows are the provider cache's own: never change them in place.
                    episode = {**episode, "stillUrl": picture}
                    counts["filled" if not own else "original" if picture == original else "shared"] += 1
                settled.append(episode)
            item["episodes"] = settled
        return counts


def share_artwork(items: Iterable[dict[str, Any]]) -> int:
    """Give all entries of a title on one server its most common poster and background."""
    titles: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        if item.get("tmdbId"):
            titles.setdefault(str(item["tmdbId"]), []).append(item)
    changed = 0
    for entries in titles.values():
        if len(entries) < 2:
            continue
        for field in ("posterUrl", "backdropUrl"):
            known = Counter(item["artwork"][field] for item in entries if item["artwork"][field])
            if not known:
                continue
            best = max(known, key=lambda url: (_tmdb_file(url) is not None, known[url], url))
            for item in entries:
                if item["artwork"][field] != best:
                    item["artwork"] = {**item["artwork"], field: best}
                    changed += 1
    return changed
