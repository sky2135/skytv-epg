#!/usr/bin/env python3
"""Trial: the builder's step for open titles on the published lists of all three servers.

    python scripts/trial_open_titles.py <folder with pub/> [minutes for each kind]
"""
import base64, collections, gzip, json, lzma, os, pathlib, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_skytvplayer_catalog as app
import title_reading
import title_search
import trial_known_works
import vod_last_publish
import vod_open_titles
import vod_title_names
import vod_tmdb
from category_language import CategoryLanguageResolver
from vod_poster_index import poster_identity
from vod_show_episodes import Episodes

work = pathlib.Path(sys.argv[1])
vod_open_titles.MINUTES = float(sys.argv[2]) if len(sys.argv) > 2 else vod_open_titles.MINUTES
pub = work / "pub"
pub.mkdir(parents=True, exist_ok=True)
trial_known_works.download(pub)
index = json.loads((pub / "index.json").read_bytes())
resolver = CategoryLanguageResolver()


def language(folder):
    said = resolver.resolve(folder) or resolver.named(folder)
    return said.codes[0] if said and len(said.codes) == 1 else None


def titles_of(kind):
    for server in index["servers"]:
        manifest = json.loads((pub / server["movies" if kind == "movie" else "series"]["file"]).read_bytes())
        for shard in manifest["shards"]:
            for item in json.loads(gzip.decompress((pub / shard["file"]).read_bytes()))["items"]:
                folder = item.get("category") or {}
                reading = title_reading.read(item["title"], kind=kind)
                count = item.get("serverEpisodeCount") or item.get("availableEpisodeCount") or 0
                seasons = collections.Counter(row["seasonNumber"] for row in item.get("episodes") or ()) or ({1: count} if count else {})
                details = vod_last_publish.details(item) or {**vod_tmdb._empty(None), "ofShow": None}
                yield vod_title_names.Title(
                    item["contentId"], f"{server['serverId']}:{folder.get('id')}", item["title"], reading.name,
                    reading.year or (item.get("releaseDate") or "")[:4] * (not item["tmdbId"]) or None, details, None,  # the server's own date
                    Episodes(dict(seasons), None) if kind == "series" else None, poster_identity(item), item.get("overview") or "",
                    language(folder.get("name") or ""), item.get("addedAt"), None, True, item.get("adult") is True)


client = vod_tmdb.TmdbClient(work / "cache", os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", ""), max_requests=8000,
                             session=app._PacedTmdbSession(app._TmdbPacer(), time.monotonic() + 7200), max_elapsed_seconds=300)
rows = []
for kind in ("series", "movie"):
    started = time.monotonic()
    titles = list(titles_of(kind))
    print(kind, len(titles), "titles read in", round(time.monotonic() - started), "s", flush=True)
    started, asked = time.monotonic(), []
    find = vod_open_titles.find

    def seen(*given):
        begun = time.monotonic()
        found = find(*given)
        print(kind, "found", len(found), "in", round(time.monotonic() - begun), "s", flush=True)
        asked.extend(found)
        return found

    vod_open_titles.find = seen
    settled = vod_title_names.settle(kind, titles, client)
    vod_open_titles.find = find
    print(kind, "settled", len(settled), "in", round(time.monotonic() - started), "s; questions so far", client.stats["requests"], flush=True)
    by_search = {title.content_id: details for title, details, _part in asked}
    before = {title.content_id for title, _details, _part in asked if title.details.get("tmdbId")}
    for content_id in {**by_search, **settled}:
        details = settled.get(content_id) or {}
        known = by_search.get(content_id) or details
        rows.append([content_id, "search" if content_id in by_search else "names", ("instead" if content_id in before else "id") if details.get("tmdbId") else "ofShow" if details else "refused",
                     *(known.get(name) for name in ("tmdbId", "originalTitle", "releaseDate", "originalLanguage", "voteCount", "runtimeMinutes",
                                                    "episodeCount")), (known.get("overview") or "")[:90],
                     [one.get("name") for one in known.get("originalPlatforms") or ()][:2]])
print(json.dumps({name: count for name, count in client.stats.items() if count}))
print("COUNT", collections.Counter((row[0].split(":")[1], row[1], row[2]) for row in rows))
packed = base64.b64encode(lzma.compress(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), preset=9)).decode()
pieces = [packed[i:i + 8000] for i in range(0, len(packed), 8000)]
for number, piece in enumerate(pieces):
    print(f"PACKED {number} {len(pieces)} {piece}")
