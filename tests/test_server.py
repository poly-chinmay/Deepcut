"""Server tests. No network: the collector is a stand-in. Run: python3 -m unittest tests/test_server.py"""
import http.client, json, os, plistlib, signal, socket, sqlite3, stat, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "tests")]
import engine, rank, server
from engine import Engine, make_request
from library import Library
from test_library import LibraryCase, NOW, TOPICS, seed


class StubCollector:
    def __init__(self, library): self.asked, self.stopped = [], False
    def start(self): pass
    def stop(self): self.stopped = True
    def status(self): return {"state": "idle", "message": "Nothing to do.", "queued": len(self.asked)}
    def ask(self, ids):
        self.asked += ids
        return self.status()


class ServerCase(LibraryCase):
    def setUp(self):
        super().setUp()
        self.app = self.dir / "app"
        (self.app / "icons").mkdir(parents=True)
        for name, text in (("index.html", "<h1>Deepcut</h1>"), ("app.js", "let a"), ("engine.wasm", "\0asm"), (".secret", "no"), ("icons/a b.png", "png"), ("odd", "?")):
            (self.app / name).write_text(text, "utf8")
        (self.dir / "outside.txt").write_text("private", "utf8")
        self.seed = seed(self.dir)
        self.start()

    def start(self):
        s = self.server = server.Server(0, self.dir / "state", TOPICS, seed=self.seed, app=self.app, engine=Engine(self.dir / "no-program"), collector=StubCollector)
        self.port, self.lib = s.server_port, s.library
        threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(s.finish)
        self.addCleanup(s.shutdown)

    def raw(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode(), {"X-Feed": "1"} if headers is None else headers)
        r = c.getresponse()
        return r, r.read()

    def call(self, method, path, body=None, headers=None):
        r, body = self.raw(method, path, body, headers)
        self.assertTrue(r.getheader("Content-Type").startswith("application/json"))
        return r.status, json.loads(body)

    def get(self, path):
        status, data = self.call("GET", "/api/" + path)
        self.assertEqual(status, 200, data)
        return data

    def post(self, path, body):
        status, data = self.call("POST", "/api/" + path, body)
        self.assertIn(status, (200, 201, 202), data)
        return data

    def feed(self, topic="alpha"): return self.get(f"feed?topics={topic}")["feeds"][topic]


