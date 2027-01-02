#!/usr/bin/env python3
"""See what a few live channels show right now (read-only).

Takes three small pictures of each channel, about ten seconds a channel, and only while the account has a
free place for it. Prints no address and no login; the pictures are encrypted for the one who started the run.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import requests

import build_vod_catalogs as vod
import sync_channel_inventory as inventory

CHANNELS = (('server_3', '549611'), ('server_3', '550398'), ('server_3', '548844'), ('server_3', '548961'), ('server_3', '548903'), ('server_3', '549745'))
ROUNDS, PAUSE = 1, 0  # how often, and the seconds from one round to the next
CERTIFICATE = """-----BEGIN CERTIFICATE-----
MIIDATCCAemgAwIBAgIUdJSxZGktbD2Ft93SSd8N2Hlqg+owDQYJKoZIhvcNAQEL
BQAwEDEOMAwGA1UEAwwFdHJpYWwwHhcNMjcwMTAyMTMwNTE0WhcNMjcwMzAzMTMw
NTE0WjAQMQ4wDAYDVQQDDAV0cmlhbDCCASIwDQYJKoZIhvcNAQEBBQADggEPADCC
AQoCggEBAJv+y58L01utuKnXRfCJpCPzWjk5rn3kJG6ah7RtLZf7r9ZhOazwOsMh
dns1IW1JuVufPTlSUbYRRh9AHTx4zux2Svqbbeo63VCWj3+hPG5IzoGvSvQN0bzg
iWBofh0RprVD2h8HsgDwFhkezJ6tlTL3Rr2qib0B9tJTNwdMgdWaKm+e+1IRJnCc
kFY8cQvlr/xraO4nuQ0NAtBdE83W6XOCDeg2i71VOVNc1H8lYUkK24OQ9HqP3RUd
td2Cyk1BIfdmfJjd0klicbuysX/hX4Ku0RBxdXdthNvgmuV7Hf317lL8rdoNIvuZ
UCXkW42iHSpUjAJfA+59/OLUjlbAFRkCAwEAAaNTMFEwHQYDVR0OBBYEFNerImuV
j04aklQVlJ7kzN9vCaUFMB8GA1UdIwQYMBaAFNerImuVj04aklQVlJ7kzN9vCaUF
MA8GA1UdEwEB/wQFMAMBAf8wDQYJKoZIhvcNAQELBQADggEBAEv6fxYSdaCBAbPI
pGKBCx6zf0HdSURsXb+ji9RtQ5iH6DWM81J9OcTYSxG8lNg8ayebHIsdIf8xAWWw
0q/+y7eVelAR2EMeVacDDiaU35klSO2Z3VstBE+zVRwgTlH3i23UDUAPqvmsoT9s
22VESYg+1MtRNH87i5SH2Kx0Czy+IvVsA8gDbAJuYqbvIaKYYwi5x5jyVBcpdNDP
LelVF7LifC30Xao90o6wZh5FvnXHPB6aSFZUSCaKlJQ0JvL9DIhkjYxH+ezxdf3m
5OWVhcJ9+mHzgODq3zHwQUYYZsRz/KqmuCqWDVm6qxhZxDZB7nwGpE0EFftDAD7e
K0Ub8w8=
-----END CERTIFICATE-----
"""
CLEAN = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/tmp")}


def free_place(config, allow_http: bool) -> bool | None:
    """Whether the account can take one more viewer without sending another one away; None when it doesn't say."""
    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({"User-Agent": vod.PROVIDER_HEADERS["User-Agent"], "Accept": "application/json"})
        status, content = inventory.safe_credentialed_get(
            session, f"{config.base_url}/player_api.php",
            params={"username": config.username, "password": config.password},
            maximum_bytes=2 * 1024 * 1024, timeout=(20, 60), allow_insecure_http=allow_http)
    if status != 200:
        print("   account: HTTP", status)
        return None
    facts = json.loads(content.decode("utf-8-sig", errors="replace")).get("user_info") or {}
    try:
        busy, places = int(facts.get("active_cons") or 0), int(facts.get("max_connections") or 0)
    except (TypeError, ValueError):
        return None
    return busy == 0 or places - busy >= 2


