#!/usr/bin/env python3
"""Trial: a store that also has TMDB's lists of the works that people know, in the languages of lists.

    python scripts/trial_known_works.py <folder> <questions a second> <minutes> <languages: en,de:20,...>
"""
import base64, collections, concurrent.futures as cf, gzip, http.client, json, lzma, os, pathlib, random, shutil, sqlite3, sys, time, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import title_reading
import title_search
import title_store as TS
import vod_last_publish
import vod_tmdb

BASE = "https://sky2135.github.io/skytv-epg/skytvplayer/"
SERVERS = ("server_1", "server_2", "server_3")
LAST = 2027


def listed(value):
    """[ID, title, original title, date, votes, language, is a documentary, poster, has a text]"""
    if isinstance(value, dict):
        row = vod_tmdb._listed(value, undated=True)
        language = vod_tmdb._original_language(value.get("original_language"))
        return [*row, language, 99 in (value.get("genre_ids") or ()), value.get("poster_path") or "", bool(value.get("overview"))] if row and language else None
    return value if isinstance(value, list) and len(value) == 9 else None


def ask(tmdb, kind, language, least, years):
    """All works of some years that so many people voted for, as a list in this language calls them."""
    client, (first, last) = tmdb.mine(), years
    api, field = ("movie", "primary_release_date") if kind == "movie" else ("tv", "first_air_date")
    return client._all(api, f"{api}:known-v1:{language}:{first}:{last}:{least}", "works", listed, {
        "language": language, f"{field}.gte": f"{first}-01-01", f"{field}.lte": f"{last}-12-31", "vote_count.gte": least,
        "sort_by": "vote_count.desc"}, 30 * 86400)


def download(pub):
    def get(name):
        path = pub / name
        for _attempt in range(4):
            if path.exists() and path.stat().st_size:
                return path
            try:
                with urllib.request.urlopen(BASE + name, timeout=120) as answer:
                    path.write_bytes(answer.read())
            except (OSError, http.client.HTTPException):
                time.sleep(3)
        raise SystemExit(f"{name} can't be read.")
    index = json.loads(get("index.json").read_bytes())
    names = [x["file"] for s in index["servers"] for plural in ("movies", "series") for x in json.loads(get(s[plural]["file"]).read_bytes())["shards"]]
    with cf.ThreadPoolExecutor(8) as pool:
        list(pool.map(get, names))
    return index


def titles_of(pub, index, server, kind):
    plural = "movies" if kind == "movie" else "series"
    manifest = json.loads((pub / next(s for s in index["servers"] if s["serverId"] == server)[plural]["file"]).read_bytes())
    items = [item for shard in manifest["shards"] for item in json.loads(gzip.decompress((pub / shard["file"]).read_bytes()))["items"]]
    habits = title_reading.Habits([item["title"] for item in items])
    return [(item["tmdbId"], item["title"], TS.Title(title_reading.read(item["title"], habits, kind=kind), (item.get("category") or {}).get("name") or "", None, None,
                                                     item.get("serverEpisodeCount") or item.get("availableEpisodeCount") or 0 if kind == "series" else 0))
            for item in items]


def measure(job):
    folder, server, kind, place = job
    index = json.loads((folder / "pub" / "index.json").read_bytes())
    titles = titles_of(folder / "pub", index, server, kind)
    store = TS.Store.open(place)
    started = time.monotonic()
    found = TS.identify([title for _right, _name, title in titles], kind, store)
    counts, others = collections.Counter(), []
    for (right, name, title), answer in zip(titles, found):
        if answer is None:
            counts["nothing", "known" if right else "unpublished"] += 1
            continue
        result = "new" if not right else "right" if answer.work.tmdb_id == right else "other"
        counts[answer.how, result] += 1
        if result != "right":
            others.append([server, kind, name, title.folder, title.episodes, right, answer.how, *answer.work[:4], answer.work.episodes])
    return server, kind, len(titles), counts, others, round(time.monotonic() - started, 1)


