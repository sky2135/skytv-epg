#!/usr/bin/env python3
"""The names of episodes that a service lists only by number.

"Breaking Bad - S02E05" is all that many uploads say. TMDB has the names. They
belong to an upload only when it numbers the season the way TMDB does, because
a wrong name is worse than a number:

* the air dates or the names that the upload does have agree with TMDB's; or
* nothing can be compared, and the season ends with the same number. The last
  season of a running show may still be shorter.

``collect`` asks TMDB for the shows of the published lists, within a time
budget, and keeps the answers in one file. ``show_extras`` publishes them with
the next lists. The format is in docs/SHOW_EXTRAS.md.
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import gzip
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from typing import Any
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_skytvplayer_catalog as catalog
import build_vod_catalogs as vod
from season_numbering import Season, air_day, read_seasons
from vod_tmdb import TmdbClient
from vod_verification_rate_limit import PacedSession, SharedRateLimiter, VerificationDeferred

CACHE_VERSION = 1
# TMDB sends up to 20 parts with one answer, but a long show with its guests is several MB.
SEASONS_A_REQUEST = 8
MAX_REQUESTS_A_SHOW = 12
# A running show gets new episodes; the others change only when somebody corrects TMDB.
RUNNING_DAYS, FINISHED_DAYS = 7, 180
MAX_NAME_LENGTH = 150
# An upload that goes on longer than this holds another show, or two seasons in one.
LONGER_SHARE = 1.25
DEFAULT_CACHE = Path(".build/episode-names/names.json.gz")

_RUNNING = frozenset({"Returning Series", "In Production", "Planned", "Pilot"})
_WORDS = re.compile(r"[^\W_]+")
_NO_NAMES = frozenset({"tba", "tbd", "tbc", "to be announced", "to be confirmed", "untitled",
                       "first episode", "last episode", "final episode"})
_EPISODE = "episode ep épisode episodio episódio epizod epizoda capítulo capitulo folge bölüm odcinek aflevering avsnitt afsnit jakso серия серія".split()
_COUNTED = frozenset((*_EPISODE, *"season series staffel saison temporada sezon show part chapter teil".split()))
_COUNT = re.compile(r"\d+|s\d+|(?:s\d+)?e\d+")  # "5", "s11e01"
_NUMBER_FIRST = re.compile(rf"\A(?:{'|'.join(_EPISODE)})\.? ?#?\d+ ?[:.|–—-]+ ?(?=\S)", re.I)
_STATED = re.compile(r"(?<![^\W\d_])E(?:p(?:isode)?)?[ ._-]?(\d{1,4})(?![^\W_])", re.I)


@dataclass
class ListedSeason:
    """A season as TMDB lists it."""

    last: int                                               # the number of its last episode
    names: dict[int, str] = field(default_factory=dict)     # only real names, not "Episode 5"
    days: dict[int, int] = field(default_factory=dict)      # when each was first shown

    def as_season(self) -> Season:
        return Season({number: self.days.get(number) for number in range(1, self.last + 1)},
                      {number: {_plain(name)} for number, name in self.names.items()})


@dataclass
class ListedShow:
    asked: str                                              # the day TMDB was asked
    running: bool
    seasons: dict[int, ListedSeason]

    @property
    def open_season(self) -> int | None:
        """The season that can still get episodes."""
        return max(self.seasons, default=None) if self.running else None

    def due(self, today: str) -> bool:
        age = date.fromisoformat(today) - date.fromisoformat(self.asked)
        return age.days >= (RUNNING_DAYS if self.running else FINISHED_DAYS)


def _plain(name: str) -> str:
    return " ".join(_WORDS.findall(unicodedata.normalize("NFKC", name).casefold()))


def _said(name: str) -> list[str]:
    """The words of a name without its numbers."""
    return [word for word in _plain(name).split() if not _COUNT.fullmatch(word)]


def real_name(name: Any, number: int) -> str | None:
    """The name, unless it only says which episode it is: "Episode 5", "5. Bölüm", "S11E05", "Last Episode", "TBA".

    "Episode 9" as the first of season 2 is none either: the show counts on.
    """
    if not isinstance(name, str):
        return None
    name = _NUMBER_FIRST.sub("", " ".join(name.split()))
    plain, said = _plain(name), _said(name)
    if not plain or plain in _NO_NAMES or (
            _COUNTED.issuperset(said) if said else not plain.replace(" ", "").isdigit() or plain.lstrip("0") == str(number)):
        return None
    return name[:MAX_NAME_LENGTH].rstrip()


def _telling(names: Mapping[int, str]) -> dict[int, str]:
    """The names without those that most of a season share but for a number: the show's own name, "Week 3"."""
    said = {number: " ".join(_said(name)) for number, name in names.items()}
    shared = {text for text, uses in Counter(said.values()).items() if text and uses > 2 and 2 * uses > len(names)}
    return {number: name for number, name in names.items() if said[number] not in shared}