class Endpoints(ServerCase):
    def test_state(self):
        state = self.get("state")
        self.assertEqual(set(state), {"version", "engine", "topics", "settings", "collector", "actions", "counts"})
        self.assertEqual((state["version"], state["engine"], state["counts"]), (2, "Python", {"videos": 52, "channels": 1}))
        self.assertEqual(state["topics"][0], {"id": "alpha", "name": "Alpha", "group": "Tests", "custom": False, "count": 52, "at": NOW})
        self.assertEqual(state["actions"], {"ratings": {}, "saved": [], "started": [], "watched": [], "channels": {}, "nights": [], "paths": {}})

    def test_feed(self):
        data = self.get("feed?topics=alpha,beta,nope")
        self.assertEqual((set(data["feeds"]), data["feeds"]["beta"]), ({"alpha", "beta"}, []))
        card = data["feeds"]["alpha"][0]
        self.assertEqual(set(card), {"id", "title", "channel", "channel_id", "views", "secs", "published_at", "snippet", "score", "parts", "why", "taste", "seen", "repeat", "usual"})
        self.assertEqual(self.get("feed")["feeds"], {})

    def test_what_you_do_changes_the_feed_and_survives_a_restart(self):
        bad, seen, blocked, follow = [v for v in self.feed() if v["id"].startswith("small")][:4]
        self.post("rate", {"id": bad["id"], "topic": "alpha", "good": False})
        self.post("watched", {"id": seen["id"], "on": True})
        self.post("channel", {"id": blocked["channel_id"], "rule": "block"})
        self.post("channel", {"id": follow["channel_id"], "rule": "follow"})
        self.post("save", {"id": seen["id"], "on": True})
        self.server.shutdown()
        self.server.finish()
        self.start()
        feed = {v["id"]: v for v in self.feed()}
        self.assertFalse({bad["id"], seen["id"], blocked["id"]} & set(feed))
        self.assertIn("from a channel you follow", feed[follow["id"]]["why"])
        self.assertEqual([(v["id"], v["topic"]) for v in self.get("state")["actions"]["saved"]], [(seen["id"], "alpha")])
        self.post("rate", {"id": bad["id"], "topic": "alpha", "good": None})
        self.assertIn(bad["id"], [v["id"] for v in self.feed()])

    def test_learning_paths(self):
        bad, hidden, seen, *_ = self.feed()
        self.post("rate", {"id": bad["id"], "topic": "alpha", "good": False})
        self.post("watched", {"id": seen["id"], "on": True})
        self.post("channel", {"id": hidden["channel_id"], "rule": "block"})
        found = self.get("path?topic=alpha")["videos"]
        self.assertTrue({bad["id"], seen["id"]} <= {v["id"] for v in found}, "what was watched is still part of the topic")
        self.assertNotIn(hidden["channel_id"], {v["channel_id"] for v in found})
        self.assertEqual(found[0]["topic"], "alpha")
        for path in ("path", "path?topic=nope"): self.assertEqual(self.call("GET", "/api/" + path)[0], 404)
        self.post("path", {"topic": "alpha", "path": {"steps": [{"name": "One", "videos": [seen["id"]]}], "out": []}})
        self.assertEqual(self.get("state")["actions"]["paths"]["alpha"]["steps"][0]["videos"][0]["title"], seen["title"])
        self.assertEqual(self.call("POST", "/api/path", {"topic": "alpha"})[0], 400)
        self.post("path", {"topic": "alpha", "path": None})
        self.assertEqual(self.get("state")["actions"]["paths"], {})

    def test_the_feed_moves_on_after_a_day(self):
        first = self.feed()[0]["id"]
        self.post("shown", {"ids": [first, "gone"], "at": time.time()})
        self.assertEqual(self.feed()[0]["id"], first)                    # the same all day
        self.post("shown", {"ids": [first], "at": time.time() - 86400})
        later = self.feed()
        self.assertNotEqual(later[0]["id"], first)
        self.assertEqual([v["seen"] for v in later if v["id"] == first], [.08])
        self.assertEqual(self.call("POST", "/api/shown", {"ids": "x", "at": 1})[0], 400)

    def test_tonight(self):
        pick = {"id": "small00", "topic": "alpha", "reasons": ["It is good."], "catch": None}
        self.post("tonight", {"night": "2027-01-02", "picks": [pick]})
        night, = self.get("state")["actions"]["nights"]
        self.assertEqual((night["night"], night["picks"][0]["title"], night["picks"][0]["reasons"]), ("2027-01-02", "Alpha lecture about subject00", ["It is good."]))
        self.assertEqual(self.call("POST", "/api/tonight", {"night": "2027-01-02"})[0], 400)

    def test_started(self):
        first = self.feed()[0]["id"]
        self.post("started", {"id": first, "on": True})
        self.assertNotIn(first, [v["id"] for v in self.feed()])
        self.assertEqual([(v["id"], v["topic"]) for v in self.get("state")["actions"]["started"]], [(first, "alpha")])
        self.post("watched", {"id": first, "on": True})
        self.assertEqual(self.get("state")["actions"]["started"], [])

    def test_taste_and_settings(self):
        for n in range(3): self.post("rate", {"id": f"chan{n}", "topic": "alpha", "good": True})
        self.assertEqual(self.post("settings", {"tuning": {"depth": .7}, "picks": ["alpha"]})["settings"]["tuning"], {"depth": .7})
        taste = self.get("taste")
        self.assertEqual(taste["taste"]["channels"][0]["name"], "Two")
        self.assertEqual((taste["tuning"], taste["defaults"], len(taste["ratings"])), ({"depth": .7}, rank.DEFAULTS, 3))
        self.assertEqual(set(taste["ratings"][0]), {"id", "title", "channel", "good", "topic"})

    def test_find_and_export(self):
        found = self.get("find?q=alpha%20subject12")["videos"]
        self.assertEqual([(v["id"], v["topic"]) for v in found], [("small12", "alpha")])
        self.assertEqual(self.get("find")["videos"], [])
        r, body = self.raw("GET", "/api/export")
        self.assertIn("attachment", r.getheader("Content-Disposition"))
        self.assertEqual(json.loads(body)["app"], "Deepcut")

    def test_topics_and_collect(self):
        status, data = self.call("POST", "/api/topics", {"name": "Jazz piano"})
        self.assertEqual((status, data["topic"]), (201, {"id": "custom-jazz-piano", "name": "Jazz piano", "group": "Your topics", "custom": True, "count": 0, "at": None}))
        self.assertEqual(self.post("collect", {"topics": ["custom-jazz-piano", "nope", 5, "custom-jazz-piano"]})["collector"]["queued"], 1)
        self.assertEqual(self.call("DELETE", "/api/topics/custom-jazz-piano"), (200, {"ok": True}))
        self.assertEqual(self.call("DELETE", "/api/topics/alpha")[0], 400)
        for body in ({}, {"topics": []}, {"topics": "alpha"}, {"topics": ["nope"]}): self.assertEqual(self.call("POST", "/api/collect", body)[0], 400)

    def test_taste_test(self):
        status, test = self.call("POST", "/api/tastetest", {"topic": "alpha"})
        self.assertEqual((status, set(test)), (201, {"id", "topic", "videos"}))
        self.assertEqual(self.get("tastetest")["sessions"], [])
        done = self.post(f"tastetest/{test['id']}", {"answers": {v["id"]: True for v in test["videos"]}})
        self.assertEqual((done["result"]["deepcut"]["would_watch"], done["overall"]["sessions"]), (5, 1))
        self.assertEqual(self.get("tastetest")["overall"], done["overall"])
        self.assertEqual(self.call("POST", "/api/tastetest/nope", {"answers": {}})[0], 404)

    def test_app_files(self):
        for path, kind, text in (("/", "text/html; charset=utf-8", b"<h1>"), ("/index.html?x=1", "text/html; charset=utf-8", b"<h1>"), ("/app.js", "text/javascript; charset=utf-8", b"let"),
                                 ("/engine.wasm", "application/wasm", b"\0asm"), ("/icons/a%20b.png", "image/png", b"png"), ("/odd", "application/octet-stream", b"?")):
            r, body = self.raw("GET", path, headers={})
            self.assertEqual((r.status, r.getheader("Content-Type"), body.startswith(text)), (200, kind, True), path)
            self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        escapes = ["/../outside.txt", "/%2e%2e/outside.txt", "/..%2foutside.txt", "/..%5coutside.txt", "//etc/passwd", "/icons", "/icons/", "/.secret", "/nope", "/a%00b", "/C:%5cx",
                   str(self.dir / "outside.txt"), "/icons/../../outside.txt", "/app.js/x", "/" + "x" * 5000]
        try: (self.app / "link.txt").symlink_to(self.dir / "outside.txt"); escapes.append("/link.txt")
        except OSError: pass                                        # Windows may not allow links
        for path in escapes: self.assertEqual(self.call("GET", path)[0], 404, path)


