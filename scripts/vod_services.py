"""Normalized streaming-service facets for TMDB-verified VOD titles.

Two halves, kept apart from matching:

* Enrichment (``detail_params``, ``service_evidence``, ``cached_service_evidence``)
  asks TMDB for ``watch/providers`` inside the detail request a match already
  makes, and keeps a compact private record: subscription (``flatrate``)
  provider IDs for ``WATCH_REGIONS`` and streamer production-company IDs. An
  ID is kept only when TMDB's own name for it agrees with the service it maps
  to, so a wrong table entry is dropped rather than mislabelling titles.
* Publication (``title_service``, ``catalog_services``) turns that record and
  a series' verified ``originalPlatforms`` into the app's ``service`` field.

Every mapping is by TMDB numeric ID. Network IDs were taken from published,
verified ``originalPlatforms`` records. Nothing here affects title identity.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

SERVICE_POLICY = 1
WATCH_REGIONS = ("US", "GB", "IN", "CA", "AU")
MAX_REGION_PROVIDERS = 12
MAX_COMPANIES = 10
MAX_TITLE_SERVICES = 6
SOURCES = ("original_network", "production_company", "watch_provider")
_DETAIL_ROUTE = re.compile(r"/(?:movie|tv)/[1-9][0-9]{0,9}\Z")

# id: (display name, kind). ``streaming`` services are subscription apps;
# ``channel`` entries are linear networks whose originals viewers browse by.
SERVICES: dict[str, tuple[str, str]] = {
    "netflix": ("Netflix", "streaming"),
    "prime_video": ("Prime Video", "streaming"),
    "disney_plus": ("Disney+", "streaming"),
    "jiohotstar": ("JioHotstar", "streaming"),
    "apple_tv": ("Apple TV", "streaming"),
    "hbo_max": ("HBO Max", "streaming"),
    "hulu": ("Hulu", "streaming"),
    "paramount_plus": ("Paramount+", "streaming"),
    "peacock": ("Peacock", "streaming"),
    "sonyliv": ("SonyLIV", "streaming"),
    "zee5": ("ZEE5", "streaming"),
    "mx_player": ("Amazon MX Player", "streaming"),
    "alt_balaji": ("ALTBalaji", "streaming"),
    "hoichoi": ("hoichoi", "streaming"),
    "aha": ("aha", "streaming"),
    "eros_now": ("Eros Now", "streaming"),
    "chaupal": ("Chaupal", "streaming"),
    "shemaroo": ("ShemarooMe", "streaming"),
    "lionsgate_play": ("Lionsgate Play", "streaming"),
    "star_plus": ("Star Plus", "channel"),
    "star_bharat": ("Star Bharat", "channel"),
    "colors": ("Colors", "channel"),
    "zee_tv": ("Zee TV", "channel"),
    "sony_tv": ("Sony Entertainment Television", "channel"),
    "sony_sab": ("Sony SAB", "channel"),
    "and_tv": ("&TV", "channel"),
    "hum_tv": ("Hum TV", "channel"),
    "ary_digital": ("ARY Digital", "channel"),
    "geo_tv": ("Geo TV", "channel"),
    "bbc": ("BBC", "channel"),
    "itv": ("ITV", "channel"),
    "channel_4": ("Channel 4", "channel"),
    "sky": ("Sky", "channel"),
    "abc": ("ABC", "channel"),
    "cbs": ("CBS", "channel"),
    "nbc": ("NBC", "channel"),
    "fox": ("FOX", "channel"),
    "the_cw": ("The CW", "channel"),
    "fx": ("FX", "channel"),
    "amc": ("AMC+", "streaming"),
    "showtime": ("Showtime", "channel"),
    "starz": ("STARZ", "streaming"),
    "mgm_plus": ("MGM+", "streaming"),
    "discovery_plus": ("discovery+", "streaming"),
    "youtube": ("YouTube", "streaming"),
    "crunchyroll": ("Crunchyroll", "streaming"),
    "britbox": ("BritBox", "streaming"),
    "acorn_tv": ("Acorn TV", "streaming"),
    "stan": ("Stan", "streaming"),
    "crave": ("Crave", "streaming"),
    "binge": ("Binge", "streaming"),
    "showmax": ("Showmax", "streaming"),
    "shahid": ("Shahid", "streaming"),
    "tving": ("TVING", "streaming"),
    "viu": ("Viu", "streaming"),
    "iqiyi": ("iQIYI", "streaming"),
    "tencent_video": ("Tencent Video", "streaming"),
    "youku": ("Youku", "streaming"),
    "mango_tv": ("Mango TV", "streaming"),
    "wetv": ("WeTV", "streaming"),
    "canal_plus": ("Canal+", "streaming"),
    "tubi": ("Tubi", "streaming"),
}


def _by_service(table: Mapping[str, Iterable[int]]) -> dict[int, str]:
    result: dict[int, str] = {}
    for service, identifiers in table.items():
        assert service in SERVICES, service
        for identifier in identifiers:
            assert identifier not in result, identifier
            result[identifier] = service
    return result


# TMDB network IDs as published in verified originalPlatforms. Successor
# brands carry their predecessors' originals (Voot/JioCinema -> JioHotstar,
# Star+ -> Disney+, CBS All Access -> Paramount+, Freevee -> Prime Video).
NETWORK_SERVICES = _by_service({
    "netflix": (213,),
    "prime_video": (1024, 5865, 7385),
    "disney_plus": (2739, 4697),
    "jiohotstar": (3919, 6074, 8036, 4008, 2532),
    "apple_tv": (2552,),
    "hbo_max": (49, 3186, 6783, 8304, 8102, 1590, 1089, 3618, 1303, 3877, 1062, 1129, 7714),
    "hulu": (453,),
    "paramount_plus": (4330, 6100, 5506, 8757, 5567, 5511, 6318, 6183, 6445, 1709, 6631),
    "peacock": (3353,),
    "sonyliv": (2646,),
    "zee5": (2590, 9530, 9290, 9293),
    "mx_player": (2964, 7774, 5920),
    "alt_balaji": (2112,),
    "hoichoi": (2139,),
    "aha": (3758,),
    "eros_now": (2716,),
    "chaupal": (6004,),
    "shemaroo": (4900,),
    "lionsgate_play": (3464,),
    "star_plus": (159,),
    "star_bharat": (2179, 858),
    "colors": (524,),
    "zee_tv": (526,),
    "sony_tv": (676,),
    "sony_sab": (1708,),
    "and_tv": (1566,),
    "hum_tv": (1204,),
    "ary_digital": (815,),
    "geo_tv": (751, 1843),
    "bbc": (4, 332, 3, 100, 9599, 1155, 3278, 6291, 6824, 6142, 15, 3546),
    "itv": (9, 5871, 149, 1159, 261, 3187, 112),
    "channel_4": (26, 1988),
    "sky": (1063, 2667, 5090, 214, 1431, 5237, 7524, 1755, 4148, 3653, 5213, 553, 4439, 5136, 2691, 115, 5946, 7380, 6841),
    "abc": (2,),
    "cbs": (16,),
    "nbc": (6,),
    "fox": (19,),
    "the_cw": (71,),
    "fx": (88,),
    "amc": (174, 4661, 6400),
    "showtime": (67,),
    "starz": (318, 5594, 6222),
    "mgm_plus": (6219, 8522, 922),
    "discovery_plus": (4353, 4883, 4983),
    "youtube": (247, 1436, 9306),
    "crunchyroll": (1112,),
    "britbox": (4025,),
    "acorn_tv": (9761, 2697, 9759, 9760),
    "stan": (1255,),
    "crave": (1344,),
    "binge": (5490, 5086),
    "showmax": (2265,),
    "shahid": (3626,),
    "tving": (3897,),
    "viu": (4597, 3174, 2980, 7648, 5972, 9261),
    "iqiyi": (1330, 7737),
    "tencent_video": (2007,),
    "youku": (1419,),
    "mango_tv": (1631,),
    "wetv": (3732,),
    "canal_plus": (285, 9779, 951),
    "tubi": (5187,),
})

# TMDB watch-provider IDs. Each is kept only when TMDB's provider_name
# contains one of the service's NAME_TOKENS (checked at enrichment time).
PROVIDER_SERVICES = _by_service({
    "netflix": (8, 1796, 175),
    "prime_video": (9, 119, 2100),
    "disney_plus": (337,),
    "jiohotstar": (122, 220, 121),
    "apple_tv": (350,),
    "hbo_max": (384, 1899),
    "hulu": (15,),
    "paramount_plus": (531, 582, 1853, 2303),
    "peacock": (386, 387),
    "sonyliv": (237,),
    "zee5": (232,),
    "mx_player": (515,),
    "alt_balaji": (319,),
    "hoichoi": (315,),
    "aha": (532,),
    "eros_now": (218,),
    "lionsgate_play": (561,),
    "bbc": (38,),
    "itv": (41,),
    "channel_4": (103,),
    "sky": (29, 39),
    "amc": (526,),
    "showtime": (37,),
    "starz": (43,),
    "mgm_plus": (34,),
    "discovery_plus": (510,),
    "youtube": (188,),
    "crunchyroll": (283,),
    "britbox": (151,),
    "acorn_tv": (87,),
    "stan": (21,),
    "crave": (230,),
    "binge": (385,),
    "shahid": (464,),
    "viu": (158,),
    "iqiyi": (581,),
    "tubi": (73,),
})

# Streamer production companies (movies). A company only names the original
# service when the same service also streams the title in a WATCH_REGION.
COMPANY_SERVICES = _by_service({
    "netflix": (178464, 145174),
    "prime_video": (20580,),
    "apple_tv": (151347, 194232),
})

NAME_TOKENS: dict[str, tuple[str, ...]] = {
    "netflix": ("netflix",), "prime_video": ("amazon", "prime"), "disney_plus": ("disney",),
    "jiohotstar": ("hotstar", "jio", "voot"), "apple_tv": ("apple",), "hbo_max": ("max", "hbo"),
    "hulu": ("hulu",), "paramount_plus": ("paramount",), "peacock": ("peacock",),
    "sonyliv": ("sony",), "zee5": ("zee",), "mx_player": ("mx player",), "alt_balaji": ("alt",),
    "hoichoi": ("hoichoi",), "aha": ("aha",), "eros_now": ("eros",), "lionsgate_play": ("lionsgate",),
    "bbc": ("bbc",), "itv": ("itv",), "channel_4": ("channel 4", "all 4"), "sky": ("sky", "now"),
    "amc": ("amc",), "showtime": ("showtime",), "starz": ("starz",), "mgm_plus": ("mgm", "epix"),
    "discovery_plus": ("discovery",), "youtube": ("youtube",), "crunchyroll": ("crunchyroll",),
    "britbox": ("britbox",), "acorn_tv": ("acorn",), "stan": ("stan",), "crave": ("crave",),
    "binge": ("binge",), "shahid": ("shahid",), "viu": ("viu",), "iqiyi": ("iqiyi",), "tubi": ("tubi",),
}


def _name(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _named(service: str, name: object) -> bool:
    text = _name(name)
    return bool(text) and any(token in text for token in NAME_TOKENS.get(service, ()))


def _positive_int(value: object) -> int | None:
    return value if type(value) is int and 1 <= value <= 9_999_999_999 else None


def detail_params(route: str, params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Add watch providers to a full detail request (same request, no extra call)."""
    query = dict(params or {})
    append = query.get("append_to_response")
    if isinstance(append, str) and _DETAIL_ROUTE.fullmatch(route):
        parts = append.split(",")
        if "credits" in parts and "watch/providers" not in parts:
            query["append_to_response"] = append + ",watch/providers"
    return query