def main():
    folder, rate, minutes = pathlib.Path(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3])
    asked = [(language, int(least or 5)) for language, _colon, least in (one.partition(":") for one in sys.argv[4].split(","))]
    (folder / "pub").mkdir(parents=True, exist_ok=True)
    index = download(folder / "pub")
    for server in SERVERS:
        known = folder / f"without_{server}"
        known.mkdir(exist_ok=True)
        for path in (folder / "pub").iterdir():
            if path.name != "index.json" and not (known / path.name).exists():
                os.link(path, known / path.name)
        (known / "index.json").write_text(json.dumps({**index, "servers": [s for s in index["servers"] if s["serverId"] != server]}))
        if not (folder / f"store_{server}.sqlite3").exists():
            TS.build([known], folder / f"store_{server}.sqlite3")
    print("stores made", flush=True)
    started = time.monotonic()
    tmdb = title_search.Clients(folder / "cache", os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", ""), per_second=rate, minutes=minutes)
    spans = [(1870, 1939), (1940, 1949), (1950, 1959), *((y, y + 4) for y in range(1960, 1980, 5)), *((y, y + 1) for y in range(1980, 2000, 2)),
             *((y, y) for y in range(2000, LAST + 1))]
    works, names, seen = {"movie": {}, "series": {}}, {"movie": collections.defaultdict(set), "series": collections.defaultdict(set)}, collections.Counter()
    jobs = [(kind, language, least, span) for language, least in asked for kind in ("movie", "series") for span in spans]
    with cf.ThreadPoolExecutor(title_search.TOGETHER) as pool:
        for (kind, language, least, span), rows in zip(jobs, pool.map(lambda job: ask(tmdb, *job), jobs)):
            if rows is None:
                seen[kind, language, "no answer"] += 1
                continue
            seen[kind, language, "works"] += len(rows)
            for number, title, original, date, votes, spoken, is_documentary, _poster, _text in rows:
                works[kind].setdefault(number, TS.Work(number, date[:4] or None, votes, spoken, False, 0, is_documentary))
                for name in (title, original):
                    if spelled := TS.key(name):
                        names[kind][spelled, number].add(TS.article(name))
            if span[0] == LAST:
                print(language, kind, round(time.monotonic() - started), "s", tmdb.questions(), "questions", {k[2]: v for k, v in seen.items() if k[:2] == (kind, language)}, flush=True)
    print("asked", tmdb.questions(), "questions in", round(time.monotonic() - started), "s;", {k: (len(works[k]), len(names[k])) for k in works}, flush=True)
    rows, results = [], {}
    for mode in ("before", "with"):
        places = {}
        for server in SERVERS:
            places[server] = folder / f"store_{server}.sqlite3"
            if mode == "with":
                made = shutil.copy(places[server], folder / f"with_{server}.sqlite3")
                with sqlite3.connect(made) as connection:
                    for kind in works:
                        have = {number for number, in connection.execute("SELECT tmdb_id FROM works WHERE kind = ?", (kind,))}
                        connection.executemany("INSERT OR IGNORE INTO works VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                            (kind, *work[:7], "") for number, work in works[kind].items() if number not in have))
                        TS.add_names(connection, kind, names[kind])
                connection.close()
                places[server] = made
        with cf.ProcessPoolExecutor(4) as pool:
            for server, kind, count, counts, others, seconds in pool.map(measure, [(folder, server, kind, places[server]) for server in SERVERS for kind in works]):
                total = collections.Counter()
                for (_how, result), number in counts.items():
                    total[result] += number
                known = total["right"] + total["other"] + total["known"]
                print("COUNT", mode, server, kind, count, dict(total), f"right {100 * total['right'] / known:.1f} % of the published, other {100 * total['other'] / max(1, total['right'] + total['other']):.2f} %",
                      {" ".join(k): v for k, v in counts.items()}, seconds, "s", flush=True)
                results[mode, server, kind] = others
    for (mode, server, kind), others in results.items():
        if mode == "with":
            old = {tuple(one[2:9]) for one in results["before", server, kind]}
            more = [one for one in others if tuple(one[2:9]) not in old]
            print("COUNT", server, kind, "other or new only with the lists", len(more))
            random.Random(1).shuffle(more)
            rows += more[:400]
    packed = base64.b64encode(lzma.compress(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), preset=9)).decode()
    pieces = [packed[i:i + 8000] for i in range(0, len(packed), 8000)]
    for number, piece in enumerate(pieces):
        print(f"PACKED {number} {len(pieces)} {piece}")


if __name__ == "__main__":
    main()
