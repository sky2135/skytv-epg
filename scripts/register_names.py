"""What a channel is called today, from the public register of channels.

Lists keep a channel's old name for years: "EPIX" is MGM+ today, and Canada's
"OLN" is Bravo. Others use a name that the guide source doesn't: "FXM" for FX
Movie Channel. The register (iptv-org, which the build loads for countries and
genres) knows both: further names in use, and which channel took the place of a
closed one.

One name stands for another only within a country, and not when it is a living
channel's own or fits two of them. Where several channels were joined into one,
or a children's channel made room for another kind, an old name doesn't tell
what the provider sends now.
"""
from __future__ import annotations

from collections import defaultdict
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


def read(directory: Path | str | None) -> profile.TodaysNames:
    """The names in a downloaded register; none without one."""
    if not directory:
        return {}
    return today(channel_metadata_enrichment._read_catalog(Path(directory), "channels.json"))


def today(channels: Iterable[Mapping[str, Any]]) -> profile.TodaysNames:
    by_id = {str(channel["id"]): channel for channel in channels}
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

    own: set[tuple[str, tuple[str, ...]]] = set()
    other: dict[tuple[str, tuple[str, ...]], set[str]] = defaultdict(set)
    markets: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for channel_id, channel in by_id.items():
        market = _MARKETS.get(channel["country"], channel["country"].casefold())
        names = [name for name in (_tokens(name) for name in (channel["name"], *(channel.get("alt_names") or ()))) if name]
        for name in names:
            markets[name].add(market)
            markets[_bare(name, market)].add(market)
        now = present(channel_id)
        if now == channel_id:
            own.update((market, form) for name in names[:1] for form in (name, _bare(name, market)))
            names = names[1:]
        elif not now or by_id[now]["country"] != channel["country"]:
            now = ""  # closed for good; whoever else has the name isn't told apart from it
        for name in names:
            other[market, name].add(now)
    return {
        (market, name): profile.TodaysName(words, only_here=len(markets[name]) == 1)
        for (market, name), found in other.items()
        if (market, name) not in own and len(found) == 1 and (now := next(iter(found)))
        and (words := profile._name_words(profile._plain(str(by_id[now]["name"]))))}


def _bare(name: tuple[str, ...], market: str) -> tuple[str, ...]:
    """Without what lists leave out: "Ha Giang TV" is "HA GIANG", and "Ten Sports Pakistan" is "TEN SPORTS"."""
    return tuple(word for word in name if word not in profile._TV_WORDS | profile._NO_FEED_WORDS
                 and profile.known_markets(word) != (market,)) or name


def _for_children(channel: Mapping[str, Any]) -> bool:
    return "kids" in (channel.get("categories") or ())


def _tokens(name: str) -> tuple[str, ...]:
    return shortened_names.tokens(profile._name_words(profile._plain(str(name))))
