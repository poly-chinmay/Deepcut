"""Deepcut server. Runs on this computer only: python3 server/server.py"""
import errno, json, os, signal, socket, sqlite3, sys, threading, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, unquote, urlsplit
import inside
from ask import candidates
from engine import Engine, make_request
from library import Library, Refused, topics_ok
from rank import DEFAULTS, MAX_SECS
from send import Sender
from tastetest import TasteTest

HERE = Path(__file__).resolve().parent
APP = HERE.parent / "app"
SEED = HERE.parent / "data" / "library.json"
MAX_BODY = 20_000               # bytes
MAX_TOPICS = 100                # in one feed request
# For a learning path a well known video is as good as a small one, and more than a few from one channel are fine.
PATH = {"n": 300, "per_channel": 40}
PATH_TUNING = {"niche": .1, "max_views": 1e12}
# Written out, because on Windows other programs can change what Python's own list says.
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
         ".wasm": "application/wasm", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".ico": "image/x-icon", ".woff2": "font/woff2"}


def log(*a): print(*a, file=sys.stderr, flush=True)


class NoCollector:
    """Stands in when collecting is turned off or can't start, so the rest of Deepcut still works."""
    def __init__(self, message): self.message = message
    def start(self): pass
    def stop(self): pass
    def ask(self, topic_ids): return self.status()
    def status(self):
        return {"state": "idle", "message": self.message, "resting_until": None, "searches_left": 0, "pages_left": 0, "queued": 0, "done": 0, "last_at": None}

def make_collector(library):
    if os.environ.get("DEEPCUT_COLLECT", "").lower() == "off": return NoCollector("Getting new videos is turned off.")
    try:
        from collect import Collector
        return Collector(library)
    except Exception:
        log(traceback.format_exc())
        return NoCollector("Getting new videos doesn't work on this computer right now. Details are in the server window.")


