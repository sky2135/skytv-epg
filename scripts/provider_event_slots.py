#!/usr/bin/env python3
"""Exact identities for provider slots whose event payload intentionally rotates.

The stream ID and numbered slot are durable; the text after the delimiter is
the current event.  These rules are deliberately anchored and are used only
when the provider category is unchanged, so an ordinary channel rename still
retains the stream-reuse quarantine.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass


_SPACE_RE = re.compile(r"\s+")
_EVENT_CATEGORY_RE = re.compile(
    r"\b(?:PPV|LIVE\s+EVENTS?|EVENTS?)\b", re.IGNORECASE
)


def exact_text_key(value: object) -> str:
    """Normalize only Unicode, case, and whitespace for exact comparisons."""

    text = unicodedata.normalize("NFKC", str(value or ""))
    return _SPACE_RE.sub(" ", text.strip()).casefold()


_EVENT_SLOT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "espn_play",
        re.compile(
            r"^\(\s*(?P<market>US|AU)\s*\)\s+ESPN\s+PLAY\s+"
            r"(?P<slot>[0-9]{1,3})(?:\s*[|:–—-]\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "us_espn_plus",
        re.compile(
            r"^US\s*\(\s*ESPN\+\s*(?P<slot>[0-9]{3})\s*\)\s*\|(?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "us_espn_numbered",
        re.compile(
            r"^US\s*\(\s*ESPN\s*(?P<slot>[0-9]{3})\s*\)\s*\|(?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "flosports",
        re.compile(
            r"^\(\s*FLSP\s+(?P<slot>[0-9]{3,4})\s*\)\s*\|(?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "flosports_no_pipe",
        re.compile(
            r"^\(\s*FLSP\s+(?P<slot>[0-9]{3})\s*\)"
            r"(?:\s+|\s*:\s*)(?P<payload>[^|\r\n]{1,300})$",
            re.IGNORECASE,
        ),
    ),
    (
        "us_flo",
        re.compile(
            r"^US\s*\(\s*FLO\s+(?P<slot>[0-9]{1,4})\s*\)\s*\|(?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "usa_flo",
        re.compile(
            r"^USA\s*-\s*FLO\s+(?P<slot>[0-9]{1,4})\s*:(?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "ppv_event",
        re.compile(
            r"^PPV\s+EVENT\s+(?P<slot>[0-9]{2})\s*:(?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "live_event",
        re.compile(
            r"^LIVE\s+EVENT\s+(?P<slot>[0-9]{2})\s*-(?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "league_event",
        re.compile(
            r"^(?P<brand>NFL|NBA|WNBA|NHL|MLB|MLS|UEFA|CFL|CHL|UFC|WWE)"
            r"(?:\s*\|\s*|\s+)(?P<slot>[0-9]{2,3})"
            r"\s*[-–—:|](?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "mlb_compact",
        re.compile(
            r"^(?P<brand>MLB)(?P<slot>[0-9]{2,3})"
            r"\s*[-–—:|](?P<payload>[^\r\n]{0,300})$",
            re.IGNORECASE,
        ),
    ),
    (
        "dazn_ppv",
        re.compile(
            r"^(?P<market>[A-Z]{2,3})\s*:\s*DAZN\+?\s+PPV\s+"
            r"(?P<slot>[0-9]{1,3})\s*-(?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "netflix_ppv",
        re.compile(
            r"^(?P<market>[A-Z]{2,3})\s*:\s*NETFLIX\s+PPV\s+"
            r"(?P<slot>[0-9]{1,3})\s*-(?:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "btn_plus",
        re.compile(
            r"^BTN\+\s*(?P<slot>[0-9]{1,3})\s+HD\s*\(D\)"
            r"(?:\s*:\s*.*)?$",
            re.IGNORECASE,
        ),
    ),
)


def event_slot_identity(
    value: object, category: object = ""
) -> tuple[str, str] | None:
    """Return ``(family, slot)`` for one complete, supported slot name."""

    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    if not text:
        return None
    for family, pattern in _EVENT_SLOT_PATTERNS:
        matched = pattern.fullmatch(text)
        if matched is None:
            continue
        if family == "flosports_no_pipe":
            if (
                not 1 <= int(matched.group("slot")) <= 999
                or not re.search(r"\b(?:FLO\s*SPORTS|FLO|FLSP)\b", str(category), re.I)
                or any(unicodedata.category(character) in {"Cc", "Cs"}
                       for character in matched.group("payload"))
            ):
                return None
            family = "flosports"
        if family == "mlb_compact":
            if (
                not 1 <= int(matched.group("slot")) <= 999
                or any(unicodedata.category(character) in {"Cc", "Cs"}
                       for character in matched.group("payload"))
            ):
                return None
            family = "league_event"
        if family == "espn_play":
            if not 1 <= int(matched.group("slot")) <= 999 or (
                re.sub(r"\s+", "", exact_text_key(category))
                not in {"sports|espn+", "|na|usaespn+"}
            ):
                return None
            family = (
                "us_espn_play" if matched.group("market").upper() == "US"
                else "au_espn_play"
            )
        # Broad commercial slot shapes are accepted only inside an explicit
        # event/PPV category.  The narrower ESPN+/Flo/league grammars are
        # self-identifying but still require an unchanged category at the
        # caller boundary.
        if family in {"dazn_ppv", "netflix_ppv", "btn_plus"} and not (
            _EVENT_CATEGORY_RE.search(str(category or ""))
        ):
            return None
        if family == "league_event":
            # The compact provider form (for example ``MLB 01: ...``) is
            # accepted only in the matching league folder.  This keeps an
            # ordinary numbered linear channel from becoming a rotating event
            # slot merely because its name has a number and a colon.
            brand = matched.groupdict().get("brand", "")
            if not re.search(
                rf"\b{re.escape(brand)}\b", str(category or ""), re.IGNORECASE
            ):
                return None
        qualifiers = [
            matched.groupdict().get("market", ""),
            matched.groupdict().get("brand", ""),
            matched.group("slot"),
        ]
        slot_key = ":".join(
            exact_text_key(value) for value in qualifiers if exact_text_key(value)
        )
        return family, slot_key
    return None


# Rotating sports slots whose provider name carries the slot, the current
# event, and a full ISO stamp with seconds, for example
# ``US (MLS 001) | MLS: Nashville vs. Miami (2025-10-18 17:55:00)`` or
# ``(MX) (VIX 04) | NFL Blitz (2026-09-20 12:45:00)``.  An empty payload or a
# far-future sentinel year (the provider uses 2098-12-31) marks an empty slot.
_DATED_SLOT_RE = re.compile(
    r"^(?P<wrapper>[^|\r\n]{1,60}?)\s*\|\s*(?P<payload>[^\r\n]{0,400}?)\s*"
    r"\((?P<stamp>(?P<year>\d{4})-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\)\s*$"
)
DATED_SLOT_SENTINEL_YEAR = 2090


@dataclass(frozen=True)
class DatedEventSlot:
    wrapper: str
    payload: str
    stamp: str
    empty: bool


def dated_event_slot(value: object) -> DatedEventSlot | None:
    """Return the parts of one dated rotating slot name, or ``None``.

    The wrapper before the first pipe must carry a slot number; this keeps a
    linear channel whose name merely ends in a date from becoming an event.
    The result is presentation evidence only and never grants stream reuse.
    """

    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    if not text or len(text) > 500 or any(
        unicodedata.category(character) in {"Cc", "Cs"} for character in text
    ):
        return None
    matched = _DATED_SLOT_RE.fullmatch(text)
    if matched is None or not re.search(r"\d", matched.group("wrapper")):
        return None
    payload = _SPACE_RE.sub(" ", matched.group("payload")).strip(" |:-–—")
    return DatedEventSlot(
        wrapper=_SPACE_RE.sub(" ", matched.group("wrapper")).strip(),
        payload=payload,
        stamp=matched.group("stamp"),
        empty=not payload or int(matched.group("year")) >= DATED_SLOT_SENTINEL_YEAR,
    )


# "TSN+ 96 :", "CHL 53 HD (D):", "NHL | 18 -" and ":Paramount+  15" are places for a game without one: the provider
# writes it behind the mark that follows the number, or in front of the mark before the place. A name with a second
# number may hold a game: "NBA 05: Lakers vs Celtics, Game 7 -".
_EMPTY_PLACE_RE = re.compile(
    r"(?=\D*\d{1,4}\D*$)(?:"
    r"[^\d]{1,60}\d+\s*(?:(?:UHD|FHD|HD|SD|HEVC|\([A-Z]{1,3}\))\s*)*[:|–—-]"
    r"|:\s*[^\d:|]{1,60}\d+)",
    re.IGNORECASE,
)


def is_empty_place(value: object) -> bool:
    """Whether a name is only the number of a place for a game, with nothing on it."""

    return _EMPTY_PLACE_RE.fullmatch(unicodedata.normalize("NFKC", str(value or "")).strip()) is not None


_NOTES = r"(?:\s*(?:(?:4K|8K|UHD|FHD|HD|SD|HEVC|RAW|VIP|\d{2}\s*FPS)(?![^\W_])|[(\[][^()\[\]]{1,40}[)\]]))*"
_BARE_PLACE_RE = re.compile(rf"(?P<series>.*\D)\d{{1,4}}{_NOTES}\s*", re.IGNORECASE)
_BEHIND_A_NUMBER_RE = re.compile(rf"{_NOTES}\s*[:|–—-]*\s*(?P<text>.*)", re.IGNORECASE)
_GAME_RE = re.compile(
    r"(?<![^\W_])(?:vs?\.?|versus|at|x)\s+\S|\s@\s|\d[:.]\d{2}|(?<![^\W_])\d{1,4}\s*[ap]\.?m(?![^\W_])", re.IGNORECASE)
_PLACES_OF_AN_EVENT_SERIES = 3


def places_without_a_game(channels: Iterable[tuple[str, str, bool]]) -> set[tuple[str, str]]:
    """The (name, category) of places that are only a number in a series whose games the provider names.

    ``channels`` holds the name and the category of each of a server's channels, and whether it is an event channel.
    "NCAAF 04" alone may belong to a service that never says what is on. Beside "NCAAF 01 Minnesota vs Syracuse 7PM"
    in the same category it is a place without a game, and so it is beside "NCAAF 22:" (`is_empty_place`). Three of
    those also prove that a series is one of events when nothing else says so ("CHL 1", "CHL 53 HD (D):").
    """

    bare: dict[tuple[str, str], list[tuple[str, str, bool]]] = {}
    channels = list(channels)
    for channel in channels:
        matched = _BARE_PLACE_RE.fullmatch(exact_text_key(channel[0]))
        if matched and re.search(r"[^\W\d_]{2}", matched["series"]):
            bare.setdefault((channel[1], matched["series"]), []).append(channel)
    marked: Counter[tuple[str, str]] = Counter()
    named = set()
    for original, category, is_event in channels:
        name = exact_text_key(original)
        for number in re.finditer(r"(?<!\d)\d{1,4}(?!\d)", name):
            series = (category, name[:number.start()])
            if series not in bare:
                continue
            text = _BEHIND_A_NUMBER_RE.fullmatch(name, number.end())["text"]
            if is_empty_place(original):
                marked[series] += 1
            elif is_event and _GAME_RE.search(text) and not text[0].isdigit():
                named.add(series)
    return {
        (name, category) for series, places in bare.items() for name, category, is_event in places
        if marked[series] >= _PLACES_OF_AN_EVENT_SERIES or is_event and (series in named or marked[series])
    }


def descriptive_event_family(value: object, category: object = "") -> str:
    """Classify one unnumbered event label without granting a stable identity."""

    raw = unicodedata.normalize("NFKC", str(value or ""))
    if (
        len(raw) > 300
        or any(unicodedata.category(character) in {"Cc", "Cs"} for character in raw)
        or not re.search(r"\bNBA\b", str(category), re.I)
    ):
        return ""
    text = _SPACE_RE.sub(" ", raw.strip())
    return "league_event" if re.fullmatch(
        r"NBA\s+Summer\s+League\s+.{1,100}?\s+(?:vs\.?|versus|at)\s+.{1,140}",
        text,
        re.IGNORECASE,
    ) else ""


def is_same_event_slot(
    old_name: object,
    new_name: object,
    old_category: object,
    new_category: object,
) -> bool:
    """Whether a change is only the rotating payload of one proven slot."""

    category_key = exact_text_key(old_category)
    if not category_key or category_key != exact_text_key(new_category):
        return False
    old_identity = event_slot_identity(old_name, old_category)
    return old_identity is not None and old_identity == event_slot_identity(
        new_name, new_category
    )


def is_same_event_presentation(
    old_name: object, new_name: object, old_category: object, new_category: object,
) -> bool:
    """Allow exact descriptive labels as aliases without granting slot reuse."""

    if is_same_event_slot(old_name, new_name, old_category, new_category):
        return True
    return bool(
        descriptive_event_family(old_name, old_category)
        and exact_text_key(old_name) == exact_text_key(new_name)
        and exact_text_key(old_category) == exact_text_key(new_category)
    )


__all__ = ["DatedEventSlot", "dated_event_slot", "descriptive_event_family", "event_slot_identity", "exact_text_key", "is_same_event_presentation", "is_same_event_slot"]
