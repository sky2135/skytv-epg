"""Bounded, optional TMDB enrichment for the SkyTVPlayer VOD export.

Only sanitized metadata is cached. Provider credentials, playback URLs, request
URLs, API keys and bearer tokens are never written to disk or included in errors.
``originalLanguage`` describes the work, never a provider's available audio.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import tempfile
import time
import unicodedata
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from functools import partial
from pathlib import Path
from typing import Any, Mapping

import requests

from vod_reviewed_corrections import correction_for
from vod_poster_index import POSTER_POLICY, MAX_IMAGES, IMAGE_PATH as POSTER_PATH, official_paths, poster_identity, shared_index, seed_collision_file
from vod_official_aliases import exact_display_key, translation_aliases
from vod_services import cached_service_evidence, detail_params, service_evidence
from vod_title_cleanup import (preprocess_provider_decorations, provider_classifier_removed,
                               provider_cleanup_requires_corroboration)


API_ROOT = "https://api.themoviedb.org/3"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_CACHE_BYTES = 512 * 1024
DETAIL_TTL = 14 * 24 * 60 * 60
SERIES_FACTS_TTL = 6 * 60 * 60
SERIES_FACTS_PARTIAL_TTL = 15 * 60
MAX_SERIES_FACT_SEASONS = 200
MAX_SERIES_SEASON_EPISODES = 10_000
MAX_NAMES = 200
MISS_TTL = TRENDING_TTL = 24 * 60 * 60
MAX_TRENDING_AGE = 7 * 24 * 60 * 60
MAX_RETRY_DELAY = 5.0
MAX_ATTEMPTS = 3
IMAGE_PATH = re.compile(r"/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)\Z", re.I)
YOUTUBE_KEY = re.compile(r"[A-Za-z0-9_-]{11}\Z")
STATUSES = {"matched_id", "matched_search", "matched_poster", "no_match", "unavailable"}
IDENTITY_POLICY = 2
MATCH_STRATEGY = 9
UNDATED_POSTER_POLICY = 1
# Regional release dates often put the same film one year apart. An adjacent
# year is accepted only for a unique exact-title candidate (see search).
ADJACENT_YEAR_POLICY = 1
# A provider-supplied TMDB ID pins the work. These lanes accept that work when
# its official title agrees exactly and the provider year is off by one but
# TMDB lists a release in the provider's year (ID_ADJACENT_YEAR_POLICY); when
# only articles, apostrophes, "&"/"and" or spacing differ and the year is
# exact (ID_LOOSE_TITLE_POLICY). Each is bound to that same provider ID.
ID_ADJACENT_YEAR_POLICY = 1
ID_LOOSE_TITLE_POLICY = 1
# Search rescue: the year-filtered search found no same-title work, but a
# search without a year finds exactly one work whose title differs only by
# articles, apostrophes, "&"/"and", punctuation or spacing ("B A Pass" /
# "B.A. Pass", "Mosley Its Complicated" / "Mosley: It's Complicated"), dated
# the provider's year or one either side. Any second such work blocks it.
SEARCH_RESCUE_POLICY = 1
# Several works share a movie's exact title and year (common for one-word
# titles). One is the film when it has at least DOMINANT_MATCH_MIN_VOTES TMDB
# votes and DOMINANT_MATCH_RATIO times the votes of every other such work,
# unless the provider labels the copy with a language that another of those
# works is originally in.
DOMINANT_MATCH_MIN_VOTES = 20
DOMINANT_MATCH_RATIO = 10
# When the provider's title labels the copy with a language, e.g. "(Telugu)",
# and the chosen work was made in another one, the copy is a dub. Dubs exist
# for widely seen works, so the refinement lanes accept a different original
# language only from DUBBED_WORK_MIN_VOTES TMDB votes up. Below that, the
# provider's film is usually a local work TMDB lacks (e.g. a Telugu "Mary").
# Indian films are routinely dubbed between Indian languages, so those count
# as one family. Only title labels count: they are part of the identity cache
# key, while category languages are not, and a category-based refusal would
# then decide other copies of the same title.
DUBBED_WORK_MIN_VOTES = 500
DUBBING_FAMILY = frozenset({"hi", "ur", "pa", "bn", "mr", "gu", "ta", "te", "kn", "ml", "or", "as"})
# TMDB dates a movie by its first cinema release in any country, or without one
# by its first premiere, whatever came before on TV, streaming or disc: a TV
# film of November 2025 that Ukraine shows in cinemas in December 2026 is dated
# December 2026. Its list of releases by country still says when viewers could
# first watch it. Type 1 is a premiere, and some festival showings are listed as
# digital or TV releases with the festival in their note; neither counts.
PUBLIC_RELEASE_TYPES = frozenset({2, 3, 4, 5, 6})
RELEASE_LIST_TTL = 30 * 24 * 60 * 60
# One release reaches the world over a few days and time zones.
SAME_RELEASE_DAYS = 7
# The list of all films in one language and year: new films come every day, old ones hardly ever.
FILM_LIST_TTL = 30 * 24 * 60 * 60
NEW_FILM_LIST_TTL = 4 * 24 * 60 * 60
# The list of all shows in one language, or from one country, of any year.
SHOW_LIST_TTL = 7 * 24 * 60 * 60
# The list of all shows that began on one day. Its names and texts change for some years.
DAY_LIST_TTL = 60 * 24 * 60 * 60
NEW_DAY_LIST_TTL = 7 * 24 * 60 * 60
# So many letters of a description tell whether another one is the same.
TEXT_BEGINNING = 160
# The films or shows found under one name.
NAME_SEARCH_TTL = 45 * 24 * 60 * 60
# A shorter description says nothing ("TBA", "Documentary.").
SHORTEST_TEXT = 20
UNMATCHED_PASSTHROUGH_POLICY = 1
PASSTHROUGH_REASONS = frozenset({"missing_identity", "no_search_results", "title_mismatch",
                                 "year_mismatch", "ambiguous_title_year", "alias_candidate_limit"})
MAX_SEARCH_PAGES = 8
MAX_ALIAS_CANDIDATES = 3
DIAGNOSTIC_REASONS = frozenset({
    "matched_id", "matched_search", "matched_alias", "matched_poster", "matched_adjacent_year", "matched_unique_title", "ambiguous_title_year",
    "no_search_results", "title_mismatch", "year_mismatch", "incomplete_search",
    "alias_candidate_limit", "unavailable", "missing_identity",
})
# Only provider decoration is removed. Articles, subtitles, sequels and numbers
# remain identity-bearing ("Doctor" must never become "Doctor Strange").
# Locale labels are recognized only in the observed spaced-dash/pipe format.
# An acronym followed by a colon can be part of the film's actual title.
PROVIDER_LOCALES = "AR|BN|CS|DA|DE|EL|EN|ENG|ES|FA|FI|FR|GU|HE|HI|HU|ID|IN|IT|JA|KM|KN|KO|LO|ML|MR|MS|NE|NL|NO|PA|PB|PL|PT|RO|RU|SI|SK|SO|SV|SW|TA|TE|TH|TL|TR|UK|UR|VI|ZH"
PROVIDER_PREFIX = re.compile(rf"^(?:(?:{PROVIDER_LOCALES})\s+[-|]\s+|(?:4K|FHD|UHD|HD|SD)\s*[-|:]\s+)")
PROVIDER_QUALITY = r"4K|FHD|UHD|HD|SD|CAM|HDCAM|HDTS|HDTC|TS|TC"
PROVIDER_LANGUAGE = r"HINDI|MARATHI|TAMIL|TELUGU|ENGLISH|PUNJABI"
PROVIDER_DECORATOR = rf"(?:{PROVIDER_QUALITY}|(?:{PROVIDER_LANGUAGE})(?:\s+DUBBED)?|DUBBED)"
PROVIDER_SUFFIX = re.compile(rf"\s*(?:\[{PROVIDER_DECORATOR}\]|\({PROVIDER_DECORATOR}\))\s*$", re.I)
PROVIDER_YEAR_SUFFIX = re.compile(r"(?:\s*\(((?:19|20)\d{2})\)|\s*\[((?:19|20)\d{2})\]|\s+-\s+((?:19|20)\d{2}))\s*$")
PROVIDER_BARE_4K_SUFFIX = re.compile(r"\s+4K\s*$", re.I)
PROVIDER_BARE_YEAR = re.compile(r"\s+((?:19|20)\d{2})\s*$")
PROVIDER_BARE_LANGUAGE = re.compile(rf"\s+(?:{PROVIDER_LANGUAGE})(?:\s+DUBBED)?\s*$", re.I)

# Movie search queries only (never legacy identity keys or series, whose
# language editions have their own corroborated lane): further observed
# provider labels. Short codes count only inside a list ("[Tam, Tel, Hin]").
MOVIE_LANGUAGE = (
    rf"{PROVIDER_LANGUAGE}|KANNADA|MALAYALAM|BANGLA|BENGALI|URDU"
    r"|GUJARATI|BHOJPURI|ODIA|TURKISH|ARABIC|GERMAN|FRENCH|SPANISH|KOREAN|CHINESE"
    r"|JAPANESE|AFRIKAANS"
    r"|HNDI|TAMI|TELGUE|TELGU|TEUGU"  # observed misspellings
)
MOVIE_LANGUAGE_CODE = r"ENG|HIN|TAM|TEL|MAL|KAN|CHI|BEN|URD|PUN"
MOVIE_LANGUAGE_LIST = (
    rf"(?:{MOVIE_LANGUAGE}|{MOVIE_LANGUAGE_CODE})"
    rf"(?:\s*[+,/&-]\s*(?:{MOVIE_LANGUAGE}|{MOVIE_LANGUAGE_CODE}))+"
)
MOVIE_DECORATOR = (
    rf"(?:{PROVIDER_QUALITY}|(?:{MOVIE_LANGUAGE})(?:\s+DUBBED)?|DUBBED|KIDS|{MOVIE_LANGUAGE_LIST})"
)
MOVIE_SUFFIX = re.compile(rf"\s*(?:\[{MOVIE_DECORATOR}\]|\({MOVIE_DECORATOR}\))\s*$", re.I)
MOVIE_BARE_LANGUAGE = re.compile(rf"\s+(?:{MOVIE_LANGUAGE})(?:\s+DUBBED)?\s*$", re.I)
# A bare language list or quality label right after a display year:
# "London Has Fallen (2016) TAMIL-HINDI-ENG", "Joker 2024 HDCAM".
MOVIE_TAG_AFTER_YEAR = re.compile(
    rf"((?:19|20)\d{{2}}[\)\]]?)\s*(?:{MOVIE_LANGUAGE_LIST}|{PROVIDER_QUALITY})\s*$", re.I,
)
# A stray full stop after a closing bracket: "Abigail (2024) (Hindi).". Other
# marks around the year are read in vod_title_cleanup._marks_around_year.
MOVIE_TRAILING_JUNK = re.compile(r"(?<=[\)\]])[\s.]+$")
# Release-style names: "Killer.Rental.2025", "Me.Myself.and.The.Void.2023 HDCAM".
MOVIE_DOTTED_NAME = re.compile(r"^[^\s.]+(?:\.[^\s.]+){2,}(?=\s|$)")


def _text(value: object, limit: int = 300) -> str | None:
    if not isinstance(value, str):
        return None
    value = unicodedata.normalize("NFC", value)
    value = " ".join("".join(c if ord(c) >= 32 else " " for c in value).split())
    return value[:limit] or None


def _integer(value: object, minimum: int = 0, maximum: int = 1_000_000_000) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    if isinstance(value, str) and not re.fullmatch(r"[0-9]{1,10}", value):
        return None
    result = int(value)
    return result if minimum <= result <= maximum else None


def _identifier(value: object) -> str | None:
    result = _integer(value, 1)
    return str(result) if result is not None else None


def _number(value: object, maximum: float = 1_000_000_000) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) and 0 <= result <= maximum else None


def _date(value: object) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _normalized_title(value: object) -> str:
    text = unicodedata.normalize("NFKD", _text(value) or "").casefold()
    return " ".join("".join(c if c.isalnum() else " " for c in text if not unicodedata.combining(c)).split())


def _title_and_year(item: Mapping[str, Any], *, cleanup: bool = False, kind: str | None = None,
                    movie_query: bool = False) -> tuple[str, str | None]:
    title = _text(item.get("title") or item.get("name")) or ""
    year = None
    for value in (item.get("year"), item.get("releaseDate"), item.get("release_date"), item.get("first_air_date")):
        match = re.match(r"^((?:19|20)\d{2})(?:$|-\d{2})", str(value or ""))
        if match:
            year = match.group(1)
            break
    if cleanup:
        title = preprocess_provider_decorations(title, source_year=year, kind=kind)
    title = PROVIDER_PREFIX.sub("", title)
    suffix_re, bare_language_re = PROVIDER_SUFFIX, PROVIDER_BARE_LANGUAGE
    if movie_query:
        suffix_re, bare_language_re = MOVIE_SUFFIX, MOVIE_BARE_LANGUAGE
        title = MOVIE_TRAILING_JUNK.sub("", title)
        dotted = MOVIE_DOTTED_NAME.match(title)
        if dotted and re.search(r"\.(?:19|20)\d{2}$", dotted.group(0)):
            title = dotted.group(0).replace(".", " ") + title[dotted.end():]
        title = MOVIE_TAG_AFTER_YEAR.sub(r"\1", title)
    displayed_year = False
    # Each iteration removes a complete known terminal segment. A hard bound
    # keeps malformed/repeated provider decoration from becoming a parser loop.
    for _ in range(12):
        cleaned = suffix_re.sub("", title).strip()
        if cleaned and cleaned != title:
            title = cleaned
            continue
        if displayed_year:
            break
        # Bare 4K is observed immediately beside an explicit display year.
        # Require that year before treating an unwrapped title word as quality.
        quality = PROVIDER_BARE_4K_SUFFIX.search(title)
        if quality:
            without_quality = title[:quality.start()].strip()
            explicit_year = PROVIDER_YEAR_SUFFIX.search(without_quality)
            if explicit_year and without_quality[:explicit_year.start()].strip():
                title = without_quality
                continue
        trailing_year = PROVIDER_YEAR_SUFFIX.search(title)
        if trailing_year and title[:trailing_year.start()].strip():
            # Explicitly wrapped display years retain their existing priority
            # over possibly polluted provider detail metadata.
            year = next(value for value in trailing_year.groups() if value)
            title = title[:trailing_year.start()].strip()
            quality = PROVIDER_BARE_4K_SUFFIX.search(title)
            if quality and title[:quality.start()].strip():
                title = title[:quality.start()].strip()
            displayed_year = True
            continue
        # The observed unwrapped language form is accepted only immediately
        # after a year, never from ordinary title words such as English Vinglish.
        language = bare_language_re.search(title)
        without_language = title[:language.start()].strip() if language else title
        bare_year = PROVIDER_BARE_YEAR.search(without_language)
        if bare_year:
            candidate_year = bare_year.group(1)
            candidate_title = without_language[:bare_year.start()].strip()
            # Bare numbers are weaker evidence than wrapped provider years.
            # Preserve standalone/numeric titles, obvious title-year phrases,
            # distant-future identity numbers and contradictory source dates.
            if (any(character.isalpha() for character in candidate_title)
                    and not candidate_title.endswith(":")
                    and not re.search(r"\b(?:of|in|year|since|until|before|after|from|to)\s*$", candidate_title, re.I)
                    and int(candidate_year) <= date.today().year + 1
                    and (year is None or year == candidate_year)):
                title, year = candidate_title, candidate_year
                displayed_year = True
                continue
        break
    return title, year


def _image(path: object, size: str) -> str | None:
    return f"https://image.tmdb.org/t/p/{size}{path}" if isinstance(path, str) and IMAGE_PATH.fullmatch(path) else None


def _enrichment_identity(item: Mapping[str, Any], kind: str) -> tuple[str, str | None, str, str | None]:
    identifier = _identifier(item.get("tmdbId") or item.get("tmdb_id") or item.get("tmdb"))
    title, year = _title_and_year(item)
    correction = _reviewed(item, kind)
    if correction:
        title = correction.get("searchTitle") or title
        year = correction.get("year") or year
        identifier = _identifier(correction["metadata"].get("tmdbId")) if correction["rejectIdentity"] else identifier
    key = f"{kind}:identity-v{IDENTITY_POLICY}:id:{identifier or ''}:title:{_normalized_title(title)}:year:{year or ''}"
    evidence = _identity_evidence(item, kind)
    if evidence:
        # Evidence is asset-specific. It must never resolve another row that
        # happens to share this normalized title/year or a recycled provider ID.
        key += f":record:{evidence['contentId']}:evidence:{evidence['fingerprint']}:{evidence['digest']}"
    poster = poster_identity(item)
    if poster:
        key += f":poster-v{POSTER_POLICY}:" + hashlib.sha256(poster.encode()).hexdigest()
    return key, identifier, title, year


def _identity_evidence(item: Mapping[str, Any], kind: str) -> dict[str, Any] | None:
    raw = item.get("_identityEvidence")
    if not isinstance(raw, Mapping):
        return None
    content_id = item.get("contentId")
    fingerprint = raw.get("fingerprint")
    if (not isinstance(content_id, str) or raw.get("contentId") != content_id
            or not re.fullmatch(rf"server_[1-9][0-9]?:{kind}:[0-9]{{1,10}}", content_id)
            or ("id" in item and str(item["id"]) != content_id.rsplit(":", 1)[1])
            or not isinstance(fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", fingerprint)):
        return None

    def names(value: object) -> list[str]:
        result = set()
        for person in value[:40] if isinstance(value, list) else []:
            name = person.get("name") if isinstance(person, Mapping) else person
            if isinstance(name, str) and len(name) <= 100 and "://" not in name:
                normalized = _normalized_title(name)
                if normalized:
                    result.add(normalized)
        return sorted(result)

    imdb = raw.get("imdbId")
    imdb = imdb if isinstance(imdb, str) and re.fullmatch(r"tt[0-9]{7,10}", imdb) else None
    directors, cast = names(raw.get("directors")), names(raw.get("cast"))
    if not imdb and not (directors and len(cast) >= 2):
        return None
    runtime = _number(raw.get("runtimeMinutes"), 10_000)
    runtime = round(runtime, 2) if runtime is not None and runtime >= 1 else None
    facts = {"imdbId": imdb, "directors": directors, "cast": cast,
             "displayTitle": _text(item.get("title") or item.get("name")),
             "runtimeMinutes": runtime}
    digest = hashlib.sha256(json.dumps(facts, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return {**facts, "contentId": content_id, "fingerprint": fingerprint, "digest": digest}


def _evidence_matches(details: Mapping[str, Any], evidence: Mapping[str, Any]) -> bool:
    external = details.get("external_ids")
    # A supplied external ID is a constraint, never an optional score bonus.
    if evidence["imdbId"]:
        identifiers = [details.get("imdb_id")]
        if isinstance(external, Mapping):
            identifiers.append(external.get("imdb_id"))
        present = [value for value in identifiers if value not in (None, "")]
        return bool(present) and all(value == evidence["imdbId"] for value in present)
    credits = details.get("credits")
    if not isinstance(credits, Mapping):
        return False
    crew, cast = credits.get("crew"), credits.get("cast")
    directors = {_normalized_title(person.get("name")) for person in crew[:1000]
                 if isinstance(person, Mapping) and person.get("job") == "Director"} if isinstance(crew, list) else set()
    actors = {_normalized_title(person.get("name")) for person in cast[:100]
              if isinstance(person, Mapping)} if isinstance(cast, list) else set()
    if not (directors.intersection(evidence["directors"]) and len(actors.intersection(evidence["cast"])) >= 2):
        return False
    runtime = _integer(details.get("runtime"), 1, 10_000)
    expected_runtime = evidence.get("runtimeMinutes")
    return not (runtime and expected_runtime and abs(runtime - expected_runtime) > 5)


def _match_diagnostic(value: object = None, *, cache_hit: bool = False) -> dict[str, Any]:
    raw = value if isinstance(value, Mapping) else {}
    reason = raw.get("reason")
    result = {"reason": reason if isinstance(reason, str) and reason in DIAGNOSTIC_REASONS else "unavailable", "cacheHit": cache_hit,
              "ignoredWithoutArtwork": raw.get("ignoredWithoutArtwork") is True,
              "candidateIds": []}
    identifiers = raw.get("candidateIds")
    if isinstance(identifiers, list):
        result["candidateIds"] = list(dict.fromkeys(identifier for value in identifiers[:100]
                                                   if (identifier := _identifier(value))))
    for field in ("searchPages", "candidateCount", "exactMatchCount", "aliasCandidatesChecked"):
        result[field] = _integer(raw.get(field), 0, 100_000) or 0
    result["evidenceMatched"] = raw.get("evidenceMatched") is True
    result["searchComplete"] = raw.get("searchComplete") is True
    if raw.get("posterPolicy") == POSTER_POLICY or result["reason"] == "matched_poster":
        result["posterPolicy"] = POSTER_POLICY
    return result


def _reviewed(item: Mapping[str, Any], kind: str) -> dict[str, Any] | None:
    content_id = str(item.get("contentId") or "")
    server_id = str(item.get("_serverId") or (content_id.split(":", 1)[0] if ":" in content_id else ""))
    return correction_for(server_id, kind, item) if server_id else None


def unmatched_passthrough_fingerprint(item: Mapping[str, Any], kind: str) -> str | None:
    """Bind an image-less movie retry decision to its complete current source.

    This is not an identity match. Only its digest is retained in private cache
    proof; source artwork URLs and provider metadata never enter that proof.
    """
    if kind != "movie" or not isinstance(item, Mapping):
        return None
    content_id = item.get("contentId")
    match = re.fullmatch(r"(server_[1-9][0-9]?):movie:([0-9]{1,10})", content_id) if isinstance(content_id, str) else None
    if (match is None or str(item.get("id")) != match[2]
            or item.get("_serverId", match[1]) != match[1]
            or str(item.get("providerStreamId", match[2])) != match[2]):
        return None
    artwork = item.get("artwork")
    if artwork is None:
        artwork = {}
    if (not isinstance(artwork, Mapping)
            or any(artwork.get(field) not in (None, "") for field in ("posterUrl", "backdropUrl"))):
        return None
    try:
        key, identifier, title, year = _enrichment_identity(item, kind)
        source = {"policy": UNMATCHED_PASSTHROUGH_POLICY, "strategy": MATCH_STRATEGY,
                  "contentId": content_id, "serverId": match[1], "id": match[2],
                  "sourceTitle": item.get("title") or item.get("name"),
                  "queryTitle": title, "queryYear": year, "tmdbId": identifier,
                  "matcherIdentity": key, "artwork": dict(artwork),
                  "languages": item.get("languages"), "releaseDate": item.get("releaseDate"),
                  "providerLastModified": item.get("providerLastModified"),
                  "evidence": _identity_evidence(item, kind), "correction": _reviewed(item, kind)}
        encoded = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return hashlib.sha256(encoded).hexdigest() if len(encoded) <= 64 * 1024 else None
    except (ValueError, TypeError, OverflowError):
        return None


def _ignored_without_artwork(value: Any, item: Mapping[str, Any], kind: str) -> bool:
    if (not isinstance(value, Mapping) or value.get("identityPolicy") != IDENTITY_POLICY
            or value.get("matchStrategy") != MATCH_STRATEGY):
        return False
    metadata, proof, diagnostic = value.get("metadata"), value.get("identity"), value.get("matchDiagnostic")
    if (not isinstance(metadata, Mapping) or metadata.get("matchStatus") != "no_match"
            or not isinstance(proof, Mapping) or not isinstance(diagnostic, Mapping)
            or diagnostic.get("reason") not in PASSTHROUGH_REASONS):
        return False
    ignored = proof.get("ignoredWithoutArtwork")
    fingerprint = unmatched_passthrough_fingerprint(item, kind)
    return bool(fingerprint and isinstance(ignored, Mapping)
                and set(ignored) == {"policyVersion", "fingerprint"}
                and type(ignored.get("policyVersion")) is int
                and ignored["policyVersion"] == UNMATCHED_PASSTHROUGH_POLICY
                and ignored.get("fingerprint") == fingerprint)


def _detail_identity(details: Mapping[str, Any], kind: str) -> dict[str, Any]:
    names = [details.get("title"), details.get("original_title")] if kind == "movie" else [details.get("name"), details.get("original_name")]
    alternatives = details.get("alternative_titles")
    alternatives = alternatives.get("titles" if kind == "movie" else "results") if isinstance(alternatives, dict) else None
    if isinstance(alternatives, list):
        names.extend(alias.get("title") for alias in alternatives[:100] if isinstance(alias, dict))
    release = _date(details.get("release_date" if kind == "movie" else "first_air_date"))
    return {"names": sorted({_normalized_title(name) for name in names if _normalized_title(name)}),
            "year": release[:4] if release else None,
            "originalTitle": _normalized_title(details.get("original_title" if kind == "movie" else "original_name")),
            "tmdbId": _identifier(details.get("id"))}


def _condense_identity_names(proof: Mapping[str, Any], *official_aliases: str) -> list[str]:
    mandatory = []
    for value in (proof.get("originalTitle"), *official_aliases):
        normalized = _normalized_title(value)
        if normalized and normalized not in mandatory:
            mandatory.append(normalized)
    for value in proof.get("names", []):
        if value not in mandatory:
            mandatory.append(value)
    return mandatory[:102]


def _detail_identity_for_query(details: Mapping[str, Any], kind: str, title: str):
    """Add only an exact official translated name needed by this query."""
    proof = _detail_identity(details, kind)
    translated = translation_aliases(details, kind, title)
    if _normalized_title(title) not in proof["names"] and translated.matched:
        proof["names"] = _condense_identity_names(proof, translated.aliases[0])
        proof["translationDisplayKey"] = translated.display_key
    return proof, translated


def _valid_year(value: object) -> bool:
    return value is None or isinstance(value, str) and bool(re.fullmatch(r"(?:19|20)[0-9]{2}", value))


def _identity_binding_valid(proof: Mapping[str, Any]) -> bool:
    """Validate typed display evidence; current-input binding is separate."""
    if not isinstance(proof, Mapping):
        return False
    provider = proof.get("providerTitle")
    names = proof.get("names")
    if (provider is not None or proof.get("translationDisplayKey") is not None) and not isinstance(names, list):
        return False
    if provider is not None:
        if (not isinstance(provider, dict)
                or set(provider) != {"policyVersion", "sourceTitleKey", "sourceYear", "matchTitleKey", "matchYear"}
                or type(provider.get("policyVersion")) is not int or provider["policyVersion"] != 1
                or not _valid_year(provider.get("sourceYear")) or not _valid_year(provider.get("matchYear"))):
            return False
        for field in ("sourceTitleKey", "matchTitleKey"):
            value = provider.get(field)
            if not isinstance(value, str) or not value or exact_display_key(value) != value:
                return False
        if _normalized_title(provider["matchTitleKey"]) not in proof.get("names", []):
            return False
    translated = proof.get("translationDisplayKey")
    if translated is not None:
        if (not isinstance(translated, str) or not translated or exact_display_key(translated) != translated
                or _normalized_title(translated) not in proof.get("names", [])
                or provider is not None and translated != provider["matchTitleKey"]):
            return False
    return True


def _cleanup_kind(item, kind):
    """Kind-specific cleanup context.

    Some real Arabic film titles begin with the word "film", so the movie
    classifier is used only for rows pinned by a provider TMDB ID, where the
    unchanged display title is still checked first (see enrich).
    """
    if kind == "movie" and not _identifier(item.get("tmdbId") or item.get("tmdb_id") or item.get("tmdb")):
        return None
    return kind


def _effective_title_and_year(item, kind, source_title, source_year):
    # Reviewed source-specific identities retain their explicit existing query.
    return ((source_title, source_year) if _reviewed(item, kind)
            else _title_and_year(item, cleanup=True, kind=_cleanup_kind(item, kind),
                                 movie_query=kind == "movie"))


def _provider_title_binding(source_title, source_year, title, year, *, force=False):
    source_key, matched_key = exact_display_key(source_title), exact_display_key(title)
    if not source_key or not matched_key:
        return None
    if force or source_key != matched_key or source_year != year:
        return {"policyVersion": 1, "sourceTitleKey": source_key, "sourceYear": source_year,
                "matchTitleKey": matched_key, "matchYear": year}
    return None


def _provider_query_context(item, kind, source_title, source_year):
    """Return the exact discovery query and guards shared by all schedulers."""
    title, year = _effective_title_and_year(item, kind, source_title, source_year)
    binding = _provider_title_binding(source_title, source_year, title, year)
    raw_display = _text(item.get("title") or item.get("name")) or ""
    # The legacy parser already removed "AR - " from source_title, so a
    # catalogue classifier word is detected on the raw display title.
    classifier_changed = provider_classifier_removed(raw_display, source_year=source_year,
                                                     kind=_cleanup_kind(item, kind))
    requires_corroboration = bool(binding is not None and not _reviewed(item, kind) and (
        provider_cleanup_requires_corroboration(source_title, source_year=source_year, kind=kind)
        or classifier_changed
    ))
    return title, year, binding, requires_corroboration


def _provider_query_constraints(item, kind, source_title, source_year):
    title, year, binding, corroboration = _provider_query_context(item, kind, source_title, source_year)
    return {"version": 1, "sourceTitleKey": exact_display_key(source_title), "sourceYear": source_year,
            "matchTitleKey": exact_display_key(title), "matchYear": year,
            "providerTitle": binding, "requiresCorroboration": corroboration,
            "correction": _reviewed(item, kind)}


def _identity_cache_key(key, item, kind, source_title, source_year):
    """Isolate new outcomes while preserving old filenames for positive reads."""
    constraints = _provider_query_constraints(item, kind, source_title, source_year)
    encoded = json.dumps(constraints, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return key + ":query-v1:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _current_query_identity(proof, item, kind, source_title, source_year):
    if not _identity_binding_valid(proof):
        return None
    title, year = source_title, source_year
    binding = proof.get("providerTitle")
    if binding is not None:
        if (binding["sourceTitleKey"] != exact_display_key(source_title)
                or binding["sourceYear"] != source_year):
            return None
        title, year = _effective_title_and_year(item, kind, source_title, source_year)
        if binding["matchTitleKey"] != exact_display_key(title) or binding["matchYear"] != year:
            return None
    if proof.get("translationDisplayKey") is not None and proof["translationDisplayKey"] != exact_display_key(title):
        return None
    return title, year


def _strict_official_title(details, kind, title):
    field, original = ("title", "original_title") if kind == "movie" else ("name", "original_name")
    key = exact_display_key(title)
    names = [details.get(field), details.get(original)]
    alternatives = details.get("alternative_titles")
    alternatives = alternatives.get("titles" if kind == "movie" else "results") if isinstance(alternatives, dict) else None
    if isinstance(alternatives, list):
        names.extend(value.get("title") for value in alternatives[:100] if isinstance(value, dict))
    return bool(key and (any(exact_display_key(value) == key for value in names)
                         or translation_aliases(details, kind, title).matched))


def _identity_matches(proof: Mapping[str, Any], title: str, year: str | None) -> bool:
    names = proof.get("names")
    if not isinstance(names, list) or len(names) > 102 or any(
            not isinstance(name, str) or not name or name != _normalized_title(name) for name in names):
        return False
    return bool(_normalized_title(title) and _normalized_title(title) in names
                and (year is None or proof.get("year") == year))


def _adjacent_year_identity_matches(proof, title, year) -> bool:
    """A provider year one away from TMDB's, bound to the provider's own year."""
    return bool(isinstance(proof, Mapping)
                and type(proof.get("adjacentYearPolicy")) is int
                and proof["adjacentYearPolicy"] == ADJACENT_YEAR_POLICY
                and isinstance(year, str) and re.fullmatch(r"(?:19|20)[0-9]{2}", year)
                and proof.get("sourceYear") == year
                and isinstance(proof.get("year"), str) and re.fullmatch(r"(?:19|20)[0-9]{2}", proof["year"])
                and abs(int(proof["year"]) - int(year)) == 1
                and _identity_matches(proof, title, None))


def _loose_title_key(value: object) -> str:
    """Compare titles ignoring only articles, apostrophes, "&"/"and" and spaces."""
    # Stored proof names are already normalized ("&" and apostrophes became
    # spaces), so "and" is dropped as a word rather than mapped to "&".
    text = re.sub(r"['\u2019\u02bc`\u00b4]", "", _text(value) or "")
    words = _normalized_title(text).split()
    if words and words[0] in {"the", "a", "an"} and len(words) > 1:
        words = words[1:]
    return "".join(word for word in words if word != "and")


def _loose_title_matches(proof, title, year) -> bool:
    names = proof.get("names") if isinstance(proof, Mapping) else None
    key = _loose_title_key(title)
    return bool(isinstance(names, list) and len(key) >= 4 and isinstance(year, str)
                and re.fullmatch(r"(?:19|20)[0-9]{2}", year) and proof.get("year") == year
                and any(isinstance(name, str) and _loose_title_key(name) == key for name in names[:102]))


def _pinned(proof, identifier) -> bool:
    return bool(identifier is not None and isinstance(proof, Mapping) and proof.get("tmdbId") == identifier)


def _id_adjacent_year_identity_matches(proof, title, year, identifier) -> bool:
    """A pinned provider ID one year from TMDB's primary year, bound to that year."""
    return bool(_pinned(proof, identifier)
                and type(proof.get("idAdjacentYearPolicy")) is int
                and proof["idAdjacentYearPolicy"] == ID_ADJACENT_YEAR_POLICY
                and proof.get("mediaKind") == "movie"
                and isinstance(year, str) and re.fullmatch(r"(?:19|20)[0-9]{2}", year)
                and proof.get("sourceYear") == year
                and isinstance(proof.get("year"), str) and re.fullmatch(r"(?:19|20)[0-9]{2}", proof["year"])
                and abs(int(proof["year"]) - int(year)) == 1
                and _identity_matches(proof, title, None))


