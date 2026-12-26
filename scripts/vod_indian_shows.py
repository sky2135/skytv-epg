"""Indian and Pakistani shows that a lookup by name misses.

Their names have no fixed spelling in Latin letters: "SeethaRama" and "Seetha Rama",
"Pehli Si Muhabbat" and "Mohabbat". Many servers also write the season behind the name,
"Kaatrukkenna Veli Season 1 Tamil HOTSTAR", and hardly any gives the year. On 25 December
2026 some 2,800 shows in the Indian and Pakistani folders of three servers had no details,
"The Family Man Season 3" and "Baakiyalakshmi" among them.

TMDB has fewer than 6,000 shows from there, so every title is compared with all of them by
its sound (see vod_indian_films). A name alone proves little, because many shows share one.
So the folder has to back what is found, with its networks or its language, or the title with
its year, its language or the day on which its first files came, and nothing may speak
against it.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Set
from datetime import date, timedelta
from functools import lru_cache
from typing import Any, NamedTuple

try:
    from .folder_networks import LABEL, NETWORK_SHARE, Folder, _networks
    from .vod_copies import HOME_SHARE, HOME_TITLES, identified
    from .vod_file_lengths import LONG_NAME, _NoAnswer
    from .vod_indian_films import _LABEL, COUNTRIES, EARLY, INDIAN, Films, _letters, latin, sound
    from .vod_series_language import language_word
    from .vod_show_episodes import ALIKE, FEW_EPISODES, NEAR_DAYS, Title, _alike, _is_same_day, _Show
except ImportError:
    from folder_networks import LABEL, NETWORK_SHARE, Folder, _networks
    from vod_copies import HOME_SHARE, HOME_TITLES, identified
    from vod_file_lengths import LONG_NAME, _NoAnswer
    from vod_indian_films import _LABEL, COUNTRIES, EARLY, INDIAN, Films, _letters, latin, sound
    from vod_series_language import language_word
    from vod_show_episodes import ALIKE, FEW_EPISODES, NEAR_DAYS, Title, _alike, _is_same_day, _Show

# A folder speaks for a language, or a country, that its name says or that at least half of what is
# identified in it has, when that is so much.
HOME, MIN_IDENTIFIED = 0.5, 5
# How two names can agree, the closest first, and how many letters the compared part needs when only
# the language of the folder backs a show, when its network, year or episodes do, and when the episodes
# and one of the others do. Measured by taking the right show of 4,900 known titles out of the lists:
# with fewer letters "Shoorveer" became "Survivor", and "Shikaari" "Scary". "Nearly" is one letter
# more, less or another in the sound: "Behen Darr Gayi Naa" and "Behan Darr Gayi Na".
LETTERS = {"written": (4, 3, 3), "sound": (6, 4, 4), "consonants": (None, 9, 6), "part": (None, 8, 8),
           "nearly": (12, 9, 9)}
# The kinds that settle it: beside a show of the same name, none that is only alike is looked for.
SAME_NAME = ("written", "sound")
# A server that holds so many more episodes than a show has holds another one, unless TMDB lacks most
# of them, or the name is too long to be shared by chance. The second one counts when more than the
# language backs the show, but its name is written in another way: "Fitrat" is no "Fittrat".
MORE_EPISODES, FAR_MORE_EPISODES = 1.5, 4
# These are made anew for each language, all others are translated.
MADE_FOR_EACH_LANGUAGE = frozenset({"Reality", "Talk", "News"})
# Everything from the season on is no part of the name.
SEASON = re.compile(r"[\s:|(-]+(?:(?:season|series|sn|s)\s*\.?\s*(\d{1,2})\b.*|season)$", re.I)
YEAR = re.compile(r"[\s-]+((?:19|20)\d{2})$")
NUMBER = re.compile(r"[\s-]+(\d{1,2})$")  # "Taaza Khabar 2" can be a season too.
# What one season takes from its show, as far as it has none of its own.
OF_SHOW = ("overview", "genres", "cast", "posterUrl", "backdropUrl", "adult")
# TMDB calls some of these shows English, "Koffee with Karan" for one. The country tells what they are in.
SPOKEN = {"IN": INDIAN - {"ur"}, "PK": frozenset({"ur"}), "BD": frozenset({"bn"})}


class Show(NamedTuple):
    """A show as TMDB lists it."""
    tmdb_id: str
    title: str
    original: str
    released: str  # may be empty
    votes: int
    language: str
    countries: tuple[str, ...]

    @property
    def languages(self) -> Set[str]:
        """The languages it can be in."""
        return {self.language} if self.language in INDIAN else {
            language for country in self.countries for language in SPOKEN.get(country, ())}


class _Place:
    """What the name of a folder and the shows identified in it say about the others."""

    def __init__(self, details: Iterable[Mapping[str, Any]], named: str | None):
        known = [show for show in details if identified(show)]
        self.folder, self.size, own = Folder(known), len(known), INDIAN & {named}  # "SUN TAMIL"
        languages = {language: count for language, count in self.folder.languages.items() if language in INDIAN}
        self.is_indian = bool(own) or self.size >= MIN_IDENTIFIED and sum(languages.values()) >= HOME * self.size
        self.languages = own | {language for language, count in languages.items()
                                if count >= max(HOME_TITLES, HOME_SHARE * self.size)}
        self.main_language = own | {language for language, count in languages.items() if count >= HOME * self.size}
        years = sorted(int(show["releaseDate"][:4]) for show in known if show.get("releaseDate"))
        self.first_year = years[len(years) // 50] if years else 0  # One in fifty is a wrong year, not a rule.


class _Name(NamedTuple):
    """A name under which the show of a title can be listed."""
    text: str
    is_part: bool  # whether it lacks something that made the title one season of the show
    season: int | None = None  # which the show has to have


class _Wanted:
    """What the title of a show says: the names it can be listed under, its year, languages and networks."""

    def __init__(self, title: Title, networks: Collection[str]):
        name = title.plain_name
        season, own = SEASON.search(title.title), SEASON.sub("", name)
        made = YEAR.search(own)
        stem = YEAR.sub("", own)
        number, last = NUMBER.search(stem), stem.split()[-1] if stem.split() else ""
        self.year = int(title.year or made and made[1] or 0) or None
        self.is_later_season = bool(number or season and season[1] and int(season[1]) > 1)
        names = [_Name(title.title, False),  # TMDB too has a "Rafta Rafta (2024)".
                 _Name(name, bool(season) and own == name), _Name(own, bool(season)), _Name(stem, bool(season or made))]
        if number:
            names.append(_Name(NUMBER.sub("", stem), True, int(number[1])))
        elif _letters(last) in networks:  # "Qurbaan Hua ZEE5"
            names.append(_Name(stem.removesuffix(last), bool(season or made)))
        self.names = [name for name in {name.text: name for name in reversed(names)}.values() if _letters(latin(name.text))][::-1]
        self.networks = {_letters(label) for label in (*LABEL.findall(title.title), last) if len(_letters(label)) > 2}
        self._languages = {word: language for word in re.findall(r"[^\W\d_]{3,}", title.title)
                           if (language := language_word(word)) in INDIAN}
        self.languages = set(self._languages.values())  # "Weekend With Ramesh Kannada"

    def is_other_edition(self, show: Show, genres: Collection[str]) -> bool:
        """Whether the title is the same show in another language: "Bigg Boss Marathi"."""
        own = _letters(show.title) + _letters(show.original)
        named = {language for word, language in self._languages.items() if _letters(word) not in own}
        return bool(named) and show.languages.isdisjoint(named) and not (
            genres and MADE_FOR_EACH_LANGUAGE.isdisjoint(genres))


class _Found(NamedTuple):
    show: _Show
    is_part: bool  # whether the title is one season of it, or may be


def _less_a_letter(key: str) -> set[str]:
    """A sound, and what is left of it without one of its letters. Two that share any differ by one letter."""
    return {key, *(key[:at] + key[at + 1:] for at in range(len(key)))}


class _Finder:
    """Finds the show of a title among all from these countries."""

    def __init__(self, shows: Iterable[Show], networks: Collection[str], client: Any):
        self._shows, self._networks, self._client = Films(shows), networks, client
        self.show = lru_cache(maxsize=None)(self._ask)
        self._nearly: dict[str, set[tuple[str, str]]] = defaultdict(set)
        for show in self._shows.by_id.values():
            for key in {sound(latin(name)) for name in (show.title, show.original)}:
                if len(key) >= min(LETTERS["nearly"]) - 1:
                    for rest in _less_a_letter(key):
                        self._nearly[rest].add((show.tmdb_id, key))

    def nearly(self, name: str) -> tuple[int, set[Show]]:
        """How many letters the sound of a name has, and the shows whose sound differs from it by one."""
        key = sound(latin(_LABEL.sub("", name).strip() or name))
        found = {entry for rest in _less_a_letter(key) for entry in self._nearly.get(rest, ())}
        return len(key), {self._shows.by_id[tmdb_id] for tmdb_id, other in found
                          if re.findall("[0-9]+", other) == re.findall("[0-9]+", key)}

    def _ask(self, tmdb_id: str) -> _Show | None:
        answer = self._client.show(tmdb_id)
        if answer is None:
            raise _NoAnswer
        return _Show(tmdb_id, answer["details"], answer["seasons"]) if answer else None  # TMDB may have deleted it.

    def find(self, title: Title, place: _Place) -> _Found | None:
        """The only show that fits."""
        wanted, alike = _Wanted(title, self._networks), defaultdict(Counter)
        for name in wanted.names:
            for kind, letters, show in self._shows.alike(name.text):
                alike[kind, name][show] = max(letters, alike[kind, name][show])
            letters, shows = self.nearly(name.text)
            alike["nearly", name].update(dict.fromkeys(shows, letters))
        for kind, needed in LETTERS.items():
            for name in wanted.names:
                fitting, namesakes = [], alike[kind, name]
                is_alone = kind in SAME_NAME and len({show.language for show in namesakes}) == 1
                for show, letters in namesakes.items():
                    if name.season and not ((known := self.show(show.tmdb_id)) and name.season in known.seasons):
                        continue
                    proofs = self._proofs(title, wanted, show, place, kind, is_alone=is_alone)
                    enough = needed[min(2, len(proofs - {"language"})) if "episodes" in proofs else proofs != {"language"}]
                    if proofs and enough and letters >= enough:
                        fitting.append((proofs, show))
                if fitting:
                    return self._only(title, wanted, name, fitting)
                if namesakes and kind in SAME_NAME:
                    return None
        return None

    def _proofs(self, title: Title, wanted: _Wanted, listed: Show, place: _Place, kind: str, *, is_alone: bool) -> set[str]:
        """What backs a show with the name of a title. Nothing does when something speaks against it."""
        show = self.show(listed.tmdb_id) if not (place.languages | wanted.languages).isdisjoint(listed.languages) else None
        if show is None or wanted.is_other_edition(listed, show.details.get("genres") or ()):
            return set()
        if not any(show.details.get(key) for key in ("releaseDate", "overview", "posterUrl")):
            return set()  # An empty entry, sometimes beside the real one: "Pakistan Idol".
        held, has, is_long = title.episodes, sum(show.seasons.values()), len(_letters(title.plain_name)) >= LONG_NAME
        proofs, networks, share = set(), _networks(show.details), place.folder.share(show.details)
        if share >= NETWORK_SHARE or any(
                _letters(network).startswith(label) for network in networks for label in wanted.networks):
            proofs.add("network")
        elif networks and place.folder.speaks_for_networks and share * place.size < HOME_TITLES:
            return set()
        spoken = place.main_language | wanted.languages
        if not spoken.isdisjoint(listed.languages) or not spoken and is_alone and is_long:
            proofs.add("language")  # In a folder of several, a long name that no show of another language has tells it.
        if held.total > FEW_EPISODES and _alike(held, show) >= ALIKE:
            proofs.add("episodes")
        if listed.tmdb_id == title.tmdb_id:
            proofs.add("server")  # It gave this ID itself.
        if held.came and listed.released:
            passed = date.fromisoformat(held.came) - date.fromisoformat(listed.released)
            if passed < -EARLY and not (kind == "written" and has <= FEW_EPISODES):
                return set()  # Its files are older than that show. TMDB's own dates are guesses where it lacks the episodes.
            if kind in SAME_NAME and timedelta(0) <= passed <= timedelta(days=NEAR_DAYS):
                proofs.add("day")  # The files began to come when the show began.
        if listed.released:
            began, latest = int(listed.released[:4]), max(held.seasons, default=1)
            is_older = wanted.is_later_season or latest > 1 and latest in show.seasons or "network" in proofs and (
                is_long or "episodes" in proofs or not wanted.year)
            if began < (wanted.year - 1 if wanted.year else place.first_year) and not is_older:
                return set()
            if wanted.year and began > wanted.year + 1:
                return set()
            if wanted.year and began >= wanted.year - 1:
                proofs.add("year")
        more = MORE_EPISODES if proofs == {"language"} else FAR_MORE_EPISODES if kind != "written" else None
        if more and has > FEW_EPISODES and held.total > more * has and not is_long:
            return set()
        return proofs

    def _only(self, title: Title, wanted: _Wanted, name: _Name, fitting: list[tuple[set[str], Show]]) -> _Found | None:
        """The show for which most speaks, the network before all. TMDB has some twice, with the same first day or none."""
        def weight(entry: tuple[set[str], Show]) -> tuple[bool, int, bool]:
            proofs, show = entry
            return "network" in proofs, len(proofs), show.language in INDIAN

        most = max(map(weight, fitting))
        best = [entry for entry in fitting if weight(entry) == most]
        best = [entry for entry in best if entry[1].released] or best
        (proofs, first), *others = sorted(best, key=lambda entry: (-entry[1].votes, int(entry[1].tmdb_id)))
        if not all(_is_same_day(first.released, other.released) for _proofs, other in others):
            return None
        show, held = self.show(first.tmdb_id), title.episodes.seasons
        begins = not held or 1 in held and (not show.seasons or 1 in show.seasons)
        return _Found(show, name.is_part or not begins or bool(wanted.year) and "year" not in proofs)


def settle(titles: Iterable[Title], client: Any, languages: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """The details to use, by content ID, for the shows of all lists that have none.

    ``client`` asks TMDB for its lists and shows as far as its allowance goes, and keeps the answers.
    ``languages`` are those that the names of the folders say.
    """
    titles = list(titles)
    shown = defaultdict(list)
    for title in titles:
        shown[title.folder].append(title.details)
    places = {folder: place for folder, details in shown.items() if (place := _Place(details, languages.get(folder))).is_indian}
    unknown = [title for title in titles if title.folder in places and not identified(title.details)]
    if not unknown:
        return {}
    lists = [client.shows_in(language) for language in sorted(INDIAN)] + [client.shows_from(country) for country in sorted(COUNTRIES)]
    if None in lists:
        print(f"series: {lists.count(None)} of {len(lists)} lists of Indian shows are still to fetch. No name is compared "
              "before all are there.")
        return {}
    networks = {_letters(network) for title in titles for network in _networks(title.details)}
    begun = (date.today() + timedelta(days=NEAR_DAYS)).isoformat()
    shows = {show[0]: Show(*show[:6], tuple(show[6])) for shows in lists for show in shows if show[3] <= begun}
    finder, settled, waiting, parts = _Finder(shows.values(), networks, client), {}, 0, 0
    for title in unknown:
        try:
            found = finder.find(title, places[title.folder])
        except _NoAnswer:
            waiting += 1
            continue
        if found is None:
            continue
        details = found.show.details
        # With the ID of the show, an app would join its seasons to one card and open only one of them.
        settled[title.content_id] = dict(title.details, ofShow={key: details.get(key) for key in OF_SHOW}) if (
            found.is_part) else dict(details, rejectedIdentity=title.tmdb_id not in (None, details["tmdbId"]))
        parts += found.is_part
    print(f"series: {len(settled):,} of {len(unknown):,} Indian shows without details were found by the sound of their "
          f"name, {parts:,} of them as one season; {waiting:,} wait for TMDB.")
    return settled