def states_another_number(title: Any, number: int) -> bool:
    """Whether the service's own title is about another episode: "Kanaa_E257_03.08.23", listed as episode 1."""
    stated = {int(found) for found in _STATED.findall(title)} if isinstance(title, str) else ()
    return bool(stated) and number not in stated


def read_season(answer: Any) -> ListedSeason | None:
    """TMDB's answer for one season. None when it isn't one, or has no episodes yet."""
    episodes = answer.get("episodes") if isinstance(answer, Mapping) else None
    found = ListedSeason(0)
    for episode in episodes if isinstance(episodes, list) else ():
        number = episode.get("episode_number") if isinstance(episode, Mapping) else None
        if type(number) is not int or number < 1:
            continue
        found.last = max(found.last, number)
        if name := real_name(episode.get("name"), number):
            found.names[number] = name
        if day := air_day(episode.get("air_date")):
            found.days[number] = day
    found.names = _telling(found.names)
    return found if found.last else None


def ask(client: TmdbClient, tmdb_id: str, seasons: int, today: str) -> ListedShow | None:
    """Everything TMDB lists for a show; None when it can't be asked now."""
    wanted, found, details = list(range(1, max(seasons, 1) + 1)), {}, None
    size = SEASONS_A_REQUEST
    for _ in range(MAX_REQUESTS_A_SHOW):
        part, wanted = wanted[:size], wanted[size:]
        state, answer = client._request(f"/tv/{tmdb_id}", {
            "language": "en-US", "append_to_response": ",".join(f"season/{number}" for number in part)})
        if state == "not_found":
            return ListedShow(today, False, {})
        if state != "ok":
            if len(part) > 1:  # perhaps too long an answer
                wanted, size = part + wanted, 1
                continue
            if details is None:
                return None
            answer = {}
        found.update((number, answer.get(f"season/{number}")) for number in part)
        if details is None:
            details = answer
            # Seasons can be named by their year, and a show can have more than the list says.
            wanted += [number for season in details.get("seasons") or () if isinstance(season, Mapping)
                       and type(number := season.get("season_number")) is int and number > 0
                       and number not in found and number not in wanted]
        if not wanted:
            break
    return ListedShow(today, details.get("status") in _RUNNING, {
        number: season for number, answer in sorted(found.items()) if (season := read_season(answer))
    }) if details is not None else None


def ends_alike(last: int, show: ListedShow, number: int) -> bool:
    """What an app can see by itself: the season ends with the same episode, or is still coming."""
    listed = show.seasons[number].last
    return last == listed or (number == show.open_season and last < listed)


def numbered_as_listed(own: Season, show: ListedShow, number: int) -> bool | None:
    """Whether an upload has a season as TMDB lists it. None where nothing can be compared and another episode is the last."""
    compared = own.agrees_with(show.seasons[number].as_season())
    return compared if compared is not None else ends_alike(max(own.numbers), show, number) or None