def _id_loose_title_identity_matches(proof, title, year, identifier) -> bool:
    return bool(_pinned(proof, identifier)
                and type(proof.get("idLooseTitlePolicy")) is int
                and proof["idLooseTitlePolicy"] == ID_LOOSE_TITLE_POLICY
                and _loose_title_matches(proof, title, year))


def _expected_languages(item: Mapping[str, Any]) -> set[str]:
    """Languages the provider's title labels give for its copy (see DUBBED_WORK_MIN_VOTES)."""
    return _labelled_languages(_text(item.get("title") or item.get("name")))


def _plausible_language(expected: set[str], original_language: str | None, votes: int) -> bool:
    """Whether a work can be the provider's copy given its language (see DUBBED_WORK_MIN_VOTES)."""
    return (not expected or original_language in expected or votes >= DUBBED_WORK_MIN_VOTES
            or (original_language in DUBBING_FAMILY and bool(expected & DUBBING_FAMILY)))


def _dominant_match(popularity: Mapping[str, tuple[int, str | None]], source_title: str | None,
                    expected: set[str] | None = None) -> str | None:
    """The clear favourite among same-title, same-year works (see DOMINANT_MATCH_*)."""
    if len(popularity) < 2:
        return None
    ranked = sorted(popularity.items(), key=lambda entry: (-entry[1][0], int(entry[0])))
    (top_id, (top_votes, top_language)), (_second_id, (second_votes, _)) = ranked[0], ranked[1]
    if top_votes < DOMINANT_MATCH_MIN_VOTES or top_votes < DOMINANT_MATCH_RATIO * max(second_votes, 1):
        return None
    labelled = _labelled_languages(source_title)
    if any(language in labelled and language != top_language for _id, (_votes, language) in ranked[1:]):
        return None
    if not _plausible_language(expected or set(), top_language, top_votes):
        return None
    return top_id


