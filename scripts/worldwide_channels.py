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

On 2 January 2027 the same was done with both sources, for every name that a
list uses in a country without a listing of it. A name that only one or two
countries list can't be measured like that. Those at the end were looked up one
by one: a channel for people abroad ("RTS Sat"), a small one with one signal
("Arewa 24"). Names whose two feeds differ are left out on purpose: TSC, Peace
TV of India, Travelxp, Hungama.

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
    ("arirang tv|arirang world|arirang tv world", "arirang", "kr"),
    ("arise news", "", ""),
    ("asharq news", "", ""),
    ("aym sports", "", ""),
    ("bbc news|bbc world news", "bbc world", ""),
    ("", "bloomberg|bloomberg tv|bloomberg television", f"bg br ca id in mn ph ro tr {_YUGOSLAVIA} {_LATIN}"),
    ("cgtn|cgtn english", "", ""),
    ("cgtn documentary", "", ""),  # some listings name the strand ("Best Eats"), others the film, at the same minute
    ("channel news asia|cna international", "cna", "al"),
    ("cnn en espanol|cnn espanol", "", ""),
    ("cnn international|cnn intl|cnni", "cnn", f"br ca id ph pt tr us {_LATIN}"),
    ("dw english|deutsche welle english", "dw|deutsche welle", f"ae at ch de es gr {_LATIN}"),
    ("euronews english", "euronews|euro news", f"al bg gr ro {_YUGOSLAVIA}"),
    ("fight sports", "", ""),
    ("fox news|fox news channel|fnc", "", ""),
    ("france 24 english|france 24 en", "", ""),
    ("gb news", "", ""),
    ("gma life tv", "gma life", ""),
    ("gma news tv|gma news tv international", "gma news", ""),  # the same minute in Singapore, Hong Kong and America
    ("iconcerts|stingray iconcerts", "", ""),
    ("kbs world", "", ""),
    ("lfc tv", "", ""),
    ("luxe tv", "", ""),
    ("mezzo live", "", ""),
    ("", "mezzo", ""),
    ("mutv", "", ""),
    ("nautical channel", "", ""),
    ("newsmax tv", "newsmax", ""),
    ("nfl network", "", ""),
    ("nhk world|nhk world japan|nhk world tv|nhk world news", "", ""),
    ("ntn24", "", ""),
    ("sky news international|sky news uk", "sky news", "ae au nz"),
    ("", "telesur", "es pt"),
    ("trace sport stars|trace sports stars|trace sports stars english|trace sports", "", ""),
    ("trt world", "", ""),
    ("tv5 monde europe|tv5monde europe", "", ""),
    ("tv chile", "", ""),
    ("tvp polonia", "", ""),
    ("utsav gold", "", ""),
    ("utsav plus", "", ""),
    # Listed in one or two countries (2 January 2027).
    ("saudi al ekhbariya", "al ekhbariya|al ikhbariya", "ae"),  # Syria has one too
    ("", "canal 24 horas", "cl"),  # Chile's is TVN's
    ("", "clan|clan tv", "es"),
    ("", "atreseries|atres series", "es ch"),
    ("", "colors rishtey|colours rishtey", "in ke tz ug za ng"),
    ("cubavision internacional|cubavision int", "cubavision", "cu"),
    ("", "dr1|dr 1", ""),
    ("", "dr2|dr 2", ""),
    ("", "enlace|tbn enlace|enlace tbn", "us"),
    ("", "ginx|ginx tv|ginx esports tv|ginx esports", "ca"),
    ("", "lnk", ""),
    ("", "lrt|lrt tv", ""),
    ("", "maria vision", "ba hr it"),
    # The Arab ones, which Azam sells in East Africa. "MBC 2" alone may be Malawi's.
    ("", "mbc 3", ""), ("", "mbc 4", ""), ("", "mbc action", ""), ("", "mbc drama", "kr"), ("", "mbc max", ""),
    ("", "nba tv|nbatv", "ca rs tr"),
    # Hong Kong's, in a British folder: "UK - NOW HK NOW SPORTS 1". In Europe NOW is Sky's own service.
    *((f"now hk now sports {number}", f"now sports {number}", "de ie it uk") for number in range(1, 8)),
    ("", "r9|r9 osterreich", ""),
    ("", "rt documentary|rt documentary channel|rt documentry", "ru"),
    ("", "svt1|svt 1", ""),
    ("", "svt2|svt 2", ""),
    ("", "tv1000 russkoe kino|tv1000 russian kino|tv1000 russian movie|tv1000 russian kino global", "lu ru ua"),
    ("", "zee news", "ca uk us"),
)
# The same for channels that have no edition anywhere. Only one or two countries list them, so nothing can be measured.
# They are here because there is just one: a country's channel for its people abroad, or a small one with one signal.
# The programmes of each listing were looked at on 2 January 2027, for some carry another channel's.
_WITH_ONE_FEED: tuple[str, ...] = (
    "3abn international|3abn international network",
    "3abn kids|3abn kids network",
    "ahlebait tv",
    "akaal channel|akaal",
    "al araby|alaraby tv|al araby tv|alaraby",
    "al araby 2|alaraby 2|alaraby tv 2|al araby tv 2|araby 2",
    "al hadath|alhadath",
    "al maghribia|almaghribia|maghribia",
    "al mamlaka|al mamlaka tv",
    "anjan tv",
    "arcadia world|arcadia world tv",
    "arewa 24",
    "arta news",
    "asianet me|asianet middle east",
    "astro vaanavil",
    "astro vellithirai",
    "astro vinmeen",
    "atn punjabi",
    "atrescine|atres cine",
    "atv avrupa",
    "auto motor und sport|auto motor sport",
    "awe plus",
    "b one|b one tv",
    "bbc arabic|bbc news arabic",
    "belros|belros tv|белрос",
    "big ten network|big ten",
    "bloomberg europe|bloomberg tv europe",
    "bn sat|bn tv sat",
    "canal algerie",
    "canale italia",
    "cgtn francais|cgtn french",
    "chada tv",
    "channels 24",
    "cinevault classics",
    "class tv moda",
    "clubland|clubland tv",
    "cnbc arabiya|cnbc arabia|cnbc arabic",
    "cnbc europe",
    "de pelicula clasico|de pelicula classico",
    "de pelicula plus",
    "deutsches musik fernsehen|dt musik fernsehen|deutche musik fernsehen",
    "dubai one",
    "dubai tv",
    "el sembrador|el sembrador tv",
    "eman channel",
    "emci tv",
    "euronews greek|euronews gr",
    "euronews italian|euronews italiano",
    "fairchild 2|fairchild tv 2|fairchild tv2",
    "filmbox arthouse",
    "fox business|fox business network|fbn",
    "france 24 espanol|france 24 spanish|france 24 en espanol",
    "france 24 francais|france 24 french",
    "fyi|fyi channel",
    "globi|tv globi",
    "guadeloupe 1ere|la 1ere guadeloupe",
    "guyane 1ere|la 1ere guyane",
    "hayat plus",
    "hon viet tv",
    "hub premier 1", "hub premier 2", "hub premier 3", "hub premier 4", "hub premier 5", "hub premier 6",
    "i24 news arabic",
    "i24 news english|i24 news en",
    "islam channel",
    "islam channel urdu|islam ch urdu",
    "italian fishing tv",
    "jewish life tv|jltv",
    "jordan tv",
    "just fishing",
    "koha|tv koha",
    "korean drama active",
    "kto|kto tv",
    "ktv kohavision",
    "lilo tv",
    "manorama news",
    "martinique 1ere|la 1ere martinique",
    "mbc bollywood",
    "mbc persia",
    "mcm top",
    "motorvision france|motorvision francais|motorvision tv france",
    "mrt 2|мрт 2",
    "mtv india",
    "multimedios costa rica",
    "music box dance",
    "music box hits",
    "muzvar tv|muzvar",
    "my channel africa",
    "nbc news now",
    "nepal 1|nepal one",
    "new brasil",
    "new k pop|new kpop",
    "news18 punjab",
    "nova pula|tv nova pula",
    "one caribbean television",
    "otv valentino",
    "peru magico",
    "pink m",
    "politics punjab|politics punjabi",
    "qvc zwei",
    "reunion 1ere|la 1ere reunion",
    "revelation tv|revelation",
    "rik sat|rik sat cyprus",
    "roya tv|roya",
    "rtl telekids",
    "rts sat",
    "samira tv|samira",
    "sangat tv|sangat",
    "sic noticias",
    "sky cinema special",
    "sky news arabia|sky news arabic",
    "sonlife|sonlife tv|sonlife broadcasting network|sbn sonlife",
    "sportska tv|sportska televizija",
    "supersport action",
    "supersport cricket|ss cricket",
    "supersport football",
    "supersport golf",
    "supersport grandstand",
    "supersport maximo 1",
    "supersport motorsport|ss motorsport|supersport motorsports|ss motorsports",
    "supersport laliga|supersport liga|supersport la liga",
    "supersport premier league|supersport pl",
    "supersport psl|ss psl",
    "supersport rugby",
    "supersport tennis",
    "supersport variety 1", "supersport variety 2", "supersport variety 3", "supersport variety 4",
    "sur peru",
    "swr fernsehen bw",
    "tbn uk",
    "telewizja biznesowa",
    "tgrt belgesel",
    "the boat show|boat show",
    "trace brasil|trace brazil",
    "trace caribbean",
    "trace jama",
    "trace latina",
    "trace mziki",
    "trace naija",
    "treehouse",
    "trt kurdi",
    "tv shenja",
    "tv2 kosmopol|kosmopol|tv 2 kosmopol",
    "tv4 hits",
    "tv5 monde afrique",
    "tvb1",
    "tvbe",
    "tvc news",
    "tvcg 1|rtvcg 1|rtcg 1",
    "tvcg 2|rtvcg 2|rtcg 2",
    "tvp info",
    "tvp world",
    "vantage dance",
    "vantage music",
    "vantage rock",
    "varzish sport|varzish sport tj|tv varzish",
    "vgn tv",
    "video italia|video italia tv",
    "vien thao tv",
    "vietface tv",
    "volksmusik tv|volksmusik",
    "w sport",
    "warner tv next",
    "wion|wion tv",
    "yaban tv|yaban",
    "ytv west|ytv pacific",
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


_CHANNELS = (
    *(Worldwide(_joined(anywhere), _joined(known), frozenset(editions.split())) for anywhere, known, editions in _TABLE),
    *(Worldwide(_joined(names), frozenset(), frozenset()) for names in _WITH_ONE_FEED),
)
_BY_NAME = {name: channel for channel in _CHANNELS for name in channel.names}
# CNBC differs from one part of the world to the next, but "CNBC Indonesia" is a channel of its own as "CNN Indonesia" is.
_OF_A_NETWORK = frozenset(name for channel in _CHANNELS[:len(_TABLE)] for name in channel.names) | {"cnbc"}
_EDITION_NAMES = _joined(_WITH_EDITIONS)


def find(name: str, markets: Collection[str]) -> Worldwide | None:
    """The worldwide channel that a row of these countries means by ``name``."""
    channel = _BY_NAME.get(name)
    return channel if channel is not None and channel.means(name, markets) else None


def is_one(name: str) -> bool:
    """Whether ``name`` is the channel of a network for the whole world, in whatever country."""
    return name in _OF_A_NETWORK


def has_editions(name: str) -> bool:
    """Whether "CNN Türk" is what Turkey calls plain ``name``."""
    return name in _EDITION_NAMES


def has_own_edition(name: str, market: str) -> bool:
    """Whether plain ``name`` means this country's own edition, not the worldwide channel."""
    return name in _BY_NAME and market in _BY_NAME[name].editions
