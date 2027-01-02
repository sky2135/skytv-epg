"""A programme's words as its viewers should read them.

Guide sources leave marks of their own software in a text, and some write the
number of an episode or its whole story into the title:

    Love \\u0026 Translation           Love & Translation
    Barbie w \\"Dziadku do Orzechów\\    Barbie w "Dziadku do Orzechów"
    S0E187 - Për Tim Bir              Për Tim Bir
    News Live (?)                     News Live

Both readers of XMLTV files call this where they read a programme, so the app,
TiviMate and the sports feed all have the plain words. Nothing is looked up or
made up: a number that leaves the title becomes the programme's episode number.
"""
from __future__ import annotations

import json
import re
from typing import NamedTuple

_LETTERS = re.compile(r"(?:\\u[0-9a-fA-F]{4})+")
# "\tKerst in Magix", "Pizzeria\n\nInclusion". Before a small letter it may be a word: "Elu\nor".
_BREAK = re.compile(r"\\[nrt](?=[\\\s]|$|[^\W\d_a-z])")
_EPISODE = r"S(?P<season>\d{1,3})\s*[:,]?\s*E(?:p\.?)?\s*(?P<number>\d{1,4})\b"
_EPISODE_FIRST = re.compile(rf"^{_EPISODE}\s*(?:[-–:.]\s*)?(?P<rest>.*)$")
_STORY_BEHIND = re.compile(rf"^(?P<name>.{{2,80}}?)\s+{_EPISODE}\s+(?P<story>\w.{{39,}})$")


class Words(NamedTuple):
    title: str
    subtitle: str
    description: str
    episode: str  # "S2 E3", only where the title said it


def plain(text: str) -> str:
    """[text] without the escapes that its source forgot to turn back into signs."""
    if "\\" not in text:
        return text
    text = _LETTERS.sub(lambda found: json.loads(f'"{found.group()}"'), text)
    text = _BREAK.sub(" ", text)
    cut = text.endswith("\\") or '\\"' in text
    text = re.sub(r"\\([\"'/])", r"\1", text).rstrip("\\")
    # Such a source also cuts a text at its last quotation mark.
    return f'{text}"' if cut and text.count('"') % 2 else text


def _code(found: re.Match[str]) -> str:
    """"S2 E3". Sources write a season or an episode they don't know as 0."""
    return " ".join(f"{letter}{int(found[part])}" for letter, part in (("S", "season"), ("E", "number")) if int(found[part]))


def words(title: str, subtitle: str = "", description: str = "") -> Words:
    """The title of a programme by itself, and what else stood in it."""
    title = title.removesuffix("(?)").rstrip() or title          # Australia's place for an age that it doesn't know
    if title.startswith("..") and title[2:3].isalpha():          # "..programmes start at 7.00pm"
        title = title[2].upper() + title[3:]
    if found := _EPISODE_FIRST.match(title):
        if found["rest"]:
            return Words(found["rest"], subtitle, description, _code(found))
        if subtitle:                                             # the name of the show stands in the second line
            return Words(subtitle, "", description, _code(found))
    elif not description and (found := _STORY_BEHIND.match(title)):
        return Words(found["name"], subtitle, found["story"], _code(found))
    return Words(title, subtitle, description, "")
