"""What else a channel is called, from the public register of channels.

Lists keep a channel's old name for years: "EPIX" is MGM+ today, and Canada's
"OLN" is Bravo. Others use a name that the guide source doesn't: "FXM" for FX
Movie Channel. And the source has names of its own: Sony Entertainment
Television is "SET" there, and Star Vijay "VIJAY TV". The register (iptv-org,
which the build loads for countries and genres) knows them all: further names in
use, and which channel took the place of a closed one.

One name stands for another only within a country, and not when it is a living
channel's own or fits two of them. Where several channels were joined into one,
or a children's channel made room for another kind, an old name doesn't tell
what the provider sends now.
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

if __package__:
    from . import channel_metadata_enrichment, provider_list_profile as profile, shortened_names
else:
    import channel_metadata_enrichment
    import provider_list_profile as profile
    import shortened_names

_MARKETS = {"GB": "uk"}
# What neither the register nor a rule tells: "Bay News 9" is listed as
# "Spectrum Bay News 9 Tampa". Each name was looked up in the source by hand.
WRITTEN_DOWN = Path(__file__).resolve().parents[1] / "config" / "channel_names.csv"


def read(directory: Path | str | None) -> profile.TodaysNames:
    """The names in a downloaded register, and those written down for the channels it doesn't know."""
    register = today(*(channel_metadata_enrichment._read_catalog(Path(directory), file)
                       for file in ("channels.json", "feeds.json") if (Path(directory) / file).is_file())
                     ) if directory else profile.TodaysNames()
    with WRITTEN_DOWN.open(encoding="utf-8", newline="") as table:
        return with_written_down(register, csv.DictReader(table))


def with_written_down(names: profile.TodaysNames, table: Iterable[Mapping[str, str]]) -> profile.TodaysNames:
    """The register's names after those of ``WRITTEN_DOWN``, whose rows say: this country, this name, listed as that.

    A star stands for the rest of a name: "SS *" is listed as "SuperSport *".
    "ABC EAST" says nothing of a row that is only called "ABC".
    """
    listed: dict[tuple[str, tuple[str, ...]], list[tuple[str, ...]]] = defaultdict(list)
    brands, eastern = dict(names.brands), set()
    for row in table:
        key = row["country"], _tokens(row["name"].removesuffix("*"))
        if row["name"].casefold().endswith(" east"):
            eastern.add(key)
        if row["name"].endswith("*"):
            brands[key] = _words(row["listed_as"].removesuffix("*"))
        else:
            listed[key].append(_words(row["listed_as"]))
    result, countries = dict(names), dict(names.countries)
    written = Counter(name for _, name in listed)
    for key, (first, *more) in listed.items():
        alone = written[key[1]] == 1 and names.countries_of(key[1]) <= {key[0]}  # nobody else is called "SAUDIA SBC"
        if alone:  # a row that names no country is this one too: "MOVIES ACTION" in "SHAHED BOX"
            countries.setdefault(key[1], {key[0]})
        known = names.get(key, profile.TodaysName((), alone))
        result[key] = known._replace(words=first, further=tuple(filter(None, (*more, known.words, *known.further))),
                                     eastern=key in eastern)
    return profile.TodaysNames(
        result, countries=countries, brands=brands, kinds=names.kinds, plus_one=names.plus_one)