def service_evidence(details: Mapping[str, Any], kind: str) -> dict[str, Any] | None:
    """Compact private evidence, or None when watch providers were not requested."""
    resource = details.get("watch/providers")
    results = resource.get("results") if isinstance(resource, Mapping) else None
    if not isinstance(results, Mapping):
        return None
    providers: dict[str, list[int]] = {}
    for region in WATCH_REGIONS:
        offers = results.get(region)
        rows = offers.get("flatrate") if isinstance(offers, Mapping) else None
        if not isinstance(rows, list):
            continue
        ranked = []
        for position, row in enumerate(rows[:100]):
            if not isinstance(row, Mapping):
                continue
            identifier = _positive_int(row.get("provider_id"))
            service = PROVIDER_SERVICES.get(identifier) if identifier else None
            if service and _named(service, row.get("provider_name")):
                priority = row.get("display_priority")
                ranked.append((priority if type(priority) is int else 10_000, position, identifier))
        identifiers = list(dict.fromkeys(identifier for *_order, identifier in sorted(ranked)))
        if identifiers:
            providers[region] = identifiers[:MAX_REGION_PROVIDERS]
    companies: list[int] = []
    rows = details.get("production_companies") if kind == "movie" else None
    for row in rows[:100] if isinstance(rows, list) else []:
        identifier = _positive_int(row.get("id")) if isinstance(row, Mapping) else None
        service = COMPANY_SERVICES.get(identifier) if identifier else None
        if service and _named(service, row.get("name")) and identifier not in companies:
            companies.append(identifier)
    return {"providers": providers, "companies": companies[:MAX_COMPANIES]}


