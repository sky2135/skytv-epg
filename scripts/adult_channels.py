"""Which channels and folders are for adults.

The app hides them from everybody who hides adult titles. So a name that only
sounds like one ("Adult Swim", "The Penthouse", "Sky Sport+ 18") must not count,
and a channel that is for adults must not pass because its folder is an ordinary
one, its name is Russian or "TV" is glued to it.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
from typing import Any, Sequence

try:
    from . import channel_countries
except ImportError:
    import channel_countries

# "For adults" as provider lists write it. A word that also means grown-ups in
# general stands here together with its "for", its "only" or its "channel".
_FOR_ADULTS = (
    "для взрослых", "взрослые каналы", "взрослый канал", "для дорослих", "за възрастни", "за возрасни", "за одрасле",
    "za odrasle", "dla dorosłych", "dla doroslych", "pro dospělé", "pre dospelých", "felnőtt", "felnőtteknek",
    "erwachsene", "erwachsenen", "volwassenen", "for voksne", "för vuxna", "aikuisviihde",
    "adultes", "adulto", "adultos", "adulti", "adulți", "për të rritur", "yetişkin", "yetişkinler", "yetişkinlere",
    "ενηλίκων", "ενήλικες", "للكبار فقط", "للبالغين", "بزرگسالان", "למבוגרים בלבד",
)
# The word in a kind of music, in the name of a cartoon network or in an amateurs' cup, and "young adults".
_NO_PROOF = re.compile(
    r"\badult[\s._-]+(?:swim|contemporary|alternative|education|animation)\b"
    r"|\b(?:pop|music|rock|young|musica|contemporaneo)[\s._-]+adult(?:s|o)?\b|\badulto[\s._-]+(?:contemporaneo|joven|jovem)\b"
    r"|\b(?:jovenes[\s._-]+adultos|jovens[\s._-]+adultos|jeunes[\s._-]+adultes|giovani[\s._-]+adulti|junge[\s._-]+erwachsene)\b"
    r"|\badult[\s._-]+(?:[\w'-]+[\s._-]+)?(?:kickball|softball|baseball|basketball|volleyball|dodgeball|pickleball|soccer"
    r"|football|futsal|hockey|tennis|golf|bowling|skating|league|tournament|nationals|championships?)\b"
)
_ADULT = re.compile(r"\badults?(?:\s?tv)?\b")
# Words and stations that say it in any folder. A station whose name is an ordinary word, too ("Venus", "Hot",
# "Juicy", "Penthouse"), is left to carried_by_operator.
_SURE = re.compile(
    r"\b(?:for\s+adults?|xxx|porn(?:o|os|hub|stars?|ography|ographic)?|eroti[ckq]\w*|onlyfans|hentai|blowjobs?|gang\s?bangs?"
    r"|(?<!\bc[\s-])anal|red\s*light|sextreme|sexation|sex\s?priv[ae]|sexto\s?senso|sexy\s?hot|erox+|exx+otica|extasy|dorcel"
    r"|barely\s?legal|reality\s?kings|evil\s?angel|beate[\s-]?uhse|cento\s?x\s?cento|private\s(?:gold|spice)"
    r"|vivid\s(?:red|touch)|penthouse\s?(?:gold|black|quickies)|shalun|russkaya\s?noch)\b"
    r"|\b(?:playboy|hustler|brazzers)(?:\s?(?:tv|hd))?\b"
    r"|\b(?:babes|dusk!?|vivid|nuart|penthouse)\s?tv\b"
    r"|(?:^|\W)18\s*\+(?:\W|$)"
    # "+18" by itself. In "Sky Sport+ 18" the plus belongs to the name.
    r"|(?<![\w+])(?<!\w\s)\+\s?18\b"
)
_SURE_IN_CYRILLIC = re.compile(r"(?<!\w)(?:эротик\w*|эротическ\w*|еротик\w*|еротичн\w*|порно\w*|русская ночь|нюарт)(?!\w)")
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_LABEL = re.compile(r"[:|]|\s-\s")
_QUALITY = frozenset({"tv", "channel", "sd", "hd", "fhd", "uhd", "4k", "hevc", "raw"})

# Deliberately narrow parental-safety skeleton.  It is not used for channel
# identity or general metadata normalization.  Keys are lowercase because the
# security normalizer casefolds before translating, covering capitals too.
_SKELETON = str.maketrans(
    {
        "α": "a",  # Greek alpha
        "а": "a",  # Cyrillic a (for example: Аdult)
        "ϲ": "c",  # Greek lunate sigma
        "σ": "c",  # NFKC/casefold result of Greek lunate sigma
        "с": "c",  # Cyrillic es (for example: erotiс)
        "ԁ": "d",  # Cyrillic Komi de (for example: Aԁult)
        "ε": "e",  # Greek epsilon
        "е": "e",  # Cyrillic ie (for example: еrotic)
        "ι": "i",  # Greek iota
        "і": "i",  # Ukrainian i (for example: erotіc)
        "ӏ": "l",  # Cyrillic palochka (for example: aduӏt)
        "ο": "o",  # Greek omicron (for example: Pοrn)
        "о": "o",  # Cyrillic o (for example: Pоrn)
        "ρ": "p",  # Greek rho
        "р": "p",  # Cyrillic er (for example: рorn)
        "ѕ": "s",  # Cyrillic dze
        "τ": "t",  # Greek tau
        "т": "t",  # Cyrillic te
        "υ": "u",  # Greek upsilon (for example: adυlt)
        "χ": "x",  # Greek chi (for example: ΧΧΧ)
        "х": "x",  # Cyrillic ha (for example: ххх)
        "×": "x",  # multiplication sign (for example: ×××)
        "у": "y",  # Cyrillic u (for example: plaуboy)
    }
)


def fold(value: object) -> str:
    """Fold Unicode disguises before applying parental-safety rules."""

    normalized = unicodedata.normalize(
        "NFKD", unicodedata.normalize("NFKC", str(value or ""))
    )
    characters: list[str] = []
    for character in normalized:
        category = unicodedata.category(character)
        if unicodedata.combining(character) or category in {"Cf", "Cs"}:
            continue
        if category == "Cc":
            # Newlines delimit the independently supplied evidence fields.
            # Preserve that boundary while dropping all other controls.
            if character.isspace():
                characters.append(" ")
            continue
        characters.append(character)
    folded = "".join(characters).casefold()
    return re.sub(r"\s+", " ", folded).strip()


_FOR_ADULTS_RE = re.compile(
    r"(?<!\w)(?:" + "|".join(sorted({fold(words).replace(" ", r"[\s._-]+") for words in _FOR_ADULTS})) + r")(?!\w)")


@lru_cache(maxsize=8192)
def _line_says_adult(line: str) -> bool:
    folded = fold(line)
    latin = folded.translate(_SKELETON)
    return bool(
        _SURE.search(latin) or _SURE_IN_CYRILLIC.search(folded)
        or _ADULT.search(_NO_PROOF.sub(" ", latin)) or _FOR_ADULTS_RE.search(_NO_PROOF.sub(" ", folded))
    )


def says_adult(text: object) -> bool:
    """Whether a folder, a channel's name or one of several lines of them says that it is for adults."""
    return any(_line_says_adult(line) for line in str(text or "").split("\n"))