def _labelled_languages(source_title: str | None) -> set[str]:
    """Languages named by the provider's trailing title labels, e.g. "(Tamil)"."""
    try:
        from vod_series_language import classify_series_language
    except ImportError:  # pragma: no cover - package import
        from .vod_series_language import classify_series_language
    result = classify_series_language(source_title or "", None)
    return set(result["languages"]) - {"und", "mul"} if result["languageSource"] == "title_suffix" else set()


def _search_rescue_identity_matches(proof, title, year) -> bool:
    names = proof.get("names") if isinstance(proof, Mapping) else None
    key = _loose_title_key(title)
    return bool(isinstance(proof, Mapping)
                and type(proof.get("searchRescuePolicy")) is int
                and proof["searchRescuePolicy"] == SEARCH_RESCUE_POLICY
                and isinstance(year, str) and re.fullmatch(r"(?:19|20)[0-9]{2}", year)
                and proof.get("sourceYear") == year
                and isinstance(proof.get("year"), str) and re.fullmatch(r"(?:19|20)[0-9]{2}", proof["year"])
                and abs(int(proof["year"]) - int(year)) <= 1
                and len(key) >= 4 and isinstance(names, list)
                and any(isinstance(name, str) and _loose_title_key(name) == key for name in names[:102]))


def _query_identity_matches(proof, title, year, identifier=None) -> bool:
    return (_identity_matches(proof, title, year) or _adjacent_year_identity_matches(proof, title, year)
            or _search_rescue_identity_matches(proof, title, year)
            or _id_adjacent_year_identity_matches(proof, title, year, identifier)
            or _id_loose_title_identity_matches(proof, title, year, identifier))


def _released_in_year(payload, identifier, year) -> bool | None:
    """Whether TMDB lists any regional release of this movie in ``year``.

    Returns None for a malformed response so the caller can defer.
    """
    if not isinstance(payload, Mapping) or ("id" in payload and _identifier(payload.get("id")) != identifier):
        return None
    results = payload.get("results")
    if not isinstance(results, list) or len(results) > 400:
        return None
    for country in results:
        dates = country.get("release_dates") if isinstance(country, Mapping) else None
        if not isinstance(dates, list) or len(dates) > 100:
            return None
        for release in dates:
            value = release.get("release_date") if isinstance(release, Mapping) else None
            if isinstance(value, str) and value[:4] == year and _date(value[:10]):
                return True
    return False


def _first_public_days(payload, identifier) -> dict[str, str] | None:
    """The first day viewers of each country could watch this movie.

    Returns None for a malformed response so the caller can ask again later.
    """
    if not isinstance(payload, Mapping) or _identifier(payload.get("id")) != identifier:
        return None
    results = payload.get("results")
    if not isinstance(results, list):
        return None
    days = {}
    for country in results:
        releases = country.get("release_dates") if isinstance(country, Mapping) else None
        if not isinstance(releases, list) or not isinstance(country.get("iso_3166_1"), str):
            return None
        public = [_date(str(release.get("release_date"))[:10]) for release in releases
                  if isinstance(release, Mapping) and _integer(release.get("type")) in PUBLIC_RELEASE_TYPES
                  and "fest" not in str(release.get("note")).casefold()]
        if any(public):
            days[country["iso_3166_1"]] = min(filter(None, public))
    return days


def earlier_release(days: Mapping[str, str], main_date: str, named_year: str) -> str | None:
    """The first day viewers could watch a movie, when well before its TMDB date.

    A year before the one in the movie's name needs two countries, so that one
    wrong entry on TMDB cannot turn a new movie into an old one.
    """
    limit = (date.fromisoformat(main_date) - timedelta(days=SAME_RELEASE_DAYS)).isoformat()
    early = sorted(day for day in days.values() if day < limit)
    if sum(day[:4] < named_year for day in early) < 2:
        early = [day for day in early if day[:4] >= named_year]
    return early[0] if early else None


def _listed(value: object, *, undated: bool = False) -> list[Any] | None:
    """[ID, title, original title, first release, votes] of a film or a show in a list of TMDB."""
    if isinstance(value, dict):
        fields = ("name", "original_name", "first_air_date") if "name" in value else (
            "title", "original_title", "release_date")
        value = [value.get(field) for field in ("id", *fields, "vote_count")]
    if not isinstance(value, list) or len(value) != 5:
        return None
    identifier, title, original, released, votes = value
    film = [_identifier(identifier), _text(title), _text(original), _date(released) or ("" if undated else None),
            _integer(votes)]
    return None if None in film else film


def _listed_show(value: object) -> list[Any] | None:
    """The same of a show, dated or not, with its original language and the countries that made it."""
    if isinstance(value, dict):
        value = [*(_listed(value, undated=True) or ()), value.get("original_language"), value.get("origin_country")]
    if not isinstance(value, list) or len(value) != 7:
        return None
    show, language = _listed(value[:5], undated=True), _original_language(value[5])
    return [*show, language, _strings(value[6])] if show and language else None


def _begun_show(value: object) -> list[Any] | None:
    """The same with the beginning of its description, which may be empty."""
    if isinstance(value, dict):
        value = [*(_listed_show(value) or ()), value.get("overview") or ""]
    if not isinstance(value, list) or len(value) != 8 or not isinstance(value[7], str):
        return None
    show = _listed_show(value[:7])
    return [*show, value[7][:TEXT_BEGINNING]] if show else None


def _named_work(value: object) -> list[Any] | None:
    """The same of a film or a show with its first poster. A film has no countries here, and its description says nothing."""
    if isinstance(value, dict):
        about = value if "name" in value else {**value, "overview": ""}
        value = [*(_begun_show(about) or ()), value.get("poster_path") or ""]
    if not isinstance(value, list) or len(value) != 9 or not isinstance(value[8], str):
        return None
    work = _begun_show(value[:8])
    return [*work, value[8]] if work else None


def _season_lengths(seasons: object) -> dict[int, int]:
    """How many episodes the seasons of a show have, without the specials."""
    lengths = {}
    for season in seasons if isinstance(seasons, list) else ():
        if isinstance(season, dict):
            number = _integer(season.get("season_number"), 1, MAX_SERIES_FACT_SEASONS)
            count = _integer(season.get("episode_count"), 1, MAX_SERIES_SEASON_EPISODES)
            if number and count:
                lengths[number] = count
    return lengths


def _all_names(details: Mapping[str, Any], kind: str) -> list[str]:
    """What TMDB calls a work: its title, the original one, its other names and those in all languages."""
    field = "title" if kind == "movie" else "name"
    others, translated = (details.get(more) or {} for more in ("alternative_titles", "translations"))
    names = [details.get(field), details.get(f"original_{field}")]
    names += (row.get("title") for row in others.get("titles") or others.get("results") or () if isinstance(row, dict))
    names += (row["data"].get(field) for row in translated.get("translations") or ()
              if isinstance(row, dict) and isinstance(row.get("data"), dict))
    return _strings(names, MAX_NAMES)


def _made_in(details: Mapping[str, Any]) -> list[str]:
    """The countries that made a work, or that it is from."""
    return _strings([*(details.get("origin_country") or ()), *(
        country.get("iso_3166_1") for country in details.get("production_countries") or () if isinstance(country, dict))])


def _known_work(cached: Mapping[str, Any]) -> dict[str, Any] | None:
    """A work as TmdbClient.work wrote it into the cache."""
    details = _cached_metadata(cached.get("details"))
    return details and {"details": details, "names": _strings(cached.get("names"), MAX_NAMES),
                        "countries": _strings(cached.get("countries")), "seasons": _season_lengths(cached.get("seasons"))}


def _episode_minutes(season: Mapping[str, Any]) -> dict[int, int]:
    """How long the episodes of a season run, by their number."""
    episodes = season.get("episodes")
    pairs = [(_integer(episode.get("episode_number"), 1, MAX_SERIES_SEASON_EPISODES), _integer(episode.get("runtime"), 1))
             for episode in (episodes if isinstance(episodes, list) else ()) if isinstance(episode, dict)]
    return {number: minutes for number, minutes in pairs if number and minutes}


def _episode_days(season: Mapping[str, Any]) -> dict[int, str]:
    """When the episodes of a season were first shown, by their number."""
    episodes = season.get("episodes")
    pairs = [(_integer(episode.get("episode_number"), 1, MAX_SERIES_SEASON_EPISODES), _date(episode.get("air_date")))
             for episode in (episodes if isinstance(episodes, list) else ()) if isinstance(episode, dict)]
    return {number: day for number, day in pairs if number and day}


# What a season says about its episodes, and the field that TMDB has it in.
SEASON_FACTS = {"minutes": ("runtime", _episode_minutes), "days": ("air_date", _episode_days)}


def _spread(lifetime: int, key: str) -> int:
    """A lifetime a little shorter or longer: what came on one day must not all run out on another."""
    return int(lifetime * (0.7 + 0.6 * int(hashlib.sha256(key.encode()).hexdigest()[:4], 16) / 0xFFFF))


def _undated_poster_identity_matches(proof, item, kind, title, year):
    """A missing TMDB year needs a separately verified title/poster identity."""
    poster = poster_identity(item)
    return bool(kind == "movie" and isinstance(proof, Mapping)
                and isinstance(year, str) and re.fullmatch(r"(?:19|20)[0-9]{2}", year)
                and type(proof.get("undatedPosterPolicy")) is int
                and proof["undatedPosterPolicy"] == UNDATED_POSTER_POLICY
                and proof.get("sourceYear") == year and proof.get("year") is None
                and proof.get("mediaKind") == "movie"
                and proof.get("posterPolicy") == POSTER_POLICY
                and poster and proof.get("posterPath") == poster
                and isinstance(proof.get("posterPaths"), list)
                and len(proof["posterPaths"]) <= MAX_IMAGES + 1
                and all(isinstance(path, str) and POSTER_PATH.fullmatch(path) for path in proof["posterPaths"])
                and poster in proof["posterPaths"] and _identity_matches(proof, title, None))


def _strings(values: object, limit: int = 40) -> list[str]:
    result: list[str] = []
    for value in values[:limit] if isinstance(values, list) else []:
        cleaned = _text(value, 100)
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


_PLATFORM_TYPES = frozenset({"streaming_service", "tv_channel", "network"})
_KNOWN_PLATFORM_NAMES = {
    "netflix": ("Netflix", "streaming_service"),
    "prime video": ("Prime Video", "streaming_service"),
    "amazon prime video": ("Prime Video", "streaming_service"),
    "starplus": ("Star Plus", "tv_channel"),
    "star plus": ("Star Plus", "tv_channel"),
    "disney+": ("Disney+", "streaming_service"),
    "apple tv+": ("Apple TV+", "streaming_service"),
    "hulu": ("Hulu", "streaming_service"),
    "max": ("Max", "streaming_service"),
    "hbo max": ("HBO Max", "streaming_service"),
    "paramount+": ("Paramount+", "streaming_service"),
    "peacock": ("Peacock", "streaming_service"),
    "sonyliv": ("SonyLIV", "streaming_service"),
    "zee5": ("ZEE5", "streaming_service"),
    "star+": ("Star+", "streaming_service"),
}


def _platforms(values: object, *, cached: bool = False) -> list[dict[str, str]]:
    """Original TMDB networks, not regional watch providers or provider folders."""
    result = []
    seen = set()
    for network in values[:40] if isinstance(values, list) else []:
        if not isinstance(network, dict):
            continue
        name = _text(network.get("name"), 100)
        if not name or "://" in name or re.search(r"[<>]|(?:password|username)=", name, re.I):
            continue
        if cached:
            if set(network) - {"name", "type", "tmdbNetworkId"} or network.get("type") not in _PLATFORM_TYPES:
                continue
            identifier = _identifier(network.get("tmdbNetworkId"))
            if "tmdbNetworkId" in network and identifier is None:
                continue
            kind = network["type"]
        else:
            identifier = _identifier(network.get("id"))
            if identifier is None:
                continue
            key = " ".join(unicodedata.normalize("NFKC", name).casefold().split())
            name, kind = _KNOWN_PLATFORM_NAMES.get(key, (name, "network"))
            if key == "amazon" and identifier == "1024":
                name, kind = "Prime Video", "streaming_service"
        signature = identifier, name, kind
        if signature in seen:
            continue
        seen.add(signature)
        value = {"name": name, "type": kind}
        if identifier is not None:
            value["tmdbNetworkId"] = identifier
        result.append(value)
    return result


def _original_language(value: Any) -> str | None:
    """A language as everybody else writes it: TMDB has codes of its own for Cantonese and Norwegian."""
    if not isinstance(value, str) or not re.fullmatch(r"[a-z]{2,3}", value):
        return None
    return {"cn": "zh", "nb": "no", "nn": "no"}.get(value, value)


def _texts(translations: object) -> dict[str, str]:
    """What a work is about by language, from TMDB's list of translations.

    A language can stand there for several countries. The country that it is named after goes first (Portuguese of
    Portugal, then of Brazil), and then the longest text.
    """
    found: dict[str, tuple[bool, int, str]] = {}
    for entry in translations[:200] if isinstance(translations, list) else []:
        data = entry.get("data") if isinstance(entry, dict) else None
        code, text = _original_language(entry.get("iso_639_1")) if isinstance(entry, dict) else None, None
        if code and isinstance(data, dict):
            text = _text(data.get("overview"), 6000)
        if text and len(text) >= SHORTEST_TEXT:
            entry_rank = str(entry.get("iso_3166_1") or "").lower() == code, len(text), text
            found[code] = max(found.get(code, (False, 0, "")), entry_rank)
    return {code: text for code, (_home, _length, text) in found.items()}


def _empty(identifier: str | None, status: str = "unavailable") -> dict[str, Any]:
    return {
        "tmdbId": identifier, "matchStatus": status, "overview": None,
        "originalTitle": None, "originalLanguage": None, "releaseDate": None,
        "genres": [], "posterUrl": None, "backdropUrl": None, "rating": None,
        "voteCount": None, "popularity": None, "runtimeMinutes": None,
        "cast": [], "directors": [], "trailerUrl": None, "seasonCount": None,
        "episodeCount": None, "status": None, "lastAirDate": None, "nextEpisode": None,
        "originalPlatforms": [], "airedEpisodeCount": None, "serviceEvidence": None,
        "adult": None, "rejectedIdentity": False,
    }


