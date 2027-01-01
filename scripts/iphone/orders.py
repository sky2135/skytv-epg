"""Does the server answer, and how many of its films and episodes come in halves (interlaced)? Its own answers about a sample of Home, without opening a stream. Counts only."""
import collections
import gzip
import json
import random
import re
import sys
import time

import look
from atoms import marks, told

KIND = {"avc1": "MP4 h264", "avc3": "MP4 h264", "hvc1": "MP4 hvc1", "hev1": "MP4 hev1", "[0][0][0][0]": "MKV", "[27][0][0][0]": "TS", "[36][0][0][0]": "TS hevc"}

WORDS = ("Just a moment", "Attention Required", "you have been blocked", "Access denied", "country or region", "rate limited", "suspended", "prohibited", "autonomous system", "browser's signature", "Forbidden", "nginx")


def check(server_id, address, most=70):
    server = look.Server(server_id, address)
    began = time.monotonic()
    found = server.sign_in("http", server.address)
    user = (found or {}).get("user_info") or {}
    server.say("signed in", {"yes": bool(found), "after": f"{time.monotonic() - began:.1f} s", "status": str(user.get("status"))[:12], "days left": round((int(user.get("exp_date") or 0) - time.time()) / 86400) if found and user.get("exp_date") else None})
    name, server.name = server.name, "nobody-of-this-name"
    server.sign_in("http with a made-up name", server.address)
    server.name = name
    server.say("its front page", look.short(look.follow(server.address + "/", server.home)["steps"]))
    for player in look.PLAYERS:
        answer = look.follow(server.api(server.address), server.home, player=player, limit=60_000)["answer"]
        text = (answer or {}).get("body", b"").decode("utf-8", "replace")
        code = re.search(r"(?:error code:\s*|Error\s+|cf-error-code\">\s*)(1\d{3})", text)
        server.say(f"to {player}", {"status": (answer or {}).get("status"), "bytes": len(text), "code": code and code[1], "mitigated": ((answer or {}).get("headers") or {}).get("cf-mitigated", "no")[:12],
                                    "ray": bool(((answer or {}).get("headers") or {}).get("cf-ray")), "words": [word for word in WORDS if word.lower() in text.lower()]})
        time.sleep(1)
    if not found:
        return
    base = look.CATALOGUE
    index = json.loads(look.ask(base + "index.json", limit=4_000_000, page=False)["body"])
    body = look.ask(base + next(row for row in index["servers"] if row["serverId"] == server_id)["home"]["file"], limit=40_000_000, page=False)["body"]
    items = json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)["items"]
    items = [row for row in (items.values() if isinstance(items, dict) else items) if row.get("adult") is False]
    chance = random.Random(7)
    for kind, action, name in (("movie", "get_vod_info", "vod_id"), ("series", "get_series_info", "series_id")):
        rows = [row for row in items if f":{kind}:" in str(row.get("contentId"))]
        chance.shuffle(rows)
        began, found, halves, seen = time.monotonic(), collections.Counter(), collections.Counter(), 0
        for row in rows[:most * 3]:
            if seen >= most or time.monotonic() - began > 50:
                break
            said = told(server, action, **{name: row["id"]})
            if kind == "movie":
                info, ending = said.get("info"), str(row.get("containerExtension"))
            else:
                seasons = said.get("episodes")
                episodes = [one for season in (seasons.values() if isinstance(seasons, dict) else seasons or []) for one in (season if isinstance(season, list) else [])]
                if not episodes:
                    continue
                info, ending = episodes[-1].get("info"), str(episodes[-1].get("container_extension"))
            seen += 1
            codec, tag, _profile, sound, _tag = marks(info)
            video = (info or {}).get("video") if isinstance(info, dict) else None
            video = video if isinstance(video, dict) else {}
            order = str(video.get("field_order") or "not said")
            found[f"{order if order in ('progressive', 'not said') else 'IN HALVES ' + order} {KIND.get(tag, tag)[:4]}"] += 1
            if order not in ("progressive", "not said", "unknown"):
                halves[f"{ending} {codec} {video.get('height')}"] += 1
        server.say(f"{kind}, {seen} looked at", dict(found.most_common(14)))
        server.say(f"{kind}, those in halves", dict(halves.most_common(8)))


if __name__ == "__main__":
    listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}
    try:
        check(sys.argv[1], listed[sys.argv[1]])
    except look.Failed as failure:
        look.HIDDEN.say(sys.argv[1], "failed", str(failure))
    except Exception as failure:  # Its text could show an address.
        look.HIDDEN.say(sys.argv[1], "failed", f"{type(failure).__name__} in line {failure.__traceback__.tb_next.tb_lineno if failure.__traceback__.tb_next else 0}")