def today(channels: Iterable[Mapping[str, Any]], feeds: Iterable[Mapping[str, Any]] = ()) -> profile.TodaysNames:
    by_id = {str(channel["id"]): channel for channel in channels}
    again = {feed["channel"] for feed in feeds if "+1" in str(feed["name"])}  # "+1", "UK +1", "+1 HD"
    following = {
        channel_id: str(channel["replaced_by"]).split("@")[0]  # "MGMPlus.us@East"
        for channel_id, channel in by_id.items() if channel.get("replaced_by")}
    before: dict[tuple[str, str], set[str]] = defaultdict(set)
    for channel_id, successor in following.items():
        before[successor, by_id[channel_id]["country"]].add(channel_id)

    def present(channel_id: str) -> str:
        """The channel that sends in this one's place, or "" when there is none."""
        seen = {channel_id}
        while channel_id in following:
            last, channel_id = by_id[channel_id], following[channel_id]
            if (channel_id not in by_id or channel_id in seen or len(before[channel_id, last["country"]]) > 1
                    or _for_children(last) != _for_children(by_id[channel_id])):
                return ""
            seen.add(channel_id)
        return "" if by_id[channel_id].get("closed") else channel_id

    own: dict[tuple[str, tuple[str, ...]], set[str]] = defaultdict(set)
    other: dict[tuple[str, tuple[str, ...]], set[str]] = defaultdict(set)
    markets: dict[tuple[str, ...], set[str]] = defaultdict(set)
    further: dict[str, list[str]] = defaultdict(list)
    kinds: dict[tuple[str, tuple[str, ...]], set[str]] = defaultdict(set)
    for channel_id, channel in by_id.items():
        market = _MARKETS.get(channel["country"], channel["country"].casefold())
        names = [name for name in (channel["name"], *(channel.get("alt_names") or ())) if _tokens(name)]
        for name in map(_tokens, names):
            for form in {name, _bare(name, market), _short(name, market)}:
                markets[form].add(market)
                kinds[market, form].update(channel.get("categories") or ())
        now = present(channel_id)
        if now == channel_id:
            for name in map(_tokens, names[:1]):
                for form in {name, _bare(name, market)}:
                    own[market, form].add(now)
            names = names[1:]
        elif not now or by_id[now]["country"] != channel["country"]:
            now = ""  # closed for good; whoever else has the name isn't told apart from it
        for name in names:
            for form in {_tokens(name), _short(_tokens(name), market)}:
                other[market, form].add(now)
        # Its own further names come before those of a channel whose place it took.
        further[now] = names + further[now] if now == channel_id else further[now] + names

    def further_names(channel_id: str, market: str) -> tuple[tuple[str, ...], ...]:
        """Those that no other channel of the country has."""
        return tuple(dict.fromkeys(
            _words(name) for name in further[channel_id] if {channel_id} == other[market, _tokens(name)].union(
                own.get((market, _tokens(name)), ()))))

    result = {}
    for (market, name), found in other.items():
        if (market, name) not in own and len(found) == 1 and (now := next(iter(found))) and _words(by_id[now]["name"]):
            result[market, name] = profile.TodaysName(
                _words(by_id[now]["name"]), len(markets[name]) == 1, further_names(now, market))
    for (market, name), found in own.items():
        if len(found) == 1 and _says_something(name) and (more := further_names(next(iter(found)), market)):
            result[market, name] = profile.TodaysName((), len(markets[name]) == 1, more)
    return profile.TodaysNames(result, countries=markets, kinds=kinds, plus_one=frozenset(
        (_MARKETS.get(channel["country"], channel["country"].casefold()), _tokens(name))
        for channel_id, channel in by_id.items() if channel_id in again
        for name in (channel["name"], *(channel.get("alt_names") or ()))))


def _bare(name: tuple[str, ...], market: str) -> tuple[str, ...]:
    """Without what lists leave out: "Ha Giang TV" is "HA GIANG", and "Ten Sports Pakistan" is "TEN SPORTS"."""
    return tuple(word for word in name if word not in profile._TV_WORDS | profile._NO_FEED_WORDS
                 and profile.known_markets(word) != (market,)) or name


def _short(name: tuple[str, ...], market: str) -> tuple[str, ...]:
    """A further name as lists write it: "Mega Channel" is "MEGA", and "TNT Romania" is "TNT".

    The country must stand at the end: "UK History" was Yesterday, and not the
    channel called History.
    """
    words = [word for word in name if word not in profile._TV_WORDS]
    while len(words) > 1 and (words[-1] in profile._NO_FEED_WORDS or profile.known_markets(words[-1]) == (market,)):
        words.pop()
    return tuple(words) if _says_something(words) else name


def _says_something(name: Iterable[str]) -> bool:
    """Whether a name has a word of its own: not "TV 1" or "Sport"."""
    return any(len(word) > 2 and word.isalpha() and word not in profile.GENERIC_WORDS for word in name)


def _for_children(channel: Mapping[str, Any]) -> bool:
    return "kids" in (channel.get("categories") or ())


def _words(name: str) -> tuple[str, ...]:
    return profile._name_words(profile._plain(str(name)))


def _tokens(name: str) -> tuple[str, ...]:
    return shortened_names.tokens(_words(name))
