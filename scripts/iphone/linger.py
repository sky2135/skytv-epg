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


def film(server, number, seconds=0):
    """The way the phone's player asks for a file: two bytes first, then all of it."""
    url, said, began = server.path(server.address, "movie", number, "mp4"), [], time.monotonic()
    way = look.follow(url, server.home, part="0-1", limit=2, page=False, player="Apple's player")
    said.append([step.get("status", step.get("failed")) for step in way["steps"]])
    good = bool(way["answer"]) and way["answer"]["status"] in (200, 206)
    came = 0
    if good:
        steps = []
        for _ in range(6):
            at = urlsplit(url)
            line = http.client.HTTPConnection(at.hostname, at.port, timeout=25)
            try:
                line.request("GET", (at.path or "/") + ("?" + at.query if at.query else ""), headers={"User-Agent": look.PLAYERS["Apple's player"], "Accept": "*/*", "Range": "bytes=0-"})
                answer = line.getresponse()
                steps.append(answer.status)
                if answer.status in look.MOVED and answer.getheader("location"):
                    url = urljoin(url, answer.getheader("location"))
                    continue
                good = answer.status in (200, 206)
                until = time.monotonic() + seconds
                while good and (came < 400_000 or time.monotonic() < until):
                    data = answer.read1(65536)
                    if not data:
                        break
                    came += len(data)
                    if came > 40_000_000:
                        time.sleep(0.2)
                break
            except (OSError, http.client.HTTPException) as failure:
                steps.append(type(failure).__name__)
                good = False
                break
            finally:
                line.close()
        said.append(steps)
    return {"steps": said, "kilobytes": came // 1024, "seconds": round(time.monotonic() - began, 1), "good": good}


def check(server_id, address):
    server = look.Server(server_id, address)
    say = lambda what, value: server.say(f"{time.monotonic() - BEGAN:.0f} s, {what}", value)
    server.bases["http"] = server.address

    def free():
        for _ in range(12):
            now = account(server)
            if now and now[0] < now[1]:
                return True
            time.sleep(20)
        say("result", "never free")
        return False
    rows, _way = server.json("get_live_streams", 60_000_000)
    good = [row["stream_id"] for row in rows if row.get("stream_id") and look.KNOWN.search(str(row.get("name"))) and not look.EVENTS.search(str(row.get("name")))
            and not look.LARGE.search(str(row.get("name"))) and str(row.get("is_adult", "0")) != "1"]
    server.random.shuffle(good)
    films = look.published(server.id, server.random)["movies"]["mp4"][:30]
    if not free():
        return
    channel = None
    for one in good[:8]:
        seen = opened(server.path(server.address, "live", one, "ts"), server.home, 40)
        say("a channel for 40 s, nothing before", seen)
        if seen.get("kilobytes", 0) > 1000:
            channel = one
            break
        time.sleep(15)
    if channel is None:
        return say("result", "no channel")

    def until_good(what, work, every, longest=260):
        shut = time.monotonic()
        while time.monotonic() - shut < longest:
            after = time.monotonic() - shut
            found = work()
            say(f"{what}, {after:.0f} s after", found)
            if found.get("good", found.get("kilobytes", 0) > 200):
                return True
            time.sleep(every)
        return False
    until_good("channel shut, a movie never asked for", lambda: film(server, films.pop(), 15), 8)
    until_good("movie shut, the channel", lambda: opened(server.path(server.address, "live", channel, "ts"), server.home, 40), 8)
    until_good("channel shut, another movie", lambda: film(server, films.pop(), 15), 20)
    until_good("movie shut, another movie", lambda: film(server, films.pop(), 10), 5)
    # Does asking keep the count alive? A long silence first.
    time.sleep(45)
    until_good("movie shut, 45 s of silence, the channel", lambda: opened(server.path(server.address, "live", channel, "ts"), server.home, 10), 10)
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
