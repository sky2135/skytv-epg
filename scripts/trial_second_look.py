#!/usr/bin/env python3
"""Trial: what the search says about titles whose work our own lookup chose.

    python scripts/trial_second_look.py <folder with pub/ and store_.sqlite3> <questions a second> <minutes> <movies>
"""
import base64, collections, concurrent.futures as cf, gzip, json, lzma, os, pathlib, random, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import title_search as S
import title_store
import vod_last_publish
from title_reading import Habits, read
from title_store import Title, Usual, groups, key, work_of

work, rate, minutes, movies = pathlib.Path(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4])
pub = work / "pub"
index = json.loads((pub / "index.json").read_bytes())
store = title_store.Store.open(work / "store_.sqlite3")
tmdb = S.Clients(work / "cache", os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", ""), per_second=rate, minutes=minutes)
rows, counts = [], collections.Counter()
for kind, plural in (("series", "series"), ("movie", "movies")):
    started, asked = time.monotonic(), []
    for server in index["servers"]:
        manifest = json.loads((pub / server[plural]["file"]).read_bytes())
        items = [item for shard in manifest["shards"] for item in json.loads(gzip.decompress((pub / shard["file"]).read_bytes()))["items"]]
        habits, usual, own = Habits([item["title"] for item in items]), Usual(), []
        for item in items:
            details = vod_last_publish.details(item)
            if not item["tmdbId"] or not details:
                continue
            title = Title(read(item["title"], habits, kind=kind), (item.get("category") or {}).get("name") or "", None, None,
                          item.get("serverEpisodeCount") or item.get("availableEpisodeCount") or 0 if kind == "series" else 0)
            usual.add(groups(title), work_of(details))
            if item["metadataMatch"] == "matched_search" and not title.reading.is_part:
                own.append((item, title, usual))
        asked += own
    random.Random(1).shuffle(asked)
    if kind == "movie":
        asked = asked[:movies]
    else:  # A show with as many episodes as the list has is hardly another one, so a part of those is enough.
        same = [one for one in asked if one[1].episodes == one[0]["episodeCount"] and one[1].episodes >= 7]
        asked = [one for one in asked if not (one[1].episodes == one[0]["episodeCount"] and one[1].episodes >= 7)] + same[:800]
    named = store.named(kind, {key(name) for _item, title, _usual in asked for name in title_store._names(title)})
    works = store.works(kind)

    def look(one):
        item, title, usual = one
        search = S._Search(title, kind, item.get("language"), named, works, usual, tmdb.mine())
        try:
            search.answer()
        except S.Unanswered:
            return None
        return [(round(chance, 4), candidate) for chance, candidate in search._chances()]

    print(kind, len(asked), "titles to ask for", flush=True)
    with cf.ThreadPoolExecutor(S.TOGETHER) as pool:
        for (item, title, _usual), chances in zip(asked, pool.map(look, asked)):
            if chances is None:
                counts[kind, "no answer"] += 1
                continue
            own = next((chance for chance, candidate in chances if candidate.work.tmdb_id == item["tmdbId"]), None)
            best = next(((chance, candidate) for chance, candidate in chances if candidate.work.tmdb_id != item["tmdbId"]), None)
            counts[kind, "only the published" if best is None else "other is likelier" if best[0] > (own or 0) else "published is likelier"] += 1
            counts[kind, "published has none of its names"] += own is None
            if best:
                rows.append([kind, item["contentId"], [
                    [*candidate.work[:4], candidate.work.episodes, sorted(candidate.work.stations)[:3], round(chance, 3), candidate.is_known,
                     (candidate.facts or {}).get("originalTitle"), ((candidate.facts or {}).get("overview") or "")[:60]]
                    for chance, candidate in chances if chance > 0.0005 or candidate.work.tmdb_id == item["tmdbId"]]])
    print(kind, round(time.monotonic() - started), "s", tmdb.questions(), "questions so far,", tmdb.without_answer, flush=True)
for name, count in sorted(counts.items()):
    print("COUNT", *name, count)
packed = base64.b64encode(lzma.compress(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), preset=9)).decode()
pieces = [packed[i:i + 8000] for i in range(0, len(packed), 8000)]
for number, piece in enumerate(pieces):
    print(f"PACKED {number} {len(pieces)} {piece}")