def _metadata(details: Mapping[str, Any], kind: str, match_status: str) -> dict[str, Any]:
    result = _empty(_identifier(details.get("id")), match_status)
    result.update({
        "overview": _text(details.get("overview"), 6000),
        "originalTitle": _text(details.get("original_title" if kind == "movie" else "original_name")),
        "releaseDate": _date(details.get("release_date" if kind == "movie" else "first_air_date")),
        "posterUrl": _image(details.get("poster_path"), "w500"),
        "backdropUrl": _image(details.get("backdrop_path"), "w1280"),
        "rating": _number(details.get("vote_average"), 10),
        "voteCount": _integer(details.get("vote_count")),
        "popularity": _number(details.get("popularity")),
        "status": _text(details.get("status"), 100),
        "adult": details.get("adult") if isinstance(details.get("adult"), bool) else None,
    })
    result["serviceEvidence"] = service_evidence(details, kind)
    result["originalLanguage"] = _original_language(details.get("original_language"))
    genres = details.get("genres")
    result["genres"] = _strings([genre.get("name") for genre in genres[:40] if isinstance(genre, dict)] if isinstance(genres, list) else [])
    if kind == "movie":
        result["runtimeMinutes"] = _integer(details.get("runtime"), 1, 10_000)
    else:
        result["originalPlatforms"] = _platforms(details.get("networks"))
        runtimes = details.get("episode_run_time")
        if isinstance(runtimes, list):
            result["runtimeMinutes"] = next((value for raw in runtimes[:100] if (value := _integer(raw, 1, 10_000)) is not None), None)
        result["seasonCount"] = _integer(details.get("number_of_seasons"), 0, 100_000)
        result["episodeCount"] = _integer(details.get("number_of_episodes"), 0, 1_000_000)
        result["lastAirDate"] = _date(details.get("last_air_date"))
        episode = details.get("next_episode_to_air")
        if isinstance(episode, dict):
            season = _integer(episode.get("season_number"), 0, 100_000)
            number = _integer(episode.get("episode_number"), 1, 100_000)
            air_date = _date(episode.get("air_date"))
            if season is not None and number is not None and air_date:
                result["nextEpisode"] = {"season": season, "episode": number, "airDate": air_date}
    credits = details.get("credits")
    if isinstance(credits, dict):
        cast = credits.get("cast")
        for person in cast[:20] if isinstance(cast, list) else []:
            if not isinstance(person, dict):
                continue
            identifier, name = _integer(person.get("id"), 1), _text(person.get("name"))
            if identifier and name:
                result["cast"].append({"id": identifier, "name": name, "character": _text(person.get("character"))})
                if len(result["cast"]) == 10:
                    break
        crew = credits.get("crew")
        result["directors"] = _strings([person.get("name") for person in crew[:1000] if isinstance(person, dict) and person.get("job") == "Director"] if isinstance(crew, list) else [], 10)
    videos = details.get("videos")
    videos = videos.get("results") if isinstance(videos, dict) else None
    trailers = [video for video in videos[:100] if isinstance(video, dict) and video.get("site") == "YouTube" and video.get("type") == "Trailer" and isinstance(video.get("key"), str) and YOUTUBE_KEY.fullmatch(video["key"])] if isinstance(videos, list) else []
    trailers.sort(key=lambda video: (video.get("official") is not True, video.get("iso_639_1") != "en"))
    if trailers:
        result["trailerUrl"] = "https://www.youtube.com/watch?v=" + trailers[0]["key"]
    return result


def _cached_metadata(data: object) -> dict[str, Any] | None:
    """Revalidate restored cache files before they enter a public catalog."""
    fields = set(_empty(None))
    optional = {"rejectedIdentity", "originalPlatforms", "airedEpisodeCount", "serviceEvidence"}
    if not isinstance(data, dict) or not fields - optional <= set(data) <= fields or data.get("matchStatus") not in STATUSES:
        return None
    identifier = _identifier(data.get("tmdbId"))
    if data["matchStatus"].startswith("matched_") and identifier is None:
        return None
    result = _empty(identifier, data["matchStatus"])
    result["rejectedIdentity"] = data.get("rejectedIdentity") is True
    for field, limit in (("overview", 6000), ("originalTitle", 300), ("status", 100)):
        result[field] = _text(data.get(field), limit)
    for field in ("releaseDate", "lastAirDate"):
        result[field] = _date(data.get(field))
    result["originalLanguage"] = _original_language(data.get("originalLanguage"))
    for field in ("genres", "directors"):
        result[field] = _strings(data.get(field), 10 if field == "directors" else 40)
    for field, size in (("posterUrl", "w500"), ("backdropUrl", "w1280")):
        url = data.get(field)
        prefix = f"https://image.tmdb.org/t/p/{size}"
        if isinstance(url, str) and url.startswith(prefix):
            result[field] = _image(url[len(prefix):], size)
    trailer = data.get("trailerUrl")
    prefix = "https://www.youtube.com/watch?v="
    if isinstance(trailer, str) and trailer.startswith(prefix) and YOUTUBE_KEY.fullmatch(trailer[len(prefix):]):
        result["trailerUrl"] = trailer
    result["rating"] = _number(data.get("rating"), 10)
    result["popularity"] = _number(data.get("popularity"))
    result["voteCount"] = _integer(data.get("voteCount"))
    result["runtimeMinutes"] = _integer(data.get("runtimeMinutes"), 1, 10_000)
    result["seasonCount"] = _integer(data.get("seasonCount"), 0, 100_000)
    result["episodeCount"] = _integer(data.get("episodeCount"), 0, 1_000_000)
    result["originalPlatforms"] = _platforms(data.get("originalPlatforms"), cached=True)
    result["serviceEvidence"] = cached_service_evidence(data.get("serviceEvidence"))
    result["airedEpisodeCount"] = _integer(data.get("airedEpisodeCount"), 0, 1_000_000)
    result["adult"] = data.get("adult") if isinstance(data.get("adult"), bool) else None
    cast = data.get("cast")
    for person in cast[:10] if isinstance(cast, list) else []:
        if not isinstance(person, dict):
            continue
        person_id, name = _integer(person.get("id"), 1), _text(person.get("name"))
        if person_id and name:
            result["cast"].append({"id": person_id, "name": name, "character": _text(person.get("character"))})
    episode = data.get("nextEpisode")
    if isinstance(episode, dict):
        season = _integer(episode.get("season"), 0, 100_000)
        number = _integer(episode.get("episode"), 1, 100_000)
        air_date = _date(episode.get("airDate"))
        if season is not None and number is not None and air_date:
            result["nextEpisode"] = {"season": season, "episode": number, "airDate": air_date}
    return result