def pictures(config, stream: str, folder: Path) -> int:
    """Save three pictures of the channel; the number that came."""
    for ending in ("ts", "m3u8"):
        address = f"{config.base_url}/live/{config.username}/{config.password}/{stream}.{ending}"
        began = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        try:
            subprocess.run(
                ["ffmpeg", "-nostdin", "-loglevel", "quiet", "-user_agent", "VLC/3.0.20 LibVLC/3.0.20",
                 "-rw_timeout", "20000000", "-t", "11", "-i", address, "-an", "-vf", "fps=1/4,scale=960:-2",
                 "-frames:v", "3", "-q:v", "7", str(folder / f"{config.server_id}_{stream}_{began}_%d.jpg")],
                env=CLEAN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=40)
        except subprocess.TimeoutExpired:
            print("   no answer in time")
        found = len(list(folder.glob(f"{config.server_id}_{stream}_{began}_*.jpg")))
        if found:
            return found
        time.sleep(3)
    return 0


def answer(config, stream: str) -> str:
    """What the provider says when no picture came: numbers only."""
    address = f"{config.base_url}/live/{config.username}/{config.password}/{stream}.ts"
    said = []
    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({"User-Agent": "VLC/3.0.20 LibVLC/3.0.20"})
        for _hop in range(5):
            with session.get(address, stream=True, allow_redirects=False, timeout=(15, 20)) as response:
                first = b"" if response.is_redirect else next(response.iter_content(188 * 20), b"")
                said.append(f"{response.status_code}" + ("" if response.is_redirect else f" with {len(first)} bytes"))
                if not response.is_redirect:
                    break
                address = requests.compat.urljoin(address, response.headers["location"])
    return ", ".join(said)


def send(folder: Path) -> None:
    """Print the pictures that came since the last time, encrypted, and forget them."""
    found = sorted(folder.glob("*.jpg"))
    if not found:
        return
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as archive:
        for picture in found:
            archive.add(picture, picture.name)
            picture.unlink()
    (folder / "cert.pem").write_text(CERTIFICATE)
    (folder / "all.tar").write_bytes(packed.getvalue())
    subprocess.run(["openssl", "cms", "-encrypt", "-binary", "-aes-256-cbc", "-outform", "DER",
                    "-in", str(folder / "all.tar"), "-out", str(folder / "all.der"), str(folder / "cert.pem")],
                   env=CLEAN, check=True)
    data = base64.b64encode((folder / "all.der").read_bytes()).decode()
    pack = hashlib.sha256(data.encode()).hexdigest()[:8]
    for number, start in enumerate(range(0, len(data), 4000)):
        print("DATA", pack, number, data[start:start + 4000], flush=True)


def main() -> int:
    allow_http = os.environ.get("ALLOW_INSECURE_PANEL_HTTP", "").strip().casefold() == "true"
    for command in (["sudo", "apt-get", "-qq", "update"],
                    ["sudo", "apt-get", "-qq", "-y", "--no-install-recommends", "install", "ffmpeg"]):
        subprocess.run(command, env=CLEAN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        for turn in range(ROUNDS):
            began = time.monotonic()
            for server, stream in CHANNELS:
                time.sleep(25)  # The provider counts the last look for a while.
                try:
                    config = vod.load_server_config(server, allow_insecure_http=allow_http)
                    place = free_place(config, allow_http)
                    found = pictures(config, stream, folder) if place else 0
                    print(time.strftime("%H:%M:%S", time.gmtime()), server, stream,
                          {True: "a free place", False: "no free place", None: "no word about places"}[place],
                          found, "pictures", flush=True)
                    if place and not found:
                        print("   it answered", answer(config, stream), flush=True)
                    send(folder)
                except Exception as error:  # Its text can hold an address.
                    print(server, stream, "failed:", type(error).__name__, flush=True)
            if turn + 1 < ROUNDS:
                time.sleep(max(0, PAUSE - (time.monotonic() - began)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
