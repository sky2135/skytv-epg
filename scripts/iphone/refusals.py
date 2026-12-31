"""Two movies of server 2 were refused in the page: by themselves, or because of what was asked before? Numbers only."""
import json
import time

import look

BEGAN = time.monotonic()
FIRST, SECOND, THIRD = ("2732454", "mp4"), ("2732450", "mp4"), ("2732449", "mkv")
listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}
server = look.Server("server_2", listed["server_2"])


def say(what, value):
    server.say(f"{time.monotonic() - BEGAN:.0f} s, {what}", value)


def film(which, part="0-1", limit=2, player="Apple's player"):
    way = look.follow(server.path(server.address, "movie", *which), server.home, part=part, limit=limit, page=player.startswith("Safari"), player=player)
    answer = way["answer"]
    steps = [step.get("status", step.get("failed")) for step in way["steps"]]
    good = bool(answer) and answer["status"] in (200, 206)
    return {"steps": steps, "good": good, **({} if good else look.refusal(answer))}


for _ in range(12):
    user = json.loads(look.follow(server.api(server.address), server.home, limit=1_000_000)["answer"]["body"])["user_info"]
    if int(user.get("active_cons") or 0) < int(user.get("max_connections") or 1):
        break
    time.sleep(20)
say("in use", user.get("active_cons"))
say("the second movie, nothing before", film(SECOND))
say("the same, as the page reads it", film(SECOND, "0-", 300_000, "Safari"))
time.sleep(30)
say("the third movie", film(THIRD, "0-", 300_000, "Safari"))
time.sleep(30)
say("the first movie", film(FIRST))
say("the same, as the page reads it", film(FIRST, "0-", 300_000, "Safari"))
shut = time.monotonic()
while time.monotonic() - shut < 200:
    after, found = time.monotonic() - shut, film(THIRD, "0-", 300_000, "Safari")
    say(f"the third movie, {after:.0f} s after the first", found)
    if found["good"]:
        break
    time.sleep(8)
say("the second movie, right after the third", film(SECOND, "0-", 300_000, "Safari"))
time.sleep(10)
say("the third movie, 10 s after the second", film(THIRD, "0-", 300_000, "Safari"))
