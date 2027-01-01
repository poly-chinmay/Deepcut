"""Server tests. No network: scrape.download is always replaced. Run: python3 -m unittest tests/test_server.py"""
import contextlib, email.message, http.client, io, json, os, signal, socket, ssl, subprocess, sys, tempfile, threading, time, unittest, urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import rank, scrape, server, store

SAMPLES = Path(os.environ.get("SAMPLE_PAGES", "sample-pages"))          # real saved pages, used only where they exist

def topic(i, name): return {"id": i, "name": name, "group": "Tests", "queries": [f"{i} q{n}" for n in range(4)], "terms": [i]}
TOPICS = [topic("alpha", "Alpha"), topic("beta", "Beta"), topic("gamma", "Gamma")]

def page(query, count=3):
    """A tiny page with the same structure as YouTube's."""
    slug = query.replace(" ", "")[:8]
    videos = [{"videoRenderer": {"videoId": f"{slug}_{n}", "title": {"runs": [{"text": f"{query} talk {n}"}]}, "ownerText": {"runs": [{"text": f"Channel {n}"}]},
        "viewCountText": {"simpleText": "8,123 views"}, "lengthText": {"simpleText": "1:02:03"}, "publishedTimeText": {"simpleText": "2 years ago"}}} for n in range(count)]
    return f"<script>var ytInitialData = {json.dumps({'contents': videos})};</script>"

class StubRank:
    """Stands in for rank.py, so these tests check the server alone."""
    @staticmethod
    def candidates(rows, terms):
        found = {v["id"]: {**v, "parts": dict.fromkeys(rank.WEIGHTS, 1), "score": 1, "searches": 1} for r in rows for v in r["videos"]}
        return list(found.values())
    @staticmethod
    def feed(candidates, ratings, n=24):
        return [{"id": c["id"], "title": c["title"]} for c in candidates if ratings.get(c["id"], {}).get("good") is not False][:n]


class ServerCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.seed = self.dir / "saved-feed.json"
        old = {"id": "old_alpha", "title": "An old alpha video", "channel": "Old", "views": 900, "secs": 900, "published": "", "age_days": None,
               "parts": dict.fromkeys(rank.WEIGHTS, 1), "score": 1, "searches": 1}
        self.seed.write_text(json.dumps({"version": 1, "topics": [], "feeds": {"alpha": {"at": 1000, "reader": "Python", "videos": [old]}},
                                         "candidates": {"alpha": [old] * 70}}), "utf8")
        self.asked = []
        self.replace(server, "rank", StubRank)
        self.replace(server, "PAUSE", 0)
        self.replace(server, "BLOOD", self.dir / "no-blood")
        self.replace(scrape, "download", self.download)
        self.noise = io.StringIO()
        quiet = contextlib.redirect_stderr(self.noise)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.start()

    def replace(self, target, name, value):
        patch = mock.patch.object(target, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def start(self):
        s = self.server = server.Server(0, self.dir / "state", TOPICS, self.seed)
        self.port = s.server_port
        threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)

    def download(self, query):
        self.asked.append(query)
        return page(query)

    def call(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        raw = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        c.request(method, path, raw, {"X-Feed": "1"} if headers is None else headers)
        r = c.getresponse()
        self.assertTrue(r.getheader("Content-Type").startswith("application/json"))
        return r.status, json.loads(r.read())

    def refresh(self, *ids):
        status, data = self.call("POST", "/refresh", {"topics": list(ids)})
        self.assertEqual(status, 202, data)
        return self.finish()

    def finish(self):
        for _ in range(500):
            job = self.call("GET", "/job")[1]["job"]
            if job["state"] != "running": return job
            time.sleep(0.01)
        self.fail("the job never ended")

    def feeds(self): return self.call("GET", "/feed")[1]["feeds"]
    def rate(self, video, good, **more):
        return self.call("POST", "/rate", {"id": video, "good": good, "topic": "alpha", "title": "T", "channel": "C", "secs": 600, **more})


class Endpoints(ServerCase):
    def test_first_run_uses_the_seed(self):
        status, state = self.call("GET", "/state")
        self.assertEqual((status, state["version"], state["job"]), (200, 1, None))
        self.assertEqual(state["topics"][0], {"id": "alpha", "name": "Alpha", "group": "Tests", "custom": False, "at": 1000, "count": 24})
        self.assertEqual((state["topics"][1]["at"], state["topics"][1]["count"]), (None, 0))
        self.assertEqual(list(self.feeds()), ["alpha"])
        self.assertEqual(len(self.server.store.feeds["alpha"]["candidates"]), 60)
        self.assertEqual(self.call("GET", "/ratings"), (200, {"ratings": {}}))

    def test_refresh(self):
        job = self.refresh("alpha", "beta", "alpha", "nope")
        self.assertEqual((job["state"], job["done"], job["total"], job["topics"], job["fresh"]), ("done", 8, 8, ["alpha", "beta"], []))
        feed = self.feeds()["beta"]
        self.assertEqual((feed["reader"], len(feed["videos"])), ("Python", 12))
        self.assertLess(abs(feed["at"] - time.time()), 30)

    def test_recent_topics_are_skipped(self):
        self.refresh("alpha")
        self.asked.clear()
        job = self.refresh("alpha", "beta")
        self.assertEqual((job["topics"], job["fresh"], len(self.asked)), (["beta"], ["alpha"], 4))
        job = self.refresh("alpha")
        self.assertEqual((job["state"], job["total"], len(self.asked)), ("done", 0, 4))

    def test_refresh_needs_a_known_topic(self):
        for body in ({}, {"topics": []}, {"topics": ["nope"]}, {"topics": "alpha"}, {"topics": [1, None, {}]}, {"topics": {"alpha": 1}}):
            self.assertEqual(self.call("POST", "/refresh", body)[0], 400, body)

    def test_one_update_at_a_time_and_two_downloads(self):
        gate, lock, active, most = threading.Event(), threading.Lock(), [0], [0]
        def slow(query):
            with lock:
                active[0] += 1
                most[0] = max(most[0], active[0])
            gate.wait(5)
            with lock: active[0] -= 1
            return page(query)
        with mock.patch.object(scrape, "download", slow):
            results = []
            callers = [threading.Thread(target=lambda: results.append(self.call("POST", "/refresh", {"topics": ["alpha"]})[0])) for _ in range(6)]
            for c in callers: c.start()
            for c in callers: c.join()
            self.assertEqual(sorted(results), [202] + [409] * 5)
            gate.set()
            self.assertEqual(self.finish()["state"], "done")
        self.assertEqual(most[0], 2)

    def test_rating_changes_the_next_feed_and_survives_a_restart(self):
        self.refresh("alpha")
        first = self.feeds()["alpha"]["videos"][0]["id"]
        self.assertEqual(self.rate(first, False, title="Bad \ud800\n title"), (200, {"ok": True}))
        self.assertNotIn(first, [v["id"] for v in self.feeds()["alpha"]["videos"]])
        self.assertEqual(self.call("GET", "/ratings")[1]["ratings"][first], {"good": False, "topic": "alpha", "title": "Bad title", "channel": "C", "secs": 600})
        self.start()
        self.assertIn(first, self.call("GET", "/ratings")[1]["ratings"])
        self.assertEqual(self.call("POST", "/rate", {"id": first, "good": None})[0], 200)
        self.assertEqual(self.feeds()["alpha"]["videos"][0]["id"], first)

    def test_bad_ratings(self):
        for change in ({"id": 5}, {"id": "../x"}, {"good": "yes"}, {"good": 1}, {"topic": "nope"}, {"topic": []}, {"title": None}, {"secs": "9"}, {"secs": float("nan")}, {"secs": True}):
            body = {"id": "abc", "good": True, "topic": "alpha", "title": "T", "channel": "C", "secs": 1, **change}
            self.assertEqual(self.call("POST", "/rate", body)[0], 400, change)
        self.assertEqual(self.call("POST", "/rate", {"id": "abc"})[0], 400)
        self.assertEqual(self.call("GET", "/ratings")[1]["ratings"], {})

    def test_many_ratings_at_once_are_all_kept(self):
        callers = [threading.Thread(target=self.rate, args=(f"v{n}", True)) for n in range(20)]
        for c in callers: c.start()
        for c in callers: c.join()
        self.assertEqual(len(json.loads((self.dir / "state" / "ratings.json").read_text("utf8"))), 20)


class CustomTopics(ServerCase):
    def add(self, name): return self.call("POST", "/topics", {"name": name})

    def test_add_refresh_restart_delete(self):
        status, data = self.add("  Sourdough   baking ")
        self.assertEqual((status, data["topic"]), (201, {"id": "custom-sourdough-baking", "name": "Sourdough baking", "group": "Your topics", "custom": True, "at": None, "count": 0}))
        self.assertEqual(self.refresh("custom-sourdough-baking")["state"], "done")
        self.assertTrue(all(q.startswith("Sourdough baking ") for q in self.asked))
        self.start()
        self.assertIn("custom-sourdough-baking", self.feeds())
        self.assertEqual(self.call("DELETE", "/topics/custom-sourdough-baking"), (200, {"ok": True}))
        self.assertNotIn("custom-sourdough-baking", self.feeds())
        self.assertEqual(len(self.call("GET", "/state")[1]["topics"]), 3)

    def test_refusals(self):
        for name in (None, 5, "", "a", "x" * 61, "\n\t ", "!!!", ["ab"]): self.assertEqual(self.add(name)[0], 400, name)
        self.assertEqual(self.add("ALPHA")[0], 409)
        self.assertEqual(self.call("DELETE", "/topics/alpha")[0], 400)
        self.assertEqual(self.call("DELETE", "/topics/nope")[0], 404)
        for n in range(30): self.assertEqual(self.add(f"Topic {n}")[0], 201)
        self.assertEqual(self.add("One more")[0], 400)

    def test_any_language_gets_a_unique_safe_id(self):
        ids = [self.add(n)[1]["topic"]["id"] for n in ("機械学習", "Машинное обучение", "हिन्दी साहित्य", "Café müsic", "C++", "C#")]
        self.assertEqual(len(set(ids)), 6)
        for i in ids: self.assertRegex(i, r"^[a-z0-9-]+$")
        self.assertIn("हिन्दी साहित्य", store.make_terms("हिन्दी साहित्य"))

    def test_queries_and_terms(self):
        self.assertEqual(store.make_terms("The history of databases"), ["the history of databases", "the history of database", "history|histories + databases|database"])
        self.assertEqual(store.make_terms("C++"), ["c++"])
        self.assertIn("Compilers from scratch", store.make_queries("Compilers"))
        self.assertNotIn("Roman history from scratch", store.make_queries("Roman history"))
        for name in ("Compilers", "Physics lecture", "Jazz explained"): self.assertIn(len(store.make_queries(name)), (4, 5))

    def test_deleted_during_its_update(self):
        new = self.add("Jazz")[1]["topic"]["id"]
        gate, begun = threading.Event(), threading.Event()
        def slow(query):
            begun.set()
            gate.wait(5)
            return page(query)
        with mock.patch.object(scrape, "download", slow):
            self.call("POST", "/refresh", {"topics": [new]})
            begun.wait(5)
            self.assertEqual(self.call("DELETE", f"/topics/{new}")[0], 200)
            gate.set()
            self.finish()
        self.assertNotIn(new, self.server.store.feeds)

    def test_deleted_and_replaced_during_its_update(self):
        """C++ and C# get the same id, so the videos of one must not land under the other."""
        new = self.add("C++")[1]["topic"]["id"]
        def swap(query):
            self.asked.append(query)
            if len(self.asked) == 1:
                self.server.store.delete_topic(new)
                self.assertEqual(self.server.store.add_topic("C#")["id"], new)
            return page(query)
        with mock.patch.object(scrape, "download", swap): job = self.refresh(new)
        self.assertEqual(job["state"], "done")
        self.assertTrue(job["message"])
        self.assertNotIn("Updated", job["message"])
        self.assertNotIn(new, self.feeds())
        self.assertLess(len(self.asked), 5)                 # no more requests for a topic that is gone

    def test_crash_halfway_through_a_delete(self):
        new = self.add("C++")[1]["topic"]["id"]
        self.refresh(new)
        (self.dir / "state" / "topics.json").write_text("[]", "utf8")     # the topic is gone, its videos are not yet
        self.start()
        self.assertNotIn(self.add("C#")[1]["topic"]["id"], self.feeds())


class Security(ServerCase):
    def test_who_may_call(self):
        me = f"127.0.0.1:{self.port}"
        for headers, status in (({}, 200), ({"Origin": "chrome-extension://abc"}, 200), ({"Host": f"localhost:{self.port}"}, 200),
                                ({"Origin": "https://evil.example"}, 403), ({"Origin": "null"}, 403), ({"Origin": f"http://{me}"}, 403),
                                ({"Host": f"evil.example:{self.port}"}, 403), ({"Host": "127.0.0.1"}, 403)):
            for path in ("/state", "/feed", "/job", "/ratings"): self.assertEqual(self.call("GET", path, headers=headers)[0], status, headers)
        for method, path in (("POST", "/refresh"), ("POST", "/rate"), ("POST", "/topics"), ("DELETE", "/topics/alpha")):
            self.assertEqual(self.call(method, path, {"topics": ["alpha"]}, headers={})[0], 403)
            self.assertEqual(self.call(method, path, {"topics": ["alpha"]}, headers={"X-Feed": "1", "Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_bad_requests(self):
        for raw in (b"", b"{", b"[]", b"null", b"\xff\xfe", b"[" * 15000): self.assertEqual(self.call("POST", "/rate", raw)[0], 400, raw[:5])
        self.assertEqual(self.call("POST", "/rate", b"x" * 300_000)[0], 413)
        self.assertEqual(self.call("POST", "/rate", b"", {"X-Feed": "1", "Content-Length": "-5"})[0], 400)
        for method, path in (("GET", "/nope"), ("GET", "/refresh"), ("POST", "/feed"), ("DELETE", "/feed")): self.assertEqual(self.call(method, path, {})[0], 404)
        self.assertEqual(self.call("PUT", "/feed")[0], 501)

    def test_a_bug_gives_a_plain_error(self):
        with mock.patch.object(StubRank, "feed", side_effect=RuntimeError("secret detail")):
            status, data = self.call("GET", "/feed")
        self.assertEqual(status, 500)
        self.assertNotIn("secret", data["error"])


class Trouble(ServerCase):
    def test_block_midway_keeps_old_results_and_resumes(self):
        def blocked_at_beta(query):
            self.asked.append(query)
            if query == "beta q1": raise scrape.Blocked(scrape.BLOCKED)
            return page(query)
        with mock.patch.object(scrape, "download", blocked_at_beta): job = self.refresh("gamma", "beta", "alpha")
        self.assertEqual(job["state"], "failed")
        self.assertIn(scrape.BLOCKED, job["message"])
        self.assertIn("1 topic updated", job["message"])
        self.assertFalse([q for q in self.asked if q.startswith("alpha")])
        self.assertLessEqual(len(self.asked), 7)
        feeds = self.feeds()
        self.assertEqual(sorted(feeds), ["alpha", "gamma"])
        self.assertEqual(feeds["alpha"]["at"], 1000)
        self.asked.clear()
        job = self.refresh("gamma", "beta", "alpha")
        self.assertEqual((job["state"], job["fresh"], len(self.asked)), ("done", ["gamma"], 8))

    def test_offline_says_so(self):
        with mock.patch.object(scrape, "download", side_effect=scrape.Offline(scrape.OFFLINE)): job = self.refresh("alpha")
        self.assertIn("internet connection", job["message"])
        self.assertNotIn("limiting", job["message"])

    def test_no_failure_leaves_a_job_running(self):
        for target, name, error in ((StubRank, "candidates", RuntimeError("x")), (store, "write_json", OSError("disk full")), (scrape, "download", SystemExit())):
            with mock.patch.object(target, name, side_effect=error): self.assertEqual(self.refresh("alpha")["state"], "failed", name)
        self.assertEqual(self.feeds()["alpha"]["at"], 1000)
        self.assertEqual(self.refresh("alpha")["state"], "done")

    def test_page_without_videos_keeps_old_results(self):
        with mock.patch.object(scrape, "download", lambda q: page(q, 0)): self.assertEqual(self.refresh("alpha")["state"], "failed")
        self.assertEqual(self.feeds()["alpha"]["at"], 1000)

    def test_a_search_that_finds_nothing_is_not_an_error(self):
        nothing = "<script>var ytInitialData = " + json.dumps({"estimatedResults": "0", "contents": []}) + ";</script>"
        new = self.call("POST", "/topics", {"name": "Zzyzx qwrtp"})[1]["topic"]["id"]
        with mock.patch.object(scrape, "download", lambda q: page(q) if q.startswith("beta") else nothing):
            job = self.refresh(new, "alpha", "beta")
        self.assertEqual(job["state"], "done")
        self.assertIn("Zzyzx qwrtp", job["message"])
        feeds = self.feeds()
        self.assertEqual((feeds[new]["videos"], len(feeds["beta"]["videos"])), ([], 12))
        self.assertEqual(feeds["alpha"]["videos"][0]["id"], "old_alpha")      # old videos are better than none
        self.assertEqual(self.refresh(new)["fresh"], [new])

    def test_broken_unicode_from_youtube_can_be_saved(self):
        with mock.patch.object(scrape, "download", lambda q: page(q).replace("talk", "\\ud83d talk")): job = self.refresh("beta")
        self.assertEqual(job["state"], "done", job)
        self.assertIn("\ufffd talk", self.feeds()["beta"]["videos"][0]["title"])

    def test_state_from_another_version(self):
        """Files that are valid JSON but lack what today's ranking needs must not break every request."""
        self.replace(server, "rank", rank)
        self.refresh("beta")
        self.rate("abc", True)
        folder = self.dir / "state"
        feeds, ratings = (json.loads((folder / f"{n}.json").read_text("utf8")) for n in ("feeds", "ratings"))
        def no_depth(f): del f["beta"]["candidates"][0]["parts"]["depth"]
        def no_score(f): del f["beta"]["candidates"][0]["score"]
        def odd_channel(f): f["beta"]["candidates"][0]["channel"] = 5
        def no_time(f): f["beta"]["at"] = float("nan")
        for change in (no_depth, no_score, odd_channel, no_time):
            changed = json.loads(json.dumps(feeds))
            change(changed)
            (folder / "feeds.json").write_text(json.dumps(changed), "utf8")
            self.start()
            self.assertEqual((self.call("GET", "/state")[0], list(self.feeds())), (200, ["alpha"]), change.__name__)
        (folder / "feeds.json").write_text(json.dumps(feeds), "utf8")
        for change in ({"title": 5}, {"channel": []}, {"secs": "9"}):
            (folder / "ratings.json").write_text(json.dumps({"abc": {**ratings["abc"], **change}}), "utf8")
            self.start()
            self.assertEqual(self.call("GET", "/feed")[0], 200, change)
            self.assertIn("beta", self.feeds())

    def test_a_file_briefly_in_use_on_windows(self):
        real, tries = os.replace, []
        def busy(a, b):
            tries.append(a)
            if len(tries) < 3: raise PermissionError(13, "in use")
            real(a, b)
        with mock.patch.object(os, "replace", busy): self.assertEqual(self.rate("abc", True)[0], 200)
        self.assertIn("abc", self.call("GET", "/ratings")[1]["ratings"])

    def test_blood_reader(self):
        (self.dir / "no-blood").write_text("not a program")
        self.refresh("alpha")                       # can't be run: OSError
        self.assertEqual(self.feeds()["alpha"]["reader"], "Python")
        video = {"id": "fromblood", "title": "t", "views": 900, "secs": 900}
        def run(outcome):
            def fake(args, **_):
                given = json.loads(Path(args[1]).read_text("utf8"))
                self.assertEqual((given[0]["id"], args[4]), ("beta", "parse"))
                self.assertTrue((Path(args[3]) / "0-3.html").exists())
                if isinstance(outcome, Exception): raise outcome
                Path(args[2]).write_text(outcome, "utf8")
            self.server.store.feeds.pop("beta", None)
            with mock.patch.object(subprocess, "run", fake): self.assertEqual(self.refresh("beta")["state"], "done")
            return self.feeds()["beta"]["reader"]
        good = [{"topic": "beta", "query": q, "videos": [video]} for q in TOPICS[1]["queries"]]
        self.assertEqual(run(json.dumps(good)), "Blood")
        for bad in (subprocess.CalledProcessError(1, "x"), subprocess.TimeoutExpired("x", 60), PermissionError(), "{", "[]", "5", json.dumps(good[:2])):
            self.assertEqual(run(bad), "Python", bad)

    def test_corrupt_state(self):
        self.refresh("beta")
        self.rate("abc", True)
        folder = self.dir / "state"
        for name, text in (("feeds.json", '{"beta": '), ("ratings.json", '{"abc": 5}'), ("topics.json", "\0")):
            (folder / name).write_text(text, "utf8")
        self.start()
        self.assertEqual(list(self.feeds()), ["alpha"])
        self.assertEqual(self.call("GET", "/ratings")[1]["ratings"], {})
        self.assertEqual(len(list(folder.glob("*.broken-*.json"))), 3)
        self.assertEqual(next(folder.glob("feeds.broken-*")).read_text("utf8"), '{"beta": ')
        self.assertEqual(self.refresh("beta")["state"], "done")

    def test_missing_seed(self):
        self.seed.unlink()
        self.start()
        self.assertEqual(self.feeds(), {})


class Download(unittest.TestCase):
    """scrape.download with a stand-in for the connection."""
    def get(self, html="", url="https://www.youtube.com/results", error=None):
        answer = io.BytesIO(html.encode())
        answer.geturl = lambda: url
        with mock.patch.object(scrape, "open_url", side_effect=error, return_value=answer): return scrape.download("x")

    def test_pages(self):
        self.assertEqual(len(scrape.parse(self.get(page("x")))), 3)
        for html, url, kind in (("", "https://www.google.com/sorry/index?q=1", scrape.Blocked), ("", "https://consent.youtube.com/m?x", scrape.Blocked),
                                ("<p>Our systems have detected unusual traffic", "https://www.youtube.com/", scrape.Blocked),
                                ('<form action="https://consent.youtube.com/save">', "https://www.youtube.com/", scrape.Blocked), ("<p>hi", "https://www.youtube.com/", scrape.BadPage)):
            with self.assertRaises(kind): self.get(html, url)
        with self.assertRaises(scrape.BadPage): scrape.parse("ytInitialData = {broken")
        with mock.patch.object(scrape, "MAX_PAGE", 10), self.assertRaises(scrape.BadPage): self.get(page("x"))

    def test_errors(self):
        def http_error(code): return urllib.error.HTTPError("u", code, "m", email.message.Message(), io.BytesIO())
        for error, kind, words in ((http_error(429), scrape.Blocked, "limiting"), (http_error(500), scrape.BadPage, "500"),
                                   (urllib.error.URLError(socket.gaierror("no name")), scrape.Offline, "internet"), (socket.timeout("timed out"), scrape.Offline, "too long"),
                                   (urllib.error.URLError(ssl.SSLCertVerificationError("bad")), scrape.Offline, "certificate"), (http.client.IncompleteRead(b""), scrape.Offline, "internet")):
            with self.assertRaises(kind) as caught: self.get(error=error)
            self.assertIn(words, str(caught.exception))

    def test_redirect_to_a_captcha_is_never_followed(self):
        req = scrape.urllib.request.Request("https://www.youtube.com/results")
        with self.assertRaises(scrape.Blocked): scrape.Redirects().redirect_request(req, None, 302, "", {}, "https://www.google.com/sorry/index")
        self.assertIsNotNone(scrape.Redirects().redirect_request(req, None, 302, "", {}, "https://www.youtube.com/other"))

    @unittest.skipUnless((SAMPLES / "0-0.html").exists(), "no saved YouTube pages here")
    def test_real_pages(self):
        for f in sorted(SAMPLES.glob("*.html")):
            html = f.read_text("utf8")
            scrape.check_page(html)
            self.assertGreater(len(scrape.parse(html)), 5, f.name)


class Program(unittest.TestCase):
    """The real command, started as a user would."""
    def launch(self, port, folder):
        env = {**os.environ, "PORT": str(port), "STATE_DIR": folder}
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {}
        return subprocess.Popen([sys.executable, str(ROOT / "server" / "server.py")], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **flags)

    def test_busy_port_and_ctrl_c(self):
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
                first.send_signal(signal.SIGINT)
                out, err = first.communicate(timeout=10)
                self.assertIn("Stopped.", out)
                self.assertNotIn("Traceback", err)
                self.assertEqual(first.returncode, 0)
            finally:
                if first.poll() is None: first.kill()
                first.communicate()

    def test_bad_port(self):
        _, said = self.launch("abc", ".").communicate(timeout=20)
        self.assertIn("PORT must be a number", said)


if __name__ == "__main__": unittest.main()
