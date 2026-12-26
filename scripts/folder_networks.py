"""Shows whose folder names the network they belong to.

A provider sorts many shows into the folder of one network: "ENGLISH | HBO MAX",
"BBC iPlayer", "ENGLISH | CBS". It also looks its shows up by name alone, so a
well-known show can carry the date and picture of a foreign namesake: the
"Chernobyl" of HBO became a Russian series of 2022, the "Criminal Minds" of CBS
the Korean one. The date then confirms the wrong show.

The folder settles it. Which networks a folder stands for is learned from the
shows identified in it, never from its name, and the right show must already be
identified somewhere in the lists, so nothing is looked up.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

try:
    from .vod_series_language import language_word
except ImportError:
    from vod_series_language import language_word

# A folder stands for the networks which at least a tenth of its shows are from,
# when those networks together made at least half of what is identified in it.
MIN_IDENTIFIED = 10
NETWORK_SHARE = 0.10
FOLDER_SHARE = 0.50
# A show keeps its identity unless the network's own show is far better known,
# or speaks the language of nearly the whole folder while this one does not.
KNOWN_VOTES = 20
KNOWN_RATIO = 10
LANGUAGE_SHARE = 0.85
LABEL = re.compile(r"[(\[]([^()\[\]]+)[)\]]")
YEAR = re.compile(r"\s*(?:19|20)\d{2}\s*")
# "Name That Tune (IT)" is the Italian show, whatever folder it is in.
HOME_COUNTRIES = frozenset(("US", "UK", "GB", "EN"))


class Show(NamedTuple):
    content_id: str
    folder: str  # of one server
    title: str
    name: str  # as it is looked up
    year: str | None
    details: Mapping[str, Any]


def _identified(metadata: Mapping[str, Any]) -> bool:
    return str(metadata.get("matchStatus") or "").startswith("matched_") and bool(metadata.get("tmdbId"))


def _networks(metadata: Mapping[str, Any]) -> set[str]:
    return {platform["name"] for platform in metadata.get("originalPlatforms") or () if platform.get("name")}


def _year(metadata: Mapping[str, Any]) -> int | None:
    value = str(metadata.get("releaseDate") or "")[:4]
    return int(value) if value.isdigit() else None


class Folder:
    """What is identified in a folder of one server."""

    def __init__(self, shows: Iterable[Mapping[str, Any]]):
        known = [show for show in shows if _identified(show)]
        self._size = len(known)
        self._counts = Counter(network for show in known for network in _networks(show))
        self.networks = {network for network, count in self._counts.items() if count >= NETWORK_SHARE * len(known)}
        own = sum(bool(_networks(show) & self.networks) for show in known)
        self.speaks_for_networks = len(known) >= MIN_IDENTIFIED and own >= FOLDER_SHARE * len(known)
        self.languages = Counter(show.get("originalLanguage") for show in known)
        language, count = self.languages.most_common(1)[0] if known else (None, 0)
        self.language = language if count >= LANGUAGE_SHARE * len(known) else None

    def share(self, show: Mapping[str, Any]) -> float:
        """How large a part of the folder is from the network of this show."""
        if self._size < MIN_IDENTIFIED:
            return 0
        return max((self._counts[network] for network in _networks(show)), default=0) / self._size


def _better_known(own: Mapping[str, Any], current: Mapping[str, Any], folder: Folder) -> bool:
    """Whether the network's own show clearly is what the folder holds."""
    votes, others = (int(show.get("voteCount") or 0) for show in (own, current))
    if votes >= KNOWN_VOTES and votes >= KNOWN_RATIO * max(others, 1):
        return True
    return (folder.language is not None and own.get("originalLanguage") == folder.language
            and current.get("originalLanguage") not in (None, folder.language))


def _title_decides(title: str, details: Mapping[str, Any]) -> bool:
    """Whether the title itself says which show it is: "Messiah (2001)", "Doc [ITA]"."""
    labels = LABEL.findall(title)
    if not _identified(details):
        return any(re.fullmatch(r"[A-Z]{2}", label) and label not in HOME_COUNTRIES for label in labels)
    return any(YEAR.fullmatch(label) or language_word(label) == details.get("originalLanguage") for label in labels)


def settle(shows: Iterable[Show]) -> dict[str, dict[str, Any]]:
    """The details to use instead, by content ID, from every show of all lists."""
    shows = list(shows)
    by_folder, works = defaultdict(list), defaultdict(dict)
    for show in shows:
        by_folder[show.folder].append(show.details)
        if show.name and _identified(show.details):
            works[show.name][show.details["tmdbId"]] = show.details
    folders = {folder: Folder(details) for folder, details in by_folder.items()}
    settled = {}
    for show in shows:
        folder, details = folders[show.folder], show.details
        if (not folder.speaks_for_networks or _networks(details) & folder.networks
                or _title_decides(show.title, details)):
            continue
        own = [work for work in works.get(show.name, {}).values()
               if work["tmdbId"] != details.get("tmdbId") and _networks(work) & folder.networks]
        if len(own) != 1:
            continue
        if _identified(details):
            fits = _better_known(own[0], details, folder)
        else:
            made = _year(own[0])
            fits = show.year is None or made is not None and abs(made - int(show.year)) <= 1
        if fits:
            settled[show.content_id] = dict(own[0], matchStatus="matched_search", rejectedIdentity=False)
    return settled