class Security(ServerCase):
    def test_who_may_call(self):
        me = f"127.0.0.1:{self.port}"
        for headers, ok in (({}, True), ({"Origin": "chrome-extension://abc"}, True), ({"Host": f"localhost:{self.port}"}, True), ({"Origin": f"http://{me}"}, True),
                            ({"Host": f"localhost:{self.port}", "Origin": f"http://localhost:{self.port}"}, True),
                            ({"Origin": "https://evil.example"}, False), ({"Origin": "null"}, False), ({"Origin": f"http://{me}.evil.example"}, False), ({"Origin": "http://127.0.0.1:1"}, False),
                            ({"Host": f"evil.example:{self.port}"}, False), ({"Host": f"evil.example:{self.port}", "Origin": f"http://evil.example:{self.port}"}, False), ({"Host": "127.0.0.1"}, False)):
            for path in ("/api/state", "/api/export", "/api/tastetest", "/"): self.assertEqual(self.raw("GET", path, headers=headers)[0].status, 200 if ok else 403, headers)
        for path in ("rate", "save", "watched", "channel", "settings", "topics", "collect", "tastetest", "tastetest/x"):
            for headers in ({}, {"X-Feed": "1", "Origin": "https://evil.example"}): self.assertEqual(self.call("POST", "/api/" + path, {"name": "Evil", "topics": ["alpha"]}, headers)[0], 403)
        self.assertEqual(self.call("DELETE", "/api/topics/alpha", headers={})[0], 403)
        self.assertEqual((len(self.get("state")["topics"]), self.server.collector.asked), (3, []))
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_bad_requests(self):
        for raw in (b"", b"{", b"[]", b"null", b"\xff\xfe", b"[" * 15000): self.assertEqual(self.call("POST", "/api/rate", raw)[0], 400, raw[:5])
        self.assertEqual(self.call("POST", "/api/rate", b"x" * 300_000)[0], 413)
        self.assertEqual(self.call("POST", "/api/rate", b"", {"X-Feed": "1", "Content-Length": "-5"})[0], 400)
        for method, path in (("GET", "/api"), ("GET", "/api/"), ("GET", "/api/nope"), ("GET", "/api/rate"), ("GET", "/api/state/x"), ("GET", "/api/__init__"), ("POST", "/api/feed"), ("POST", "/"), ("POST", "/app.js"), ("DELETE", "/api/topics")):
            self.assertEqual(self.call(method, path, {})[0], 404, path)
        self.assertEqual(self.call("PUT", "/api/feed")[0], 501)
        for path, body in (("rate", {"id": "chan0", "topic": "alpha"}), ("channel", {"id": "UC_two"}), ("save", {"id": "chan0"}), ("settings", {"x": 1}), ("topics", {})): self.assertEqual(self.call("POST", "/api/" + path, body)[0], 400, path)
        self.assertEqual(self.call("POST", "/api/save", {"id": "nope", "on": True})[0], 404)

    def test_a_bug_gives_a_plain_error(self):
        with mock.patch.object(Library, "counts", side_effect=RuntimeError("secret detail")): status, data = self.call("GET", "/api/state")
        self.assertEqual(status, 500)
        self.assertNotIn("secret", data["error"])
        with mock.patch.object(Library, "rate", side_effect=sqlite3.OperationalError("database or disk is full")): self.assertIn("full", self.call("POST", "/api/rate", {"good": True})[1]["error"])


