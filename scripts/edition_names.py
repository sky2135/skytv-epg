"""What the guide sources write around a channel's name, which no list for the country writes.

Four habits of their listings' IDs:

* the country's own code in front of its channels: "CA.-.Travelxp.ca", "ID.-.BabyTV.id";
* a neighbour's channels with that country's code: "TV3.EE.ru" in the Russian file is Estonia's TV3, and
  "CY.-.Sigma.TV.gr" in the Greek one is from Cyprus;
* the language of the titles: "HBO.CJK.hk" and "HBO.English.hk" are one HBO, "Discovery.Rus.lv" is Latvia's Discovery.
  But "EBS.English.kr" is a channel: "EBS.English.Korean.kr" has its titles in Korean;
* the part of the world that an edition is made for: "CNBC.Africa.za", "TV5MONDE.ASIE.hk", "TVN.ASIA.th". In that
  country the plain name means it, unless the country has another edition of the channel as well.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence

try:
    from . import other_words
except ImportError:  # run as a script
    import other_words

_CODE_IN_FRONT = re.compile(r"\A([A-Z]{2,3})\.-\.+(?=.+\.([a-z]{2})\d?\Z)")
# (code in front, the file it stands in) -> whose channel that is. "UK.-." and "PR.-." in America's file stay, and so do
# the leagues and companies that stand there in the same way: "NHL.-.", "SXM.-.".
_IN_FRONT: Mapping[tuple[str, str], str] = {
    ("CA", "ca"): "ca", ("ID", "id"): "id", ("IL", "il"): "il", ("MYF", "my"): "my", ("BH", "ba"): "ba", ("CY", "gr"): "cy"}
# The Russian file has channels of all countries around. "TV", "HD", "DC" and "FM" stand there, too, and are no countries.
_BEHIND = "UA|KZ|KG|BY|MD|GE|AZ|TJ|EE|LV|LT|DE|RO|RS|UK"
_CODE_BEHIND = re.compile(rf"(?:\.\[({_BEHIND})\]|\.\(({_BEHIND})\)|\.({_BEHIND}))\.ru\Z")

# The Russian and the Ukrainian file also write the country's name: "8.канал.(Беларусь).HD.[CIS].ua".
_NEIGHBOURS = {"Беларусь": "by", "Казахстан": "kz", "Кыргызстан": "kg", "Молдова": "md"}
IN_THE_CIS = frozenset(_NEIGHBOURS.values())
_NAME_BEHIND = re.compile(rf"\.\(({'|'.join(_NEIGHBOURS)})\)((?:\.HD)?)(?:\.\[[A-Z]{{2,3}}\])?\.(?:ru|ua)\Z")

# What a country's file writes behind a name for the language of the titles.
TITLE_LANGUAGES: Mapping[str, frozenset[str]] = {
    "lv": frozenset({"eng", "rus", "ru", "lv"}), "lt": frozenset({"eng", "rus", "en", "lt"}),
    "ee": frozenset({"eng", "rus", "ee"}), "cy": frozenset({"greek"}), "kr": frozenset({"korean", "cjk"}),
    **dict.fromkeys(("hk", "tw", "jp", "cn", "sg"), frozenset({"cjk"})),
}
# There "english" says the same where the channel is listed with other titles as well.
_ALSO_WITH_ENGLISH_TITLES = frozenset({"hk", "tw", "jp", "cn", "sg", "kr", "cy", "bg"})
_ENGLISH = "english"
_FEWER_CAN_READ = re.compile(r"\.(?:CJK|Rus|RU|Greek|Cyrillic)(?:\.HD)?\.[a-z]{2}\Z")

# "Sky News Arabia" is a channel of its own, and so are the African ones of Vox and Trace.
_OWN_CHANNELS = frozenset({"voxafrica", "traceafrica", "skynewsarabia"})
_NO_REGION = frozenset({"arabia"})
_IN_ENGLISH = frozenset({"english", "eng", "en"})
_MANY_LANGUAGES = frozenset({"in"})  # where a channel in English is another one: "Discovery.English.in"
KNOWN_ELSEWHERE = 5  # so many other countries list a channel by its plain name
# (file, word) that an operator writes before the names of the channels it brings there: "ATN.Colors.ca".
OPERATORS = frozenset({(".ca", "atn"), (".ca2", "atn"), (".hk", "atn")})


def at_home(epg_id: str) -> str:
    """The ID as the channel's own country would write it: "Sigma.TV.cy" for "CY.-.Sigma.TV.gr"."""
    if (front := _CODE_IN_FRONT.match(epg_id)) and (market := _IN_FRONT.get((front[1], front[2]))):
        name = epg_id[front.end():]
        return name if market == front[2] else f"{name.rpartition('.')[0]}.{market}"
    if behind := _CODE_BEHIND.search(epg_id):
        return f"{epg_id[:behind.start()]}.{next(filter(None, behind.groups())).casefold()}"
    if behind := _NAME_BEHIND.search(epg_id):
        return f"{epg_id[:behind.start()]}{behind[2]}.{_NEIGHBOURS[behind[1]]}"
    return epg_id


