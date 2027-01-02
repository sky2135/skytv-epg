#!/usr/bin/env python3
"""Trial: a published list as if nobody had seen it, with the other two as the store and TMDB for the rest.

    python scripts/trial_whole_list.py <folder> <server> unseen|own <questions a second> <minutes> [<share of the open titles to ask for>]

"own" asks only about titles that were published without a work, with all three lists as the store.
"""
import base64, collections, concurrent.futures as cf, gzip, http.client, json, lzma, os, pathlib, random, sys, time, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import playlist_titles as P
import title_search
import title_store

BASE = "https://sky2135.github.io/skytv-epg/skytvplayer/"
work, server, mode, rate, minutes = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3], float(sys.argv[4]), float(sys.argv[5])
pub = work / "pub"
pub.mkdir(parents=True, exist_ok=True)


def get(name):
    path = pub / name
    for attempt in range(4):
        if path.exists() and path.stat().st_size:
            return path
        try:
            with urllib.request.urlopen(BASE + name, timeout=120) as answer:
                path.write_bytes(answer.read())
        except (OSError, http.client.HTTPException):
            time.sleep(3)
    raise SystemExit(f"{name} can't be read.")


index = json.loads(get("index.json").read_bytes())
shards = {(s["serverId"], kind): [x["file"] for x in json.loads(get(s[plural]["file"]).read_bytes())["shards"]]
          for s in index["servers"] for plural, kind in (("movies", "movie"), ("series", "series"))}
with cf.ThreadPoolExecutor(8) as pool:
    list(pool.map(get, [name for names in shards.values() for name in names]))
left_out = server if mode == "unseen" else ""
known = work / f"without_{left_out}"
known.mkdir(exist_ok=True)
for path in pub.iterdir():
    if path.name != "index.json" and not (known / path.name).exists():
        os.link(path, known / path.name)
(known / "index.json").write_text(json.dumps({**index, "servers": [s for s in index["servers"] if s["serverId"] != left_out]}))
place = work / f"store_{left_out}.sqlite3"
if not place.exists():
    title_store.build([known], place)


def rows(name):
    return json.loads(gzip.decompress((pub / name).read_bytes()))["items"]


said, published, details = {}, {}, {}
for kind, number, folder_id in (("movie", "stream_id", "movie"), ("series", "series_id", "series")):
    titles = [row for name in shards[server, kind] for row in rows(name)]
    folders = {name: str(i) for i, name in enumerate(dict.fromkeys((row.get("category") or {}).get("name") or "" for row in titles), 1)}
    said[kind] = json.dumps([{number: row["id"], "name": row["title"], "category_id": folders[(row.get("category") or {}).get("name") or ""]}
                             for row in titles]).encode(), json.dumps([{"category_id": i, "category_name": name} for name, i in folders.items()]).encode()
    published.update(((kind, str(row["id"])), row["tmdbId"]) for row in titles)
    if kind == "series":
        for row in titles:
            seasons = collections.defaultdict(list)
            for episode in row.get("episodes") or [{"id": f"{row['id']}-{n}", "title": "", "seasonNumber": 1, "episodeNumber": n}
                                                   for n in range(1, (row.get("serverEpisodeCount") or row.get("availableEpisodeCount") or 0) + 1)]:
                seasons[str(episode["seasonNumber"])].append({"id": str(episode["id"]), "title": episode["title"], "season": episode["seasonNumber"],
                                                              "episode_num": episode["episodeNumber"]})
            if seasons:
                details[str(row["id"])] = {"episodes": dict(seasons)}
store = title_store.Store.open(place)
started = time.monotonic()
listed = P.read_server(*said["movie"], *said["series"], details=details, store=store)
print("read", round(time.monotonic() - started), "s;", len(listed.movies), "movies,", len(listed.shows), "shows", flush=True)
tmdb = title_search.Clients(work / "cache", os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", ""), per_second=rate, minutes=minutes)
lists = (("movie", listed.movies), ("series", listed.shows))
share, skipped, search = float(sys.argv[6]) if len(sys.argv) > 6 else 1, set(), title_search.search


def only_some(asked, kind, *more):
    """The answers for titles picked at random."""
    picked = [one for one in asked if random.random() < share]
    skipped.update({id(title.reading) for title, _spoken in asked} - {id(title.reading) for title, _spoken in picked})
    answers = {id(title.reading): answer for (title, _spoken), answer in zip(picked, search(picked, kind, *more))}
    return [answers.get(id(title.reading)) for title, _spoken in asked]


if mode == "unseen":
    random.seed(1)
    title_search.search = only_some
    told = P.make(listed, store, work / f"out_{server}", tmdb=tmdb)
    print(json.dumps(told, ensure_ascii=False), flush=True)
else:
    def only_unpublished(asked, kind, *more):
        """Published works are in the store already, and the question here is what TMDB says about the others."""
        wanted = [(title, spoken) for title, spoken in asked if id(title.reading) in unknown]
        answers = {id(title.reading): answer for (title, _spoken), answer in zip(wanted, search(wanted, kind, *more))}
        return [answers.get(id(title.reading)) for title, _spoken in asked]

    title_search.search = only_unpublished
    for kind, items in lists:
        unknown = {id(item.reading) for item in items if not published[kind, item.item_id]}
        P.identify(items, kind, store, tmdb)
stats = collections.Counter()
for client in tmdb._all:
    stats.update({name: count for name, count in client.stats.items() if isinstance(count, int) and count})
counts, answers = collections.Counter(), []
for kind, items in lists:
    for item in items:
        right, found = published[kind, item.item_id], item.found
        way = "not asked" if found is None and id(item.reading) in skipped else "nothing" if found is None else "tmdb" if item.told or found.how == "search" else "store"
        counts[kind, way, "unpublished" if not right else "" if not found else "right" if found.work.tmdb_id == right else "other"] += 1
        if way == "tmdb" or mode == "unseen" and way == "nothing" and right:
            answers.append([kind, item.item_id] if found is None else [
                kind, item.item_id, *found.work[:4], found.work.episodes, (item.told or {}).get("originalTitle"), (item.told or {}).get("runtimeMinutes"),
                (item.told or {}).get("overview", "") and item.told["overview"][:90], sorted(found.work.stations)[:2]])
print(json.dumps({"questions": tmdb.questions(), "withoutAnswer": tmdb.without_answer, "seconds": round(time.monotonic() - started), **stats}))
for name, count in sorted(counts.items()):
    print("COUNT", *name, count)
packed = base64.b64encode(lzma.compress(json.dumps(answers, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), preset=9)).decode()
pieces = [packed[i:i + 8000] for i in range(0, len(packed), 8000)]
for number, piece in enumerate(pieces):
    print(f"PACKED {number} {len(pieces)} {piece}")
