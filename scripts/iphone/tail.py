"""A film that was read to its end: how long does the server count it, and does hanging up on one more request end that? Numbers only."""
import http.client
import json
import sys
import threading
import time
from urllib.parse import urljoin, urlsplit

import look
from linger import account, opened

BEGAN = time.monotonic()
listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}


def part(server, number, wanted, most=None):
    """Asks for a part. With `most` it hangs up after so many bytes, else it reads all that comes."""
    url, steps, came, size, whole = server.path(server.address, "movie", number, "mp4"), [], 0, 0, False
    for _ in range(6):
        at = urlsplit(url)
        look.HIDDEN.add(at.hostname)
        line = http.client.HTTPConnection(at.hostname, at.port, timeout=25)
        try:
            line.request("GET", (at.path or "/") + ("?" + at.query if at.query else ""),
                         headers={"User-Agent": look.SAFARI, "Accept": "*/*", "Origin": look.PAGE, "Referer": look.PAGE + "/", "Range": f"bytes={wanted}"})
            answer = line.getresponse()
            steps.append(answer.status)
            if answer.status in look.MOVED and answer.getheader("location"):
                url = urljoin(url, answer.getheader("location"))
                continue
            size = int((answer.getheader("content-range") or "/0").rpartition("/")[2] or 0)
            while most is None or came < most:
                data = answer.read1(65536)
                if not data:
                    whole = True
                    break
                came += len(data)
            break
        except (OSError, http.client.HTTPException) as failure:
            steps.append(type(failure).__name__)
            break
        finally:
            line.close()
    return {"steps": steps, "kilobytes": came // 1024, "to its end": whole, "good": bool(steps) and steps[-1] in (200, 206)}, size


def check(server_id):
    server = look.Server(server_id, listed[server_id])
    say = lambda what, value: server.say(f"{time.monotonic() - BEGAN:.0f} s, {what}", value)
    server.bases["http"] = server.address
    for _ in range(12):
        now = account(server)
        if now and now[0] < now[1]:
            break
        time.sleep(20)
    say("in use, allowed", now)
    films = look.published(server.id, server.random)["movies"]["mp4"][:30]
    rows, _way = server.json("get_live_streams", 60_000_000)
    good = [row["stream_id"] for row in rows if row.get("stream_id") and look.KNOWN.search(str(row.get("name"))) and not look.EVENTS.search(str(row.get("name")))
            and not look.LARGE.search(str(row.get("name"))) and str(row.get("is_adult", "0")) != "1"]
    server.random.shuffle(good)
    live = lambda number: opened(server.path(server.address, "live", number, "ts"), server.home, 6)
    channel = None
    for one in good[:6]:
        seen = live(one)
        say("a channel, nothing before", seen)
        if seen.get("kilobytes", 0) > 200:
            channel = one
            break
        time.sleep(10)
    number, size = None, 0
    for one in films[:6]:
        found, size = part(server, one, "0-", 400_000)
        say("a movie, hung up", found)
        if found["good"] and size:
            number = one
            break
    if not channel or not number:
        return say("result", "nothing to try")
    other = next(one for one in films if one != number)

    def next_one(what, work, every=6, longest=200):
        shut = time.monotonic()
        while time.monotonic() - shut < longest:
            after, found, used = time.monotonic() - shut, work(), account(server)
            say(f"{what}, {after:.0f} s after", {**found, "in use": used and used[0]})
            if found.get("good", found.get("kilobytes", 0) > 200):
                return
            time.sleep(every)
    say("ONE. the end of a movie, read whole", part(server, number, f"{size - 300_000}-")[0])
    next_one("another movie", lambda: part(server, other, "0-", 400_000)[0])
    say("TWO. the end of a movie, read whole", part(server, number, f"{size - 300_000}-")[0])
    next_one("the channel", lambda: live(channel))
    say("THREE. the end of a movie, read whole", part(server, number, f"{size - 300_000}-")[0])
    say("the same movie, hung up at once", part(server, number, "0-", 1)[0])
    next_one("another movie", lambda: part(server, other, "0-", 400_000)[0])
    say("FOUR. the end of a movie, read whole", part(server, number, f"{size - 300_000}-")[0])
    say("the same movie, hung up at once", part(server, number, "0-", 1)[0])
    next_one("the channel", lambda: live(channel))


def guarded(name):
    try:
        check(name)
    except look.Failed as failure:
        look.HIDDEN.say(name, "failed", str(failure))
    except Exception as failure:  # Its text could show an address.
        look.HIDDEN.say(name, "failed", f"{type(failure).__name__} in line {failure.__traceback__.tb_next.tb_lineno if failure.__traceback__.tb_next else 0}")


work = [threading.Thread(target=guarded, args=(name,)) for name in sys.argv[1:]]
for one in work:
    one.start()
for one in work:
    one.join()