class Handler(BaseHTTPRequestHandler):
    timeout = 15                # seconds a silent client may hold a connection

    # Answers

    def send(self, code, body, kind, **headers):
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     "X-Frame-Options": "DENY", **headers}.items(): self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD": self.wfile.write(body)

    def reply(self, code, data, **headers):
        self.send(code, json.dumps(data, ensure_ascii=False).encode("utf8", "replace"), TYPES[".json"], **headers)

    def send_error(self, code, message=None, explain=None):
        """The base class calls this for broken requests and unknown methods. Same JSON as everything else."""
        self.reply(code, {"error": "This request isn't supported."})

    # Requests

    def check_allowed(self, changes):
        """Only Deepcut's own page and extension may call: no other website, and no other name pointing at this address."""
        port, host, origin = self.server.server_port, self.headers.get("Host"), self.headers.get("Origin")
        ok = host in (f"127.0.0.1:{port}", f"localhost:{port}")
        ok = ok and (origin is None or origin.startswith("chrome-extension://") or origin == f"http://{host}")
        if not ok or (changes and self.headers.get("X-Feed") != "1"): raise Refused(403, "Only Deepcut can use this server.")

    def read_body(self):
        try: size = int(self.headers.get("Content-Length", 0))
        except ValueError: size = -1
        if size < 0: raise Refused(400, "The request could not be read.")
        # Closing with unread data would hide our answer from the client, so a moderate body is read anyway.
        raw = self.rfile.read(min(size, 1_000_000))
        if size > MAX_BODY: raise Refused(413, "The request is too large.")
        return raw

    def json_body(self, raw):
        try: body = json.loads(raw)
        except (ValueError, RecursionError): body = None
        if not isinstance(body, dict): raise Refused(400, "The request could not be read.")
        return body

    def answer(self):
        try:
            raw = self.read_body()
            self.check_allowed(self.command != "GET")
            url = urlsplit("http://x" + self.path) if self.path.startswith("/") else None
            path = unquote(url.path) if url else ""
            if self.command == "GET" and path != "/api" and not path.startswith("/api/"): return self.file(path)
            call, _, rest = path[len("/api/"):].partition("/")
            route = getattr(self, f"{self.command.lower()}_{call}{'_one' if rest else ''}", None) if call.isalpha() else None
            if not route: raise Refused(404, "There is nothing at this address.")
            about = [rest] if rest else []
            if self.command == "GET": about.append({k: v[0] for k, v in parse_qs(url.query).items()})
            if self.command == "POST": about.append(self.json_body(raw))
            route(*about)
        except Refused as e: self.reply(e.status, {"error": str(e)})
        except (ConnectionError, socket.timeout): self.close_connection = True     # the tab was closed
        except Exception as e:
            log(traceback.format_exc())
            full = isinstance(e, sqlite3.OperationalError) and "full" in str(e)
            self.reply(500, {"error": "This computer's disk is full, so nothing could be saved." if full else
                             "Something went wrong in the server. Details are in its window."})

    do_GET = do_POST = do_DELETE = answer

    def file(self, path):
        """One file of the app. Nothing outside its folder, no hidden files, no list of a folder."""
        app, parts = self.server.app, path.split("/")[1:]
        if path == "/": parts = ["index.html"]
        if any(not p or p.startswith(".") or set(p) & set("\\:\0") for p in parts): raise Refused(404, "There is nothing at this address.")
        try:
            found = app.joinpath(*parts).resolve()
            if app not in found.parents or not found.is_file(): raise FileNotFoundError
            body = found.read_bytes()
        except (OSError, ValueError): raise Refused(404, "There is nothing at this address.") from None
        self.send(200, body, TYPES.get(found.suffix.lower(), "application/octet-stream"), **{"Cache-Control": "no-cache"})

    def log_message(self, *a): pass

    # The API in docs/architecture.md: get_x is GET /api/x, and post_x_one is POST /api/x/<something>

    def get_state(self, query):
        library, counts = self.server.library, self.server.library.topic_counts()
        about = lambda t: {**{k: t[k] for k in ("id", "name", "group", "custom", "section", "about") if k in t}, **counts.get(t["id"], {"count": 0, "at": None})}
        self.reply(200, {"version": 2, "engine": self.server.engine.name, "topics": [about(t) for t in library.topics()], "settings": library.settings(),
                         "collector": self.server.collector.status(), "actions": library.actions(), "counts": library.counts()})

    def get_feed(self, query):
        library = self.server.library
        ids = [t for t in query.get("topics", "").split(",") if t][:MAX_TOPICS]
        found = library.rank_input(ids)
        feeds = self.server.engine.feeds(found, library.personal_input())
        picks = library.settings()["picks"]
        if set(picks) <= set(ids): library.want_inside(inside.to_read(feeds, [t for t in found["topics"] if t["id"] in picks]))     # not for a preview of one topic
        feeds = inside.add(feeds, found["topics"], library.inside())
        videos = {v["id"]: {k: x for k, x in v.items() if k != "hits"} for v in found["videos"]}
        usual = library.usual_views([videos[v["id"]] for feed in feeds.values() for v in feed])
        for v in videos.values(): v["usual"] = usual.get(v["channel_id"])
        self.reply(200, {"feeds": {t: [{**videos[v["id"]], **v} for v in feed] for t, feed in feeds.items()}, "at": int(time.time())})

    def get_path(self, query):
        """What a learning path can be made of: the topic's videos without anything personal, except for hidden channels. app/path.js puts them in order."""
        library = self.server.library
        found = library.rank_input([query.get("topic", "")])
        if not found["topics"]: raise Refused(404, "That topic doesn't exist.")
        topic, videos = found["topics"][0]["id"], {v["id"]: {k: x for k, x in v.items() if k != "hits"} for v in found["videos"]}
        feed = self.server.engine.feeds(found, {"tuning": PATH_TUNING, "block": library.personal_input()["block"]}, **PATH)[topic]
        self.reply(200, {"videos": [{**videos[v["id"]], **{k: v[k] for k in ("score", "parts")}, "topic": topic} for v in feed]})

    def get_find(self, query):
        library = self.server.library
        self.reply(200, {"videos": library.with_topic(library.find(query.get("q", ""))), "moments": library.find_moments(query.get("q", ""))})

    def get_ask(self, query):
        listed = lambda key: [x for x in query.get(key, "").split(",") if x][:MAX_TOPICS]
        try: low, high = (min(MAX_SECS, max(0, int(query[key]))) if key in query else other for key, other in (("min", None), ("max", MAX_SECS)))
        except ValueError: raise Refused(400, "A length is a number of seconds.") from None
        library = self.server.library
        answer = candidates(library, self.server.engine, listed("topics"), listed("words"), low, high)
        self.reply(200, inside.add_to_ask(answer, library.topics(), library.inside()))

    def get_taste(self, query):
        library = self.server.library
        learned = self.server.engine.rank(make_request({"topics": [], "videos": []}, **library.personal_input()))["taste"]
        ratings = [{k: r[k] for k in ("id", "title", "channel", "good", "topic")} for r in library.ratings()]
        self.reply(200, {"taste": learned, "tuning": library.settings()["tuning"], "defaults": DEFAULTS, "ratings": ratings})

    def get_export(self, query):
        self.reply(200, self.server.library.export(), **{"Content-Disposition": f'attachment; filename="deepcut-{time.strftime("%Y-%m-%d")}.json"'})

    def get_tastetest(self, query): self.reply(200, self.server.tastetest.history())

    def done(self, _=None): self.reply(200, {"ok": True})

    def post_rate(self, body):
        if "good" not in body: raise Refused(400, "A rating is true, false or null.")
        self.done(self.server.library.rate(body.get("id"), body.get("topic"), body["good"]))

    def post_save(self, body): self.done(self.server.library.save(body.get("id"), body.get("on")))
    def post_watched(self, body): self.done(self.server.library.watched(body.get("id"), body.get("on")))

    def post_started(self, body): self.done(self.server.library.started(body.get("id"), body.get("on")))
    def post_shown(self, body): self.done(self.server.library.shown(body.get("ids"), body.get("at")))

    def post_tonight(self, body): self.done(self.server.library.keep_night(body.get("night"), body.get("picks")))

    def post_path(self, body):
        if "path" not in body: raise Refused(400, "That isn't a learning path.")
        self.done(self.server.library.set_path(body.get("topic"), body["path"]))

    def post_channel(self, body):
        if "rule" not in body: raise Refused(400, "A channel can be followed, blocked or neither.")
        self.done(self.server.library.set_channel(body.get("id"), body["rule"]))

    def post_settings(self, body): self.reply(200, {"settings": self.server.library.save_settings(body)})

    def post_topics(self, body):
        topic = self.server.library.add_topic(body.get("name"))
        self.reply(201, {"topic": {**{k: topic[k] for k in ("id", "name", "group", "custom")}, "count": 0, "at": None}})

    def delete_topics_one(self, topic_id): self.done(self.server.library.delete_topic(topic_id))

    def post_collect(self, body):
        ids, known = body.get("topics"), {t["id"] for t in self.server.library.topics()}
        ids = [t for t in dict.fromkeys(i for i in ids if isinstance(i, str)) if t in known] if isinstance(ids, list) else []
        if not ids: raise Refused(400, "Pick at least one topic to update.")
        self.reply(202, {"collector": self.server.collector.ask(ids)})

    def post_tastetest(self, body): self.reply(201, self.server.tastetest.start(body.get("topic")))
    def post_tastetest_one(self, test_id, body): self.reply(200, self.server.tastetest.finish(test_id, body.get("answers")))