def cached_service_evidence(value: object) -> dict[str, Any] | None:
    """Revalidate restored evidence shape; IDs no longer mapped stay harmless."""
    if not isinstance(value, Mapping) or set(value) != {"providers", "companies"}:
        return None
    providers, companies = value["providers"], value["companies"]
    if (not isinstance(providers, Mapping) or set(providers) - set(WATCH_REGIONS)
            or not isinstance(companies, list) or len(companies) > MAX_COMPANIES
            or any(_positive_int(identifier) is None for identifier in companies)
            or len(set(companies)) != len(companies)):
        return None
    result: dict[str, Any] = {"providers": {}, "companies": list(companies)}
    for region in WATCH_REGIONS:
        if region not in providers:
            continue
        identifiers = providers[region]
        if (not isinstance(identifiers, list) or not 1 <= len(identifiers) <= MAX_REGION_PROVIDERS
                or any(_positive_int(identifier) is None for identifier in identifiers)
                or len(set(identifiers)) != len(identifiers)):
            return None
        result["providers"][region] = list(identifiers)
    return result


def title_service(kind: str, original_platforms: object = (), evidence: object = None) -> dict[str, Any] | None:
    """Published ``service`` object for one verified title, or None if unknown.

    Order: mapped original networks (series, TMDB order), streamer production
    companies corroborated by availability (movies), then subscription
    availability ranked by how many WATCH_REGIONS carry it.
    """
    originals: list[str] = []
    unmapped = None
    if kind == "series" and isinstance(original_platforms, list):
        for platform in original_platforms:
            if not isinstance(platform, Mapping):
                continue
            raw = platform.get("tmdbNetworkId")
            service = NETWORK_SERVICES.get(int(raw)) if isinstance(raw, str) and raw.isdigit() else None
            if service:
                originals.append(service)
            elif unmapped is None and isinstance(platform.get("name"), str) and platform["name"].strip():
                unmapped = platform["name"].strip()[:100]
    evidence = cached_service_evidence(evidence)
    availability: dict[str, tuple[int, int, int]] = {}
    if evidence:
        for region_index, region in enumerate(WATCH_REGIONS):
            for position, identifier in enumerate(evidence["providers"].get(region, [])):
                service = PROVIDER_SERVICES.get(identifier)
                if not service:
                    continue
                regions, first_region, best = availability.get(service, (0, region_index, position))
                availability[service] = (regions + 1, first_region, min(best, position))
    produced = []
    if kind == "movie" and evidence:
        produced = [COMPANY_SERVICES[identifier] for identifier in evidence["companies"]
                    if COMPANY_SERVICES.get(identifier) in availability]
    available = sorted(availability, key=lambda service: (-availability[service][0], availability[service][1],
                                                           availability[service][2], service))
    ordered = list(dict.fromkeys(originals + produced + available))[:MAX_TITLE_SERVICES]
    if not ordered and unmapped is None:
        return None
    source = None
    if ordered:
        source = SOURCES[0] if originals else SOURCES[1] if produced else SOURCES[2]
    result: dict[str, Any] = {"primary": ordered[0] if ordered else None, "source": source, "ids": ordered}
    if not originals and unmapped is not None:
        result["unmappedNetwork"] = unmapped
    return result