class TmdbClient:
    # Production clients turn on the movie refinement lanes: search rescue
    # (SEARCH_RESCUE_POLICY) and the clear-favourite choice among same-title,
    # same-year works (DOMINANT_MATCH_*). They can cost extra searches, so
    # offline fixtures that script every request leave them off unless tested.
    refinement_lanes = False
    """Optional TMDB client with a request budget and persistent safe caches.

    Search requires an exact title and a known release year. Ambiguous results
    are left unmatched. Supplied sessions remain owned by their caller.
    """

    def __init__(self, cache_dir: Path, token: str = "", api_key: str = "", max_requests: int | None = 1500, session: Any = None, now: Any = None, max_elapsed_seconds: float = 300):
        self.cache_dir = Path(cache_dir) / "tmdb-v1"
        self.token = token.strip()
        self.api_key = api_key.strip()
        # Long verification passes use a shared rate limit and resumable wall
        # time batches. Normal publishers retain their existing explicit quota.
        self.max_requests = None if max_requests is None else max(0, int(max_requests))
        self.reset_elapsed_budget(max_elapsed_seconds)
        self.session = session if session is not None else requests.Session()
        self._owns_session = session is None
        self._now = now
        self.stats = {key: 0 for key in ("requests", "cacheHits", "cacheMisses", "staleFallbacks", "matches", "noMatches", "errors", "budgetExhausted", "elapsedBudgetExhausted", "retries", "cacheWriteErrors", "ignoredWithoutArtwork")}
        self.last_match_diagnostic = _match_diagnostic()
        self.never_looked_up = False  # The last title asked for waits, and nothing is stored under what it is now.
        self.poster_index = shared_index(self.cache_dir)
        seed_collision_file(self.poster_index, self.cache_dir.parent.parent / "enrichment-collisions.json")
        self._poster_cache_state = {}
        self._identity_cache_files = {}
        self._series_facts_memo: dict[str, dict[str, Any] | None] = {}
        self._series_facts_status_memo: dict[str, str] = {}
        self._series_facts_read_memo: dict[str, tuple[object, bool]] = {}
        self.last_series_facts_status = "unverified"

    def __enter__(self) -> "TmdbClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_session:
            self.session.close()

    def reset_elapsed_budget(self, seconds: float) -> None:
        """Start a new bounded metadata phase without charging unrelated work."""
        limit = float(seconds)
        if not math.isfinite(limit) or limit < 0:
            raise ValueError("Metadata elapsed budget must be finite and non-negative.")
        self.max_elapsed_seconds = limit
        self._started_at = time.monotonic()

    def _timestamp(self) -> float:
        value = self._now() if callable(self._now) else self._now
        if value is None:
            return time.time()
        if isinstance(value, datetime):
            return value.replace(tzinfo=timezone.utc).timestamp() if value.tzinfo is None else value.timestamp()
        return float(value)

    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / (hashlib.sha256(key.encode("utf-8")).hexdigest() + ".json")

    def _read_cache(self, key: str, max_stale_seconds: int | None = None) -> tuple[Any, bool]:
        return self._read_cache_file(self._cache_path(key), max_stale_seconds)

    def _read_cache_file(self, path: Path, max_stale_seconds: int | None = None) -> tuple[Any, bool]:
        try:
            if path.stat().st_size > MAX_CACHE_BYTES:
                return None, False
            entry = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(entry, dict) or entry.get("version") != 1 or not isinstance(entry.get("data"), dict):
                return None, False
            expires = entry.get("expiresAt")
            if isinstance(expires, bool) or not isinstance(expires, (int, float)) or not math.isfinite(expires):
                return None, False
            now = self._timestamp()
            if max_stale_seconds is not None and now - expires > max_stale_seconds:
                return None, False
            return entry["data"], expires > now
        except (OSError, ValueError, TypeError):
            return None, False

    def identity_cache_path(self, item, kind, *, key=None, title=None, year=None):
        """Return the actual last validated file, including a legacy fallback."""
        if key is None:
            key, _identifier, title, year = _enrichment_identity(item, kind)
        variant = self._cache_path(_identity_cache_key(key, item, kind, title, year))
        return self.cache_dir / self._identity_cache_files.get(variant.name, variant.name)

    def _read_identity_cache(self, key, item, kind, title, year):
        return self._read_cache_file(self.identity_cache_path(item, kind, key=key, title=title, year=year))

    def _adopt_identity_cache_path(self, key, candidate_key, item, kind, title, year):
        variant_name = self._cache_path(_identity_cache_key(key, item, kind, title, year)).name
        self._identity_cache_files[variant_name] = self.identity_cache_path(
            item, kind, key=candidate_key, title=title, year=year).name

    def _write_cache(self, key: str, data: dict[str, Any], ttl: int) -> None:
        temporary = None
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            entry = {"version": 1, "expiresAt": self._timestamp() + ttl, "data": data}
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache_dir, suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(entry, handle, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            temporary.replace(self._cache_path(key))
        except (OSError, ValueError, TypeError):
            self.stats["cacheWriteErrors"] += 1
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def _retry_delay(self, value: object, attempt: int) -> float:
        try:
            delay = float(value)
        except (ValueError, TypeError):
            try:
                parsed = parsedate_to_datetime(str(value))
                delay = parsed.timestamp() - self._timestamp()
            except (ValueError, TypeError, OverflowError):
                delay = 0.5 * (2 ** attempt)
        return min(MAX_RETRY_DELAY, max(0.0, delay)) if math.isfinite(delay) else MAX_RETRY_DELAY

    def _request(self, route: str, params: Mapping[str, Any] | None = None) -> tuple[str, dict[str, Any] | None]:
        if not (self.token or self.api_key):
            return "disabled", None
        query = detail_params(route, params)
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        else:
            query["api_key"] = self.api_key
        for attempt in range(MAX_ATTEMPTS):
            if time.monotonic() - self._started_at >= self.max_elapsed_seconds:
                self.stats["elapsedBudgetExhausted"] += 1
                return "unavailable", None
            if self.max_requests is not None and self.stats["requests"] >= self.max_requests:
                self.stats["budgetExhausted"] += 1
                return "unavailable", None
            self.stats["requests"] += 1
            response = None
            retry_delay = None
            try:
                response = self.session.get(API_ROOT + route, params=query, headers=headers, timeout=(5, 15), stream=True, allow_redirects=False)
                code = response.status_code
                if code == 404:
                    return "not_found", None
                if code == 429 or 500 <= code < 600:
                    retry_delay = self._retry_delay(response.headers.get("Retry-After"), attempt)
                elif code != 200:
                    self.stats["errors"] += 1
                    return "unavailable", None
                else:
                    length = response.headers.get("Content-Length")
                    if length and str(length).isdigit() and int(length) > MAX_RESPONSE_BYTES:
                        raise ValueError("Response exceeds metadata limit")
                    chunks, size = [], 0
                    for chunk in response.iter_content(chunk_size=65536):
                        if time.monotonic() - self._started_at >= self.max_elapsed_seconds:
                            self.stats["elapsedBudgetExhausted"] += 1
                            return "unavailable", None
                        if not chunk:
                            continue
                        size += len(chunk)
                        if size > MAX_RESPONSE_BYTES:
                            raise ValueError("Response exceeds metadata limit")
                        chunks.append(chunk)
                    payload = json.loads(b"".join(chunks))
                    if not isinstance(payload, dict):
                        raise ValueError("Invalid metadata response")
                    return "ok", payload
            except requests.RequestException:
                retry_delay = self._retry_delay(None, attempt)
            except (ValueError, TypeError, OverflowError):
                self.stats["errors"] += 1
                return "unavailable", None
            finally:
                if response is not None:
                    response.close()
            if attempt + 1 < MAX_ATTEMPTS:
                self.stats["retries"] += 1
                time.sleep(retry_delay or 0)
        self.stats["errors"] += 1
        return "unavailable", None

    @staticmethod
    def _kind(kind: str) -> str:
        if kind not in {"movie", "series"}:
            raise ValueError("Metadata kind must be movie or series.")
        return "movie" if kind == "movie" else "tv"

    def _identity_cache(self, key: str, item: Mapping[str, Any], kind: str,
                        identifier: str | None, title: str, year: str | None) -> tuple[dict[str, Any] | None, bool, bool]:
        metadata, fresh, rejected = self._main_identity_cache(key, item, kind, identifier, title, year)
        if metadata is not None and metadata["matchStatus"].startswith("matched_"):
            return metadata, fresh, rejected
        stopped = self._passthrough_cache(key, item, kind)
        if stopped is not None:
            metadata = _cached_metadata(stopped["metadata"])
            return metadata, True, metadata["rejectedIdentity"]
        return metadata, fresh, rejected

    def _passthrough_cache(self, key, item, kind):
        fingerprint = unmatched_passthrough_fingerprint(item, kind)
        if fingerprint is None:
            return None
        # Main identity keys are shared across providers. Keep a separate
        # record-bound envelope so another source's miss cannot erase a stop.
        _old_key, _identifier, title, year = _enrichment_identity(item, kind)
        variant = _identity_cache_key(key, item, kind, title, year)
        for cache_key in (self._passthrough_key(variant, fingerprint), variant):
            value, _fresh = self._read_cache(cache_key)
            if (_ignored_without_artwork(value, item, kind)
                    and _cached_metadata(value.get("metadata")) is not None):
                return value
        return None

    @staticmethod
    def _passthrough_key(key, fingerprint):
        return f"{key}:unmatched-passthrough-v{UNMATCHED_PASSTHROUGH_POLICY}:{fingerprint}"

    def _main_identity_cache(self, key: str, item: Mapping[str, Any], kind: str,
                             identifier: str | None, title: str, year: str | None,
                             *, remember: bool = True) -> tuple[dict[str, Any] | None, bool, bool]:
        """Read only caches corroborated against the current display identity.

        Legacy positive entries can be reused without requests when their own
        original title and year independently agree. Rejected legacy entries
        never become stale fallbacks. New entries retain bounded alias proof so
        translated original titles can be reused safely after an API check.
        """
        variant = _identity_cache_key(key, item, kind, title, year)
        variant_name = self._cache_path(variant).name
        self._identity_cache_files.pop(variant_name, None)
        poster = poster_identity(item)
        if poster:
            self._poster_cache_state[variant] = (False, False, None)
        candidates = [variant]
        if poster:
            posterless_key = key.rsplit(f":poster-v{POSTER_POLICY}:", 1)[0]
            candidates.append(_identity_cache_key(posterless_key, item, kind, title, year))
        candidates.append(key)
        if poster:
            candidates.append(posterless_key)
        rejected = False
        for candidate in dict.fromkeys(candidates):
            value, fresh = self._read_cache(candidate)
            if candidate != variant:
                metadata = _cached_metadata(value.get("metadata")) if isinstance(value, dict) else None
                # Old namespaces are positive-only candidates. Their misses do
                # not encode current discovery constraints and cannot transfer.
                if metadata is None or not metadata["matchStatus"].startswith("matched_"):
                    continue
                if candidate != key and metadata["matchStatus"] == "matched_poster":
                    continue
            metadata, accepted_fresh, invalid = self._validate_identity_cache(
                value, fresh, variant, item, kind, identifier, title, year, remember=remember)
            rejected = rejected or invalid
            if metadata is not None:
                self._identity_cache_files[variant_name] = self._cache_path(candidate).name
                return metadata, accepted_fresh, invalid
            if candidate == variant and invalid and isinstance(value, Mapping):
                rejected_metadata = _cached_metadata(value.get("metadata"))
                correction = _reviewed(item, kind)
                rejected_ids = correction.get("rejectedTmdbIds", []) if correction else []
                if rejected_metadata and (rejected_metadata["rejectedIdentity"]
                                          or rejected_metadata["tmdbId"] in rejected_ids):
                    return None, False, True
        evidence = _identity_evidence(item, kind)
        if evidence:
            return None, False, rejected
        correction = _reviewed(item, kind)
        # Only pre-policy entries use these keys; these too are positive-only.
        raw_identifier = _identifier(item.get("tmdbId") or item.get("tmdb_id") or item.get("tmdb"))
        legacy_key = f"{kind}:id:{raw_identifier}" if raw_identifier else f"{kind}:title:{_normalized_title(title)}:year:{year or ''}"
        legacy, legacy_fresh = self._read_cache(legacy_key)
        metadata = _cached_metadata(legacy)
        if metadata is None or not metadata["matchStatus"].startswith("matched_"):
            return None, False, rejected
        if correction and correction["rejectIdentity"]:
            return None, False, True
        valid = bool(year and _normalized_title(title)
                     and _normalized_title(metadata["originalTitle"]) == _normalized_title(title)
                     and (metadata["releaseDate"] or "")[:4] == year
                     and (identifier is None or metadata["tmdbId"] == identifier))
        if valid and metadata["matchStatus"] != "matched_poster":
            if remember:
                self._remember_poster(kind, metadata, {"names": [_normalized_title(title)], "year": year})
            if poster:
                self._poster_cache_state[variant] = (True, legacy_fresh, None)
            self._identity_cache_files[variant_name] = self._cache_path(legacy_key).name
            return metadata, legacy_fresh, False
        return None, False, True

    def _validate_identity_cache(self, value, fresh, memo_key, item, kind, identifier, title, year, *, remember):
        poster = poster_identity(item)
        evidence = _identity_evidence(item, kind)
        correction = _reviewed(item, kind)
        rejected_ids = correction.get("rejectedTmdbIds", []) if correction else []
        if isinstance(value, dict) and value.get("identityPolicy") == IDENTITY_POLICY:
            metadata = _cached_metadata(value.get("metadata"))
            proof = value.get("identity")
            if metadata is not None:
                if metadata["tmdbId"] in rejected_ids:
                    return None, False, True
                if not metadata["matchStatus"].startswith("matched_"):
                    if value.get("matchStrategy") != MATCH_STRATEGY:
                        return None, False, False
                    if isinstance(proof, Mapping) and "ignoredWithoutArtwork" in proof:
                        # Ordinary miss freshness cannot transfer a stopped
                        # record's decision to another or changed source.
                        fresh = _ignored_without_artwork(value, item, kind)
                    attempted = proof.get("posterCandidate") if isinstance(proof, dict) else None
                    if poster:
                        self._poster_cache_state[memo_key] = (False, fresh, _identifier(attempted))
                    return metadata, fresh, metadata["rejectedIdentity"]
                query = _current_query_identity(proof, item, kind, title, year) if isinstance(proof, dict) else None
                identity_agrees = query is not None and _query_identity_matches(proof, *query, identifier)
                if isinstance(proof, dict) and "undatedPosterPolicy" in proof:
                    identity_agrees = (query is not None and value["metadata"].get("releaseDate") is None
                        and metadata["matchStatus"] == "matched_poster"
                        and _undated_poster_identity_matches(proof, item, kind, *query))
                if identity_agrees and (
                    proof.get("tmdbId") == metadata["tmdbId"]
                    and (identifier is None or metadata["tmdbId"] == identifier)
                    and proof.get("originalTitle") == _normalized_title(metadata["originalTitle"])
                    and proof.get("year") == ((metadata["releaseDate"] or "")[:4] or None)
                    and (metadata["matchStatus"] != "matched_poster" or (
                        proof.get("posterPolicy") == POSTER_POLICY and proof.get("posterPath") == poster
                        and proof.get("mediaKind") == kind and not self.poster_index.collided(poster)))
                    and (not evidence or (proof.get("evidenceDigest") == evidence["digest"]
                                          and proof.get("evidenceFingerprint") == evidence["fingerprint"]
                                          and proof.get("contentId") == evidence["contentId"]))
                ):
                    if remember:
                        self._remember_poster(kind, metadata, proof)
                    if metadata["matchStatus"] == "matched_poster" and self.poster_index.collided(poster):
                        return None, False, True
                    if poster:
                        self._poster_cache_state[memo_key] = (True, fresh, None)
                    return metadata, fresh, metadata["rejectedIdentity"]
            return None, False, True
        return None, False, False

    def _remember_poster(self, kind, metadata, proof):
        path = poster_identity({"artwork": {"posterUrl": metadata.get("posterUrl")}})
        paths = {path} if path else set()
        additional = proof.get("posterPaths")
        if proof.get("mediaKind") == kind and isinstance(additional, list) and len(additional) <= MAX_IMAGES + 1:
            paths.update(value for value in additional if isinstance(value, str) and POSTER_PATH.fullmatch(value))
        if metadata.get("tmdbId"):
            self.poster_index.add(kind, metadata["tmdbId"], paths, proof)

    def warm_poster_index(self, items, kind):
        """Seed once per prepared group from current identity-verified caches."""
        self._kind(kind)
        seeded = 0
        for item in items:
            key, identifier, title, year = _enrichment_identity(item, kind)
            metadata, _fresh, _rejected = self._identity_cache(key, item, kind, identifier, title, year)
            seeded += bool(metadata and metadata["matchStatus"].startswith("matched_"))
        return seeded

    def poster_candidate(self, item, kind):
        """Cheap index candidate lookup; never performs HTTP or reads files."""
        path = poster_identity(item)
        if not path:
            return None
        _key, identifier, source_title, source_year = _enrichment_identity(item, kind)
        title, year = _effective_title_and_year(item, kind, source_title, source_year)
        candidate = self.poster_index.lookup(path, kind, _normalized_title(title), year, allow_missing_year=year is None)
        correction = _reviewed(item, kind)
        rejected = correction.get("rejectedTmdbIds", []) if correction else []
        return candidate if candidate and candidate not in rejected and (identifier is None or candidate == identifier) else None

    def poster_retry_candidate(self, item, kind):
        """Prioritize missing identities, using the existing priority-read memo."""
        candidate = self.poster_candidate(item, kind)
        if candidate:
            old_key, _identifier, title, year = _enrichment_identity(item, kind)
            key = _identity_cache_key(old_key, item, kind, title, year)
            matched, fresh, attempted = self._poster_cache_state.get(key, (False, False, None))
            if not matched and not (fresh and attempted == candidate):
                return candidate
        return None

    def _write_identity_cache(self, key: str, metadata: dict[str, Any], ttl: int,
                              proof: Mapping[str, Any] | None = None) -> None:
        errors_before = self.stats["cacheWriteErrors"]
        self._write_cache(key, {"identityPolicy": IDENTITY_POLICY,
                                "matchStrategy": MATCH_STRATEGY,
                                "matchDiagnostic": _match_diagnostic(self.last_match_diagnostic),
                                "identity": dict(proof or {}), "metadata": metadata}, ttl)
        if ":query-v1:" in key and self.stats["cacheWriteErrors"] == errors_before:
            self._identity_cache_files.pop(self._cache_path(key).name, None)

    def ignored_without_artwork(self, item: Mapping[str, Any], kind: str) -> bool:
        """Inspect a validated durable miss without writes, HTTP or statistics."""
        if unmatched_passthrough_fingerprint(item, kind) is None:
            return False
        key, identifier, title, year = _enrichment_identity(item, kind)
        metadata, _fresh, _rejected = self._main_identity_cache(key, item, kind, identifier, title, year, remember=False)
        if metadata is not None and metadata["matchStatus"].startswith("matched_"):
            return False
        return self._passthrough_cache(key, item, kind) is not None

    def reopen_unmatched_without_artwork(self, item: Mapping[str, Any], kind: str) -> bool:
        """Remove only this source's stop proof after an optional temporary failure.

        Keep its ordinary miss, reason and rejection state for the normal TTL.
        Other sources and current verified positives are never rewritten.
        """
        fingerprint = unmatched_passthrough_fingerprint(item, kind)
        if fingerprint is None:
            return False
        old_key, _identifier, title, year = _enrichment_identity(item, kind)
        key = _identity_cache_key(old_key, item, kind, title, year)
        changed = False
        errors_before = self.stats["cacheWriteErrors"]
        for cache_key in (key, self._passthrough_key(key, fingerprint)):
            value, _fresh = self._read_cache(cache_key)
            if not _ignored_without_artwork(value, item, kind):
                continue
            metadata = _cached_metadata(value.get("metadata"))
            if metadata is None:
                continue
            proof = dict(value["identity"])
            proof.pop("ignoredWithoutArtwork", None)
            diagnostic = _match_diagnostic(value.get("matchDiagnostic"))
            diagnostic["ignoredWithoutArtwork"] = False
            self._write_cache(cache_key, {"identityPolicy": IDENTITY_POLICY,
                "matchStrategy": MATCH_STRATEGY, "matchDiagnostic": diagnostic,
                "identity": proof, "metadata": metadata}, MISS_TTL)
            changed = True
        if changed:
            self.last_match_diagnostic["ignoredWithoutArtwork"] = False
        return changed and self.stats["cacheWriteErrors"] == errors_before

    def enrichment_priority(self, item: Mapping[str, Any], kind: str) -> int:
        """Prioritize missing titles, then stale matches/misses, then fresh cache.

        Reading priority does not consume HTTP requests or mutate statistics.
        This prevents refreshing early catalog entries from starving new titles.
        """
        self._kind(kind)
        key, identifier, title, year = _enrichment_identity(item, kind)
        cached, fresh, _rejected = self._identity_cache(key, item, kind, identifier, title, year)
        if _reviewed(item, kind) and (cached is None or not fresh):
            return -1
        if cached is None:
            return 0
        if fresh:
            return 3
        return 1 if cached["matchStatus"].startswith("matched_") else 2

    def _series_season_dates(self, identifier: str, season: int, count: int):
        key = f"series:episode-dates-v1:{identifier}:season:{season}"

        def valid(value):
            if (not isinstance(value, dict) or set(value) != {"tmdbId", "season", "episodeCount", "episodes"}
                    or value["tmdbId"] != identifier or type(value["season"]) is not int
                    or value["season"] != season or type(value["episodeCount"]) is not int
                    or value["episodeCount"] != count or not isinstance(value["episodes"], list)
                    or len(value["episodes"]) != count):
                return False
            return all(isinstance(pair, list) and len(pair) == 2 and type(pair[0]) is int
                       and pair[0] == index and (pair[1] is None or _date(pair[1]) == pair[1])
                       for index, pair in enumerate(value["episodes"], 1))

        cached, fresh = self._read_cache(key)
        if fresh and valid(cached):
            return cached["episodes"]
        before = self.stats["budgetExhausted"], self.stats["elapsedBudgetExhausted"]
        state, details = self._request(f"/tv/{identifier}/season/{season}")
        if (state != "ok" or not isinstance(details, dict)
                or _integer(details.get("season_number"), 1, MAX_SERIES_FACT_SEASONS) != season):
            self.last_series_facts_status = self._series_failure_status(state, before)
            return None
        episodes = details.get("episodes")
        if not isinstance(episodes, list) or len(episodes) != count:
            self.last_series_facts_status = "failed"
            return None
        dates = {}
        for episode in episodes:
            if not isinstance(episode, dict):
                self.last_series_facts_status = "failed"
                return None
            number = _integer(episode.get("episode_number"), 1, MAX_SERIES_SEASON_EPISODES)
            if (number is None or number in dates
                    or _integer(episode.get("season_number"), 1, MAX_SERIES_FACT_SEASONS) != season
                    or (episode.get("show_id") is not None and _identifier(episode["show_id"]) != identifier)):
                self.last_series_facts_status = "failed"
                return None
            dates[number] = _date(episode.get("air_date"))
        if set(dates) != set(range(1, count + 1)):
            self.last_series_facts_status = "failed"
            return None
        payload = {"tmdbId": identifier, "season": season, "episodeCount": count,
                   "episodes": [[number, dates[number]] for number in sorted(dates)]}
        # Active and future season dates can change; every date is recomputed
        # against UTC today when facts are refreshed, never inferred from last #.
        self._write_cache(key, payload, SERIES_FACTS_TTL if any(d is None or d >= self._utc_today() for d in dates.values()) else DETAIL_TTL)
        return payload["episodes"]

    def this_year(self) -> int:
        return int(self._utc_today()[:4])

    def _utc_today(self) -> str:
        return datetime.fromtimestamp(self._timestamp(), timezone.utc).date().isoformat()

    def _series_failure_status(self, state, before):
        return "deferred" if (state == "disabled" or before != (
            self.stats["budgetExhausted"], self.stats["elapsedBudgetExhausted"]
        )) else "failed"

    def _aired_episode_count(self, identifier: str, details: Mapping[str, Any]) -> int | None:
        """Count fully enumerated dated regular episodes; season 0 is excluded.

        TV/season summary counts and last/next episode numbers are completeness
        checks only, never substitutes for episode-level air dates. Missing
        seasons, missing dates, partial responses and budget deferral yield null.
        """
        seasons = details.get("seasons")
        total = _integer(details.get("number_of_seasons"), 0, MAX_SERIES_FACT_SEASONS)
        if not isinstance(seasons, list) or total is None or len(seasons) > MAX_SERIES_FACT_SEASONS + 1:
            return None
        regular = {}
        for summary in seasons:
            if not isinstance(summary, dict):
                return None
            season = _integer(summary.get("season_number"), 0, MAX_SERIES_FACT_SEASONS)
            if season is None:
                return None
            if season == 0:
                continue
            count = _integer(summary.get("episode_count"), 0, MAX_SERIES_SEASON_EPISODES)
            if count is None or season in regular:
                return None
            regular[season] = count
        if set(regular) != set(range(1, total + 1)):
            return None
        if not regular:
            return 0 if _integer(details.get("number_of_episodes")) == 0 else None
        aired = 0
        today = self._utc_today()
        for season, count in sorted(regular.items()):
            episodes = self._series_season_dates(identifier, season, count)
            if episodes is None or any(air_date is None for _number, air_date in episodes):
                return None
            aired += sum(air_date <= today for _number, air_date in episodes)
        declared = _integer(details.get("number_of_episodes"), 0, 1_000_000)
        if declared is not None and aired > declared:
            self.last_series_facts_status = "failed"
            return None
        return aired

    @staticmethod
    def _series_facts_agree(facts, metadata, query):
        if (not isinstance(facts, dict) or set(facts) != {"policyVersion", "asOfDate", "identity", "metadata", "completionStatus"}
                or type(facts.get("policyVersion")) is not int or facts["policyVersion"] != 1
                or facts.get("completionStatus") not in {"available", "failed", "deferred"}):
            return False
        fresh = _cached_metadata(facts.get("metadata"))
        proof = facts.get("identity")
        if (fresh is None or not fresh["matchStatus"].startswith("matched_")
                or not isinstance(proof, dict) or fresh["tmdbId"] != metadata["tmdbId"]
                or proof.get("tmdbId") != metadata["tmdbId"]
                or (fresh["releaseDate"] or "")[:4] != (metadata["releaseDate"] or "")[:4]
                or proof.get("year") != ((fresh["releaseDate"] or "")[:4] or None)):
            return False
        original = _normalized_title(metadata["originalTitle"])
        if original:
            return original == _normalized_title(fresh["originalTitle"]) == proof.get("originalTitle")
        return _query_identity_matches(proof, *query)

    def _series_metadata_with_current_facts(self, metadata, query):
        """Do not publish yesterday's aired count as a verified count today."""
        result = dict(metadata)
        result["airedEpisodeCount"] = None
        identifier = metadata["tmdbId"]
        if identifier in self._series_facts_memo:
            facts, fresh = self._series_facts_memo[identifier], True
        else:
            # A parallel publishing worker may see a legacy identity variant
            # after another client refreshed this same verified work. Facts
            # remain ID-scoped, but every application still checks its title
            # and year proof below. Cache negative reads only in this no-wire
            # path so they cannot suppress a later targeted refresh.
            if identifier not in self._series_facts_read_memo:
                self._series_facts_read_memo[identifier] = self._read_cache(f"series:facts-v1:{identifier}")
            facts, fresh = self._series_facts_read_memo[identifier]
        if (fresh and isinstance(facts, dict) and facts.get("asOfDate") == self._utc_today()
                and self._series_facts_agree(facts, metadata, query)):
            safe = _cached_metadata(facts["metadata"])
            for field in ("originalPlatforms", "airedEpisodeCount", "seasonCount", "episodeCount", "status", "lastAirDate", "nextEpisode"):
                result[field] = safe[field]
        return result

    def refresh_series_facts(self, item: Mapping[str, Any]) -> dict[str, Any] | None:
        """Backfill facts for an already corroborated series, without matching.

        No search or provider category is used. All detail/season requests share
        this client's ordinary request/deadline limits. Each item first passes
        the existing identity-cache validator; complete facts are shared by
        canonical TMDB ID and UTC date across servers and persisted separately.
        """
        key, identifier, title, year = _enrichment_identity(item, "series")
        self.last_series_facts_status = "unverified"
        cached, _fresh, _rejected = self._identity_cache(key, item, "series", identifier, title, year)
        if cached is None or not cached["matchStatus"].startswith("matched_"):
            return None
        identifier = cached["tmdbId"]
        stored, _fresh = self._read_identity_cache(key, item, "series", title, year)
        proof = stored.get("identity") if isinstance(stored, dict) else None
        query = _current_query_identity(proof, item, "series", title, year) if isinstance(proof, dict) else (title, year)
        if query is None:
            self.last_series_facts_status = "failed"
            return cached
        facts_key = f"series:facts-v1:{identifier}"
        reused = True
        memo = self._series_facts_memo.get(identifier)
        if identifier in self._series_facts_memo and (memo is None or memo.get("asOfDate") == self._utc_today()):
            facts = self._series_facts_memo[identifier]
        else:
            facts, fresh = self._read_cache(facts_key)
            if not fresh or not isinstance(facts, dict) or facts.get("asOfDate") != self._utc_today() or not self._series_facts_agree(facts, cached, query):
                facts = None
                reused = False
                before = self.stats["budgetExhausted"], self.stats["elapsedBudgetExhausted"]
                state, details = self._request(f"/tv/{identifier}", {"append_to_response": "alternative_titles,translations"})
                self.last_series_facts_status = self._series_failure_status(state, before)
                if state == "ok" and isinstance(details, dict) and _identifier(details.get("id")) == identifier:
                    identity, _translation = _detail_identity_for_query(details, "series", query[0])
                    fresh_metadata = _metadata(details, "series", "matched_id")
                    candidate = {"policyVersion": 1, "asOfDate": self._utc_today(), "identity": identity, "metadata": fresh_metadata, "completionStatus": "available"}
                    if (self._series_facts_agree(candidate, cached, query)
                            and (_query_identity_matches(identity, *query)
                                 or isinstance(proof, Mapping) and _id_loose_title_identity_matches(
                                     proof, *query, proof.get("tmdbId"))
                                 and _loose_title_matches(identity, *query))):
                        self.last_series_facts_status = "available"
                        fresh_metadata["airedEpisodeCount"] = self._aired_episode_count(identifier, details)
                        candidate["completionStatus"] = self.last_series_facts_status
                        facts = candidate
                        self._write_cache(facts_key, facts, SERIES_FACTS_TTL if fresh_metadata["airedEpisodeCount"] is not None else SERIES_FACTS_PARTIAL_TTL)
            self._series_facts_memo[identifier] = facts
            self._series_facts_status_memo[identifier] = self.last_series_facts_status
        if facts is None or not self._series_facts_agree(facts, cached, query):
            self.last_series_facts_status = self._series_facts_status_memo.get(identifier, "failed") if facts is None else "failed"
            return self._series_metadata_with_current_facts(cached, query)
        self.last_series_facts_status = "cache_hit" if reused and facts["completionStatus"] == "available" else facts["completionStatus"]
        metadata = dict(cached)
        safe_facts = _cached_metadata(facts["metadata"])
        for field in ("originalPlatforms", "airedEpisodeCount", "seasonCount", "episodeCount", "status", "lastAirDate", "nextEpisode"):
            metadata[field] = safe_facts[field]
        if not isinstance(proof, dict):
            proof = facts["identity"]
        cache_key = _identity_cache_key(key, item, "series", title, year)
        previous_diagnostic = self.last_match_diagnostic
        if isinstance(stored, dict):
            self.last_match_diagnostic = _match_diagnostic(stored.get("matchDiagnostic"))
        errors_before = self.stats["cacheWriteErrors"]
        self._write_identity_cache(cache_key, metadata, DETAIL_TTL, proof)
        if self.stats["cacheWriteErrors"] != errors_before:
            self.last_series_facts_status = "failed"
        self.last_match_diagnostic = previous_diagnostic
        return metadata

    def _undated_poster_candidate(self, item, title, year, rejected_ids, evidence):
        """Discover one undated movie without relaxing ordinary year matching."""
        state, search = self._request("/search/movie", {"query": title, "page": 1, "include_adult": "true"})
        self.last_match_diagnostic["searchPages"] += 1
        if state != "ok" or not isinstance(search, dict):
            return "unavailable", None, "incomplete_search"
        rows = search.get("results")
        pages = _integer(search.get("total_pages"), 0, 100_000)
        total = _integer(search.get("total_results"), 0, 10_000_000)
        if (not isinstance(rows, list) or len(rows) > 100 or pages is None or total is None
                or _integer(search.get("page"), 1, 100_000) != 1
                or pages > 1 or total != len(rows) or (pages == 0 and rows)):
            return "unavailable", None, "incomplete_search"
        self.last_match_diagnostic.update(searchComplete=True, candidateCount=len(rows))
        if len(rows) != 1:
            return "no_match", None, "ambiguous_title_year" if rows else "no_search_results"
        candidate = rows[0]
        identifier = _identifier(candidate.get("id")) if isinstance(candidate, dict) else None
        if not identifier:
            return "unavailable", None, "incomplete_search"
        self.last_match_diagnostic["candidateIds"] = [identifier]
        supplied = _enrichment_identity(item, "movie")[1]
        if identifier in rejected_ids or (supplied and supplied != identifier):
            return "no_match", None, "title_mismatch"
        names = {_normalized_title(candidate.get(field)) for field in ("title", "original_title")}
        if _normalized_title(title) not in names:
            return "no_match", None, "title_mismatch"
        if candidate.get("release_date") not in (None, ""):
            return "no_match", None, "year_mismatch"
        append = "credits,videos,alternative_titles,translations,images,release_dates"
        if evidence and evidence["imdbId"]:
            append += ",external_ids"
        state, details = self._request(f"/movie/{identifier}", {"append_to_response": append})
        if state != "ok" or not isinstance(details, dict) or _identifier(details.get("id")) != identifier:
            return "unavailable", None, "incomplete_search"
        if details.get("release_date") not in (None, ""):
            return "no_match", None, "year_mismatch"
        proof, _translation = _detail_identity_for_query(details, "movie", title)
        if not _identity_matches(proof, title, None) or evidence and not _evidence_matches(details, evidence):
            return "no_match", None, "title_mismatch"
        releases = details.get("release_dates")
        countries = releases.get("results") if isinstance(releases, dict) else None
        if not isinstance(countries, list) or len(countries) > 250:
            return "unavailable", None, "incomplete_search"
        for country in countries:
            dates = country.get("release_dates") if isinstance(country, dict) else None
            if not isinstance(dates, list):
                return "unavailable", None, "incomplete_search"
            if dates:
                # Existing regional dates need the normal date rules; this
                # exception is only for a genuinely undated TMDB record.
                return "no_match", None, "year_mismatch"
        poster = poster_identity(item)
        paths, complete = official_paths(details)
        if not complete:
            return "unavailable", None, "incomplete_search"
        if not poster or poster not in paths or self.poster_index.collided(poster):
            return "no_match", None, "title_mismatch"
        return "ok", details, "matched_poster"

    def enrich(self, item: Mapping[str, Any], kind: str) -> dict[str, Any]:
        api_kind = self._kind(kind)
        self.last_match_diagnostic = _match_diagnostic()
        self.never_looked_up = False
        key, identifier, title, year = _enrichment_identity(item, kind)
        provider_identifier = identifier
        source_title, source_year = title, year
        cache_key = _identity_cache_key(key, item, kind, title, year)
        evidence = _identity_evidence(item, kind)
        correction = _reviewed(item, kind)
        rejected_ids = correction.get("rejectedTmdbIds", []) if correction else []
        requests_before = self.stats["requests"]
        cached, fresh, rejected = self._identity_cache(key, item, kind, identifier, title, year)
        if kind == "series" and cached and cached["matchStatus"].startswith("matched_"):
            cached = self._series_metadata_with_current_facts(cached, (title, year))
        rejected = rejected or bool(correction and correction["rejectIdentity"])
        poster_attempt = None
        if cached is None:
            fresh = False
        if fresh and cached and not cached["matchStatus"].startswith("matched_") and self.poster_retry_candidate(item, kind):
            fresh = False
        if fresh:
            self.stats["cacheHits"] += 1
            stored, _fresh = self._read_identity_cache(key, item, kind, source_title, source_year)
            if not cached["matchStatus"].startswith("matched_"):
                stored = self._passthrough_cache(key, item, kind) or stored
            diagnostic = stored.get("matchDiagnostic") if isinstance(stored, Mapping) else None
            self.last_match_diagnostic = _match_diagnostic(diagnostic, cache_hit=True)
            if _ignored_without_artwork(stored, item, kind):
                self.last_match_diagnostic["ignoredWithoutArtwork"] = True
                self.stats["ignoredWithoutArtwork"] += 1
            if not diagnostic:
                self.last_match_diagnostic["reason"] = cached["matchStatus"] if cached["matchStatus"].startswith("matched_") else "unavailable"
            return cached
        self.stats["cacheMisses"] += 1
        title, year, provider_binding, requires_corroboration = _provider_query_context(
            item, kind, source_title, source_year)

        def unavailable(reason: str = "unavailable") -> dict[str, Any]:
            self.last_match_diagnostic["reason"] = reason
            if cached is not None:
                self.stats["staleFallbacks"] += 1
            result = cached if cached is not None else _empty(None if rejected else identifier)
            result["rejectedIdentity"] = rejected
            # Record attempted failures without storing HTTP responses or errors.
            # Untouched titles remain uncached so the next run prioritizes them.
            # A failed refresh retains every previously successful metadata field.
            if self.stats["requests"] > requests_before:
                previous, _fresh = self._read_identity_cache(key, item, kind, source_title, source_year)
                proof = previous.get("identity") if isinstance(previous, dict) else None
                if cached is not None and cached["matchStatus"].startswith("matched_") and not proof:
                    proof = {"names": [_normalized_title(cached["originalTitle"])],
                             "originalTitle": _normalized_title(cached["originalTitle"]),
                             "year": (cached["releaseDate"] or "")[:4], "tmdbId": cached["tmdbId"]}
                self._write_identity_cache(cache_key, result, MISS_TTL, proof)
            else:
                # What refuses it here, if anything, was stored for another ID, picture or reading of the name.
                self.never_looked_up = cached is None and self._read_cache(cache_key)[0] is None
            return result

        def no_match(reason: str = "title_mismatch") -> dict[str, Any]:
            self.last_match_diagnostic["reason"] = reason
            result = _empty(None, "no_match")
            result["rejectedIdentity"] = rejected
            self.stats["noMatches"] += 1
            proof = {"posterCandidate": poster_attempt} if poster_attempt else {}
            fingerprint = unmatched_passthrough_fingerprint(item, kind) if reason in PASSTHROUGH_REASONS else None
            if fingerprint:
                proof["ignoredWithoutArtwork"] = {"policyVersion": UNMATCHED_PASSTHROUGH_POLICY,
                                                   "fingerprint": fingerprint}
                self.last_match_diagnostic["ignoredWithoutArtwork"] = True
            self._write_identity_cache(cache_key, result, MISS_TTL, proof)
            if fingerprint:
                self._write_identity_cache(self._passthrough_key(cache_key, fingerprint), result, MISS_TTL, proof)
            return result

        if not (self.token or self.api_key):
            return unavailable()
        # A provider ID alone does not identify the displayed asset. Original
        # title is deliberately never an identity fallback: it may be polluted.
        if not title or "://" in title or not _normalized_title(title):
            rejected = bool(identifier) or rejected
            return no_match("missing_identity")
        match_status = "matched_id" if identifier else "matched_search"
        details = None
        alias_match = False
        poster = poster_identity(item)
        poster_available = bool(poster and not self.poster_index.collided(poster))
        poster_assisted = False
        missing_year_poster = False
        undated_poster = False
        adjacent_year = False
        search_rescue = False
        undated_unique = False
        if requires_corroboration and not poster_available and not evidence:
            return no_match("missing_identity" if year is None else "title_mismatch")
        if evidence and evidence["imdbId"]:
            # Bound external identity avoids choosing among same-name works or
            # an incomplete title search. It does not relax display title/year
            # checks, supplied IDs, reviewed rejections, or the global budget.
            if not year:
                return no_match("missing_identity")
            state, found = self._request(f"/find/{evidence['imdbId']}", {"external_source": "imdb_id"})
            if state != "ok" or found is None:
                return unavailable()
            results = found.get("movie_results" if kind == "movie" else "tv_results")
            if (not isinstance(results, list) or len(results) > 100
                    or any(not isinstance(candidate, dict)
                           or type(candidate.get("id")) is not int or not _identifier(candidate["id"])
                           or candidate.get("media_type", api_kind) != api_kind for candidate in results)):
                self.stats["errors"] += 1
                return unavailable()
            found_ids = {_identifier(candidate["id"]) for candidate in results}
            self.last_match_diagnostic.update(candidateCount=len(found_ids),
                                              candidateIds=sorted(found_ids, key=int))
            if len(found_ids) > 1:
                return unavailable("ambiguous_title_year")
            if found_ids:
                found_id = next(iter(found_ids))
                if found_id in rejected_ids:
                    rejected = True
                    return no_match("title_mismatch")
                if identifier is not None and found_id != identifier:
                    rejected = True
                    return unavailable()
                identifier = found_id
                state, details = self._request(f"/{api_kind}/{identifier}",
                                               {"append_to_response": "credits,videos,alternative_titles,translations,external_ids"})
                if state != "ok" or not details or _identifier(details.get("id")) != identifier:
                    if state == "ok":
                        self.stats["errors"] += 1
                    rejected = True
                    return unavailable()
        if not identifier and poster_available:
            candidate = self.poster_candidate(item, kind)
            if candidate:
                identifier = candidate
                poster_assisted = True
                missing_year_poster = year is None
                poster_attempt = candidate
        if not identifier:
            # A year is necessary to distinguish remakes, reboots and common titles,
            # unless the whole catalogue holds exactly one work with that title.
            if not title or "://" in title or not _normalized_title(title):
                return no_match("missing_identity")
            if not year:
                if evidence or requires_corroboration:
                    return no_match("missing_identity")
                state, unique_id = self._unique_undated_title(api_kind, kind, title, rejected_ids)
                if state == "unavailable":
                    return unavailable("incomplete_search")
                if state != "ok":
                    return no_match("ambiguous_title_year" if state == "ambiguous" else "missing_identity")
                identifier = unique_id
                undated_unique = True
        if not identifier:
            matches: set[str] = set()
            candidates: dict[str, tuple[tuple[str, ...], str | None]] = {}
            eligible: set[str] = set()
            same_title_other_year = False
            same_title_other_ids: set[str] = set()
            adjacent_ids: set[str] = set()
            popularity: dict[str, tuple[int, str | None]] = {}
            total_pages, total_results, observed_results = None, None, 0
            for page in range(1, MAX_SEARCH_PAGES + 1):
                params = {"query": title, "page": page, "include_adult": "true", "year" if kind == "movie" else "first_air_date_year": year}
                state, search = self._request(f"/search/{api_kind}", params)
                if state != "ok" or search is None:
                    return unavailable("incomplete_search")
                results = search.get("results")
                page_count = _integer(search.get("total_pages", 1), 0, 100_000)
                result_count = _integer(search.get("total_results"), 0, 10_000_000)
                if (not isinstance(results, list) or len(results) > 100 or page_count is None
                        or _integer(search.get("page", page), 1, 100_000) != page
                        or (page_count == 0 and results)
                        or (page > 1 and (page_count != total_pages or not results))
                        or (page > 1 and result_count != total_results)):
                    self.stats["errors"] += 1
                    return unavailable("incomplete_search")
                total_pages, total_results = page_count, result_count
                observed_results += len(results)
                self.last_match_diagnostic["searchPages"] = page
                for candidate in results:
                    if not isinstance(candidate, dict):
                        self.stats["errors"] += 1
                        return unavailable("incomplete_search")
                    names = (candidate.get("title"), candidate.get("original_title")) if kind == "movie" else (candidate.get("name"), candidate.get("original_name"))
                    release = _date(candidate.get("release_date" if kind == "movie" else "first_air_date"))
                    candidate_id = _identifier(candidate.get("id"))
                    if not candidate_id:
                        self.stats["errors"] += 1
                        return unavailable("incomplete_search")
                    signature = (tuple(sorted({_normalized_title(name) for name in names if _normalized_title(name)})), release)
                    if candidate_id in candidates and candidates[candidate_id] != signature:
                        return unavailable("incomplete_search")
                    candidates[candidate_id] = signature
                    if candidate_id in rejected_ids:
                        continue
                    same_title = _normalized_title(title) in signature[0]
                    if release is None or release[:4] == year:
                        eligible.add(candidate_id)
                    if same_title and release and release[:4] != year:
                        same_title_other_year = True
                        same_title_other_ids.add(candidate_id)
                        if abs(int(release[:4]) - int(year)) == 1:
                            adjacent_ids.add(candidate_id)
                    if same_title and release and release[:4] == year:
                        matches.add(candidate_id)
                        popularity[candidate_id] = (_integer(candidate.get("vote_count"), 0, 100_000_000) or 0,
                                                    _text(candidate.get("original_language"), 3))
                self.last_match_diagnostic.update(candidateCount=len(candidates), exactMatchCount=len(matches),
                                                  candidateIds=sorted(matches or eligible or set(candidates), key=int)[:100])
                self.last_match_diagnostic["searchComplete"] = bool(
                    page >= max(1, total_pages) and (total_results is None or observed_results == total_results))
                # Two distinct exact IDs are enough to prove ambiguity. Evidence
                # may resolve a small set, but never a partially inspected set.
                if (len(matches) > 1 and ((not evidence and not poster_available) or len(matches) > MAX_ALIAS_CANDIDATES)
                        and not (self.refinement_lanes and kind == "movie" and not evidence)):
                    return no_match("ambiguous_title_year")
                if total_pages > MAX_SEARCH_PAGES:
                    return unavailable("incomplete_search")
                if page >= max(1, total_pages):
                    if total_results is not None and observed_results != total_results:
                        return unavailable("incomplete_search")
                    break
            else:
                return unavailable("incomplete_search")

            if (kind == "movie" and poster_available and not matches
                    and (not candidates or any(signature[1] is None for signature in candidates.values()))):
                state, undated_details, reason = self._undated_poster_candidate(item, title, year, rejected_ids, evidence)
                if state == "unavailable":
                    return unavailable(reason)
                if state == "ok":
                    details = undated_details
                    identifier = _identifier(details["id"])
                    poster_assisted = undated_poster = True
                else:
                    return no_match(reason)
            # The search's year filter already matched a release in the
            # provider's year (often a regional one). A single exact-title work
            # whose primary date is one year away is that film; any second
            # same-title work in another year makes it a guess, so it is not.
            if (not undated_poster and not matches and not evidence and not requires_corroboration
                    and len(adjacent_ids) == 1 and same_title_other_ids == adjacent_ids):
                identifier = next(iter(adjacent_ids))
                adjacent_year = True
            if (self.refinement_lanes and kind == "movie" and len(matches) > 1 and not evidence
                    and not requires_corroboration):
                favourite = _dominant_match(popularity, _text(item.get("title") or item.get("name")),
                                            _expected_languages(item))
                if favourite is None:
                    return no_match("ambiguous_title_year")
                matches = {favourite}
                self.last_match_diagnostic["dominantMatch"] = True
            if (self.refinement_lanes and kind == "movie" and year and not undated_poster and not adjacent_year and not matches
                    and not evidence and not requires_corroboration and not (candidates and eligible)):
                rescue_state, rescue_id = self._search_rescue(api_kind, kind, title, year, rejected_ids,
                                                                  _expected_languages(item))
                if rescue_state == "unavailable":
                    return unavailable("incomplete_search")
                if rescue_state == "ok":
                    identifier, search_rescue = rescue_id, True
            if undated_poster or adjacent_year or search_rescue:
                pass
            elif not candidates:
                return no_match("no_search_results")
            elif len(matches) == 1 and not evidence:
                identifier = next(iter(matches))
            else:
                # Search may find an official alternate title, while exposing
                # only the primary/original title in its results. All eligible
                # candidates must be checked before accepting such a match.
                check_ids = eligible if evidence else matches or eligible
                if not check_ids:
                    return no_match("year_mismatch" if same_title_other_year else "title_mismatch")
                if len(check_ids) > MAX_ALIAS_CANDIDATES:
                    return no_match("ambiguous_title_year" if len(matches) > 1 else "alias_candidate_limit")
                corroborated = []
                poster_tie = bool(poster_available and len(matches) > 1 and not evidence)
                translated_candidates = set()
                translations_complete = True
                for candidate_id in sorted(check_ids, key=int):
                    append = "credits,videos,alternative_titles,translations" + (",external_ids" if evidence and evidence["imdbId"] else "")
                    if poster_tie or requires_corroboration and poster_available:
                        append += ",images"
                    state, candidate_details = self._request(f"/{api_kind}/{candidate_id}", {"append_to_response": append})
                    if state != "ok" or not candidate_details or _identifier(candidate_details.get("id")) != candidate_id:
                        if state == "ok":
                            self.stats["errors"] += 1
                        return unavailable("incomplete_search")
                    self.last_match_diagnostic["aliasCandidatesChecked"] += 1
                    candidate_proof, translated = _detail_identity_for_query(candidate_details, kind, title)
                    translations_complete = translations_complete and translated.complete
                    if (_identity_matches(candidate_proof, title, year)
                            and (not evidence or _evidence_matches(candidate_details, evidence))):
                        corroborated.append((candidate_id, candidate_details))
                        if "translationDisplayKey" in candidate_proof:
                            translated_candidates.add(candidate_id)
                        if len(corroborated) > 1 and not poster_tie:
                            return no_match("ambiguous_title_year")
                if translated_candidates and not translations_complete:
                    return unavailable("incomplete_search")
                if poster_tie:
                    with_poster = []
                    for candidate_id, candidate_details in corroborated:
                        paths, complete = official_paths(candidate_details)
                        if not complete:
                            return unavailable("incomplete_search")
                        if poster in paths:
                            with_poster.append((candidate_id, candidate_details))
                    if len(with_poster) != 1:
                        return no_match("ambiguous_title_year")
                    corroborated = with_poster
                    poster_assisted = True
                if not corroborated:
                    return no_match("ambiguous_title_year" if matches else "title_mismatch")
                identifier, details = corroborated[0]
                alias_match = not matches
                self.last_match_diagnostic["evidenceMatched"] = bool(evidence)
        if details is None:
            append = "credits,videos,alternative_titles,translations" + (",external_ids" if evidence and evidence["imdbId"] else "")
            if poster_assisted or requires_corroboration and poster_available:
                append += ",images"
            state, details = self._request(f"/{api_kind}/{identifier}", {"append_to_response": append})
            if state == "not_found":
                rejected = True
                return no_match()
            if state != "ok" or not details or _identifier(details.get("id")) != identifier:
                if state == "ok":
                    self.stats["errors"] += 1
                return unavailable()
        proof, translated = _detail_identity_for_query(details, kind, title)
        if (provider_binding is not None and provider_identifier and identifier == provider_identifier
                and not (evidence or poster_assisted or undated_poster or adjacent_year or undated_unique
                         or search_rescue)
                and not _identity_matches(proof, title, year)):
            # A pinned work whose official title is the unchanged display
            # title keeps the pre-cleanup decision (e.g. a film titled "Film X").
            source_proof, source_translated = _detail_identity_for_query(details, kind, source_title)
            if _identity_matches(source_proof, source_title, source_year):
                title, year, provider_binding, requires_corroboration = source_title, source_year, None, False
                proof, translated = source_proof, source_translated
        if undated_poster:
            paths, _complete = official_paths(details)
            proof.update(undatedPosterPolicy=UNDATED_POSTER_POLICY, sourceYear=year,
                         mediaKind=kind, posterPath=poster, posterPolicy=POSTER_POLICY,
                         posterPaths=sorted(paths))
        if adjacent_year:
            proof.update(adjacentYearPolicy=ADJACENT_YEAR_POLICY, sourceYear=year)
        if search_rescue:
            proof.update(searchRescuePolicy=SEARCH_RESCUE_POLICY, sourceYear=year)
        # Lanes for a work pinned by the provider's own TMDB ID only; never for
        # a poster-index, evidence or search candidate.
        pinned = bool(provider_identifier and identifier == provider_identifier and not evidence
                      and not poster_assisted and year and not _identity_matches(proof, title, year)
                      and not self._poster_owned_elsewhere(poster, kind, identifier))
        id_adjacent = id_loose = False
        if pinned:
            candidate = {**proof, "mediaKind": kind}
            if (kind == "movie" and isinstance(proof.get("year"), str)
                    and abs(int(proof["year"]) - int(year)) == 1 and _identity_matches(proof, title, None)):
                # TMDB search's year filter would have matched any regional
                # release; require the same evidence for the pinned work.
                state, dates = self._request(f"/movie/{identifier}/release_dates")
                released = _released_in_year(dates, identifier, year) if state == "ok" else None
                if state == "ok" and released is None:
                    self.stats["errors"] += 1
                if released is None and state != "not_found":
                    return unavailable("incomplete_search")
                candidate.update(idAdjacentYearPolicy=ID_ADJACENT_YEAR_POLICY, sourceYear=year)
                id_adjacent = bool(released) and _id_adjacent_year_identity_matches(candidate, title, year, identifier)
            elif provider_binding is None:
                # Cleaned queries keep their exact official-title requirement.
                candidate.update(idLooseTitlePolicy=ID_LOOSE_TITLE_POLICY)
                id_loose = _id_loose_title_identity_matches(candidate, title, year, identifier)
            if id_adjacent or id_loose:
                proof = candidate
        if not (_identity_matches(proof, title, year)
                or adjacent_year and _adjacent_year_identity_matches(proof, title, year)
                or search_rescue and _search_rescue_identity_matches(proof, title, year)
                or id_adjacent or id_loose
                or _undated_poster_identity_matches(proof, item, kind, title, year)):
            rejected = True
            if "translations" in details and not translated.complete:
                return unavailable("incomplete_search")
            return no_match("year_mismatch" if year is not None and proof.get("year") != year else "title_mismatch")
        if evidence:
            if not _evidence_matches(details, evidence):
                return no_match("title_mismatch")
            self.last_match_diagnostic["evidenceMatched"] = True
            proof.update(contentId=evidence["contentId"], evidenceFingerprint=evidence["fingerprint"], evidenceDigest=evidence["digest"])
        paths, images_complete = official_paths(details)
        if missing_year_poster or provider_binding is not None:
            if not _strict_official_title(details, kind, title):
                return no_match("title_mismatch")
        if missing_year_poster:
            if not images_complete:
                return unavailable("incomplete_search")
        needs_poster = poster_assisted or (requires_corroboration
                                           and not (evidence and self.last_match_diagnostic["evidenceMatched"]))
        if needs_poster and images_complete and poster and poster not in paths:
            # Appended images follow the request language, so a localized
            # provider poster is absent there. Check the work's own complete
            # image list once before calling the poster a mismatch.
            state, found = self._localized_poster(api_kind, identifier, poster)
            if state != "ok":
                return unavailable("incomplete_search")
            if found:
                paths.add(poster)
        if requires_corroboration and not (evidence and self.last_match_diagnostic["evidenceMatched"]):
            if not images_complete:
                return unavailable("incomplete_search")
            if not poster or poster not in paths or self.poster_index.collided(poster):
                return no_match("title_mismatch")
            poster_assisted = True
        if poster_assisted:
            if poster not in paths or self.poster_index.collided(poster):
                return no_match("title_mismatch")
            proof.update(posterPath=poster, posterPolicy=POSTER_POLICY)
            match_status = "matched_poster"
        proof.update(mediaKind=kind, posterPaths=sorted(paths))
        if missing_year_poster:
            provider_binding = _provider_title_binding(source_title, source_year, title, year, force=True)
        if provider_binding is not None:
            proof["providerTitle"] = provider_binding
        if not _identity_binding_valid(proof):
            return unavailable("incomplete_search")
        result = _metadata(details, kind, match_status)
        if kind == "series":
            result = self._series_metadata_with_current_facts(result, (title, year))
        self._remember_poster(kind, result, proof)
        result["rejectedIdentity"] = rejected
        self.stats["matches"] += 1
        self.last_match_diagnostic["reason"] = ("matched_poster" if poster_assisted else "matched_alias" if alias_match
                                                else "matched_adjacent_year" if adjacent_year or id_adjacent
                                                else "matched_unique_title" if undated_unique else match_status)
        self._write_identity_cache(cache_key, result, DETAIL_TTL, proof)
        return result

    def _localized_poster(self, api_kind, identifier, poster):
        """Whether ``poster`` is one of the work's posters in any language.

        Returns ("ok", bool) or a non-ok state for a failed/malformed response.
        """
        state, images = self._request(f"/{api_kind}/{identifier}/images")
        if state == "not_found":
            return "ok", False
        posters = images.get("posters") if state == "ok" and isinstance(images, dict) else None
        if (state != "ok" or not isinstance(posters, list)
                or ("id" in images and _identifier(images.get("id")) != identifier)):
            if state == "ok":
                self.stats["errors"] += 1
            return "unavailable", False
        return "ok", any(isinstance(image, dict) and image.get("file_path") == poster
                         for image in posters[:10_000])

    def _poster_owned_elsewhere(self, poster, kind, identifier) -> bool:
        """A provider poster already verified for a different work vetoes ID lanes."""
        owners = self.poster_index.identities(poster, kind) if poster else set()
        return bool(owners - {identifier})

    def _search_rescue(self, api_kind, kind, title, year, rejected_ids, expected=frozenset()):
        """Return the only work whose loose title equals ``title`` (see SEARCH_RESCUE_POLICY).

        A search without a year is inspected completely. Exactly one work may
        share the loose title, and its year must be ``year`` or one either
        side. An undated or second same-title work makes it a guess.
        """
        key = _loose_title_key(title)
        if len(key) < 4:
            return "none", None
        found: dict[str, tuple[str | None, str | None, int]] = {}
        total_pages, total_results, observed = None, None, 0
        for page in range(1, MAX_SEARCH_PAGES + 1):
            state, search = self._request(f"/search/{api_kind}", {"query": title, "page": page, "include_adult": "true"})
            if state != "ok" or search is None:
                return "unavailable", None
            results = search.get("results")
            page_count = _integer(search.get("total_pages", 1), 0, 100_000)
            result_count = _integer(search.get("total_results"), 0, 10_000_000)
            if (not isinstance(results, list) or len(results) > 100 or page_count is None
                    or (page > 1 and (page_count != total_pages or result_count != total_results))):
                self.stats["errors"] += 1
                return "unavailable", None
            total_pages, total_results = page_count, result_count
            if total_pages > MAX_SEARCH_PAGES:
                return "none", None
            observed += len(results)
            for candidate in results:
                if not isinstance(candidate, dict) or not _identifier(candidate.get("id")):
                    self.stats["errors"] += 1
                    return "unavailable", None
                names = ((candidate.get("title"), candidate.get("original_title")) if kind == "movie"
                         else (candidate.get("name"), candidate.get("original_name")))
                if key in {_loose_title_key(name) for name in names}:
                    release = _date(candidate.get("release_date" if kind == "movie" else "first_air_date"))
                    language = candidate.get("original_language")
                    found[_identifier(candidate["id"])] = (
                        release[:4] if release else None,
                        language if isinstance(language, str) else None,
                        _integer(candidate.get("vote_count", 0), 0, 100_000_000) or 0)
            if len(found) > 1:
                return "none", None
            if page >= max(1, total_pages):
                if total_results is not None and observed != total_results:
                    return "unavailable", None
                break
        else:
            return "unavailable", None
        if len(found) != 1:
            return "none", None
        identifier, (found_year, language, votes) = next(iter(found.items()))
        if identifier in rejected_ids or found_year is None or abs(int(found_year) - int(year)) > 1:
            return "none", None
        if not _plausible_language(set(expected), language, votes):
            return "none", None
        return "ok", identifier

    def _unique_undated_title(self, api_kind, kind, title, rejected_ids):
        """Return the only work in TMDB whose title is exactly ``title``.

        Without a year, a title identifies a work only when no other work of
        any year shares it. Every result page is inspected; a title that is too
        common to inspect fully, or shared by two works, is never guessed.
        """
        key = _normalized_title(title)
        if len(key.replace(" ", "")) < 4:
            return "none", None
        found: set[str] = set()
        total_pages = None
        for page in range(1, MAX_SEARCH_PAGES + 1):
            state, search = self._request(f"/search/{api_kind}", {"query": title, "page": page, "include_adult": "true"})
            if state != "ok" or search is None:
                return "unavailable", None
            results = search.get("results")
            page_count = _integer(search.get("total_pages", 1), 0, 100_000)
            if (not isinstance(results, list) or len(results) > 100 or page_count is None
                    or (page > 1 and page_count != total_pages)):
                self.stats["errors"] += 1
                return "unavailable", None
            total_pages = page_count
            if total_pages > MAX_SEARCH_PAGES:
                return "ambiguous", None
            for candidate in results:
                if not isinstance(candidate, dict) or not _identifier(candidate.get("id")):
                    self.stats["errors"] += 1
                    return "unavailable", None
                names = ((candidate.get("title"), candidate.get("original_title")) if kind == "movie"
                         else (candidate.get("name"), candidate.get("original_name")))
                if key in {_normalized_title(name) for name in names}:
                    found.add(_identifier(candidate["id"]))
            if len(found) > 1:
                return "ambiguous", None
            if page >= max(1, total_pages):
                break
        if len(found) != 1 or next(iter(found)) in rejected_ids:
            return "none", None
        return "ok", next(iter(found))

    def first_public_days(self, identifier: str) -> dict[str, str] | None:
        """First public day by country, or None when TMDB could not be asked."""
        key = f"movie:first-public-days-v1:{identifier}"
        cached, fresh = self._read_cache(key)
        known = cached.get("days") if cached else None
        if not isinstance(known, dict) or any(_date(day) is None for day in known.values()):
            known = None
        if known is not None and fresh:
            self.stats["cacheHits"] += 1
            return known
        self.stats["cacheMisses"] += 1
        state, payload = self._request(f"/movie/{identifier}/release_dates")
        days = {} if state == "not_found" else None
        if state == "ok":
            days = _first_public_days(payload, identifier)
            if days is None:
                self.stats["errors"] += 1
        if days is None:
            # An older answer is better than none.
            self.stats["staleFallbacks"] += known is not None
            return known
        self._write_cache(key, {"days": days}, RELEASE_LIST_TTL)
        return days

    def films_in(self, language: str, year: int) -> list[list[Any]] | None:
        """Every film of a language and year (see _listed), or None when TMDB could not be asked."""
        return self._all("movie", f"movie:films-in-v1:{language}:{year}", "films", _listed, {
            "with_original_language": language, "primary_release_year": year, "sort_by": "primary_release_date.asc"},
            NEW_FILM_LIST_TTL if year >= self.this_year() - 1 else FILM_LIST_TTL)

    def shows_in(self, language: str) -> list[list[Any]] | None:
        """Every show in a language (see _listed_show), or None when TMDB could not be asked."""
        return self._all("tv", f"series:shows-in-v1:{language}", "shows", _listed_show, {
            "with_original_language": language, "sort_by": "first_air_date.desc"}, SHOW_LIST_TTL)

    def shows_from(self, country: str) -> list[list[Any]] | None:
        """Every show from a country, in whatever language TMDB has it."""
        return self._all("tv", f"series:shows-from-v1:{country}", "shows", _listed_show, {
            "with_origin_country": country, "sort_by": "first_air_date.desc"}, SHOW_LIST_TTL)

    def shows_begun(self, day: str, language: str) -> list[list[Any]] | None:
        """Every show that began on a day (see _begun_show), named and described in a language as far as TMDB can."""
        return self._all("tv", f"series:begun-v1:{language}:{day}", "shows", _begun_show, {
            "first_air_date.gte": day, "first_air_date.lte": day, "language": language},
            NEW_DAY_LIST_TTL if int(day[:4]) >= self.this_year() - 1 else DAY_LIST_TTL)

    def _all(self, api_kind: str, key: str, field: str, listed: Callable[[object], list[Any] | None],
             query: Mapping[str, Any], lifetime: int) -> list[list[Any]] | None:
        """All works that TMDB has under a query, page by page."""
        cached, fresh = self._read_cache(key)
        known = cached.get(field) if cached else None
        if not isinstance(known, list) or any(listed(work) != work for work in known):
            known = None
        if known is not None and fresh:
            self.stats["cacheHits"] += 1
            return known
        self.stats["cacheMisses"] += 1
        works, page, pages = [], 0, 1
        while page < pages:
            page += 1
            state, payload = self._request(f"/discover/{api_kind}", {**query, "include_adult": "false", "page": page})
            results = payload.get("results") if state == "ok" else None
            if not isinstance(results, list):
                # An older answer is better than none.
                self.stats["staleFallbacks"] += known is not None
                return known
            works.extend(work for work in map(listed, results) if work)
            pages = min(_integer(payload.get("total_pages")) or 0, 500)  # TMDB serves no more.
        self._write_cache(key, {field: works}, _spread(lifetime, key))
        return works

    def films_called(self, name: str, year: str | None, language: str | None = None) -> list[list[Any]] | None:
        """The first films that TMDB finds under a name, those of its year included, or None when it could not be asked.

        A film without a date is one of them, with an empty date (see _listed). Each has the title that it has in
        ``language``, or else the English one.
        """
        return self._called("movie", name, {"primary_release_year": year} if year else {}, language)

    def shows_called(self, name: str, year: str | None, language: str | None = None) -> list[list[Any]] | None:
        """The same for the shows of a name."""
        return self._called("tv", name, {"first_air_date_year": year} if year else {}, language)

    def _called(self, api_kind: str, name: str, year: Mapping[str, str], language: str | None) -> list[list[Any]] | None:
        titled = {"language": language} if language else {}
        key = f"{api_kind}:called-v1{language or ''}:{''.join(year.values())}:{name}"
        return self._searched(api_kind, key, partial(_listed, undated=True), [
            {"query": name, **titled, **only} for only in ((year, {}) if year else ({},))])

    def works_named(self, kind: str, name: str, year: str | None, language: str) -> list[list[Any]] | None:
        """The first works that TMDB finds under a name, as it lists them in a language (see _named_work).

        ``kind`` is "movie" or "series". The answer is None when TMDB could not be asked.
        """
        api_kind = self._kind(kind)
        only = {"primary_release_year" if kind == "movie" else "first_air_date_year": year} if year else {}
        return self._searched(api_kind, f"{api_kind}:named-v1:{language}:{year or ''}:{name}", _named_work, [
            {"query": name, "language": language, **only}])

    def _searched(self, api_kind: str, key: str, listed: Callable[[object], list[Any] | None],
                  queries: Sequence[Mapping[str, str]]) -> list[list[Any]] | None:
        """The first page of works that TMDB has for each query."""
        cached, fresh = self._read_cache(key)
        known = cached.get("found") if cached else None
        if not isinstance(known, list) or any(listed(work) != work for work in known):
            known = None
        if known is not None and fresh:
            self.stats["cacheHits"] += 1
            return known
        self.stats["cacheMisses"] += 1
        found = {}
        for query in queries:
            state, payload = self._request(f"/search/{api_kind}", {"include_adult": "false", **query})
            results = payload.get("results") if state == "ok" else None
            if not isinstance(results, list):
                # An older answer is better than none.
                self.stats["staleFallbacks"] += known is not None
                return known
            found.update((work[0], work) for result in results if (work := listed(result)))
        self._write_cache(key, {"found": list(found.values())}, _spread(NAME_SEARCH_TTL, key))
        return list(found.values())

    def has_poster(self, kind: str, identifier: str, poster: str) -> bool | None:
        """Whether a picture is one of the posters of a work, in any language. None when TMDB could not be asked."""
        key = f"{self._kind(kind)}:poster-v1:{identifier}:{poster}"
        cached, fresh = self._read_cache(key)
        known = cached.get("has") if cached else None
        known = known if isinstance(known, bool) else None
        if known is not None and fresh:
            self.stats["cacheHits"] += 1
            return known
        self.stats["cacheMisses"] += 1
        state, has = self._localized_poster(self._kind(kind), identifier, poster)
        if state != "ok":
            self.stats["staleFallbacks"] += known is not None
            return known
        self._write_cache(key, {"has": has}, _spread(NAME_SEARCH_TTL, key))
        return has

    def film(self, identifier: str) -> dict[str, Any] | None:
        """A film by its ID: its "details" as a lookup returns them, and the "countries" that made it.

        Nothing is in it when TMDB has no such film, and it is None when TMDB could not be asked.
        """
        key = f"movie:film-v1:{identifier}"
        cached, fresh = self._read_cache(key)
        details = _cached_metadata(cached.get("details")) if cached else None
        known = {"details": details, "countries": _strings(cached.get("countries"))} if details else (
            {} if cached == {"gone": True} else None)
        if known is not None and fresh:
            self.stats["cacheHits"] += 1
            return known
        self.stats["cacheMisses"] += 1
        state, payload = self._request(f"/movie/{identifier}", {"append_to_response": "credits,videos"})
        if state == "not_found":
            self._write_cache(key, {"gone": True}, DETAIL_TTL)
            return {}
        if state != "ok" or _identifier(payload.get("id")) != identifier:
            self.stats["staleFallbacks"] += known is not None
            return known
        found = {"details": _metadata(payload, "movie", "matched_search"), "countries": _made_in(payload)}
        self._write_cache(key, found, DETAIL_TTL)
        return found

    def show(self, identifier: str) -> dict[str, Any] | None:
        """A show by its ID: its "details" as a lookup returns them, and how many episodes its "seasons" have.

        Nothing is in it when TMDB has no such show, and it is None when TMDB could not be asked.
        """
        key = f"series:show-v1:{identifier}"
        cached, fresh = self._read_cache(key)
        details = _cached_metadata(cached.get("details")) if cached else None
        known = {"details": details, "seasons": _season_lengths(cached.get("seasons"))} if details else (
            {} if cached == {"gone": True} else None)
        if known is not None and fresh:
            self.stats["cacheHits"] += 1
            return known
        self.stats["cacheMisses"] += 1
        state, payload = self._request(f"/tv/{identifier}", {"append_to_response": "credits,videos"})
        if state == "not_found":
            self._write_cache(key, {"gone": True}, DETAIL_TTL)
            return {}
        if state != "ok" or _identifier(payload.get("id")) != identifier:
            self.stats["staleFallbacks"] += known is not None
            return known
        found = {"details": _metadata(payload, "series", "matched_search"),
                 "seasons": _season_lengths(payload.get("seasons"))}
        self._write_cache(key, dict(found, seasons=[
            {"season_number": season, "episode_count": count} for season, count in found["seasons"].items()]), DETAIL_TTL)
        return found

    def work(self, kind: str, identifier: str) -> dict[str, Any] | None:
        """A film or a show by its ID, with all "names" that TMDB has for it in any language.

        Its "details" are as a lookup returns them, and with them come the "countries" that made it and how many
        episodes its "seasons" have. Nothing is in it when TMDB has no such work, and it is None when TMDB could
        not be asked.
        """
        key = f"{kind}:work-v1:{identifier}"
        cached, fresh = self._read_cache(key)
        known = {} if cached == {"gone": True} else _known_work(cached) if cached else None
        if known is not None and fresh:
            self.stats["cacheHits"] += 1
            return known
        self.stats["cacheMisses"] += 1
        state, payload = self._request(f"/{self._kind(kind)}/{identifier}", {
            "append_to_response": "credits,videos,alternative_titles,translations"})
        if state == "not_found":
            self._write_cache(key, {"gone": True}, _spread(DETAIL_TTL, key))
            return {}
        if state != "ok" or _identifier(payload.get("id")) != identifier:
            self.stats["staleFallbacks"] += known is not None
            return known
        work = {"details": _metadata(payload, kind, "matched_id"), "names": _all_names(payload, kind),
                "countries": _made_in(payload), "seasons": [
                    {"season_number": season, "episode_count": count}
                    for season, count in _season_lengths(payload.get("seasons")).items()]}
        self._write_cache(key, work, _spread(DETAIL_TTL, key))
        return _known_work(work)

    def texts(self, kind: str, identifier: str) -> dict[str, str] | None:
        """What a work is about, in every language that TMDB has a text in. None when TMDB could not be asked."""
        key = f"{kind}:texts-v1:{identifier}"
        cached, fresh = self._read_cache(key)
        known = cached.get("texts") if cached else None
        known = known if isinstance(known, dict) and all(
            _original_language(code) == code and isinstance(text, str) and SHORTEST_TEXT <= len(text) <= 6000
            for code, text in known.items()) else None
        if known is not None and fresh:
            self.stats["cacheHits"] += 1
            return known
        self.stats["cacheMisses"] += 1
        state, payload = self._request(f"/{self._kind(kind)}/{identifier}/translations")
        if state not in ("ok", "not_found"):
            self.stats["staleFallbacks"] += known is not None
            return known
        found = _texts(payload.get("translations")) if state == "ok" else {}
        self._write_cache(key, {"texts": found}, _spread(DETAIL_TTL, key))
        return found

    def episode_minutes(self, identifier: str, season: int) -> dict[int, int] | None:
        """How long the episodes of a season run, by their number, or None when TMDB could not be asked."""
        return self._season(identifier, season, "minutes")

    def episode_days(self, identifier: str, season: int) -> dict[int, str] | None:
        """When the episodes of a season were first shown, by their number, or None when TMDB could not be asked."""
        return self._season(identifier, season, "days")

    def _season(self, identifier: str, season: int, wanted: str) -> dict[int, Any] | None:
        keys = {facts: f"series:episode-{facts}-v1:{identifier}:{season}" for facts in SEASON_FACTS}
        cached, fresh = self._read_cache(keys[wanted])
        known = SEASON_FACTS[wanted][1](cached) if cached else None
        if known is not None and fresh:
            self.stats["cacheHits"] += 1
            return known
        self.stats["cacheMisses"] += 1
        state, payload = self._request(f"/tv/{identifier}/season/{season}")
        if state not in ("ok", "not_found"):
            self.stats["staleFallbacks"] += known is not None
            return known
        found = {}
        for facts, (field, read) in SEASON_FACTS.items():  # One request tells them all.
            found[facts] = read(payload if state == "ok" else {})
            self._write_cache(keys[facts], {"episodes": [
                {"episode_number": number, field: fact} for number, fact in found[facts].items()]}, DETAIL_TTL)
        return found[wanted]

    def trending(self, kind: str) -> dict[str, int]:
        api_kind = self._kind(kind)
        key = f"{kind}:trending:week"
        cached, fresh = self._read_cache(key, MAX_TRENDING_AGE - TRENDING_TTL)
        if not isinstance(cached, dict) or any(_identifier(k) != k or _integer(v, 1, 500) is None for k, v in cached.items()):
            cached, fresh = None, False
        if fresh:
            self.stats["cacheHits"] += 1
            return cached
        self.stats["cacheMisses"] += 1
        ranking: dict[str, int] = {}
        rank = 0
        for page in range(1, 6):
            state, payload = self._request(f"/trending/{api_kind}/week", {"page": page})
            if state != "ok" or payload is None or not isinstance(payload.get("results"), list):
                if cached is not None:
                    self.stats["staleFallbacks"] += 1
                    return cached
                return ranking
            results = payload["results"]
            for item in results[:100]:
                rank += 1
                identifier = _identifier(item.get("id")) if isinstance(item, dict) else None
                if identifier and identifier not in ranking:
                    ranking[identifier] = rank
            total_pages = _integer(payload.get("total_pages", 1), 0, 1_000_000)
            if not results or total_pages is not None and page >= total_pages:
                break
        self._write_cache(key, ranking, TRENDING_TTL)
        return ranking
