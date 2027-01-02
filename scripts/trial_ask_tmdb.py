#!/usr/bin/env python3
"""Ask TMDB for a sample of published titles and print the answers packed, to work out rules for them elsewhere."""
import base64, collections, json, lzma, os, pathlib, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_skytvplayer_catalog as app_catalog
import title_store
import vod_tmdb

rows = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
rate, workers, seconds = float(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
pacer, local, clients = app_catalog._TmdbPacer(rate), threading.local(), []
deadline = time.monotonic() + seconds
cache = pathlib.Path(tempfile.mkdtemp())
lock = threading.Lock()


def client():
    if not hasattr(local, "client"):
        session = app_catalog._PacedTmdbSession(pacer, deadline)
        local.client = vod_tmdb.TmdbClient(cache, os.environ.get("TMDB_READ_ACCESS_TOKEN", ""), os.environ.get("TMDB_API_KEY", ""),
                                           1_000_000, session=session, max_elapsed_seconds=seconds)
        with lock:
            clients.append(local.client)
    return local.client


details, days = {}, {}


def ask(row):
    kind, language, key = row["kind"], row["language"], title_store.key
    answers, wanted = [], {}
    for name, year in row["ask"]:
        for only in dict.fromkeys((year, None)):
            works = client().works_named(kind, name, only, language)
            if works is None:
                answers.append([name, only, None])
                continue
            answers.append([name, only, [[w[0], w[1], w[2], w[3], w[4], w[5], w[6]] for w in works]])
            same = sorted((w for w in works if key(name) in (key(w[1]), key(w[2]))), key=lambda w: -w[4])[:8]
            near = [w for w in works if not year or w[3] and abs(int(w[3][:4]) - int(year)) <= 1][:3]
            for w in (*same, *near):
                wanted[w[0]] = wanted.get(w[0]) or bool(kind == "movie" and year and w[3] and w[3][:4] != year and abs(int(w[3][:4]) - int(year)) <= 2)
    for number, other_year in wanted.items():
        if (kind, number) not in details:
            work = client().work(kind, number)
            facts = work and work.get("details")
            details[kind, number] = None if work is None else {} if not facts else {
                "names": work["names"], "countries": work["countries"], "date": facts["releaseDate"], "votes": facts["voteCount"],
                "language": facts["originalLanguage"], "adult": facts["adult"], "episodes": facts["episodeCount"], "seasons": work["seasons"],
                "stations": [s["name"] for s in facts["originalPlatforms"]] if facts.get("originalPlatforms") else [], "genres": facts["genres"],
                "minutes": facts["runtimeMinutes"], "popularity": facts["popularity"], "original": facts["originalTitle"],
                "cast": [p["name"] for p in facts["cast"][:3]], "about": (facts["overview"] or "")[:160]}
        if other_year and number not in days:
            days[number] = client().first_public_days(number)
    return answers


started = time.monotonic()
with ThreadPoolExecutor(workers) as pool:
    answers = list(pool.map(ask, rows))
stats = collections.Counter()
for one in clients:
    stats.update({name: count for name, count in one.stats.items() if isinstance(count, int)})
print(json.dumps({"rows": len(rows), "seconds": round(time.monotonic() - started), "details": len(details), "days": len(days),
                  "unanswered": sum(works is None for a in answers for *_rest, works in a), **{k: v for k, v in stats.items() if v}}))
packed = base64.b64encode(lzma.compress(json.dumps({
    "answers": answers, "details": [[*k, v] for k, v in details.items()], "days": days}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), preset=9)).decode()
pieces = [packed[i:i + 8000] for i in range(0, len(packed), 8000)]
for number, piece in enumerate(pieces):
    print(f"PACKED {number} {len(pieces)} {piece}")
