"""Sending the library to the online Deepcut, with a made up other side. Run: python3 -m unittest tests/test_send.py"""
import contextlib, http.server, io, json, os, stat, sys, tempfile, threading, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "tests")]
import send
from collect import Collector
from library import Library
from test_library import TOPICS, seed

TO = {"to": "https://deepcut.test", "key": "k" * 43}


class Other:
    """Takes everything that `odd` doesn't say no to, and saves it after `slow` questions."""
    def __init__(self): self.id, self.batches, self.got, self.odd, self.topics, self.slow, self.need = None, [], [], lambda x: False, [t["id"] for t in TOPICS], 0, 10
    def __call__(self, settings): return self.talk
    def talk(self, batch=None):
        if batch:
            assert len(send.text(batch).encode()) < 20_000 and len(batch) == 1
            kind, listed = next(iter(batch.items()))
            if any(map(self.odd, listed)): raise send.Refusal("odd")
            self.got += [(kind, x) for x in listed]
            self.id = self.id or "first"
            self.batches.append(str(len(self.batches)))
            return {"batch": self.batches[-1]}
        late, self.slow = self.slow, max(0, self.slow - 1)
        return {"id": self.id, "batches": self.batches[:len(self.batches) - 1] if late else self.batches, "topics": {t: {"goal": 10, "need": self.need} for t in self.topics}}
    def kind(self, name): return [x for k, x in self.got if k == name]


