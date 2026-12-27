"""Which languages a show is heard in, as its episode files say.

With each episode a provider sends the language of a sound track, read from the
file itself. Nothing else tells that the Korean show in "ENGLISH | NETFLIX" is
its English dub, or what a show speaks that nobody could identify.

It can only add a language: of a file with five tracks the provider sends one.
And it isn't always true. Many programs write English on every file they make,
so Pakistani, Turkish and Balkan shows say English, and one Indian network writes
Tamil on its Telugu and Kannada shows. The other shows of the folder decide what
to believe (``Folders``).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from typing import Any

try:
    from .build_vod_catalogs import LANGUAGE_CODES
    from .category_language import unpublished_folders
    from .vod_series_language import language_word
except ImportError:
    from build_vod_catalogs import LANGUAGE_CODES
    from category_language import unpublished_folders
    from vod_series_language import language_word


_CODES = LANGUAGE_CODES - {"und", "mul"}
_VARIETIES = {"nob": "no", "nno": "no", "cmn": "zh", "yue": "zh"}  # Bokmål, Nynorsk, Mandarin, Cantonese
MIN_FOLDER_SHOWS = 10  # identified, before a folder counts as one of English shows


def _spoken(episode: Mapping[str, Any]) -> set[str]:
    """The languages one episode's file names, as far as the lists can show them."""
    info = episode.get("info")
    audio = info.get("audio") if isinstance(info, Mapping) else None
    found = set()
    for track in audio if isinstance(audio, list) else [audio]:
        tags = track.get("tags") if isinstance(track, Mapping) else None
        name = tags.get("language") if isinstance(tags, Mapping) else None
        if isinstance(name, str) and len(name) <= 20:
            name = name.strip().casefold()
            found.add(_VARIETIES.get(name) or language_word(name))
    return found & _CODES


def seasons(payload: Any) -> list[tuple[Any, Any]]:
    """The groups of a show's episodes in a provider's answer, each with the season it stands under.

    A show with the seasons 0, 1, 2 and so on comes as a list of lists: PHP leaves such keys out when it writes JSON.
    """
    if isinstance(payload, Mapping):
        return list(payload.items())
    if isinstance(payload, list) and payload and all(isinstance(rows, list) for rows in payload):
        return list(enumerate(payload))
    return [(None, payload)]


def read(detail: Any) -> dict[str, Any] | None:
    """How many episodes a show has at the provider, and how many of them name each language."""
    groups = seasons(detail.get("episodes") if isinstance(detail, Mapping) else None)
    episodes = [row for _, rows in groups if isinstance(rows, list) for row in rows if isinstance(row, Mapping)]
    if not episodes:
        return None
    named = Counter(code for episode in episodes for code in _spoken(episode))
    return {"episodes": len(episodes), "languages": dict(sorted(named.items()))}


def is_valid(sound: Any) -> bool:
    """Whether a stored value is what ``read`` returns."""
    if sound is None:
        return True
    if not isinstance(sound, Mapping) or set(sound) != {"episodes", "languages"}:
        return False
    episodes, languages = sound["episodes"], sound["languages"]
    return (type(episodes) is int and episodes > 0 and isinstance(languages, Mapping)
            and all(code in _CODES and type(count) is int and 0 < count <= episodes
                    for code, count in languages.items()))


class Folders:
    """What the known shows of each folder prove about the languages in it."""

    def __init__(self, shows: Iterable[tuple[str, str | None, Collection[str]]]):
        """``shows``: the folder, the language an identified show was made in, and those its name or folder gives it."""
        self._made: dict[str, Counter[str]] = {}
        self._known: dict[str, Counter[str]] = {}
        for folder, original, named in shows:
            self._made.setdefault(folder, Counter()).update([original] if original else [])
            self._known.setdefault(folder, Counter()).update({original, *named} - {None, "und", "mul"})
        self.unpublished = unpublished_folders(self._made)

    def is_english(self, folder: str) -> bool:
        """Most shows here were made in English, as in "ENGLISH | NETFLIX" and "Disney+"."""
        made = self._made.get(folder, Counter())
        return (folder not in self.unpublished and made.total() >= MIN_FOLDER_SHOWS and made["en"] == max(made.values())
                and made["en"] >= 0.4 * made.total())

    def heard(self, folder: str, sound: Mapping[str, Any] | None) -> list[str]:
        """The languages to believe, the most frequent first."""
        if not sound or folder in self.unpublished:
            return []
        episodes, languages, english = sound["episodes"], sound["languages"], self.is_english(folder)
        named, known = sum(languages.values()), self._known.get(folder, Counter())

        def counts(code: str, count: int) -> bool:
            if code == "en":  # What programs write by themselves: only where it is no surprise.
                return english and 3 * count >= named and 4 * count >= episodes
            return (english or known[code] >= 2) and 4 * count >= named and 10 * count >= episodes
        return [code for code, count in sorted(languages.items(), key=lambda pair: (-pair[1], pair[0]))
                if counts(code, count)]


def worth_asking(published: Iterable[Mapping[str, Any]]) -> set[str]:
    """The published shows whose language their sound could settle.

    Those are the shows without a language, and those made in another language
    which stand among English ones and may be dubbed.
    """
    shows = []
    for item in published:
        original = item.get("originalLanguage") if (item.get("metadataMatch") or "").startswith("matched_") else None
        shows.append((item["id"], (item.get("category") or {}).get("name") or "", original,
                      item.get("languages") or ["und"], item.get("languageSource")))
    folders = Folders((folder, original, languages) for _id, folder, original, languages, _source in shows)
    return {identifier for identifier, folder, _original, languages, source in shows
            if languages == ["und"] and folder not in folders.unpublished
            or source == "verified_original" and "en" not in languages and folders.is_english(folder)}
