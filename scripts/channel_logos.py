"""Logos for channels whose provider dresses their names up.

A channel finds its logo by the guide it is connected to and by its whole name.
"IT - CINE 34 ᴴᴰ" without a guide has neither, although the guide source and the
public channel list both know Cine 34. Here the list's labels and marks are
taken off and the country is the one the list means (``channel_countries``), so
that the name can be looked up in its own country. Without a country there is no
logo: UTV is another channel in India than in Northern Ireland.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Iterable, Mapping

try:
    from . import channel_countries, provider_list_profile as profile
except ImportError:  # run as a script
    import channel_countries
    import provider_list_profile as profile


@dataclass(frozen=True)
class ListedName:
    """What a list says about one row."""

    name: str
    countries: tuple[str, ...]
    listings: tuple[str, ...]      # guide IDs of that name and country, best first


def read_names(
    rows: Iterable[Mapping[str, str]], guide_ids: Iterable[str],
) -> dict[tuple[str, str], ListedName]:
    """The own name and country of every row that tells them, by server and stream ID."""
    by_server: dict[str, list[Mapping[str, str]]] = defaultdict(list)
    for row in rows:
        by_server[row["server_id"]].append(row)
    catalog = profile.GuideCatalog.from_ids(tuple(guide_ids))
    found: dict[tuple[str, str], ListedName] = {}
    for server_id, members in by_server.items():
        names = [(row.get("channel_name", ""), row.get("category_name", "")) for row in members]
        learned = profile.ListProfile(names, catalog)
        lands = channel_countries.CountryReader(names, learned)
        for row, (name, category) in zip(members, names):
            reading = learned.read(name, category)
            countries = lands.country(name, category)
            if not countries and reading.markets == ("ae",):  # Arabic channels rarely say which country's they are
                countries = tuple(sorted(channel_countries.ARAB))
            if reading.no_guide or not reading.words or not countries:
                continue
            found[server_id, row["stream_id"]] = ListedName(
                " ".join(reading.words), countries,
                # "FR (C+CAR) TF1" runs hours later, but it is TF1.
                learned.candidates(replace(reading, resold=False)))
    return found
