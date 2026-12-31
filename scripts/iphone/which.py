"""Server 3 refused six known channels in a row with nothing on. Is it the channels, what was asked before, or who asks? Numbers only."""
import http.client
import json
import sys
import time
from collections import Counter
from urllib.parse import urljoin, urlsplit

import look
from linger import account

BEGAN = time.monotonic()


def fetched(url, seconds=2.0, most=300_000, headers=None):
    """Reads for a moment, then hangs up."""
    steps, came, began = [], 0, time.monotonic()
    for _ in range(6):
        at = urlsplit(url)
        look.HIDDEN.add(at.hostname)
        line = http.client.HTTPConnection(at.hostname, at.port, timeout=12)
        try:
            line.request("GET", (at.path or "/") + ("?" + at.query if at.query else ""), headers={"Accept": "*/*", **headers})
            answer = line.getresponse()
            steps.append(answer.status)
            if answer.status in look.MOVED and answer.getheader("location"):
                url = urljoin(url, answer.getheader("location"))
                continue
            size = int((answer.getheader("content-range") or "/0").rpartition("/")[2] or 0)
            while answer.status in (200, 206) and (most is None or came < most) and time.monotonic() - began < seconds + 10:
                data = answer.read1(65536)
                if not data:
                    break
                came += len(data)
            return {"steps": steps, "kilobytes": came // 1024, "good": came > 1000}, size
        except (OSError, http.client.HTTPException) as failure:
            return {"steps": [*steps, type(failure).__name__], "kilobytes": came // 1024, "good": came > 1000}, 0
        finally:
            line.close()
    return {"steps": steps, "good": False}, 0


SAFARI = {"User-Agent": look.SAFARI, "Origin": look.PAGE, "Referer": look.PAGE + "/"}
ANDROID = {"User-Agent": look.PLAYERS["our Android app"]}


def check(server_id, address):
    server = look.Server(server_id, address)
    say = lambda what, value: server.say(f"{time.monotonic() - BEGAN:.0f} s, {what}", value)
    server.bases["http"] = server.address
    for _ in range(12):
        now = account(server)
        if now and now[0] < now[1]:
            break
        time.sleep(20)
    say("in use, allowed", now)
    rows, _way = server.json("get_live_streams", 60_000_000)
    folders = {}
    for row in rows:
        folders.setdefault(row.get("category_id"), len(folders) + 1)
    good = [row for row in rows if row.get("stream_id") and look.KNOWN.search(str(row.get("name"))) and not look.EVENTS.search(str(row.get("name")))
            and not look.LARGE.search(str(row.get("name"))) and str(row.get("is_adult", "0")) != "1"]
    first, second = list(good), list(good)
    look.Server(server_id, address).random.shuffle(first)  # As the check of 5:20 PM, whose first channel came at once.
    other = look.Server(server_id, address).random
    films = look.published(server_id, other)["movies"]["mp4"][:30]
    other.shuffle(second)  # As the checks whose six channels were all refused.
    live = lambda row, headers=SAFARI, form="ts": fetched(server.path(server.address, "live", row["stream_id"], form), headers=headers)[0]
    say("channels to pick from, folders", [len(good), len(folders)])
    refused, works = [], []
    for turn in range(6):
        for name, rows_of in (("second", second), ("first", first)):
            row = rows_of[turn]
            found = live(row)
            (works if found["good"] else refused).append(row)
            say(f"{name} order, channel {turn + 1}", {**found, "folder": folders[row.get("category_id")], "guide": bool(row.get("epg_channel_id")), "in use": (account(server) or [None])[0]})
            time.sleep(2)
    for row in refused[:5]:
        say("refused before, asked again", {"as Safari": live(row)["steps"], "as the Android app": live(row, ANDROID)["steps"], "Apple form": live(row, ANDROID, "m3u8")["steps"]})
        time.sleep(2)
    tally = Counter()
    for row in first[6:22]:
        found = live(row)
        tally["plays" if found["good"] else str(found["steps"][-1:])] += 1
        time.sleep(1.5)
    say("sixteen more of the first order", dict(tally))
    tally = Counter()
    for row in second[6:22]:
        found = live(row)
        tally["plays" if found["good"] else str(found["steps"][-1:])] += 1
        time.sleep(1.5)
    say("sixteen more of the second order", dict(tally))
    if not works:
        return say("result", "no channel plays")
    film = lambda number, part, most: fetched(server.path(server.address, "movie", number, "mp4"), most=most, headers={**SAFARI, "Range": f"bytes={part}"})
    size = 0
    for number in films[:5]:
        found, size = film(number, "0-", 400_000)
        say("a movie, hung up", found)
        if found["good"] and size:
            break

    def next_one(what, work):
        shut = time.monotonic()
        while time.monotonic() - shut < 90:
            after, found = time.monotonic() - shut, work()
            say(f"{what}, {after:.0f} s after", {**found, "in use": (account(server) or [None])[0]})
            if found["good"]:
                return
            time.sleep(5)
    for turn in range(2):
        say("the end of a movie, read whole", film(number, f"{size - 300_000}-", None)[0])
        next_one("a channel that plays", lambda: live(works[0]))
        say("the end of a movie, read whole", film(number, f"{size - 300_000}-", None)[0])
        next_one("another movie", lambda: film(next(one for one in films if one != number), "0-", 400_000)[0])


if __name__ == "__main__":
    listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}
    for name in sys.argv[1:]:
        try:
            check(name, listed[name])
        except look.Failed as failure:
            look.HIDDEN.say(name, "failed", str(failure))
        except Exception as failure:  # Its text could show an address.
            look.HIDDEN.say(name, "failed", f"{type(failure).__name__} in line {failure.__traceback__.tb_next.tb_lineno if failure.__traceback__.tb_next else 0}")
