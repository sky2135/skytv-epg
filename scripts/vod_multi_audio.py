"""Copies of a movie or show that hold several sound tracks.

Providers list "Harry Potter (2026) [ENG]" beside "Harry Potter (2026) [MULTI]". Nothing in their
data says what the second one holds, so both were English, and an app, which offers one choice per
set of languages, showed one of the two and hid the other. They are not the same thing: on
26 December 2026 the English of that [MULTI] copy was the version with a narrator for blind people.

* ``names_too_few`` finds the copies that say they hold several languages while the lists name one
  at most. They are published with ``moreLanguages: true``. No language is guessed.
* ``file_languages`` gives all languages of a copy whose file was opened and read. The few of them
  stand in ``data/vod_file_languages.json`` and count like a provider's own field for audio.
"""
from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

try:
    from .vod_reviewed_corrections import _signature
    from .vod_series_language import _CODES, _label, _title_suffix
except ImportError:
    from vod_reviewed_corrections import _signature
    from vod_series_language import _CODES, _label, _title_suffix

FIELD = "moreLanguages"
DATA = Path(__file__).resolve().parents[1] / "data" / "vod_file_languages.json"
_ROW = {"serverId", "kind", "recordId", "title", "languages", "readOn"}

# No film is called "Multi Audio", so these count anywhere: "Dual.Audio", "MultiAudio", "Multi Language".
_TRACKS = re.compile(r"\b(?:multi|dual)[ ._-]?(?:audio|lang(?:uage)?s?)\b", re.I)
# "Le Message (1976) MULTI", "Shin.Ultraman.2022.1080p.DUAL.2.0". Before the year it is a name: "Dual (2022)".
_BEHIND_YEAR = re.compile(r"\S.*\b(?:19|20)\d{2}\b.*\b(?:multi|dual)\b(?![ ._-]?sub)", re.I)
# "VOD | MultiAudio", "NETFLIX (MULTI LANGUAGE)", but not "NETFLIX [MULTI-SUB]", which speaks of subtitles.
_FOLDER = re.compile(
    r"\b(?:multi|dual)(?:[ ._-]?(?:audio|lang(?:uage)?s?|lingual))?\b(?![ ._-]?sub)|\b(?:multi|bi)lingual\b", re.I)


def names_too_few(title: str | None, folder: str | None, languages: Collection[str]) -> bool:
    """Whether a copy says that it holds several languages, of which ``languages`` names one at most.

    Its own label decides. A folder decides only for a title that names no language: in
    "KOREAN (MULTI LANGUAGE)" stand "Doctor Prisoner (Tamil)" and "Doctor Prisoner (Hindi)".
    """
    if len(set(languages) & _CODES) > 1:
        return False
    title = title or ""
    if _TRACKS.search(title) or _BEHIND_YEAR.search(title):
        return True
    behind_bar = title.rpartition("|")[2] if "|" in title else ""  # "Visfot - 2024 | Hindi"
    named, several = _title_suffix(title) or _label(behind_bar, misspelt=True) or ([], False)
    return several or not named and bool(_FOLDER.search(folder or ""))


def is_valid(item: Mapping[str, Any]) -> bool:
    """Whether a published title has no mark, or a right one."""
    return FIELD not in item or item[FIELD] is True and len(set(item["languages"]) & _CODES) < 2


def _validate(document: Any) -> dict[tuple[str, str, str], dict[str, Any]]:
    if not isinstance(document, dict) or set(document) != {"version", "about", "files"} or document["version"] != 1:
        raise ValueError("Invalid list of file languages.")
    result = {}
    for row in document["files"]:
        if (not isinstance(row, dict) or set(row) != _ROW or not re.fullmatch(r"server_[1-9][0-9]?", row["serverId"])
                or row["kind"] not in {"movie", "series"} or not re.fullmatch(r"[0-9]{1,10}", row["recordId"])
                or not _signature(row["title"]) or date.fromisoformat(row["readOn"]).isoformat() != row["readOn"]):
            raise ValueError("Invalid file in the list of file languages.")
        languages = row["languages"]
        if not languages or len(set(languages)) != len(languages) or not _CODES.issuperset(languages):
            raise ValueError("Invalid languages in the list of file languages.")
        key = row["serverId"], row["kind"], row["recordId"]
        if key in result:
            raise ValueError("A file stands twice in the list of file languages.")
        result[key] = row
    return result


@lru_cache(maxsize=1)
def _files() -> dict[tuple[str, str, str], dict[str, Any]]:
    return _validate(json.loads(DATA.read_text(encoding="utf-8")))


def file_languages(server_id: str, kind: str, item: Mapping[str, Any]) -> list[str]:
    """The languages read from the file of this copy, or none.

    A provider gives the number of a title that left to another one, so the title must be the same.
    """
    row = _files().get((server_id, kind, str(item.get("id"))))
    return list(row["languages"]) if row and _signature(item.get("title")) == _signature(row["title"]) else []
