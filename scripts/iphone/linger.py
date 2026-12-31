"""How long does each server count a channel after it was closed? Then a movie is refused. Numbers only: the log is public."""
import http.client
import json
import sys
import threading
import time
from urllib.parse import urljoin, urlsplit

import look

BEGAN = time.monotonic()


def account(server):
    way = look.follow(server.api(server.address), server.home, limit=1_000_000)
    try:
        user = json.loads(way["answer"]["body"])["user_info"]
        return int(user.get("active_cons") or 0), int(user.get("max_connections") or 1)
    except (TypeError, KeyError, ValueError):
        return None


def opened(url, home, seconds, piece=65536):
    """Reads a stream for some seconds the way a page does, then hangs up. Gives the steps and how much came."""
    steps = []
    for _ in range(6):
        at = urlsplit(url)
        look.HIDDEN.add(at.hostname)
        line = http.client.HTTPConnection(at.hostname, at.port, timeout=25)
        began = time.monotonic()
        try:
            line.request("GET", (at.path or "/") + ("?" + at.query if at.query else ""),
                         headers={"User-Agent": look.SAFARI, "Accept": "*/*", "Origin": look.PAGE, "Referer": look.PAGE + "/"})
            answer = line.getresponse()
            steps.append(answer.status)
            if answer.status in look.MOVED and answer.getheader("location"):
                url = urljoin(url, answer.getheader("location"))
                continue
            came, first = 0, None
            while answer.status == 200 and time.monotonic() - began < seconds:
                data = answer.read1(piece)
                if not data:
                    break
                came += len(data)
                first = first or round(time.monotonic() - began, 1)
            return {"steps": steps, "first after": first, "kilobytes": came // 1024, "seconds": round(time.monotonic() - began, 1)}
        except (OSError, http.client.HTTPException) as failure:
            return {"steps": steps, "failed": type(failure).__name__, "seconds": round(time.monotonic() - began, 1)}
        finally:
            line.close()
    return {"steps": steps}


def film(server, number):
    began = time.monotonic()
    way = look.follow(server.path(server.address, "movie", number, "mp4"), server.home, part="0-65535", limit=65536, page=False)
    return {"steps": [step.get("status", step.get("failed")) for step in way["steps"]], "kilobytes": len((way["answer"] or {}).get("body", b"")) // 1024,
            "seconds": round(time.monotonic() - began, 1), "good": bool(way["answer"]) and way["answer"]["status"] in (200, 206)}


def check(server_id, address):
    server = look.Server(server_id, address)
    say = lambda what, value: server.say(f"{time.monotonic() - BEGAN:.0f} s, {what}", value)
    server.bases["http"] = server.address
    for _ in range(8):
        now = account(server)
        say("in use, allowed", now)
        if now and now[0] < now[1]:
            break
        time.sleep(30)
    else:
        return say("result", "never free")
    rows, _way = server.json("get_live_streams", 60_000_000)
    good = [row["stream_id"] for row in rows if row.get("stream_id") and look.KNOWN.search(str(row.get("name"))) and not look.EVENTS.search(str(row.get("name")))
            and not look.LARGE.search(str(row.get("name"))) and str(row.get("is_adult", "0")) != "1"]
    server.random.shuffle(good)
    channels, films = good[:6], look.published(server.id, server.random)["movies"]["mp4"][:8]
    number = None
    for one in films:
        found = film(server, one)
        say("a movie, nothing else on", found)
        time.sleep(6)
        if found["good"]:
            number = one
            break
    if number is None:
        return say("result", "no movie to try")
    say("in use, allowed", account(server))
    for turn, watched in enumerate((12, 60), 1):
        for one in list(channels):
            channels.remove(one)
            seen = opened(server.path(server.address, "live", one, "ts"), server.home, watched)
            say(f"round {turn}, a channel for {watched} s", seen)
            if seen.get("kilobytes", 0) > 200:
                break
            time.sleep(8)
        else:
            return say("result", "no channel to try")
        shut, fine = time.monotonic(), 0
        while time.monotonic() - shut < 300 and fine < 2:
            found, used = film(server, number), account(server)
            fine = fine + 1 if found["good"] else 0
            say(f"round {turn}, {time.monotonic() - shut:.0f} s after the channel", {"movie": found["steps"], "took": found["seconds"], "in use": used and used[0]})
            time.sleep(10)
    if channels:
        found = film(server, number)
        seen = opened(server.path(server.address, "live", channels[0], "ts"), server.home, 8)
        say("a channel right after a movie", {"movie": found["steps"], "channel": seen})
        if len(channels) > 1:
            say("another channel right after it", opened(server.path(server.address, "live", channels[1], "ts"), server.home, 8))
    time.sleep(3)
    say("in use, allowed", account(server))


def guarded(name, address):
    try:
        check(name, address)
    except look.Failed as failure:
        look.HIDDEN.say(name, "failed", str(failure))
    except Exception as failure:  # Its text could show an address.
        look.HIDDEN.say(name, "failed", type(failure).__name__)


def main():
    listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}
    work = [threading.Thread(target=guarded, args=(name, listed[name])) for name in sys.argv[1:]]
    for one in work:
        one.start()
    for one in work:
        one.join()


if __name__ == "__main__":
    main()