class Server(ThreadingHTTPServer):
    # On Windows this option would let two servers share the port without an error.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port, state_dir, topics, channels=None, seed=SEED, app=APP, engine=None, collector=make_collector):
        """Takes the port first: if another Deepcut has it, the library is not touched."""
        super().__init__(("127.0.0.1", port), Handler)
        try:
            self.app, self.engine = Path(app).resolve(), engine or Engine()
            self.library = Library(Path(state_dir) / "library.db", topics, channels or {}, seed)
            self.tastetest, self.collector, self.sender = TasteTest(self.library, self.engine), collector(self.library), Sender(self.library, state_dir)
        except BaseException:
            self.server_close()
            raise

    def server_bind(self):
        # The base class looks up this computer's name, which can take seconds on a Mac.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, socket.timeout)): log(traceback.format_exc())

    def finish(self):
        self.collector.stop()
        self.sender.stop()
        self.server_close()
        self.library.close()


def read_json(name, default=None):
    try: return json.loads((HERE / name).read_text("utf8"))
    except (OSError, ValueError) as e:
        if default is None: sys.exit(f"server/{name} could not be read: {e}")
        log(f"server/{name} could not be read: {e}")
        return default

def stop(*_): raise KeyboardInterrupt

def main():
    try:
        port = int(os.environ.get("PORT") or 8787)
        if not 0 < port < 65536: raise ValueError
    except ValueError: sys.exit("PORT must be a number from 1 to 65535.")
    topics, channels = read_json("topics.json"), read_json("channels.json", {})
    if not topics_ok(topics): sys.exit("server/topics.json does not have the right shape.")
    folder = Path(os.environ.get("STATE_DIR") or HERE / "state")
    signal.signal(signal.SIGTERM, stop)
    try:
        server = Server(port, folder, topics, channels)
        try:
            server.collector.start()
            server.sender.start()                                    # does nothing until an address is set: server/send.py
            print(f"Deepcut is running on http://127.0.0.1:{port}. Ranking with {server.engine.name}. Press Ctrl+C to stop.", flush=True)
            server.serve_forever()
        finally:
            for s in (signal.SIGINT, signal.SIGTERM): signal.signal(s, signal.SIG_IGN)     # a second Ctrl+C must not cut this short
            server.finish()
    except KeyboardInterrupt: print("\nStopped.", flush=True)
    except sqlite3.OperationalError as e:
        if "locked" in str(e): sys.exit(f"Another Deepcut is already using the library in {folder}. Stop that one first.")
        sys.exit(f"The server can't use its library in {folder}: {e}.")
    except OSError as e:
        if e.filename: sys.exit(f"The server can't use its folder {folder}: {e.strerror}.")
        if e.errno != errno.EADDRINUSE: sys.exit(f"Port {port} can't be used: {e.strerror}. To use another port, set PORT.")
        sys.exit(f"Port {port} is already in use. Deepcut may already be running in another window. To use another port, set PORT.")

if __name__ == "__main__": main()