def service_of(kind: str, metadata: Mapping[str, Any]) -> dict[str, Any] | None:
    """The ``service`` object that the details of one title give it. Those of the last publish hold it ready-made."""
    return metadata.get("service") or title_service(
        kind, metadata.get("originalPlatforms"), metadata.get("serviceEvidence"))


def of_works(titles: Iterable[tuple[str, Mapping[str, Any]]]) -> dict[tuple[str, str], dict[str, Any]]:
    """One ``service`` for all copies of a work, by kind and TMDB ID, from (kind, details) of every title.

    Servers list a work once per language and upload, and the details of each copy were asked for on a day of its own.
    On 26 December 2026 12,720 copies had no service although another copy of the same work had one. So a row
    "Netflix" had only the Polish copy of a film, under its Polish name. The newest details speak for all copies:
    those with the most votes, because votes only grow.
    """
    known: dict[tuple[str, str], tuple[tuple, dict[str, Any]]] = {}
    for kind, metadata in titles:
        if not str(metadata.get("matchStatus") or "").startswith("matched_"):
            continue
        service = service_of(kind, metadata)
        if service is None:
            continue
        place = bool(service["ids"]), metadata.get("voteCount") or 0, len(service["ids"]), service["ids"]
        work = kind, metadata["tmdbId"]
        if work not in known or place > known[work][0]:
            known[work] = place, service
    return {work: service for work, (_place, service) in known.items()}


