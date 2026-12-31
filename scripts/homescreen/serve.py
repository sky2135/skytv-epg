"""The page of the Home Screen test, over plain http, and what it reports."""
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diagnose_safari import Films  # noqa: E402

PAGE = b"""<!doctype html><html><head><meta charset="utf-8"><title>Webcheck</title>
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Webcheck"></head>
<body style="font:20px -apple-system;background:#101828;color:#fff;padding:60px 20px">
<h2>Made-up page</h2><p id="where"></p><p id="film">Film: starting</p>
<video id="v" muted playsinline autoplay style="width:100%" src="/h264-aac.mp4"></video>
<form onsubmit="return false" style="margin-top:20px"><input name="user" autocomplete="username" placeholder="Username" style="font:20px -apple-system;width:45%">
<input type="password" name="word" autocomplete="current-password" placeholder="Password" style="font:20px -apple-system;width:45%"></form>
<script>
var v = document.getElementById('v'), told = false;
var where = {standalone: !!navigator.standalone, display: matchMedia('(display-mode: standalone)').matches, from: location.protocol,
  secure: isSecureContext, managed: typeof ManagedMediaSource, visits: Number(localStorage.visits || 0) + 1};
localStorage.visits = where.visits;
document.getElementById('where').textContent = 'Opened ' + (where.standalone ? 'from the Home Screen' : 'in Safari') + ', over ' + where.from + ' visit ' + where.visits;
function tell(plays) { if (told) return; told = true; document.getElementById('film').textContent = 'Film: ' + (plays ? 'plays' : 'does not play');
  where.film = plays; fetch('/said?' + encodeURIComponent(JSON.stringify(where))); }
v.play().catch(function (e) { where.start = e.name; });
setInterval(function () { if (v.currentTime > 2 && v.videoWidth) tell(true); }, 300); setTimeout(function () { tell(false); }, 11000);
</script></body></html>"""


class Page(Films):
    def do_GET(self):
        if self.path == "/app.html":
            return self.give(200, PAGE, "text/html")
        if self.path.startswith("/said?"):
            from urllib.parse import unquote
            print("the page says:", unquote(self.path[6:]), flush=True)
            return self.give(200, b"", "text/plain")
        return super().do_GET()


if __name__ == "__main__":
    Page.folder = Path(sys.argv[1])
    ThreadingHTTPServer(("0.0.0.0", 80), Page).serve_forever()
