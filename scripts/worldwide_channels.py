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

Other channels are one in a part of the world: the AXN of Singapore is that of
Thailand, Malaysia and the Philippines, but not Japan's or Spain's. They stand
in a second table, measured in the same way.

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
    ("gma news tv|gma news tv international", "gma news", ""),  # the same minute in Singapore, Hong Kong and America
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
# (names, countries) of channels with one feed for South-East Asia, Hong Kong and Taiwan. On 1 and 2 January 2027 at least
# three of these countries listed each of them, and all of them the same titles at the same minute; Malaysia's listings
# begin three minutes later. A country whose own listing shows other programmes is left out: Indonesia's TLC, Taiwan's
# Cartoon Network. HBO, Cinemax and Warner TV aren't here, because they differ.
_IN_ASIA: tuple[tuple[str, str], ...] = (
    ("abc australia|australia plus", "hk id my ph sg th tw vn"),
    ("animal planet|animal plannet", "hk id my ph sg th vn"),  # Vietnam's listing has two n
    ("animax|animax asia", "hk id my ph sg th tw vn"),
    ("asian food network|afn", "hk id my ph sg th tw vn"),
    ("axn|axn asia", "hk id my ph sg th tw vn"),
    ("bbc earth", "hk id my ph th tw vn"),  # Singapore's listing stands eight hours late
    ("bbc lifestyle", "hk id my ph sg th tw vn"),
    ("cartoon network", "hk my sg th vn"),
    ("cbeebies|cbeebies asia|bbc cbeebies", "hk id my ph sg th tw vn"),
    ("celestial classic movies|ccm", "hk id ph sg th tw vn"),
    ("cnbc|cnbc asia", "hk id my ph sg th tw vn"),
    ("crime investigation|crime and investigation|crime plus investigation", "hk id my ph sg tw vn"),
    ("discovery|discovery channel", "hk my sg th vn"),
    ("discovery asia", "hk id my ph sg th vn"),
    ("dmax|dmax asia", "hk id my ph sg th tw vn"),
    ("dreamworks|dreamworks channel|dreamworks tv", "hk id my ph sg th tw vn"),
    ("france 24", "hk id my sg th tw"),
    ("global trekker", "hk id my ph sg th tw vn"),
    ("hbo family", "hk id my ph sg tw vn"),
    ("hgtv|hgtv asia", "hk id my ph sg th tw vn"),
    ("history|history channel|the history channel|history asia", "hk id my ph sg th vn"),
    ("hits", "hk id my ph sg th tw vn"),
    ("hits movies", "hk id ph sg th tw vn"),  # Malaysia's listing has them an hour later
    ("hits now", "hk id my ph sg th tw vn"),
    ("lifetime|lifetime asia", "hk id my ph sg tw vn"),
    ("love nature|love nature asia", "hk id my ph sg th tw vn"),
    ("nhk world premium|nhk premium", "hk id my ph sg th tw vn"),
    ("nickelodeon|nickelodeon asia", "hk id my ph sg th vn"),
    ("nick jr|nick jr asia", "hk id my ph sg th tw vn"),
    ("outdoor channel", "hk id my ph sg th tw vn"),
    ("phoenix chinese|phoenix chinese channel", "hk id my ph sg th vn"),
    ("rock action", "hk id my ph sg th vn"),
    ("rock entertainment", "hk id my ph sg th tw vn"),
    ("spotv", "hk id my ph sg th tw vn"),
    ("spotv 2", "hk id my ph sg th tw vn"),
    ("tlc|tlc asia", "hk my ph sg th vn"),
    ("tvn|tvn asia", "hk id my ph sg th tw vn"),
)
# Brands whose channel in a country is that country's own edition, although the
# plain name is how viewers there write it: "MTV" is MTV España in Spain.
_WITH_EDITIONS = "arirang|bein sports|bloomberg|bloomberg tv|cnn|euronews|eurosport|eurosport 1|eurosport 2|france 24|i24 news|mtv|sky news"
# Vietnam's own channels stand right in its listings, but many of these don't: Discovery is an hour late, ABC Australia two
# and a quarter, DW seven. So its viewers get another country's listing.
_AT_A_WRONG_HOUR = "vn"
# Feeds with English titles first; the rest follow by size.
ENGLISH_FEEDS = ("uk", "us", "ca", "ie", "sg", "za", "ae", "hk", "mt", "in", "au")


def _joined(names: str) -> frozenset[str]:
    return frozenset(name.replace(" ", "") for name in names.split("|") if name)


@dataclass(frozen=True)
class Worldwide:
    """One such channel, by its names without spaces."""

    anywhere: frozenset[str]
    known_country: frozenset[str]
    editions: frozenset[str] = frozenset()
    area: frozenset[str] = frozenset()  # the only countries where it is one channel; empty for the whole world

    @property
    def names(self) -> frozenset[str]:
        return self.anywhere | self.known_country

    def means(self, name: str, markets: Collection[str]) -> bool:
        """Whether a row or listing of these countries called ``name`` is this channel."""
        if self.area:
            return name in self.names and bool(markets) and self.area.issuperset(markets)
        return name in self.anywhere or (
            name in self.known_country and bool(markets) and not self.editions & set(markets))


_CHANNELS = (
    *(Worldwide(_joined(anywhere), _joined(known), frozenset(editions.split())) for anywhere, known, editions in _TABLE),
    *(Worldwide(frozenset(), _joined(names), area=frozenset(countries.split())) for names, countries in _IN_ASIA),
)
_BY_NAME = {name: channel for channel in _CHANNELS for name in channel.names}
_EDITION_NAMES = _joined(_WITH_EDITIONS)


def find(name: str, markets: Collection[str]) -> Worldwide | None:
    """The worldwide channel that a row of these countries means by ``name``."""
    channel = _BY_NAME.get(name)
    return channel if channel is not None and channel.means(name, markets) else None


def at_a_wrong_hour(name: str, market: str) -> bool:
    """Whether this country's listing of such a channel can't be trusted."""
    return market == _AT_A_WRONG_HOUR and find(name, (market,)) is not None


def has_editions(name: str) -> bool:
    """Whether "CNN Türk" is what Turkey calls plain ``name``."""
    return name in _EDITION_NAMES


def has_own_edition(name: str, market: str) -> bool:
    """Whether plain ``name`` means this country's own edition, not the worldwide channel."""
    return name in _BY_NAME and market in _BY_NAME[name].editions
