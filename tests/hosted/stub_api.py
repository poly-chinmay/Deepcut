"""Stands in for the api behind the real edge, for test_edge.py: says what reached it. Standard library only."""
import json, socket, ssl, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NAME = socket.gethostname()
seen = {}                                            # how often each path was asked for here


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf8", "replace")
        path = self.path.partition("?")[0]
        seen[path] = seen.get(path, 0) + 1
        if path == "/api/slow": time.sleep(1)
        if path == "/api/die": self.close_connection = True; return
        status = {"/api/busy": 503, "/api/fault": 500, "/api/no": 401}.get(path, 200)
        text = json.dumps({"copy": NAME, "port": self.client_address[1], "times": seen[path], "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body, "fill": "x" * 2000}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(text)))
        self.send_header("Cache-Control", "private, no-store" if path.startswith("/api") or path.startswith("/new") else "public, max-age=1, stale-while-revalidate=86400" if path == "/short.js" else "public, max-age=300")
        if status == 503: self.send_header("Retry-After", "7")
        self.end_headers()
        if self.command != "HEAD": self.wfile.write(text)

    do_GET = do_HEAD = do_POST = do_DELETE = answer
    def log_message(self, *_): pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", 8000), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("/run/deepcut/tls.crt", "/run/deepcut/tls.key")
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    server.serve_forever()
