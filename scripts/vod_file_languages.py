"""Languages of copies whose own file was opened and read.

Providers list "Harry Potter (2026) [ENG]" beside "Harry Potter (2026) [MULTI]". Nothing in their data says what the
second one holds, so both were English, and an app, which offers one choice per set of languages, showed one of the two
and hid the other. They are not the same thing: on 26 December 2026 the English of that [MULTI] copy was the version
with a narrator for blind people.

``data/vod_file_languages.json`` holds the copies that were read, among them the movies that server 2 calls "Multi Audio"
(``scripts/read_file_languages.py``). They count like a provider's own field for audio.
How apps tell the other copies of this kind apart is written in docs/VOD_VERSIONS.md.
"""
from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

try:
    from .vod_reviewed_corrections import _signature
    from .vod_series_language import _CODES
except ImportError:
    from vod_reviewed_corrections import _signature
    from vod_series_language import _CODES

DATA = Path(__file__).resolve().parents[1] / "data" / "vod_file_languages.json"
_ROW = {"serverId", "kind", "recordId", "title", "languages", "readOn"}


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


def file_languages(server_id: str, kind: str, record_id: Any, *titles: Any) -> list[str]:
    """The languages read from the file of this copy, or none.

    A provider gives the number of a title that left to another one, so one of its titles must be the same: the provider's,
    or the one that the guide gave the copy because the file holds another film (see vod_wrong_films).
    """
    row = _files().get((server_id, kind, str(record_id)))
    return list(row["languages"]) if row and _signature(row["title"]) in map(_signature, titles) else []
