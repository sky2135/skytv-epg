"""Channels that show the same programmes at the same moment in every country.

A guide from another country is normally the wrong guide: Challenge, Space and
Nick Jr. are different channels from one country to the next. The channels
below are not. "DK | EURONEWS" may take Britain's listing while Denmark's feed
has none, and a channel that has such a listing already keeps it.

The table was measured, not guessed. On 25 December 2026 the listings that the
guide source has under one name in at least three countries were compared over
36 hours, and a name is here when nearly all of them agree. Some of the brands
have an edition of their own in a few countries: "CNN Türk", "Euronews
Albania", "Sky News Australia". There a plain "CNN" does not mean the
worldwide channel.

The module is pure facts: no network, no Sheet, no clock.
"""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

_LATIN = "mx ar co cl pe ec uy cr pa sv do"
_YUGOSLAVIA = "rs hr ba"
# (names that mean the channel anywhere,
#  names that mean it where the row's country is known and has no edition of its own,
#  the countries that have one)
_TABLE: tuple[tuple[str, str, str], ...] = (
    ("al arabiya", "", ""),
    ("al jazeera english|al jazeera international|al jazeera en", "al jazeera", "ae be fr gr lu ph ro tr"),
    ("arirang tv", "arirang", "kr"),
    ("arise news", "", ""),
    ("asharq news", "", ""),
    ("aym sports", "", ""),
    ("bbc news|bbc world news", "bbc world", ""),
    ("", "bloomberg|bloomberg tv|bloomberg television", f"bg br ca id in mn ph ro tr {_YUGOSLAVIA} {_LATIN}"),
    ("cgtn|cgtn english", "", ""),
    ("channel news asia|cna international", "cna", "al"),
    ("cnn en espanol", "", ""),
    ("cnn international|cnn intl", "cnn", f"br ca id ph pt tr us {_LATIN}"),
    ("dw english|deutsche welle english", "dw|deutsche welle", f"ae at ch de es gr {_LATIN}"),
    ("euronews english", "euronews|euro news", f"al bg gr ro {_YUGOSLAVIA}"),
    ("fight sports", "", ""),
    ("fox news|fox news channel", "", ""),
    ("france 24 english|france 24 en", "", ""),
    ("gb news", "", ""),
    ("gma life tv", "gma life", ""),
    ("iconcerts|stingray iconcerts", "", ""),
    ("kbs world", "", ""),
    ("luxe tv", "", ""),
    ("mezzo live", "", ""),
    ("", "mezzo", ""),
    ("mutv", "", ""),
    ("nautical channel", "", ""),
    ("newsmax tv", "newsmax", ""),
    ("nfl network", "", ""),
    ("nhk world|nhk world japan|nhk world tv", "", ""),
    ("ntn24", "", ""),
    ("sky news international|sky news uk", "sky news", "ae au nz"),
    ("trace sport stars", "", ""),
    ("trt world", "", ""),
    ("tv5 monde europe|tv5monde europe", "", ""),
    ("tv chile", "", ""),
    ("tvp polonia", "", ""),
    ("utsav gold", "", ""),
    ("utsav plus", "", ""),
)
# Brands whose channel in a country is that country's own edition, although the
# plain name is how viewers there write it: "MTV" is MTV España in Spain.
_WITH_EDITIONS = "arirang|bein sports|bloomberg|bloomberg tv|cnn|euronews|eurosport|eurosport 1|eurosport 2|france 24|i24 news|mtv|sky news"
# Feeds with English titles first; the rest follow by size.
ENGLISH_FEEDS = ("uk", "us", "ca", "ie", "sg", "za", "ae", "hk", "mt", "in", "au")


def _joined(names: str) -> frozenset[str]:
    return frozenset(name.replace(" ", "") for name in names.split("|") if name)


@dataclass(frozen=True)
class Worldwide:
    """One such channel, by its names without spaces."""

    anywhere: frozenset[str]
    known_country: frozenset[str]
    editions: frozenset[str]

    @property
    def names(self) -> frozenset[str]:
        return self.anywhere | self.known_country

    def means(self, name: str, markets: Collection[str]) -> bool:
        """Whether a row or listing of these countries called ``name`` is this channel."""
        return name in self.anywhere or (
            name in self.known_country and bool(markets) and not self.editions & set(markets))


_CHANNELS = tuple(
    Worldwide(_joined(anywhere), _joined(known), frozenset(editions.split()))
    for anywhere, known, editions in _TABLE
)
_BY_NAME = {name: channel for channel in _CHANNELS for name in channel.names}
_EDITION_NAMES = _joined(_WITH_EDITIONS)


def find(name: str, markets: Collection[str]) -> Worldwide | None:
    """The worldwide channel that a row of these countries means by ``name``."""
    channel = _BY_NAME.get(name)
    return channel if channel is not None and channel.means(name, markets) else None


def has_editions(name: str) -> bool:
    """Whether "CNN Türk" is what Turkey calls plain ``name``."""
    return name in _EDITION_NAMES


def has_own_edition(name: str, market: str) -> bool:
    """Whether plain ``name`` means this country's own edition, not the worldwide channel."""
    return name in _BY_NAME and market in _BY_NAME[name].editions