def listed_seasons(show: ListedShow, seasons: Mapping[int, Season]) -> set[int]:
    """The seasons of TMDB's list that an upload has. None of them unless the upload is clearly the show of that list.

    One season must be TMDB's. None may be another one, or go on far beyond it: the American
    "Shark Tank" stands under the ID of the Australian one, whose seasons are half as long.
    """
    numbers = seasons.keys() & show.seasons.keys()
    same = {numbered_as_listed(seasons[number], show, number) for number in numbers}
    longer = any(max(seasons[number].numbers) > LONGER_SHARE * show.seasons[number].last + 1 for number in numbers)
    return set(numbers) if True in same and False not in same and not longer else set()


def name_parts(show: ListedShow, entries: Mapping[str, Mapping[int, Season]], unlisted: bool) -> dict[str, Any]:
    """What an app needs to name the episodes of a show; empty where no upload would get a name from it.

    ``entries`` are the seasons of each upload whose episodes the guide knows,
    ``unlisted`` says that there are more uploads.
    """
    names: dict[str, dict[str, str]] = {}
    last: dict[str, int] = {}
    numbered: dict[str, dict[str, bool]] = {}
    for number, listed in show.seasons.items():
        useful, differ = unlisted, {}
        for content_id, seasons in entries.items():
            if number not in seasons:
                continue
            own = seasons[number]
            same = bool(numbered_as_listed(own, show, number))
            if same is not ends_alike(max(own.numbers), show, number):
                differ[content_id] = same
            useful = useful or (same and len(own.names) < len(own.numbers))
        if useful and listed.names:
            names[str(number)] = {str(episode): name for episode, name in sorted(listed.names.items())}
            last[str(number)] = listed.last
            for content_id, same in differ.items():
                numbered.setdefault(content_id, {})[str(number)] = same
    if not names:
        return {}
    return {"names": names, "last": last, **({"numbered": numbered} if numbered else {}),
            **({"running": show.open_season} if str(show.open_season) in names else {})}


def named_alike(parts: Mapping[str, Any], content_id: str, season: int, last: int) -> bool:
    """The rule of an app: whether an upload whose season ends with ``last`` takes the names of that season."""
    number = str(season)
    if number not in parts.get("names", {}):
        return False
    known = parts.get("numbered", {}).get(content_id, {}).get(number)
    return known if known is not None else (
        last == parts["last"][number] or (season == parts.get("running") and last < parts["last"][number]))


def check_parts(parts: Mapping[str, Any]) -> int:
    """The number of names, when the parts fit together as ``name_parts`` makes them."""
    names, last, running = parts.get("names", {}), parts.get("last", {}), parts.get("running")
    fits = names.keys() == last.keys() and (running is None or str(running) in names)
    for number, season in names.items():
        fits = fits and bool(season) and all(isinstance(name, str) and name.strip() for name in season.values()) \
            and 0 < min(map(int, season)) and max(map(int, season)) <= last[number]
    for seasons in parts.get("numbered", {}).values():
        fits = fits and seasons.keys() <= names.keys() and all(type(same) is bool for same in seasons.values())
    if not fits:
        raise ValueError("The names of a show's episodes do not fit together.")
    return sum(map(len, names.values()))


# --- The answers between two builds ------------------------------------------

def load(path: Path) -> dict[str, ListedShow]:
    try:
        content = json.loads(gzip.decompress(path.read_bytes()))
        if content["version"] != CACHE_VERSION:
            return {}
        return {tmdb_id: ListedShow(asked, running, {
            int(number): ListedSeason(last, {int(key): name for key, name in names.items()},
                                      {int(key): day for key, day in days.items()})
            for number, (last, names, days) in seasons.items()})
            for tmdb_id, (asked, running, seasons) in content["shows"].items()}
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError):
        return {}  # it is filled again


