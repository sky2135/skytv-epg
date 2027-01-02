#!/usr/bin/env python3
"""Trial: what a store that also has the pages of the best known works finds in a list that nobody has seen.

    python scripts/trial_known_pages.py <folder> <questions a second> <minutes> [<servers>]
"""
import base64, collections, concurrent.futures as cf, contextlib, json, lzma, os, pathlib, random, sqlite3, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import known_works
import title_search
import title_store
import trial_known_works as T

folder, rate, minutes = pathlib.Path(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3])
SERVERS = sys.argv[4].split(",") if len(sys.argv) > 4 else T.SERVERS


def main():
    (folder / "pub").mkdir(parents=True, exist_ok=True)
    index = T.download(folder / "pub")
    place = folder / "known.sqlite3"
    started = time.monotonic()
    with contextlib.closing(sqlite3.connect(place)) as known, contextlib.closing(title_search.Clients(
            folder / "none", os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", ""), per_second=rate, minutes=minutes)) as tmdb:
        known.executescript(known_works._SCHEMA)
        told = known_works.collect(known, tmdb, int(time.time()))
        print("COUNT collected", dict(told), "questions", tmdb.questions(), "in", round(time.monotonic() - started), "s;", place.stat().st_size, "bytes", flush=True)
        for kind in ("movie", "series"):
            print("COUNT", kind, known.execute("SELECT count(*), count(facts), min(CASE WHEN facts IS NOT NULL THEN votes END) FROM works WHERE kind = ?", (kind,)).fetchone(), flush=True)
    rows, results = [], {}
    for mode in ("before", "with"):
        places = {}
        for server in SERVERS:
            without = folder / f"without_{server}"
            without.mkdir(exist_ok=True)
            for path in (folder / "pub").iterdir():
                if path.name != "index.json" and not (without / path.name).exists():
                    os.link(path, without / path.name)
            (without / "index.json").write_text(json.dumps({**index, "servers": [s for s in index["servers"] if s["serverId"] != server]}))
            places[server] = folder / (f"store_{server}.sqlite3" if mode == "with" else f"plain_{server}.sqlite3")
            begun = time.monotonic()
            title_store.build([without], places[server], known=place if mode == "with" else None)
            print("store", mode, server, round(time.monotonic() - begun), "s", places[server].stat().st_size, "bytes", flush=True)
        with cf.ProcessPoolExecutor(3) as pool:
            for server, kind, count, counts, others, seconds in pool.map(T.measure, [(folder, server, kind, places[server]) for server in SERVERS for kind in ("movie", "series")]):
                total = collections.Counter()
                for (_how, result), number in counts.items():
                    total[result] += number
                published = total["right"] + total["other"] + total["known"]
                print("COUNT", mode, server, kind, count, dict(total), f"right {100 * total['right'] / published:.1f} % of the published, other {100 * total['other'] / max(1, total['right'] + total['other']):.2f} %",
                      {" ".join(k): v for k, v in counts.items()}, seconds, "s", flush=True)
                results[mode, server, kind] = others
    for (mode, server, kind), others in results.items():
        if mode == "with":
            old = {tuple(one[2:9]) for one in results["before", server, kind]}
            more = [one for one in others if tuple(one[2:9]) not in old]
            print("COUNT", server, kind, "other or new only with the known works", len(more))
            random.Random(1).shuffle(more)
            rows += more[:400]
    packed = base64.b64encode(lzma.compress(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), preset=9)).decode()
    pieces = [packed[i:i + 8000] for i in range(0, len(packed), 8000)]
    for number, piece in enumerate(pieces):
        print(f"PACKED {number} {len(pieces)} {piece}")


if __name__ == "__main__":
    main()
