"""Feed server for the new-tab page. Runs on this computer only: python3 server.py"""
import json, os, subprocess, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import rank, scrape

HERE = Path(__file__).parent
PORT = int(os.environ.get("PORT", 8787))
WAIT = 600                      # seconds before the same topic is fetched again
FEED, RATINGS = HERE / "feed.json", HERE / "ratings.json"
BLOOD = HERE / "blood-scraper" / "blood-scrape"
TOPICS = json.loads((HERE / "topics.json").read_text("utf8"))
busy, files = threading.Lock(), threading.Lock()

def load(p, default): return json.loads(p.read_text("utf8")) if p.exists() else default

def save(p, data):
    tmp = p.with_suffix(".tmp"); tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf8"); tmp.replace(p)

def read_pages(topics, folder):
    """Blood when it is built, otherwise Python. Both give the same videos."""
    if BLOOD.exists():
        (folder / "topics.json").write_text(json.dumps(topics), "utf8")
        try:
            subprocess.run([str(BLOOD), str(folder / "topics.json"), str(folder / "out.json"), str(folder), "parse"], check=True, capture_output=True, timeout=60)
            return json.loads((folder / "out.json").read_text("utf8")), "Blood"
        except (OSError, subprocess.SubprocessError) as e: print("Blood reader failed, using Python:", e)
    return [{"topic": t, "query": q, "videos": scrape.parse((folder / f"{i}-{j}.html").read_text("utf8"))}
            for i, (t, c) in enumerate(topics.items()) for j, q in enumerate(c["queries"])], "Python"

def refresh(names):
    """Scrape the named topics. Nothing is saved unless every page arrives, so a block keeps the old feed."""
    feed = load(FEED, {})
    todo = {t: TOPICS[t] for t in names if t in TOPICS and time.time() - feed.get(t, {}).get("at", 0) > WAIT}
    if not todo: return feed
    stop = threading.Event()
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        def get(job):
            if stop.is_set(): return
            try: (folder / job[0]).write_text(scrape.download(job[1]), "utf8")
            except Exception: stop.set(); raise
        with ThreadPoolExecutor(3) as ex:
            list(ex.map(get, [(f"{i}-{j}.html", q) for i, c in enumerate(todo.values()) for j, q in enumerate(c["queries"])]))
        rows, reader = read_pages(todo, folder)
    skip = {i for i, r in load(RATINGS, {}).items() if not r["good"]}
    for t, c in todo.items():
        feed[t] = {"at": int(time.time()), "reader": reader, "videos": rank.feed([r for r in rows if r["topic"] == t], c["terms"], skip)}
    save(FEED, feed)
    return feed

class Handler(BaseHTTPRequestHandler):
    def reply(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def allowed(self):
        """Only this computer's extension may call: no other website, and no renamed host."""
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}") and (origin is None or origin.startswith("chrome-extension://"))

    def do_GET(self):
        if not self.allowed(): return self.reply(403, {"error": "not allowed"})
        if self.path == "/feed": return self.reply(200, load(FEED, {}))
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed() or self.headers.get("X-Feed") != "1": return self.reply(403, {"error": "not allowed"})
        try: body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 20000)))
        except ValueError: return self.reply(400, {"error": "bad request"})
        if self.path == "/refresh":
            if not busy.acquire(blocking=False): return self.reply(409, {"error": "Already refreshing"})
            try: self.reply(200, refresh(body.get("topics", [])))
            except Exception as e:
                print("refresh failed:", repr(e)); self.reply(502, {"error": "YouTube didn't answer normally, so you're seeing the saved feed"})
            finally: busy.release()
        elif self.path == "/rate" and isinstance(body.get("id"), str):
            with files:
                r = load(RATINGS, {})
                if body.get("good") is None: r.pop(body["id"], None)
                else: r[body["id"]] = {"topic": str(body.get("topic")), "title": str(body.get("title")), "good": bool(body["good"])}
                save(RATINGS, r)
            self.reply(200, {"ok": True})
        else: self.reply(404, {"error": "not found"})

    def log_message(self, *a): pass

if __name__ == "__main__":
    print(f"Feed server on http://127.0.0.1:{PORT}. Reading pages with {'Blood' if BLOOD.exists() else 'Python'}. Ctrl+C stops it.")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
