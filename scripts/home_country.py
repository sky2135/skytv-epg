"""Where a channel is at home, for rows of a list that name no country.

Folders such as "FOOTBALL", "KIDS" or "4K UHD" hold channels of many countries,
and neither their names nor their neighbours say of which. Often the channel's
own name does: only India has a "Super Hungama", and only Britain "TNT Sports
Ultimate". The public register of channels (``register_names``) knows the
countries of far more channels than the guide source lists, so a name that it
has in two countries stays open: "Mega TV" and "Prime".

A label that isn't about what the channels show could be a country's:
"NPL | Mega TV" is Nepal's. Such a row isn't read here.

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence

# What lists put in front of names, or call a folder, that says nothing about a country.
TOPICS = frozenset(
    "football soccer cricket cric rugby tennis golf boxing mma ufc wwe wrestling racing motor motorsport motorsports "
    "motogp f1 formula basketball baseball hockey darts snooker cycling fight fights league leagues epl ucl uel uefa fifa "
    "laliga bundesliga nfl nba nhl mlb mls wnba ncaa psl ipl match matches sport sports la liga "
    "4k 8k uhd fhd hd hdr sd hevc h265 h264 raw vip ppv 24 7 247 2160p 1080p "
    "tv live channel channels stream streams movie movies film films cinema series shows drama comedy action kids children "
    "cartoon cartoons anime family music songs radio concerts news business weather documentary documentaries docs nature "
    "science history travel food cooking lifestyle fashion shopping religion religious islamic christian quran gospel "
    "general entertainment variety international world global premium classic classics hits relax event events replay "
    "extra plus max other others misc various mix best top new only".split())
# A channel for adults keeps its placeholder there: its name is often an ordinary word.
FOR_ADULTS = frozenset("adult adults xxx porn porno erotic erotica 18".split())


def says_topic(label: str, category: Iterable[str]) -> bool:
    """Whether a label tells what the channels show: "EPL", "4K", and "CR" in "WORLD CRICKET"."""
    return all(
        word in TOPICS or len(word) > 1 and any(topic in TOPICS and topic.startswith(word) for topic in category)
        for word in label.split())


def find(listed: Collection[str], known: Collection[str], neighbours: Mapping[str, Sequence[str]]) -> str:
    """The one country that has a channel of some name, or "".

    ``listed`` are the countries of the guide source that list it, and ``known``
    those where the register has one. The register goes first: "Now 80s" is a
    British channel that Belgium's feed lists as well. A smaller country's feed
    repeats its larger neighbour's channels.
    """
    countries = {*(known or listed)}
    countries = [country for country in countries if countries.isdisjoint(neighbours.get(country, ()))]
    return countries[0] if len(countries) == 1 else ""
