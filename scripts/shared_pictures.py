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
import hashlib
import re
from typing import Any
from urllib.parse import urlsplit

from season_numbering import Season, read_seasons

# TMDB's size for episode pictures: 300 by 169, whole. Its 600 by 900 cut-out,
# which many servers name, keeps only a tall strip from the middle of the scene.
EPISODE_PICTURE = "https://image.tmdb.org/t/p/w300/"
SHOW_PICTURE_USES = 3

_TMDB_PATH = re.compile(r"/t/p/[^/]+/([^/]+)")

Episode = tuple[int, int]  # season, number


def _tmdb_file(url: Any) -> str | None:
    if not isinstance(url, str) or "image.tmdb.org" not in url:
        return None
    parts = urlsplit(url)
    match = _TMDB_PATH.fullmatch(parts.path) if parts.hostname == "image.tmdb.org" else None
    return match.group(1) if match else None


def _bare_name(url: str) -> str:
    return urlsplit(url).path.rsplit("/", 1)[-1].rsplit(".", 1)[0]


class _Season(Season):
    """A season with the pictures that its entries give each episode."""

    def __init__(self, days: Mapping[int, int | None], names: dict[int, set[str]]):
        super().__init__(days, names)
        self.pictures: dict[int, Counter] = {}

    def join(self, other: _Season) -> None:
        super().join(other)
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
        seasons = read_seasons(episodes, _Season)
        uses: dict[str, set[Episode]] = {}
        for episode in episodes:
            picture = self._picture(episode.get("stillUrl"))
            if picture and picture.startswith(EPISODE_PICTURE):
                uses.setdefault(picture, set()).add((episode["seasonNumber"], episode["episodeNumber"]))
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
