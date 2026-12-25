"""Local stations by the names viewers know them by.

These are public facts about the channels, so they hold for any provider list.

Canada: the guide source lists the over-the-air stations by call sign
("CJOH-DT.ca2"); providers write the network and the place ("CTV Ottawa").
The places were checked on 25 December 2026 against the stations' own
newscasts in the source: CJOH carries "CTV News Ottawa", CBXFT "Le téléjournal
Alberta". CTV's stations in the Atlantic provinces, TVA's and Noovo's carry no
newscast with a place in its name; those lines rest on the licence alone.

Australia: the source lists the free channels once per city ("7mateSydney.au")
and has no guide without one. Providers often leave the city out ("7 MATE HD").
Sydney and Melbourne share one time zone and, on 25 December 2026, the same
programmes at the same times on every channel but 9Life and 9Rush. A name
without a city therefore means Sydney's guide, except for those two.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

# Network -> the source's name, joined and without "DT" -> places, as written.
_CANADA: Mapping[str, Mapping[str, str]] = {
    "ctv": {
        "cjoh": "ottawa", "cfcf": "montreal", "ckco": "kitchener|kitchener waterloo",
        "ctvhalifax": "atlantic", "ckcw": "moncton", "cklt": "saint john", "cjcb": "sydney|cape breton",
        "cfplachannellondon": "london", "ckprthunderbay": "thunder bay",
        "mctvctvsudburych5": "sudbury|northern ontario", "mctvctvnorthbay": "north bay",
        "mctvctvsaultstemarie": "sault ste marie", "mctvctvtimmins": "timmins",
    },
    "global": {
        "chex": "peterborough", "ckws": "kingston", "globalbc": "vancouver|british columbia",
        "globalmanitoba": "winnipeg", "globalokanagan": "kelowna",
        "globalmaritimes": "halifax|atlantic|new brunswick", "globalmaritimescihf": "halifax|atlantic|new brunswick",
    },
    "cbc": {
        "cbat": "new brunswick|fredericton", "cbct": "charlottetown|pei|prince edward island",
        "cbkt": "regina|saskatchewan", "cbmt": "montreal", "cbmtcbcmontreal": "montreal",
        "cfyk": "yellowknife|north", "cbxt": "edmonton", "cbht": "halifax|nova scotia",
        "cbcstjohns": "newfoundland", "cbctelevisionwindsor9": "windsor",
    },
    "tva": {
        "cftm": "montreal", "cftmmontreal": "montreal", "cfcm": "quebec", "chltsherbrooke": "sherbrooke",
        "chem": "trois rivieres", "cjpm": "saguenay|chicoutimi", "cfer": "rimouski",
        "cimt": "riviere du loup", "chau": "carleton|gaspesie", "chot": "gatineau|hull|ottawa gatineau",
        "cfem": "rouyn noranda|abitibi",
    },
    # Radio-Canada, whose Montreal station is also the national feed.
    "ici tele|ici radio canada tele|radio canada tele|radio canada": {
        "cbft": "|montreal|grand montreal", "cbftmontreal": "|montreal|grand montreal",
        "cbaft": "acadie|moncton|atlantique", "cbxft": "alberta|edmonton",
        "cbuft": "cb yukon|colombie britannique|colombie britannique yukon|vancouver",
        "cjbr": "est quebec|est du quebec|rimouski", "cksh": "estrie|sherbrooke",
        "cktm": "mauricie|mauricie centre du quebec|trois rivieres", "cboft": "ottawa gatineau|ottawa",
        "cbvt": "quebec", "cbkft": "saskatchewan|regina", "cblft": "ontario|toronto",
        "cbwft": "manitoba|winnipeg", "cktv": "saguenay|saguenay lac st jean|saguenay lac saint jean",
    },
    "noovo|v tele": {
        "cfjp": "montreal", "cfap": "quebec", "cfgs": "gatineau", "cfks": "sherbrooke",
        "cfkm": "trois rivieres", "cfrs": "saguenay", "cftf": "riviere du loup",
        "cftfchannel29": "riviere du loup", "cfvs": "val dor|rouyn noranda",
    },
}
# Channels with one feed that the source lists under a name nobody else writes.
_CANADA_CHANNELS: Mapping[str, str] = {
    "accessiblemediainc": "ami|ami tv", "amitele": "ami tele fr",
    "cpaccablepublicaffairschannel": "cpac en", "cpacfcablepublicaffairschannelfrench": "cpac fr",
    "chnu": "joytv|joytv 10|joytv 10 british columbia", "ciit": "faith tv",
    "fairchildtoronto": "fairchild tv|fairchild television",
    "fairchildvancouvervchild": "fairchild tv pacific|fairchild television pacific",
    "investigationdiscovery": "id", "meteomediamm": "meteo|meteo media",
    "msnbccanadacaribbeanandinternational": "msnbc", "ytv": "youth television",
    # The Montreal station of that name, not Radio-Canada's ICI Télé.
    "icitele": "ici tv|ici tv montreal|ici television|ici television montreal",
}
# The source's name without the city -> how viewers write it, older names included:
# ABC ME became ABC Entertains and ABC TV Plus ABC Family in 2024, 10 Shake
# became Nickelodeon in 2023.
_AUSTRALIA: Mapping[str, str] = {
    "7": "7|seven|channel 7|channel seven", "9": "9|nine|channel 9|channel nine",
    "10": "10|ten|channel 10|channel ten|network 10",
    "7two": "7 two|seven two", "7mate": "7 mate|seven mate", "7flix": "7 flix|seven flix",
    "9gem": "9 gem|nine gem|gem", "9go": "9 go|nine go", "9life": "9 life|nine life", "9rush": "9 rush|nine rush",
    "10bold": "10 bold|ten bold|bold|10 bold drama|10 drama", "10peach": "10 peach|ten peach|peach|10 peach comedy|10 comedy",
    "nickelodeon": "nickelodeon|10 shake|ten shake",
    "abc": "abc|abc tv|abc 1", "abcnews": "abc news|abc news 24|abc 24", "abckids": "abc kids",
    "abcentertains": "abc entertains|abc me", "abcfamily": "abc family|abc tv plus|abc plus",
    "sbs": "sbs|sbs one|sbs 1", "sbsviceland": "sbs viceland", "sbsfood": "sbs food|sbs food network",
    "sbsworldmovies": "sbs world movies", "sbsworldwatch": "sbs world watch", "nitv": "nitv|sbs nitv",
}
_CITIES: Mapping[str, str] = {  # Canberra has Sydney's time and its channels
    "sydney": "sydney|canberra", "melbourne": "melbourne", "brisbane": "brisbane", "adelaide": "adelaide",
    "perth": "perth", "hobart": "hobart",
}
_CITY_DECIDES = frozenset({"9life", "9rush"})
_AUSTRALIA_CHANNELS: Mapping[str, str] = {
    "bloombergtelevision": "bloomberg|bloomberg australia",
    "skythoroughbredcentral": "thoroughbred central|sky racing thoroughbred central",
    "tvsn": "tvsn shopping",
}
# The source's own name for these is another channel's name: "ICI.Tele.ca2" is
# Montréal's ICI Télévision, and "CNN.International.ae" carries France 24.
_MISLEADING: Mapping[str, frozenset[str]] = {
    "ca": frozenset({"icitele"}), "ae": frozenset({"cnninternational"}),
}


def _names_by_id() -> dict[str, dict[str, tuple[tuple[str, ...], ...]]]:
    found: dict[str, dict[str, list[str]]] = {
        "ca": {listed: names.split("|") for listed, names in _CANADA_CHANNELS.items()},
        "au": {listed: names.split("|") for listed, names in _AUSTRALIA_CHANNELS.items()},
    }
    for networks, stations in _CANADA.items():
        for listed, places in stations.items():
            found["ca"].setdefault(listed, []).extend(
                f"{network} {place}" for network in networks.split("|") for place in places.split("|"))
    for listed, names in _AUSTRALIA.items():
        for city, places in _CITIES.items():
            without = [""] if city == "sydney" and listed not in _CITY_DECIDES else []
            found["au"].setdefault(listed + city, []).extend(
                f"{name} {place}" for name in names.split("|") for place in (*places.split("|"), *without))
    return {
        market: {listed: tuple(tuple(name.split()) for name in names) for listed, names in stations.items()}
        for market, stations in found.items()
    }


_NAMES = _names_by_id()


def _listed(words: Sequence[str]) -> str:
    return "".join(word for word in words if word != "dt")


def other_names(market: str, words: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """What viewers call the channel that the country's source lists under ``words``."""
    return _NAMES.get(market, {}).get(_listed(words), ())


def misleading(market: str, words: Sequence[str]) -> bool:
    """Whether the source lists this channel under another channel's name."""
    return _listed(words) in _MISLEADING.get(market, ())