def code_in_front(epg_id: str) -> bool:
    """Whether the ID has the country's own code before the name: "CA.-.SSTV.ca"."""
    return bool((front := _CODE_IN_FRONT.match(epg_id)) and _IN_FRONT.get((front[1], front[2])) == front[2])


def from_a_neighbour(epg_id: str) -> bool:
    """Whether the listing stands in another country's file."""
    return at_home(epg_id).rpartition(".")[2] != epg_id.rpartition(".")[2]


def titles_fewer_can_read(epg_id: str) -> bool:
    """Whether the ID says that its titles are in Chinese, Russian or Greek; the same channel stands there in English."""
    return bool(_FEWER_CAN_READ.search(epg_id))


def with_english_titles(listed: Iterable[tuple[str, str, tuple[str, ...]]]) -> set[str]:
    """The IDs (of ID, country and name) whose "English" is the language of the titles: "HBO.English.hk"."""
    names: dict[tuple[str, tuple[str, ...]], list[str]] = defaultdict(list)
    for epg_id, market, words in listed:
        if market in _ALSO_WITH_ENGLISH_TITLES:
            names[market, words].append(epg_id)
    return {
        epg_id for (market, words), ids in names.items()
        if words[-1] == _ENGLISH and (market, words[:-1]) in names and not any(map(_says_titles, ids)) for epg_id in ids}


def _says_titles(epg_id: str) -> bool:
    *_, before, last = ("", "", *epg_id.casefold().rpartition(".")[0].split("."))
    return before == _ENGLISH and last in {"korean", "cjk", "greek", "cyrillic"}


def _without_region(market: str, words: Sequence[str]) -> tuple[tuple[str, ...], str] | None:
    """The name without the part of the world that holds the country, or without "English", and which of both it was."""
    words = tuple(words)
    if words[-2:] == ("pan", "regional"):
        words = (*words[:-2], "panregional")
    region = words[-1]
    if len(words) < 2 or region in _NO_REGION or "".join(words) in _OWN_CHANNELS:
        return None
    if region in _IN_ENGLISH and market not in _MANY_LANGUAGES:
        return words[:-1], _ENGLISH
    return (words[:-1], region) if market in other_words.REGIONS.get(region, ()) else None


def plain_names(
    listed: Iterable[tuple[str, str, tuple[str, ...]]],
) -> Iterator[tuple[str, tuple[str, ...], frozenset[str]]]:
    """(country, plain name, IDs) for each edition of a part of the world that is its country's only one.

    The caller must still know that the country lists no channel of the plain name, and that other countries do.
    """
    editions: dict[tuple[str, tuple[str, ...]], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for epg_id, market, words in listed:
        if found := _without_region(market, words):
            editions[market, found[0]][found[1]].add(epg_id)
    for (market, name), by_region in editions.items():
        if len(by_region) == 1:
            yield market, name, frozenset(next(iter(by_region.values())))