def _is_adult(row: Any) -> bool:
    return row.metadata.genre == "adult" or row.metadata.content_rating == "adult"


def _words(name: str) -> list[str]:
    return [word for word in re.findall(r"\w+", fold(_BRACKETS.sub(" ", name))) if word not in _QUALITY]


def _operator_and_station(name: str) -> tuple[str, str]:
    """("claro", "venus") from "(AR) Claro VENUS", ("", "") from a name without an operator in front."""
    words = _words(name)
    while words and channel_countries.is_country(words[0]):
        words = words[1:]
    return (words[0], " ".join(words[1:])) if len(words) > 1 else ("", "")


def _carried(rows: Sequence[Any]) -> tuple[set[str], dict[tuple[str, str], set[str]]]:
    """The names in folders for adults, and what each operator has for adults outside of them."""
    stations: set[str] = set()
    carried: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in rows:
        if not _is_adult(row):
            continue
        if says_adult(row.category_name):
            stations.add(" ".join(_words(_LABEL.split(_BRACKETS.sub(" ", row.channel_name))[-1])))
        else:
            operator, station = _operator_and_station(row.channel_name)
            carried[row.server_id, operator].add(station)
    return stations, carried


def carried_by_operator(rows: Sequence[Any]) -> tuple[list[Any], int]:
    """Mark "Carib Venus" and "Claro VENUS", whose names alone say nothing, and count them.

    Three things have to agree. A folder for adults has a channel of this very
    name. The operator in front of the name stands on at least two more channels
    for adults of the same server, outside its folders for adults ("Claro
    PLAYBOY", "Claro SEXTREME"). And it is an operator, not a country: Russia's
    SHOT TV and Peru's Latina share their names with channels for adults.
    A reviewer's decision stays.
    """
    stations, carried = _carried(rows)
    output, marked = [], 0
    for row in rows:
        operator, station = _operator_and_station(row.channel_name)
        if (
            operator and len(station) > 3 and station in stations and len(carried[row.server_id, operator]) > 1
            and not _is_adult(row) and not row.metadata.locked and row.metadata.status != "approved"
        ):
            marked += 1
            evidence = {**row.metadata_evidence, "facets": {
                **row.metadata_evidence.get("facets", {}), "genre": "adult_station_of_operator"}}
            row = replace(row, metadata_evidence=evidence, metadata=replace(
                row.metadata, genre="adult", subgenres=[], sports=[], religions=[], audiences=["adults"], content_rating="adult"))
        output.append(row)
    return output, marked


# The app hides, locks and keeps out of its search what the guide is this sure of. Its line is at 0.9.
CONFIDENCE = 0.97


def with_certainty(rows: Sequence[Any]) -> tuple[list[Any], int]:
    """Say of the channels for adults how sure that is, and count those that said less.

    A row has one confidence, the lowest of all that is known about it. "Carib
    RedLight" was adult with the 0.78 of its country, so every app showed it to
    those who hide adult titles. Sure is what the folder or the name says, what a
    reviewer said, and a channel of an operator with more of them ("Carib
    Penthouse"). What only the channel register calls adult keeps its own
    confidence: Brazil's Canal Brasil shows such films at night.
    """
    _, carried = _carried(rows)
    output, raised = [], 0
    for row in rows:
        if _is_adult(row) and row.metadata.confidence < CONFIDENCE:
            operator, _ = _operator_and_station(row.channel_name)
            if (
                says_adult(f"{row.category_name}\n{row.channel_name}") or row.metadata.status == "approved"
                or operator and len(carried[row.server_id, operator]) > 2
            ):
                raised += 1
                row = replace(row, metadata=replace(row.metadata, confidence=CONFIDENCE))
        output.append(row)
    return output, raised
