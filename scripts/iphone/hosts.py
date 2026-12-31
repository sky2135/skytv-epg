"""Which free web hosts answer over plain http, and what their https does. No logins, nothing private."""
import concurrent.futures as cf
import subprocess
import sys

NAMES = [name for name in sys.argv[1:] if name != "-v"] or """
a.b.surge.sh www.surge.surge.sh surge.surge.sh
test.atwebpages.com skyplayertest.atwebpages.com demo.atwebpages.com atwebpages.com
test.myartsonline.com test.getenjoyment.net test.scienceontheweb.net test.onlinewebshop.net
test.orgfree.com test.ueuo.com test.6te.net
test.freehostia.com
www.test.ct.ws www.test.rf.gd www.test.infinityfreeapp.com
test.byethost7.com
a.b.gitlab.io
a.b.s3.amazonaws.com my.bucket.s3.amazonaws.com
test.helioho.st
www.test.alwaysdata.net
test.x10.mx
test.eu5.org test.eu5.net
test.is-best.net
test.tripod.com
test.byet.host
test.w3spaces.com
test.dx.am test.noads.biz
""".split()


def run(cmd, timeout=20):
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace", input="")
        return done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "no answer in time"


def look(name):
    lines = [f"== {name}"]
    code, out, err = run(["curl", "-s", "-o", "/dev/null", "-m", "12", "-w",
                          "%{http_code} to=%{redirect_url} type=%{content_type} ip=%{remote_ip} t=%{time_total}", f"http://{name}"])
    lines.append(f"  http   exit={code} {out[:220]}")
    code, out, err = run(["curl", "-sS", "-o", "/dev/null", "-m", "12", "-w",
                          "%{http_code} to=%{redirect_url} t=%{time_total}", f"https://{name}"])
    lines.append(f"  https  exit={code} {out[:160]} {err.strip()[:170]}")
    code, out, err = run(["bash", "-c",
                          "timeout 10 openssl s_client -connect \"$1:443\" -servername \"$1\" </dev/null 2>/dev/null"
                          " | openssl x509 -noout -subject -enddate -ext subjectAltName 2>/dev/null", "x", name.split("/")[0]])
    lines.append("  cert   " + (" ".join(out.split())[:260] or "none"))
    if "-v" in sys.argv:
        code, out, err = run(["curl", "-sI", "--compressed", "-m", "12", f"http://{name}"])
        lines += ["  head   " + line for line in out.split("\n")[:22] if line.strip() and "cookie" not in line.lower()]
    return "\n".join(lines)


with cf.ThreadPoolExecutor(12) as pool:
    for text in pool.map(look, NAMES):
        print(text, flush=True)
