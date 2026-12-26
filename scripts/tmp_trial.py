"""Temporary: for how many published movies without a description Wikipedia has an article. Only a sample is asked."""
import collections, difflib, gzip, json, os, random, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vod_indian_films import _LABEL, latin, sound
from vod_tmdb import _title_and_year

SITE, WIKI = "https://sky2135.github.io/skytv-epg/skytvplayer/", "https://en.wikipedia.org/w/api.php"
SAMPLE, STARTED, SECONDS = int(os.environ.get("SAMPLE", "300")), time.monotonic(), 840
site, wiki = requests.Session(), requests.Session()
wiki.headers["User-Agent"] = "title-description-count/1.0 (one small sample)"
LANGUAGES = {"hindi": "Hindi", "tamil": "Tamil", "telugu": "Telugu", "kannada": "Kannada", "malayalam": "Malayalam", "bangla": "Bengali",
             "bengali": "Bengali", "marathi": "Marathi", "punjabi": "Punjabi", "gujarati": "Gujarati", "pakistan": "Urdu", "urdu": "Urdu"}


def load(name):
    for attempt in range(4):
        try:
            answer = site.get(SITE + name, timeout=60)
            answer.raise_for_status()
            raw = answer.content
            return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
        except requests.RequestException:
            time.sleep(2)
    raise SystemExit("the lists did not come")


def ask(words):
    """The first articles for these words: title, short description, first paragraph."""
    for attempt in range(3):
        answer = wiki.get(WIKI, params={"action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrsearch": words,
                                        "gsrlimit": 5, "prop": "extracts|description", "exintro": 1, "explaintext": 1, "exlimit": 5,
                                        "maxlag": 5}, timeout=30)
        if answer.status_code == 200 and "error" not in (found := answer.json()):
            pages = sorted((found.get("query") or {}).get("pages") or [], key=lambda page: page.get("index", 9))
            return [(page["title"], page.get("description") or "", " ".join((page.get("extract") or "").split())) for page in pages]
        time.sleep(float(answer.headers.get("Retry-After") or 3))
    return None


def plain(name):
    return re.sub(r"\s*[(\[][^()\[\]]*[)\]]\s*", " ", _LABEL.sub("", name)).strip() or name


def fits(kind, name, year, page):
    title, description, text = page
    said = f"{description}. {text[:400]}".casefold()
    if sound(latin(re.sub(r"\s*\([^()]*\)$", "", title))) != sound(latin(name)):
        return False
    if kind == "series":
        return bool(re.search(r"television|tv series|soap opera|web series|reality show|talk show|game show|drama series|serial\b", said))
    if not re.search(r"\bfilm\b|\bmovie\b", said):
        return False
    years = {int(found) for found in re.findall(r"\b(?:19|20)\d\d\b", f"{title} {description} {text[:250]}")}
    return not year or any(abs(int(year) - other) <= 1 for other in years)


index, random_ = load("index.json"), random.Random(5)
for server in index["servers"]:
    if server["serverId"] != "server_1":
        continue
    for kind in ("movies",):
        shards = load(server[kind]["file"])["shards"]
        with ThreadPoolExecutor(8) as pool:
            items = [item for part in pool.map(lambda shard: load(shard["file"])["items"], shards) for item in part]
        bare = [item for item in items if not item["overview"]]
        works = {}
        for item in bare:
            name, year = _title_and_year({"title": item["title"]}, cleanup=True, kind="series" if kind == "series" else "movie",
                                         movie_query=kind == "movies")
            works.setdefault((sound(latin(plain(name))), year), (plain(name), year, item))
        print(f"{kind}: {len(items)} titles, {len(bare)} without a description, {len(works)} different works", flush=True)
        chosen, found, near, silent, asked = random_.sample(sorted(works.values(), key=lambda work: work[2]["id"]), min(SAMPLE, len(works))), [], 0, 0, 0
        for name, year, item in chosen:
            if time.monotonic() - STARTED > SECONDS:
                break
            asked += 1
            folder = (item["category"] or {}).get("name") or ""
            language = next((LANGUAGES[word] for word in re.findall("[a-z]+", f"{item['title']} {folder}".casefold()) if word in LANGUAGES), "")
            pages = ask(f"{name} {year or str()} {language} film")
            if pages is None:
                silent += 1
                continue
            page = next((page for page in pages if fits(kind, name, year, page)), None)
            alike = lambda page: difflib.SequenceMatcher(None, latin(re.sub(r"\s*\([^()]*\)$", "", page[0])).casefold(), latin(name).casefold()).ratio()
            if page:
                found.append((item, page))
                print(f"FOUND {kind} | {folder} | {item['title']} => {page[0]} | {page[1]} | {page[2][:110]}", flush=True)
            elif pages and alike(best := max(pages, key=alike)) > 0.7:
                near += 1
                print(f"NEAR {kind} | {folder} | {item['title']} => {best[0]} | {best[1]}", flush=True)
            else:
                print(f"none {kind} | {folder} | {item['title']} | {[page[0] for page in pages[:2]]}", flush=True)
            time.sleep(0.1)
        print(f"RESULT {kind}: of {asked} asked {len(found)} have an article of that name, {near} one with a name like it, {silent} without an answer", flush=True)