class Sending(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.library = Library(":memory:", TOPICS, {}, seed(self.folder)); self.addCleanup(self.library.close)
        self.other, self.slept = Other(), []
        self.sender = send.Sender(self.library, self.folder, self.other, self.slept.append)

    def test_all_once_then_only_what_changed(self):
        first = self.sender.send(TO)
        self.assertEqual(first["videos"], 52)
        self.assertEqual({k for k, _ in self.other.got}, {"videos", "channels", "searches"})
        order = [k for k, _ in self.other.got]
        self.assertEqual(order, sorted(order, key=send.KINDS.index))
        self.other.got.clear()
        self.assertEqual(sum(self.sender.send(TO).values()), 0)
        v = self.library.videos(["small00"])[0]
        self.library.save_videos([{**v, "views": v["views"] + 1}], 2_000_000_000)
        self.sender.send(TO)
        self.assertEqual([(k, x["id"], x["views"]) for k, x in self.other.got], [("videos", "small00", v["views"] + 1)])

    def test_nothing_personal(self):
        l = self.library
        mine = l.add_topic("My secret illness")["id"]
        l.save_search(mine, l.all_topics()[mine]["queries"][0], [{"id": "secret1", "title": "Only for me", "channel_id": "UC_s", "channel": "Secret"}], 1)
        l.link_channel(mine, "UC_secret", "Secret channel", None, "found")
        l.save_channel("UC_secret", "Secret channel", None, [{"id": "secret2", "title": "Also mine"}], 1)
        l.save_inside("secret1", [{"at": 0, "title": "Secret chapter"}], "creator", 1)
        l.rate("small00", "alpha", True); l.save("small01", True); l.watched("small02", True); l.save_settings({"picks": ["beta"]}); l.set_channel("UC_two", "follow")
        self.sender.send(TO)
        sent = json.dumps(self.other.got)
        for word in ("ecret", "illness", "Only for me", "Also mine", mine, "rating", "good", "saved", "watched", "picks", "follow"): self.assertNotIn(word, sent)
        self.assertEqual({k for x in self.other.kind("videos") for k in x}, {"id", "title", "channel", "channel_id", "views", "secs", "published_at", "age_unit", "snippet"})

    def test_only_what_is_saved_there_counts(self):
        self.other.slow = 10 ** 6                                    # taken, never saved
        with self.assertRaises(send.Trouble): self.sender.send(TO)
        before, self.other.slow = len(self.other.kind("videos")), 0
        self.sender.send(TO)
        self.assertGreater(len(self.other.kind("videos")), before)
        self.assertEqual({x["id"] for x in self.other.kind("videos")}, {r[0] for r in self.library.rows("SELECT id FROM videos")})

    def test_an_odd_entry_does_not_hold_up_the_others(self):
        self.other.odd = lambda x: x.get("id") in ("small03", "small30")
        first = self.sender.send(TO)
        self.assertEqual((first["refused"], first["videos"]), (2, 50))
        self.assertEqual(sum(self.sender.send(TO).values()), 0)

    def test_when_all_is_refused_it_stops(self):
        self.other.odd = lambda x: True
        send.ODD, old = 5, send.ODD; self.addCleanup(setattr, send, "ODD", old)
        with self.assertRaises(send.Trouble): self.sender.send(TO)
        self.assertEqual(self.library.rows("SELECT count(*) FROM sent")[0][0], 5)

    def test_a_new_library_there_gets_all_again(self):
        self.sender.send(TO)
        self.other.id, self.other.batches = None, []; self.other.got.clear()
        self.assertEqual(self.sender.send(TO)["videos"], 52)
        self.assertEqual(sum(self.sender.send(TO).values()), 0)
        self.assertEqual(self.sender.send({**TO, "to": "https://other.test"})["videos"], 52)

    def test_a_topic_the_other_side_learns_later(self):
        self.other.topics = []
        self.assertEqual(sum(self.sender.send(TO).values()), 0)
        self.other.topics = [t["id"] for t in TOPICS]
        self.assertEqual(self.sender.send(TO)["videos"], 52)

    def test_a_channel_that_does_not_fit_any_more(self):
        self.sender.send(TO)
        topic, channel = self.library.rows("SELECT topic, channel FROM links LIMIT 1")[0]
        with self.library.change() as db: db.execute("DELETE FROM links WHERE channel = ?", (channel,))
        self.library.set_kv("collector", {"misfits": {topic: ["UC" + "m" * 22]}})      # came with Deepcut, and was dropped before the first sending
        self.other.got.clear(); self.sender.send(TO)
        self.assertEqual({x["id"]: x["topics"] for x in self.other.kind("channels")}, {channel: [], "UC" + "m" * 22: []})
        self.other.got.clear(); self.sender.send(TO)
        self.assertEqual(self.other.got, [])

    def test_the_collector_hears_how_much_is_needed(self):
        self.library.save_settings({"picks": ["alpha", "beta"]})
        c = Collector(self.library)
        self.assertEqual(c.goal(), 1000)
        for need, goal in ((10, 1000), (4, 400), (0, 0)):
            self.other.need = need
            self.sender.send(TO)
            self.assertEqual(c.goal(), goal)
        self.assertEqual(c.missing(), 0)
        self.other.need = 10; self.sender.send(TO)
        self.assertEqual(c.active(), {t["id"]: 1 if t["id"] in ("alpha", "beta") else .5 for t in TOPICS})      # people there can pick any of them
        c.now = lambda: time.time() + 4 * 86400                      # no news for days: as if nobody brings any
        self.assertEqual(c.goal(), 1000)

    def test_batches_are_small(self):
        rows = [(str(i), {"id": "x" * 11, "title": "я" * 300, "ids": ["y"] * (i % 50)}) for i in range(500)]
        made = list(send.batches(rows))
        self.assertEqual([r for b in made for r in b], rows)
        for b in made:
            self.assertLess(len(send.text({"videos": [x for _, x in b]}).encode()), 20_000)
            self.assertLessEqual(send.count([x for _, x in b]), send.VALUES)

    def test_off_until_an_address_is_set(self):
        quiet = contextlib.redirect_stderr(io.StringIO())
        with quiet: self.sender.look()
        self.assertEqual(self.other.got, [])
        self.assertIn("Off", send.main([], self.folder))
        said = send.main(["https://deepcut.test/"], self.folder)
        file = self.folder / "send.json"
        if os.name != "nt": self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        key = json.loads(file.read_text())["key"]
        self.assertNotIn(key, said)                                  # only its SHA-256 is needed online
        self.assertEqual(said, send.main(["https://deepcut.test"], self.folder))       # asking again keeps the key
        with quiet: self.sender.look()
        n = len(self.other.got)
        self.assertGreater(n, 52)
        with quiet: self.sender.look()                               # not before the hour is over
        self.assertEqual(len(self.other.got), n)
        self.assertIn("52 videos", send.main([], self.folder))
        send.main(["https://elsewhere.test"], self.folder)
        self.assertNotEqual(json.loads(file.read_text())["key"], key)
        send.main(["off"], self.folder)
        self.assertEqual(list(self.folder.glob("send*")), [])

    def test_trouble_is_told_and_tried_again_later(self):
        send.main(["https://deepcut.test"], self.folder)
        def away(batch=None): raise send.Trouble("It can't be reached.")
        self.sender.online = lambda s: away
        with contextlib.redirect_stderr(io.StringIO()): self.sender.look()
        self.assertIn("can't be reached", send.main([], self.folder))
        self.assertLessEqual(self.sender.next, time.time() + send.AFTER_TROUBLE)

    def test_addresses(self):
        for bad in ("http://deepcut.test", "deepcut.test", "https://", "https://u:p@deepcut.test", "https://deepcut.test/x", "https://deepcut.test?x", "https://deepcut.test:x"): self.assertFalse(send.address_ok(bad), bad)

    def test_the_key_does_not_follow_a_redirect(self):
        asked = []
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append((self.path, self.headers["Authorization"]))
                self.send_response(429 if self.path == "/busy/api/library" else 302); self.send_header("Location", "/elsewhere"); self.send_header("Retry-After", "7"); self.end_headers()
            def log_message(self, *a): pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with self.assertRaises(send.Trouble): send.Online({"to": url, "key": "k"})()
        with self.assertRaises(send.Later) as e: send.Online({"to": url + "/busy", "key": "k"})()
        self.assertEqual(e.exception.seconds, 7)
        self.assertEqual(asked, [("/api/library", "Bearer k"), ("/busy/api/library", "Bearer k")])


if __name__ == "__main__": unittest.main()
