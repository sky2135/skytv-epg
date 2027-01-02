#!/usr/bin/env python3
"""Connect beIN's Arabic channels to the listing that is beIN's own.

EPGShare's listings belong to countries, except one: IDs ending in ``.bein``
are beIN's service for the Middle East and North Africa.  They are the file
names of its logos ("logos-_beINSPORTS8_AR.bein"), and provider lists write its
channels in every order: "Bein Sport HD1 1080", "BEIN SPORTS 1 EN 4K", "beIN
SPORTS 2 (N) - SD".  So neither the country nor the whole name finds the guide.
Here both sides are reduced to what tells the channels apart: the edition
(English, French, Xtra, Max, News) and the number.

beIN runs other channels in France, Turkey, North America and Asia, so only a
row for which the list names an Arab country, or none, may take this guide.
"UK | beIN Sports 1 English" may as well: beIN has no channels in the United
Kingdom, and there "UK" only says the same as "English".

Its film, series and drama channels are not in that listing.  The second source
lists them under Egypt, by their names ("BEIN.MOVIES.ACTION.eg"), and provider
lists number them: "beIN MOVIES 4K 2", "BEIN MOVIES ACTION 2 HD".

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence

BRAND = "bein"
SUFFIX = ".bein"
HOME = "ae"  # EPGShare's one market for the Arab countries

Channel = frozenset[str]  # {"english", "1"}

_EDITION_LANGUAGES = frozenset({"english", "french"})
_SAME_WORD = {
    "en": "english", "eng": "english", "fr": "french", "fre": "french", "extra": "xtra",
}
_NOTHING = frozenset({BRAND, "sport", "sports", "ar", "arabic", "ultra", "new", "logos"})
_PICTURE = r"(?:2160|1080|720|576|480)[pi]?|[48]k|[fu]?hd|sd|hevc|hdr|raw|lq|hq|[56]0fps"
# "sports1", "hd1" and "beinsportsxtra3" hold several words.
_TOKEN = re.compile(rf"(?P<picture>{_PICTURE})|bein|sports?|xtra|max|al ?kass|[^\W\d_]+|\d+", re.I)
_LOGO_FILE = re.compile(r"_?(?:digital(?:_mono(?:-[\w-]*)?)?|bein\.com)", re.I)
_TEXT_LANGUAGE = re.compile(r"_(AR|EN)\.bein\Z", re.I)
_ENTERTAINMENT = re.compile(r"(bein\.(?:movies|series|drama)\b.*)\.(?:ae|eg|qa|sa)", re.I)
# The names of beIN Movies 1 to 4.  Turkey's beIN has film channels of these names too, which have no numbers.
_FILMS = {"premiere": "1", "action": "2", "drama": "3", "family": "4"}


def _channel(text: str) -> Channel | None:
    words = [match.group().casefold().replace(" ", "") for match in _TOKEN.finditer(text)
             if not match.group("picture")]
    if BRAND not in words and "alkass" not in words:
        return None
    return frozenset(
        str(int(word)) if word.isdigit() else _SAME_WORD.get(word, word)
        for word in words if word not in _NOTHING
    ) or None


def _names(channel: Channel) -> tuple[Channel, ...]:
    """What lists may call the channel of this listing: {"movies", "action"} is also "Movies 2"."""
    films = [*channel & _FILMS.keys()]
    if "movies" in channel and len(channel) == 2 and films:
        number = _FILMS[films[0]]
        return channel, channel | {number}, frozenset({"movies", number})
    return (channel, channel | {"1"}) if channel == {"drama"} else (channel,)


def channel_of_guide(epg_id: str) -> Channel | None:
    """"beIN_SPORTS1_ENGLISH_Digital_Mono_AR.bein" is {"english", "1"}, "BeIn.Series.HD.1.eg" {"series", "1"}."""
    if named := _ENTERTAINMENT.fullmatch(epg_id):
        return _channel(named[1].replace(".", " "))
    match = _TEXT_LANGUAGE.search(epg_id)
    return _channel(BRAND + " " + _LOGO_FILE.sub("", epg_id[:match.start()]).replace("_", " ")) if match else None


def index(epg_ids: Iterable[str]) -> dict[Channel, tuple[str, ...]]:
    """The listing's guides by channel, in the order to try them.

    Every channel is listed with Arabic and with English texts.  The titles are
    the same and the Arabic copy is the fuller one, except for Al Kass and the
    drama channel, whose Arabic titles are in Arabic letters.
    """
    found: dict[Channel, list[tuple[bool, str]]] = defaultdict(list)
    for epg_id in epg_ids:
        if channel := channel_of_guide(str(epg_id)):
            arabic = str(epg_id).upper().endswith(("_AR.BEIN", ".ARABIC.EG"))
            for name in _names(channel):
                found[name].append((arabic == bool(channel & {"alkass", "drama"}), str(epg_id)))
    return {channel: tuple(epg_id for _, epg_id in sorted(ids)) for channel, ids in found.items()}


def guides(
    words: Sequence[str], markets: Collection[str], listing: Mapping[Channel, tuple[str, ...]],
    *, elsewhere: Collection[str],
) -> tuple[str, ...]:
    """The own guides of the channel with this name, best first.

    ``markets`` are the countries the list names for it, ``elsewhere`` the
    countries in which beIN has channels of its own.
    """
    channel = _channel(" ".join(words))
    if channel is None or not markets and "movies" in channel and not any(map(str.isdigit, channel)):
        return ()  # "beIN Movies Action" may be Turkey's
    if markets and HOME not in markets and (set(markets) & set(elsewhere) or not channel & _EDITION_LANGUAGES):
        return ()
    return listing.get(channel, ())
