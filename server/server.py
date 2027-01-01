"""Deepcut server. Runs on this computer only: python3 server/server.py"""
import errno, json, os, socket, subprocess, sys, tempfile, threading, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
import rank, scrape
from store import Refused, Store, topics_ok

HERE = Path(__file__).resolve().parent
SEED = HERE.parent / "extension" / "saved-feed.json"
BLOOD = HERE / "blood-scraper" / "blood-scrape"
WAIT = 600                      # seconds before the same topic is fetched again
PAUSE = 0.7                     # seconds each downloader rests between pages, to be gentle on YouTube
PARALLEL = 2
MAX_BODY = 20_000               # bytes


def log(*a): print(*a, file=sys.stderr, flush=True)

def topics(n): return f"{n} topic" if n == 1 else f"{n} topics"


# Reading pages

def read_with_blood(topic, pages):
    """Rows from the Blood reader. Raises on any trouble, and the caller then uses Python."""
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        (folder / "topics.json").write_text(json.dumps([topic]), "utf8")
        for j, html in enumerate(pages): (folder / f"0-{j}.html").write_text(html, "utf8")
        subprocess.run([str(BLOOD), str(folder / "topics.json"), str(folder / "out.json"), d, "parse"],
                       check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        rows = json.loads((folder / "out.json").read_text("utf8"))
    if [(r["topic"], r["query"]) for r in rows] != [(topic["id"], q) for q in topic["queries"]]: raise ValueError("wrong rows")
    if not any(r["videos"] for r in rows): raise ValueError("no videos")
    return rows

def read_pages(topic, pages):
    """Blood when it is built, otherwise Python. Both give the same videos."""
    if BLOOD.exists():
        try: return read_with_blood(topic, pages), "Blood"
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e: log("Blood reader failed, using Python:", repr(e))
    rows = [{"topic": topic["id"], "query": q, "videos": scrape.parse(html)} for q, html in zip(topic["queries"], pages)]
    if not any(r["videos"] for r in rows) and not all(map(scrape.nothing_found, pages)): raise scrape.BadPage(scrape.UNREADABLE)
    return rows, "Python"


class Updater:
    """Runs one update at a time in the background."""
    def __init__(self, store):
        self.store, self.lock, self.stop, self.job = store, threading.Lock(), threading.Event(), None

    def status(self):
        with self.lock: return self.job and dict(self.job)

    def change(self, **fields):
        with self.lock: self.job = {**self.job, **fields}

    def start(self, ids):
        known = self.store.topics()
        ids = [t for t in dict.fromkeys(i for i in ids if isinstance(i, str)) if t in known] if isinstance(ids, list) else []
        if not ids: raise Refused(400, "Pick at least one topic to update.")
        _, feeds, _ = self.store.snapshot()
        fresh = [t for t in ids if t in feeds and 0 <= time.time() - feeds[t]["at"] < WAIT]
        todo = [t for t in ids if t not in fresh]
        with self.lock:
            if self.job and self.job["state"] == "running": raise Refused(409, "An update is already running.")
            self.job = job = {"state": "running", "done": 0, "total": sum(len(known[t]["queries"]) for t in todo),
                              "topics": todo, "fresh": fresh, "message": "Starting the update."}
        try: threading.Thread(target=self.run, args=([known[t] for t in todo], len(fresh)), daemon=True).start()
        except RuntimeError:
            self.change(state="failed", message="The update could not start. Try again.")
            raise
        return job

    def run(self, todo, fresh):
        """Every way out of here sets a final state, so the app never waits for a dead job."""
        updated, empty = 0, []
        try:
            for topic in todo:
                if not self.store.has(topic): continue                    # deleted during this update
                self.change(message=f"Searching YouTube for {topic['name']}.")
                pages = self.download(topic)
                if pages is None: continue
                rows, reader = read_pages(topic, pages)
                found = rank.candidates(rows, topic["terms"])
                if not self.store.save_feed(topic, reader, found): continue
                if found: updated += 1
                else: empty.append(topic["name"])
            said = [f"Updated {topics(updated)}."] if updated else []
            if empty: said.append(f"Found no fitting videos for {', '.join(empty)}.")
            if fresh: said.append(f"Skipped {topics(fresh)} updated less than 10 minutes ago.")
            self.change(state="done", message=" ".join(said) or "Nothing was updated.")
        except BaseException as e:
            if not isinstance(e, scrape.PageError): log(traceback.format_exc())
            said = str(e) if isinstance(e, scrape.PageError) else "Something went wrong on this computer, so the update stopped. Details are in the server window."
            if updated: said += f" {topics(updated).capitalize()} updated before that."
            self.change(state="failed", message=said + " Your saved videos are still here.")

    def download(self, topic):
        """All pages of one topic, two at a time, or None if it is deleted meanwhile.
        The first problem stops both downloaders and is raised here."""
        queries = topic["queries"]
        pages, problems, todo, lock = [None] * len(queries), [], list(enumerate(queries)), threading.Lock()
        halt = threading.Event()
        def work():
            while not (halt.is_set() or self.stop.is_set()) and self.store.has(topic):
                with lock:
                    if not todo: return
                    i, query = todo.pop(0)
                try: pages[i] = scrape.download(query)
                except BaseException as e:
                    problems.append(e)
                    halt.set()
                    return
                with self.lock: self.job = {**self.job, "done": self.job["done"] + 1}
                halt.wait(PAUSE)
        # Plain daemon threads: a thread pool would keep Ctrl+C waiting for a slow page.
        workers = [threading.Thread(target=work, daemon=True) for _ in range(PARALLEL)]
        for w in workers: w.start()
        for w in workers: w.join()
        # Two pages can fail together. A block matters most, so it is the one reported.
        if problems: raise next((p for p in problems if isinstance(p, scrape.Blocked)), problems[0])
        if self.stop.is_set(): raise scrape.PageError("The server was stopped.")
        return None if None in pages else pages


# HTTP

class Handler(BaseHTTPRequestHandler):
    timeout = 15                # seconds a silent client may hold a connection

    def reply(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf8", "replace")
        self.send_response(code)
        for k, v in (("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(body))),
                     ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")): self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD": self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        """The base class calls this for broken requests and unknown methods. Same JSON as everything else."""
        self.reply(code, {"error": "This request isn't supported."})

    def check_allowed(self, changes):
        """Only this computer's extension may call: no other website, and no other name pointing at this address."""
        port, origin = self.server.server_port, self.headers.get("Origin")
        ok = self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")
        ok = ok and (origin is None or origin.startswith("chrome-extension://"))
        if not ok or (changes and self.headers.get("X-Feed") != "1"): raise Refused(403, "Only the Deepcut extension can use this server.")

    def read_body(self):
        try: size = int(self.headers.get("Content-Length", 0))
        except ValueError: size = -1
        if size < 0: raise Refused(400, "The request could not be read.")
        # Closing with unread data would hide our answer from the client, so a moderate body is read anyway.
        raw = self.rfile.read(min(size, 1_000_000))
        if size > MAX_BODY: raise Refused(413, "The request is too large.")
        return raw

    def answer(self, routes, changes=False):
        try:
            raw = self.read_body()
            self.check_allowed(changes)
            path = self.path.split("?")[0]
            if self.command == "DELETE" and path.startswith("/topics/"): return self.reply(*self.delete_topic(path[len("/topics/"):]))
            if path not in routes: raise Refused(404, "There is nothing at this address.")
            self.reply(*(routes[path](self.json_body(raw)) if self.command == "POST" else routes[path]()))
        except Refused as e: self.reply(e.status, {"error": str(e)})
        except (ConnectionError, socket.timeout): self.close_connection = True     # the tab was closed
        except Exception:
            log(traceback.format_exc())
            self.reply(500, {"error": "Something went wrong in the server. Details are in its window."})

    def json_body(self, raw):
        try: body = json.loads(raw)
        except (ValueError, RecursionError): body = None
        if not isinstance(body, dict): raise Refused(400, "The request could not be read.")
        return body

    def do_GET(self): self.answer({"/state": self.state, "/feed": self.feed, "/job": self.job, "/ratings": self.ratings})
    def do_POST(self): self.answer({"/refresh": self.refresh, "/topics": self.add_topic, "/rate": self.rate}, changes=True)
    def do_DELETE(self): self.answer({}, changes=True)

    def state(self):
        listed, feeds, ratings = self.server.store.snapshot()
        return 200, {"version": 1, "job": self.server.updater.status(), "topics": [self.about(t, feeds.get(t["id"]), ratings) for t in listed]}

    def about(self, topic, feed, ratings):
        return {**{k: topic[k] for k in ("id", "name", "group")}, "custom": self.server.store.is_custom(topic["id"]),
                "at": feed["at"] if feed else None, "count": len(rank.feed(feed["candidates"], ratings)) if feed else 0}

    def feed(self):
        listed, feeds, ratings = self.server.store.snapshot()
        found = ((t["id"], feeds[t["id"]]) for t in listed if t["id"] in feeds)
        return 200, {"feeds": {i: {"at": f["at"], "reader": f["reader"], "videos": rank.feed(f["candidates"], ratings)} for i, f in found}}

    def job(self): return 200, {"job": self.server.updater.status()}
    def ratings(self): return 200, {"ratings": self.server.store.snapshot()[2]}
    def refresh(self, body): return 202, {"job": self.server.updater.start(body.get("topics"))}
    def add_topic(self, body): return 201, {"topic": self.about(self.server.store.add_topic(body.get("name")), None, {})}

    def delete_topic(self, topic_id):
        self.server.store.delete_topic(topic_id)
        return 200, {"ok": True}

    def rate(self, body):
        self.server.store.rate(body)
        return 200, {"ok": True}

    def log_message(self, *a): pass


class Server(ThreadingHTTPServer):
    # On Windows this option would let two servers share the port without an error.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port, state_dir, built_in, seed=SEED):
        super().__init__(("127.0.0.1", port), Handler)
        try: self.store = Store(state_dir, built_in, seed)
        except BaseException:
            self.server_close()
            raise
        self.updater = Updater(self.store)

    def server_bind(self):
        # The base class looks up this computer's name, which can take seconds on a Mac.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def main():
    try:
        port = int(os.environ.get("PORT") or 8787)
        if not 0 < port < 65536: raise ValueError
    except ValueError: sys.exit("PORT must be a number from 1 to 65535.")
    try: built_in = json.loads((HERE / "topics.json").read_text("utf8"))
    except (OSError, ValueError) as e: sys.exit(f"server/topics.json could not be read: {e}")
    if not topics_ok(built_in): sys.exit("server/topics.json does not have the right shape.")
    folder = Path(os.environ.get("STATE_DIR") or HERE / "state")
    try: server = Server(port, folder, built_in)
    except OSError as e:
        if e.filename: sys.exit(f"The server can't use its folder {folder}: {e.strerror}.")
        if e.errno != errno.EADDRINUSE: sys.exit(f"Port {port} can't be used: {e.strerror}. To use another port, set PORT.")
        sys.exit(f"Port {port} is already in use. Deepcut may already be running in another window. To use another port, set PORT.")
    print(f"Deepcut is running on http://127.0.0.1:{port}. Reading pages with {'Blood' if BLOOD.exists() else 'Python'}. Press Ctrl+C to stop.", flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: print("\nStopped.")
    finally:
        server.updater.stop.set()
        server.server_close()

if __name__ == "__main__": main()
