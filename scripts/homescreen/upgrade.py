"""Made-up web hosts on this Mac: one without https, one that is silent there, one with a wrong certificate, and one that sends https back to http."""
import json
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REFUSE, SILENT, WRONG = "127.0.0.2", "127.0.0.3", "127.0.0.5"
BEGIN = time.time()


def say(words):
    print(f"{time.time() - BEGIN:7.1f} s  {words}", flush=True)


class Page(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    scheme = "http"

    def do_GET(self):
        if "favicon" in self.path or "apple-touch" in self.path:
            return self.answer(404, b"")
        # Behind Cloudflare the visitor's own way there stands in a header.
        visitor = self.headers.get("Cf-Visitor")
        scheme = json.loads(visitor)["scheme"] if visitor else self.scheme
        kind = "Cloudflare" if visitor else self.headers.get("Host", "").split(".")[0]
        say(f"{kind} asked over {scheme} for {self.path}")
        if visitor and scheme == "https":
            return self.answer(301, b"", Location=f"http://{self.headers['Host']}{self.path}")
        return self.answer(200, f"<!doctype html><title>x</title><body>{kind} over {scheme}</body>".encode())

    def answer(self, status, body, **headers):
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class Secure(Page):
    scheme = "https"


def plain(address, port=80):
    ThreadingHTTPServer((address, port), Page).serve_forever()


def wrong(folder):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(f"{folder}/wrong.pem", f"{folder}/wrong.key")
    server = ThreadingHTTPServer((WRONG, 443), Secure)
    server.handle_error = lambda *_: say("wrong: https tried and left")
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    server.serve_forever()


def silent():
    server = socket.create_server((SILENT, 443))
    kept = []
    while True:
        kept.append(server.accept()[0])
        say("silent: https tried, no answer given")


if __name__ == "__main__":
    for address in (REFUSE, SILENT, WRONG):
        threading.Thread(target=plain, args=(address,), daemon=True).start()
    threading.Thread(target=plain, args=("127.0.0.1", 8090), daemon=True).start()
    threading.Thread(target=silent, daemon=True).start()
    threading.Thread(target=wrong, args=(sys.argv[1],), daemon=True).start()
    while True:
        time.sleep(60)
