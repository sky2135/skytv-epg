"""Made-up names on this Mac whose https is missing, silent, good, wrong or sends back to http."""
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NAMES = {"refuse": "127.0.0.2", "silent": "127.0.0.3", "both": "127.0.0.4", "wrong": "127.0.0.5", "back": "127.0.0.6"}
BEGIN = time.time()


class Page(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    secure = False

    def do_GET(self):
        name = (self.headers.get("Host") or "").split(".")[0]
        scheme = "https" if self.secure else "http"
        mark = self.path.strip("/") or "top"
        if "favicon" not in mark and "apple-touch" not in mark:
            print(f"{time.time() - BEGIN:7.1f} s  {name} asked over {scheme} for {mark}", flush=True)
        if self.secure and name == "back":
            self.send_response(301)
            self.send_header("Location", f"http://{self.headers.get('Host')}{self.path}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        page = (f"""<!doctype html><meta name="viewport" content="width=device-width"><body style="font:24px -apple-system">
<p>{name} over {scheme} {mark}</p><p><a href="http://both.skycheck.test/link">Link</a></p>
<p><a href="#" onclick="location.replace('http://both.skycheck.test/replace');return false">Replace</a></p>
<p><a href="http://both.skycheck.test:8080/port">Port</a></p></body>""").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, *_):
        pass


class Secure(Page):
    secure = True


def plain(address, port=80):
    ThreadingHTTPServer((address, port), Page).serve_forever()


def secure(address, folder, certificate):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(f"{folder}/{certificate}.pem", f"{folder}/{certificate}.key")
    class Told(ThreadingHTTPServer):
        def finish_request(self, request, client_address):
            begin = time.time()
            try:
                request.settimeout(20)
                request.do_handshake()
            except (OSError, ssl.SSLError) as error:
                print(f"{time.time() - BEGIN:7.1f} s  {address} https tried, given up after {time.time() - begin:.1f} s: {type(error).__name__}", flush=True)
                return
            super().finish_request(request, client_address)

    server = Told((address, 443), Secure)
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    server.serve_forever()


def silent(address):
    server = socket.create_server((address, 443))
    kept = []
    while True:
        kept.append(server.accept()[0])
        print(f"{time.time() - BEGIN:7.1f} s  silent: https tried, no answer given", flush=True)


if __name__ == "__main__":
    folder = sys.argv[1]
    for name, address in NAMES.items():
        threading.Thread(target=plain, args=(address,), daemon=True).start()
    threading.Thread(target=plain, args=(NAMES["both"], 8080), daemon=True).start()
    threading.Thread(target=silent, args=(NAMES["silent"],), daemon=True).start()
    for name, certificate in (("both", "good"), ("back", "good"), ("wrong", "wrong")):
        threading.Thread(target=secure, args=(NAMES[name], folder, certificate), daemon=True).start()
    while True:
        time.sleep(60)
