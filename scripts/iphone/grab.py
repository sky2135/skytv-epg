"""The first seconds of a few channels, to see here why an iPhone refuses them. They leave the machine only sealed."""
import json
import os
import re
import sys
import time
from urllib.parse import urljoin, urlsplit
import http.client

import look
from atoms import SAFARI


def piece(url, seconds, most):
    for _ in range(6):
        at = urlsplit(url)
        look.HIDDEN.add(at.hostname)
        line = http.client.HTTPConnection(at.hostname, at.port, timeout=20)
        try:
            line.request("GET", (at.path or "/") + ("?" + at.query if at.query else ""), headers=SAFARI)
            answer = line.getresponse()
            if answer.status in look.MOVED and answer.getheader("location"):
                url = urljoin(url, answer.getheader("location"))
                continue
            data, began = b"", time.monotonic()
            while answer.status == 200 and len(data) < most and time.monotonic() - began < seconds:
                more = answer.read1(65536)
                if not more:
                    break
                data += more
            return answer.status, data
        except (OSError, http.client.HTTPException) as failure:
            return type(failure).__name__, b""
        finally:
            line.close()
    return "round and round", b""


def main(server_id, words, folder):
    listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}
    server = look.Server(server_id, listed[server_id])
    rows = json.loads(look.follow(server.api(server.address, "get_live_streams"), server.home, limit=90_000_000, wait=60)["answer"]["body"])
    os.makedirs(folder, exist_ok=True)
    names, number, notes = set(), 0, []
    for word in words.split("|"):
        found = [row for row in rows if re.search(word, str(row.get("name")), re.I) and row["name"] not in names][:2]
        for row in found:
            number += 1
            names.add(row["name"])
            status, data = piece(server.path(server.address, "live", row["stream_id"], "ts"), 5, 1_200_000)
            server.say(f"channel {number}", {"answer": status, "KB": len(data) // 1024})
            notes.append(f"{number} {row['name']} {status} {len(data)}")
            if data:
                open(f"{folder}/{number}.ts", "wb").write(data)
            time.sleep(1)
    open(f"{folder}/names.txt", "w").write("\n".join(notes))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:4])
    except Exception as failure:  # Its text could show an address.
        look.HIDDEN.say(sys.argv[1], "failed", f"{type(failure).__name__} in line {failure.__traceback__.tb_next.tb_lineno if failure.__traceback__.tb_next else 0}")