class Engines(LibraryCase):
    def setUp(self):
        super().setUp()
        self.lib = self.open(seed=seed(self.dir))
        self.request = make_request(self.lib.rank_input(["alpha"]), now=NOW)

    def program(self, code):
        """A stand-in for the Blood program, written in Python."""
        path = self.dir / "program"
        path.write_text(f"#!{sys.executable}\nimport json, sys, time\n{code}\n", "utf8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return Engine(path, timeout=3)

    def test_cache(self):
        e = Engine(self.dir / "none")
        with mock.patch.object(rank, "rank", wraps=rank.rank) as real:
            first = e.rank(self.request)
            self.assertIs(e.rank(make_request(self.lib.rank_input(["alpha"]), now=NOW)), first)
            self.assertEqual(real.call_count, 1)
            self.lib.rate("chan0", "alpha", True)
            e.rank(make_request(self.lib.rank_input(["alpha"]), now=NOW, **self.lib.personal_input()))
            self.assertEqual(real.call_count, 2)
        self.assertEqual((first["engine"], e.name), ("Python", "Python"))

    @unittest.skipIf(os.name == "nt", "needs a script that can be run directly")
    def test_program_and_fallback(self):
        good = self.program(f"sys.path.insert(0, {str(ROOT / 'server')!r})\nimport rank\nassert sys.argv[1:] == ['rank']\nprint(json.dumps(rank.rank(json.load(sys.stdin))))")
        answer = good.rank(self.request)
        self.assertEqual((answer["engine"], good.name), ("Blood", "Blood"))
        expected = rank.rank(self.request)
        self.assertEqual(answer["feeds"], expected["feeds"])
        for code in ("sys.exit(1)", "print('{')", "print('[]')", "print('{\"feeds\": {}, \"taste\": {}}')", "time.sleep(30)", "print(json.dumps({'feeds': {'alpha': [{'id': 'x'}]}, 'taste': {}}))"):
            broken = self.program(code)
            if "sleep" in code: broken.timeout = .3
            answer = broken.rank(self.request)
            self.assertEqual((answer["engine"], answer["feeds"], broken.name), ("Python", expected["feeds"], "Python"), code)
            self.assertIn("Blood engine failed", self.noise.getvalue())

    @unittest.skipUnless(engine.PROGRAM.exists(), "the Blood engine is not built")
    def test_real_program(self):
        answer = Engine().rank(self.request)
        self.assertEqual((answer["engine"], answer["feeds"]), ("Blood", rank.rank(self.request)["feeds"]))


class Collecting(unittest.TestCase):
    def test_off_and_broken(self):
        with mock.patch.dict(os.environ, DEEPCUT_COLLECT="off"): off = server.make_collector(None)
        self.assertIsInstance(off, server.NoCollector)
        self.assertEqual(off.ask(["alpha"])["state"], "idle")
        with mock.patch.dict(os.environ, DEEPCUT_COLLECT=""), mock.patch.dict(sys.modules, collect=None), mock.patch.object(server, "log") as log:
            self.assertIn("doesn't work", server.make_collector(None).status()["message"])
        log.assert_called_once()


class Program(unittest.TestCase):
    """The real command, started as a user would."""
    def launch(self, port, folder):
        env = {**os.environ, "PORT": str(port), "STATE_DIR": folder, "DEEPCUT_COLLECT": "off"}
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {}
        return subprocess.Popen([sys.executable, str(ROOT / "server" / "server.py")], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **flags)

    def test_busy_port_and_stopping(self):
        for how in (signal.SIGINT, signal.SIGTERM):
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            with tempfile.TemporaryDirectory() as folder:
                first = self.launch(port, folder)
                try:
                    self.assertIn("Deepcut is running", first.stdout.readline())
                    _, said = self.launch(port, folder).communicate(timeout=20)
                    self.assertIn("already in use", said)
                    self.assertNotIn("Traceback", said)
                    if os.name == "nt": return                  # Ctrl+C can't be sent to one process there
                    first.send_signal(how)
                    out, err = first.communicate(timeout=10)
                    self.assertIn("Stopped.", out)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(first.returncode, 0)
                    self.assertFalse(list(Path(folder).glob("*-wal")))      # the library was closed properly
                finally:
                    if first.poll() is None: first.kill()
                    first.communicate()

    def test_bad_port(self):
        _, said = self.launch("abc", ".").communicate(timeout=20)
        self.assertIn("PORT must be a number", said)


class Autostart(unittest.TestCase):
    """Only what would be written. Nothing is installed."""
    def test_files(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import install_autostart as auto
        home, script = Path("/home/me"), str(ROOT / "server" / "server.py")
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "", "APPDATA": ""}), mock.patch.object(subprocess, "run") as run:
            path, text, on, off = auto.plan("darwin", "/my python/python3", home)
            self.assertEqual(plistlib.loads(text.encode())["ProgramArguments"], ["/my python/python3", script])
            self.assertEqual(plistlib.loads(text.encode())["KeepAlive"], {"SuccessfulExit": False})      # starts again after a crash
            self.assertEqual((path, on[0][-1]), (home / "Library/LaunchAgents/local.deepcut.plist", str(path)))
            path, text, on, off = auto.plan("linux", "/my 100% python/python3", home)
            self.assertEqual(path, home / ".config/systemd/user/deepcut.service")
            self.assertIn('ExecStart="/my 100%% python/python3" "', text)
            path, text, on, off = auto.plan("win32", "C:\\My Python\\python.exe", home)
            self.assertEqual((path.name, path.parent.name, on, off), ("Deepcut.cmd", "Startup", [], []))
            self.assertIn('/min "C:\\My Python\\python.exe" "', text)
            with mock.patch("builtins.print"): auto.main(["--print"])
            run.assert_not_called()


if __name__ == "__main__": unittest.main()
