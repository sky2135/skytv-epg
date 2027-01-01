"""What are the files really that the servers call mp4 or mkv? Their own answers about a sample of Home, without opening a stream. Counts only."""
import collections
import gzip
import json
import random
import sys
import time

import look
from atoms import marks, told

KIND = {"avc1": "MP4 h264", "avc3": "MP4 h264", "hvc1": "MP4 hvc1", "hev1": "MP4 hev1", "[0][0][0][0]": "MKV", "[27][0][0][0]": "TS", "[36][0][0][0]": "TS hevc"}


def check(server_id, address, most=45):
    server = look.Server(server_id, address)
    base = look.CATALOGUE
    index = json.loads(look.ask(base + "index.json", limit=4_000_000, page=False)["body"])
    body = look.ask(base + next(row for row in index["servers"] if row["serverId"] == server_id)["home"]["file"], limit=40_000_000, page=False)["body"]
    items = json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)["items"]
    items = [row for row in (items.values() if isinstance(items, dict) else items) if row.get("adult") is False]
    chance = random.Random(7)
    for kind, action, name in (("movie", "get_vod_info", "vod_id"), ("series", "get_series_info", "series_id")):
        rows = [row for row in items if f":{kind}:" in str(row.get("contentId"))]
        chance.shuffle(rows)
        began, found, seen = time.monotonic(), collections.Counter(), 0
        for row in rows[:most * 3]:
            if seen >= most or time.monotonic() - began > 50:
                break
            said = told(server, action, **{name: row["id"]})
            if kind == "movie":
                info, ending = said.get("info"), str(row.get("containerExtension"))
                if ending != "mp4":
                    continue
            else:
                seasons = said.get("episodes")
                episodes = [one for season in (seasons.values() if isinstance(seasons, dict) else seasons or []) for one in (season if isinstance(season, list) else [])]
                if not episodes:
                    continue
                info, ending = episodes[-1].get("info"), str(episodes[-1].get("container_extension"))
            seen += 1
            codec, tag, _profile, sound, _tag = marks(info)
            found[f"{ending}: {KIND.get(tag, tag)} {codec} {sound}"] += 1
        server.say(f"{kind}, {seen} looked at", dict(found.most_common(14)))


if __name__ == "__main__":
    listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}
    try:
        check(sys.argv[1], listed[sys.argv[1]])
    except look.Failed as failure:
        look.HIDDEN.say(sys.argv[1], "failed", str(failure))
    except Exception as failure:  # Its text could show an address.
        look.HIDDEN.say(sys.argv[1], "failed", f"{type(failure).__name__} in line {failure.__traceback__.tb_next.tb_lineno if failure.__traceback__.tb_next else 0}")
