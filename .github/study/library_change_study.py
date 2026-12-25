"""How much of the movie and show lists differs between publishes. Prints counts only."""
import collections, concurrent.futures as cf, gzip, hashlib, json, math, sys, time
from pathlib import Path

MOVIE = ("id title category adult languages language tmdbId containerExtension releaseDate addedAt originalLanguage genres "
         "service overview popularity rating artwork cast directors directorPeople creditsCheckedAt castComplete "
         "directorsComplete castBillingOrderComplete").split()
SERIES = ("id title category adult languages language tmdbId releaseDate addedAt originalLanguage genres service overview "
          "popularity rating artwork latestEpisodeAddedAt providerLastModified lastAirDate originalPlatforms "
          "availableEpisodeCount").split()
dumps = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

def lean(item, kind):
    out = {k: item[k] for k in (MOVIE if kind == "movies" else SERIES) if item.get(k) not in (None, [], "")}
    if len(out.get("overview", "")) > 2048: out["overview"] = out["overview"][:2048]
    return out

def coarse(item):
    out = dict(item)
    p = out.get("popularity")
    if p: out["popularity"] = float(f"{p:.1e}")
    r = out.get("rating")
    if r: out["rating"] = round(r, 1)
    return out

def read(args):
    path, kind = args
    raw = json.loads(gzip.open(path).read())["items"]
    rows = []
    for it in raw:
        full = {k: v for k, v in it.items() if k not in ("episodeInventoryCheckedAt",)}
        rows.append((it["id"], hashlib.sha1(dumps(full).encode()).hexdigest(), lean(it, kind)))
    return rows

def load(root):
    index = json.loads((root / "index.json").read_text()); out = {}
    with cf.ProcessPoolExecutor() as pool:
        for s in index["servers"]:
            for kind in ("movies", "series"):
                m = json.loads((root / s[kind]["file"]).read_text())
                rows = [r for part in pool.map(read, [(root / x["file"], kind) for x in m["shards"]], chunksize=4) for r in part]
                out[s["serverId"], kind] = ({i: f for i, f, _ in rows}, {i: l for i, _, l in rows})
    return index["generatedAt"], out

def bits(identifier): return format(int(hashlib.sha256(identifier.encode()).hexdigest()[:8], 16), "032b")

def slots(items, cap):
    groups = collections.defaultdict(list)
    for i, it in items.items(): groups[it["category"]["id"] or ""].append((bits(i), i))
    out = {}
    def cut(cat, prefix, rows):
        if len(rows) <= cap: out[f"{cat}/{prefix}"] = [i for _, i in sorted(rows)]; return
        for bit in "01": 
            part = [r for r in rows if r[0][len(prefix)] == bit]
            if part: cut(cat, prefix + bit, part)
    for cat, rows in groups.items(): cut(cat, "", rows)
    return out

def pack(items, ids): return gzip.compress(("[" + ",".join(dumps(items[i]) for i in ids) + "]").encode(), 6, mtime=0)

def files(args):
    items, cap = args
    return {slot: (hashlib.sha1(data := pack(items, ids)).hexdigest(), len(data)) for slot, ids in slots(items, cap).items()}

def main():
    roots = [Path(p) for p in sys.argv[1:]]
    previous = None
    for root in roots:
        started = time.time(); when, now = load(root)
        print(f"\n===== {when} read in {time.time()-started:.0f}s", flush=True)
        if previous:
            for key, (full, items) in now.items():
                ofull, old = previous[1][key]
                both = old.keys() & items.keys()
                added, gone = items.keys() - old.keys(), old.keys() - items.keys()
                changed = [i for i in both if items[i] != old[i]]
                fields = collections.Counter(k for i in changed for k in items[i].keys() | old[i].keys() if items[i].get(k) != old[i].get(k))
                rough = [i for i in both if coarse(items[i]) != coarse(old[i])]
                only = collections.Counter("+".join(sorted(k for k in items[i].keys() | old[i].keys() if items[i].get(k) != old[i].get(k))) for i in changed)
                print(f"{key[0]} {key[1]}: {len(items)} titles, added {len(added)}, gone {len(gone)}, whole record changed {sum(full[i]!=ofull[i] for i in both)}, "
                      f"what the app keeps changed {len(changed)}, with rounded numbers {len(rough)}; changed file {len(pack(items, sorted(changed)+sorted(added)))//1000} KB")
                print("   fields", fields.most_common(14)); print("   together", only.most_common(6))
                if key[0] == "server_2":
                    a, b = {i: coarse(x) for i, x in old.items()}, {i: coarse(x) for i, x in items.items()}
                    with cf.ProcessPoolExecutor(4) as pool:
                        jobs = [(x, cap) for cap in (500, 200, 60) for x in (a, b)]
                        res = list(pool.map(files, jobs))
                    for n, cap in enumerate((500, 200, 60)):
                        fa, fb = res[2*n], res[2*n+1]; diff = [s for s in fb if fa.get(s, ("",))[0] != fb[s][0]]
                        print(f"   at most {cap}: {len(fb)} files {sum(x[1] for x in fb.values())/1e6:.1f} MB; to fetch {len(diff)} files {sum(fb[s][1] for s in diff)/1e6:.1f} MB")
        previous = (when, now)
if __name__ == "__main__":
    main()