def save(path: Path, shows: Mapping[str, ListedShow]) -> None:
    content = {"version": CACHE_VERSION, "shows": {
        tmdb_id: [show.asked, show.running, {number: [season.last, season.names, season.days]
                                             for number, season in show.seasons.items()}]
        for tmdb_id, show in sorted(shows.items())}}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(gzip.compress(catalog.json_bytes(content), mtime=0))
    temporary.replace(path)


# --- Which shows, and in which order -----------------------------------------

def published_shows(app_dir: Path) -> Iterator[tuple[str, Mapping[str, Any], Sequence[Mapping[str, Any]]]]:
    """(server, show, its episodes as far as they are known) for every identified show of the published lists."""
    index = vod._read_bounded_json(app_dir / "index.json", vod.MAX_INDEX_BYTES, "App index")
    for server in index["servers"]:
        for shard in catalog.read_artifact(app_dir, server["series"])["shards"]:
            for item in catalog.read_artifact(app_dir, shard)["items"]:
                if item.get("tmdbId"):
                    yield server["serverId"], item, item["episodes"] or [
                        episode for reference in item.get("episodeFiles") or []
                        for episode in catalog.read_artifact(app_dir, reference)["items"]]


def waiting(shows: Iterable[tuple[str, Mapping[str, Any], Sequence[Mapping[str, Any]]]],
            known: Mapping[str, ListedShow], today: str) -> list[tuple[str, int]]:
    """The shows to ask for with their number of seasons: new ones before old answers, the best known first."""
    found: dict[str, list] = {}
    for _server, item, episodes in shows:
        show = found.setdefault(str(item["tmdbId"]), [0.0, 0])
        show[0] = max(show[0], item.get("popularity") or 0)
        show[1] = max(show[1], item.get("seasonCount") or 0)
    due = [(tmdb_id in known, -popularity, tmdb_id, seasons) for tmdb_id, (popularity, seasons) in found.items()
           if tmdb_id not in known or known[tmdb_id].due(today)]
    return [(tmdb_id, seasons) for _known, _popularity, tmdb_id, seasons in sorted(due)]


def collect(work: Sequence[tuple[str, int]], known: dict[str, ListedShow], today: str, *, token: str, api_key: str,
            seconds: float, rate: float = 15, workers: int = 6) -> dict[str, int]:
    """Ask TMDB for as many shows as the time allows."""
    limiter = SharedRateLimiter(rate=rate, deadline=time.time() + seconds)
    local, counts = threading.local(), {"waiting": len(work), "asked": 0, "failed": 0}

    def one(show: tuple[str, int]) -> ListedShow | None | bool:
        if limiter.last_deferred or limiter.remaining_seconds <= 0:
            return False
        if not hasattr(local, "client"):
            local.client = TmdbClient(Path(os.devnull), token=token, api_key=api_key, max_requests=None,
                                      session=PacedSession(limiter), max_elapsed_seconds=seconds)
        try:
            return ask(local.client, *show, today)
        except VerificationDeferred:
            return False

    with ThreadPoolExecutor(workers) as pool:
        for (tmdb_id, _seasons), answer in zip(work, pool.map(one, work)):
            if answer:
                known[tmdb_id] = answer
                counts["asked"] += 1
            elif answer is None:
                counts["failed"] += 1
    return {**counts, "requests": limiter.snapshot()["wireAttempts"]}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("collect",))
    parser.add_argument("--app-dir", type=Path, required=True, help="the published lists")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--seconds", type=float, default=1800)
    args = parser.parse_args(argv)
    token, api_key = (os.environ.get(name, "").strip() for name in ("TMDB_READ_ACCESS_TOKEN", "TMDB_API_KEY"))
    if not (token or api_key):
        print("TMDB needs a key.", file=sys.stderr)
        return 1
    today = datetime.now(timezone.utc).date().isoformat()
    known = load(args.cache)
    counts = collect(waiting(published_shows(args.app_dir), known, today), known, today,
                     token=token, api_key=api_key, seconds=args.seconds)
    save(args.cache, known)
    print("Episode names: " + json.dumps({**counts, "known": len(known)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