def validate_title_service(value: object) -> bool:
    if not isinstance(value, Mapping) or not {"primary", "source", "ids"} <= set(value) <= {"primary", "source", "ids", "unmappedNetwork"}:
        return False
    ids = value["ids"]
    if (not isinstance(ids, list) or len(ids) > MAX_TITLE_SERVICES or len(set(ids)) != len(ids)
            or any(service not in SERVICES for service in ids)):
        return False
    if ids:
        if value["primary"] != ids[0] or value["source"] not in SOURCES:
            return False
    elif value["primary"] is not None or value["source"] is not None or "unmappedNetwork" not in value:
        return False
    if "unmappedNetwork" in value:
        name = value["unmappedNetwork"]
        if (not isinstance(name, str) or not name or name != name.strip() or len(name) > 100
                or "://" in name or any(ord(character) < 32 for character in name)
                or value["source"] == SOURCES[0]):
            return False
    return True


def catalog_services(items: Iterable[Mapping[str, Any]], *, max_unmapped: int = 40) -> dict[str, Any]:
    """Dataset-level facet list for the app's browse-by-service screens."""
    titles: dict[str, int] = {}
    primary: dict[str, int] = {}
    unmapped: dict[str, int] = {}
    for item in items:
        service = item.get("service")
        if not isinstance(service, Mapping):
            continue
        for identifier in service.get("ids", []):
            titles[identifier] = titles.get(identifier, 0) + 1
        if service.get("primary"):
            primary[service["primary"]] = primary.get(service["primary"], 0) + 1
        if service.get("unmappedNetwork"):
            unmapped[service["unmappedNetwork"]] = unmapped.get(service["unmappedNetwork"], 0) + 1
    services = [{"id": identifier, "name": SERVICES[identifier][0], "kind": SERVICES[identifier][1],
                 "titleCount": count, "primaryCount": primary.get(identifier, 0)}
                for identifier, count in sorted(titles.items(), key=lambda pair: (-pair[1], pair[0]))]
    networks = [{"name": name, "titleCount": count}
                for name, count in sorted(unmapped.items(), key=lambda pair: (-pair[1], pair[0]))[:max_unmapped]]
    return {"policyVersion": SERVICE_POLICY, "services": services, "unmappedNetworks": networks}
