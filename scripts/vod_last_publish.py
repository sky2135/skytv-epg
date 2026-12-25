"""What the last publish knew of titles that wait for a new lookup.

The details of a title (picture, story, rating, cast) are stored under its name,
year, TMDB ID and picture. When a provider sends another picture or none, nothing
is stored under what it sends now, and the title waits: a build looks up a few
hundred. On 25 December 2026 server 1 did that with 11,610 movies in one night.

The same record under the same name is the title it was yesterday, so it keeps
what the last publish said of it until its own lookup comes, unless the ID or the
picture it comes with now belongs to another work. That lookup decides, with one
exception. A title which only its picture had identified keeps its details while
it comes without a picture: no lookup can find then what the picture had proved.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import Any, NamedTuple

try:
    from .vod_services import validate_title_service
    from .vod_tmdb import _cached_metadata, _empty
except ImportError:
    from vod_services import validate_title_service
    from vod_tmdb import _cached_metadata, _empty


class Waiting(NamedTuple):
    """A title as the provider sends it now."""
    title: str
    tmdb_id: str | None = None
    picture: str | None = None  # when it is an official one
    looked_up: bool = False  # and not found, without a picture


def details(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """The details of a published movie or show, as a lookup returns them."""
    artwork = item.get("artwork") or {}
    known = _cached_metadata({
        **{field: item.get(field) for field in _empty(None)},
        "matchStatus": item.get("metadataMatch"), "rejectedIdentity": False, "serviceEvidence": None,
        "posterUrl": artwork.get("posterUrl"), "backdropUrl": artwork.get("backdropUrl")})
    if known is None or not known["matchStatus"].startswith("matched_"):
        return None
    # The service is published, but not what it was read from.
    service = item.get("service")
    return {**known, "service": service if service and validate_title_service(service) else None}


def keep(waiting: Mapping[str, Waiting], published: Iterable[Mapping[str, Any]],
         pictures: Mapping[str, Collection[str]]) -> dict[str, dict[str, Any]]:
    """The details to use, by content ID, for [waiting] titles which the last publish had identified.

    [pictures] tells to which works an official picture belongs, as far as today's lists prove it.
    """
    kept = {}
    for item in published:
        title, work = waiting.get(item["contentId"]), item.get("tmdbId")
        if title is None or title.title != item["title"]:
            continue  # A provider gives the number of a title that left to another one.
        if title.looked_up and item.get("metadataMatch") != "matched_poster":
            continue
        shown = pictures.get(title.picture or "")
        if title.tmdb_id not in (None, work) or shown and work not in shown:
            continue
        known = details(item)
        if known is not None:
            kept[item["contentId"]] = known
    return kept
