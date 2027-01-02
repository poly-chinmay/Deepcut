"""Library tests. No network. Run: python3 -m unittest tests/test_library.py"""
import contextlib, io, json, sqlite3, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "tests")]
import library
from library import DAY, Library, Refused

NOW = 1_800_000_000
TOPICS = [{"id": i, "name": i.title(), "group": "Tests", "queries": [f"{i} q{n}" for n in range(4)], "terms": [i]} for i in ("alpha", "beta", "gamma")]
CHANNELS = {"alpha": [{"handle": "@one"}, {"id": "UC_two", "handle": "@two", "name": "Two"}]}

def video(id, title=None, **more):
    return {"id": id, "title": title or f"{id} talk", "channel": f"Maker of {id}", "channel_id": f"UC_{id}", "views": 9000, "secs": 3000,
            "published_at": NOW - 400 * DAY, "snippet": None, **more}

def seed(folder):
    """A small library.json. Each alpha search has 2 very popular videos first, which only YouTube's side can pick, then 10 small ones."""
    searches, videos = [], {}
    for q in range(4):
        rows = [video(f"big{q}{n}", f"Alpha hit number{q}{n}", views=3_000_000) for n in range(2)]
        rows += [video(f"small{q}{n}", f"Alpha lecture about subject{q}{n}") for n in range(10)]
        searches.append({"topic": "alpha", "query": f"alpha q{q}", "at": NOW, "ids": [v["id"] for v in rows]})
        videos.update({v["id"]: v for v in rows})
    for n in range(4): videos[f"chan{n}"] = video(f"chan{n}", f"Alpha workshop on thing{n}", channel="Two", channel_id="UC_two", published_at=NOW - (n + 1) * 2 * DAY)
    path = Path(folder) / "seed.json"
    path.write_text(json.dumps({"version": 2, "at": NOW, "searches": searches, "videos": list(videos.values()),
        "channels": [{"id": "UC_two", "name": "Two", "handle": "@two", "at": NOW, "topics": [{"id": "alpha", "source": "curated"}]}]}), "utf8")
    return path


class LibraryCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.noise = io.StringIO()
        quiet = contextlib.redirect_stderr(self.noise)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.lib = self.open(":memory:")

    def open(self, path=None, topics=TOPICS, channels=None, seed=None):
        lib = Library(path or self.dir / "library.db", topics, channels or {}, seed)
        self.addCleanup(lib.close)
        return lib

    def refused(self, status, call, *a):
        with self.assertRaises(Refused) as e: call(*a)
        self.assertEqual(e.exception.status, status)
        self.assertTrue(str(e.exception).endswith("."))


class Videos(LibraryCase):
    def test_a_seed_is_read_once(self):
        path = seed(self.dir)
        lib = self.open(seed=path)
        self.assertEqual(lib.counts(), {"videos": 52, "channels": 1})
        self.assertEqual(lib.topic_counts()["alpha"], {"count": 52, "at": NOW})
        self.assertEqual(lib.topic_counts()["beta"], {"count": 0, "at": None})
        self.assertEqual(lib.channels_for("alpha")[0]["next_at"], NOW + 2 * DAY)          # it posts every two days
        lib.close()
        with mock.patch.object(Library, "put_videos") as again: self.assertEqual(self.open(seed=path).counts()["videos"], 52)
        again.assert_not_called()

    def test_bad_seeds_are_not_fatal(self):
        for n, text in enumerate(("{", "[]", '{"at": 1, "videos": [{}]}', '{"at": 1, "videos": [{"id": "a", "title": "t"}], "searches": 5}')):
            path = self.dir / "bad.json"
            path.write_text(text, "utf8")
            self.assertEqual(self.open(self.dir / f"{n}.db", seed=path).counts()["videos"], 0)
        self.assertEqual(self.open(self.dir / "x.db", seed=self.dir / "missing.json").counts()["videos"], 0)

    def test_search_replaces_its_old_ranks(self):
        lib = self.lib
        self.assertTrue(lib.save_search("alpha", "alpha q0", [video("a"), video("b"), video("a")], NOW))
        lib.save_search("alpha", "alpha q1", [video("b")], NOW)
        hits = {v["id"]: v["hits"] for v in lib.rank_input(["alpha", "nope"])["videos"]}
        self.assertEqual(hits, {"a": {"alpha": {"ranks": [0], "channel": False}}, "b": {"alpha": {"ranks": [1, 0], "channel": False}}})
        lib.save_search("alpha", "alpha q0", [video("c")], NOW + 9)
        self.assertEqual([v["id"] for v in lib.rank_input(["alpha"])["videos"]], ["b", "c"])
        self.assertEqual(lib.videos(["a"]), [])                                           # nothing leads to it any more
        lib.save_search("alpha", "alpha q0", [], NOW + 20)                               # nothing found: the old ones stay
        self.assertEqual(lib.searches_for("alpha")[0], {"query": "alpha q0", "fetched_at": NOW + 20})
        self.assertEqual(lib.searches_for("alpha")[3], {"query": "alpha q3", "fetched_at": None})
        self.assertEqual([v["id"] for v in lib.rank_input(["alpha"])["videos"]], ["b", "c"])
        self.assertFalse(lib.save_search("nope", "alpha q0", [video("z")], NOW))
        self.assertFalse(lib.save_search("alpha", "other words", [video("z")], NOW))
        self.assertEqual(lib.counts()["videos"], 2)

    def test_better_data_wins(self):
        lib, year = self.lib, 365 * DAY
        get = lambda: lib.videos(["a"])[0]
        lib.save_search("alpha", "alpha q0", [video("a", snippet="About it", published_at=NOW - year, age_unit="y")], NOW)
        lib.save_channel("UC_a", "New name", "@a", [video("a", "New title", channel=None, channel_id=None, views=9500, secs=None, published_at=NOW - year + 999, age_unit="y")], NOW + 999)
        self.assertEqual(get(), {"id": "a", "title": "New title", "channel": "New name", "channel_id": "UC_a", "views": 9500, "secs": 3000, "published_at": NOW - year, "snippet": "About it"})
        lib.save_search("alpha", "alpha q0", [video("a", published_at=NOW - year + 5 * DAY, age_unit="mo")], NOW)
        self.assertEqual(get()["published_at"], NOW - year + 5 * DAY)
        lib.save_search("alpha", "alpha q0", [video("a", published_at=None)], NOW)
        self.assertEqual(get()["published_at"], NOW - year + 5 * DAY)
        lib.save_search("alpha", "alpha q0", [video("b", published_at=NOW - 3 * DAY)], NOW)            # the unit follows from the age
        lib.save_search("alpha", "alpha q0", [video("b", published_at=NOW - 14 * DAY)], NOW + 11 * DAY)
        self.assertEqual(lib.videos(["b"])[0]["published_at"], NOW - 3 * DAY)

    def test_strange_videos(self):
        rows = [video("../x"), video(5), video("ok", "Half \ud83d emoji\n"), video("no"), video("odd", views=-5, secs=float("nan"), channel=7)]
        rows[3]["title"] = None
        self.lib.save_search("alpha", "alpha q0", rows, NOW)
        self.assertEqual([(v["id"], v["title"], v["views"], v["secs"]) for v in self.lib.videos(["ok", "no", "odd"])], [("ok", "Half emoji", 9000, 3000), ("odd", "odd talk", 0, None)])

    def test_channels(self):
        lib = self.open(channels=CHANNELS)
        self.assertEqual([(c["id"], c["fetched_at"], c["next_at"], c["source"]) for c in lib.channels_for("alpha")], [("@one", None, 0, "curated"), ("UC_two", None, 0, "curated")])
        lib.save_channel("UC_one", "One", "@One", [video(f"o{n}", channel=None, channel_id=None, published_at=NOW - n * 40 * DAY) for n in range(5)], NOW)
        known = {c["id"]: c for c in lib.channels_for("alpha")}
        self.assertEqual(set(known), {"UC_one", "UC_two"})
        self.assertEqual(known["UC_one"], {"id": "UC_one", "name": "One", "handle": "@One", "source": "curated", "fetched_at": NOW, "next_at": NOW + 14 * DAY})
        self.assertTrue(all(v["hits"]["alpha"] == {"ranks": [], "channel": True} for v in lib.rank_input(["alpha"])["videos"]))
        self.assertEqual(lib.rank_input(["alpha"], searches_only=True)["videos"], [])
        self.assertTrue(lib.link_channel("alpha", "UC_one", "One", "@One", "found"))
        self.assertTrue(lib.link_channel("beta", "UC_one", "One", "@One", "found"))
        self.assertFalse(lib.link_channel("nope", "UC_one", "One", "@One", "found"))
        self.assertEqual([lib.channels_for(t)[-1]["source"] for t in ("alpha", "beta")], ["curated", "found"])
        lib.close()
        self.assertEqual(len(self.open(channels=CHANNELS).channels_for("alpha")), 2)     # @one is not added a second time

    def test_a_channel_with_a_new_handle(self):
        lib = self.open(channels=CHANNELS)
        lib.save_channel("UC_one", "One", "@renamed", [video("o")], NOW, asked="@one")
        for _ in range(2):
            self.assertEqual({(c["id"], c["handle"]) for c in lib.channels_for("alpha")}, {("UC_one", "@renamed"), ("UC_two", "@two")})
            lib.close()
            lib = self.open(channels=CHANNELS)                                           # channels.json still has the old one

    def test_find(self):
        lib = self.lib
        lib.save_search("alpha", "alpha q0", [video("a", "Čapek and robots"), video("b", "Cooking", snippet="with a robot arm"), video("c", "机械学习入门", channel="Robotics Lab")], NOW)
        for full_text in (True, False):
            lib.full_text = full_text and lib.full_text
            self.assertEqual(lib.find("robot")[0]["id"], "a")
            self.assertEqual({v["id"] for v in lib.find("robot")}, {"a", "b", "c"})
            self.assertEqual([v["id"] for v in lib.find("学习")], ["c"])
            self.assertEqual([v["id"] for v in lib.find("cook robot")], ["b"])
            for nothing in ("", '"', "%", "*", "a OR", "' --", None, "zzz"): self.assertEqual(lib.find(nothing), [], nothing)
        self.assertEqual(len(lib.find("robot", 2)), 2)
        lib.set_channel("UC_a", "block")
        self.assertNotIn("a", [v["id"] for v in lib.find("robot")])
        self.assertEqual(lib.with_topic(lib.find("cooking"))[0]["topic"], "alpha")


class Topics(LibraryCase):
    def test_add_and_delete(self):
        lib = self.lib
        topic = lib.add_topic("  Sourdough   baking ")
        self.assertEqual((topic["id"], topic["name"], topic["custom"], len(topic["queries"])), ("custom-sourdough-baking", "Sourdough baking", True, 3))
        self.assertEqual(lib.topics()[-1], topic)
        lib.save_settings({"picks": ["alpha", topic["id"]]})
        lib.save_search(topic["id"], topic["queries"][0], [video("a"), video("b"), video("c")], NOW)
        lib.link_channel(topic["id"], "UC_a", "A", None, "found")
        lib.rate("a", topic["id"], True)
        lib.save("b", True)
        lib.delete_topic(topic["id"])
        self.assertEqual((lib.settings()["picks"], lib.ratings()[0]["topic"], lib.counts()), (["alpha"], None, {"videos": 2, "channels": 0}))
        self.assertIsNone(lib.actions()["saved"][0]["topic"])
        again = lib.add_topic("Sourdough baking")
        self.assertEqual((again["id"], lib.rank_input([again["id"]])["videos"]), (topic["id"], []))

    def test_replaced_during_its_update(self):
        """C++ and C# get the same id, so the videos of one must not land under the other."""
        old = self.lib.add_topic("C++")
        self.lib.delete_topic(old["id"])
        self.assertEqual(self.lib.add_topic("C#")["id"], old["id"])
        self.assertFalse(self.lib.save_search(old["id"], old["queries"][0], [video("a")], NOW))

    def test_refusals(self):
        add = self.lib.add_topic
        for name in (None, 5, "", "a", "x" * 61, "\n\t ", "!!!", ["ab"]): self.refused(400, add, name)
        self.refused(409, add, "ALPHA")
        self.refused(400, self.lib.delete_topic, "alpha")
        self.refused(404, self.lib.delete_topic, "nope")
        for n in range(30): add(f"Topic {n}")
        self.refused(400, add, "One more")

    def test_names(self):
        ids = [self.lib.add_topic(n)["id"] for n in ("機械学習", "Машинное обучение", "हिन्दी साहित्य", "Café müsic", "C++", "C#")]
        self.assertEqual(len(set(ids)), 6)
        for i in ids: self.assertRegex(i, r"^[a-z0-9-]+$")
        self.assertEqual(library.make_terms("The history of databases"), ["the history of databases", "the history of database", "history|histories + databases|database"])
        self.assertEqual(library.make_terms("C++"), ["c++"])
        self.assertIn("Compilers from scratch", library.make_queries("Compilers"))
        self.assertIn("Roman history full course", library.make_queries("Roman history"))
        for name in ("Compilers", "Physics lecture", "Jazz explained"): self.assertEqual(len(library.make_queries(name)), 3)

    def test_reworded_queries_are_forgotten(self):
        lib = self.open()
        lib.save_search("alpha", "alpha q0", [video("a")], NOW)
        lib.close()
        changed = [{**TOPICS[0], "queries": ["new words"]}, *TOPICS[1:]]
        self.assertEqual(self.open(topics=changed).rank_input(["alpha"])["videos"], [])


class Personal(LibraryCase):
    def setUp(self):
        super().setUp()
        self.lib.save_search("alpha", "alpha q0", [video(i) for i in "abcd"], NOW)

    def test_taste_fades_and_learns_from_what_you_do(self):
        lib, now = self.lib, time.time()
        lib.rate("a", "alpha", True); lib.started("b", True); lib.save("b", True); lib.started("c", True)
        with lib.change() as db:
            for n in (1, 2, 3): db.execute("INSERT INTO shown (video, day) VALUES ('d', ?)", (library.day_of(now) - n,))
        weights = lambda: {i: h["weight"] for i, h in lib.personal_input()["habits"].items()}
        self.assertEqual(weights(), {"b": .4, "c": .2, "d": -.1})
        lib.put_test({"id": "t", "answers": {"c": False, "a": False}, "done_at": now})
        self.assertEqual(weights()["c"], -.5)
        self.assertNotIn("a", weights())
        with lib.change() as db: db.execute("UPDATE ratings SET at = ?", (now - 45 * 86400,)); db.execute("UPDATE saved SET at = ?", (now - 4000 * 86400,))
        self.assertEqual(lib.personal_input()["ratings"]["a"]["weight"], .5)
        self.assertEqual(weights()["b"], .2)                         # it was also opened, today

    def test_actions(self):
        lib = self.lib
        lib.rate("a", "alpha", True); lib.rate("b", "alpha", True); lib.rate("b", "beta", False); lib.rate("c", None, True); lib.rate("c", "alpha", None)
        for i in "abc": lib.save(i, True)
        lib.save("a", True); lib.save("b", False); lib.watched("d", True)
        lib.set_channel("UC_a", "follow"); lib.set_channel("UC_b", "block"); lib.set_channel("UC_b", None); lib.set_channel("UC_c", "block")
        a = lib.actions()
        self.assertEqual((a["ratings"], [v["id"] for v in a["saved"]], a["watched"]), ({"a": True, "b": False}, ["c", "a"], ["d"]))
        self.assertEqual(a["saved"][0], {**video("c"), "topic": "alpha"})
        self.assertEqual(a["channels"], {"UC_a": {"rule": "follow", "name": "Maker of a"}, "UC_c": {"rule": "block", "name": "Maker of c"}})
        self.assertEqual(lib.personal_input(), {"ratings": {"a": {"good": True, "title": "a talk", "channel": "Maker of a", "secs": 3000, "weight": 1.0},
            "b": {"good": False, "title": "b talk", "channel": "Maker of b", "secs": 3000, "weight": 1.0}},
            "habits": {i: {"weight": .4, "title": f"{i} talk", "channel": f"Maker of {i}", "secs": 3000} for i in "cd"}, "watched": ["d"], "follow": ["UC_a"], "block": ["UC_c"], "tuning": {}, "seen": {}})
        out = json.loads(json.dumps(lib.export()))
        self.assertEqual((len(out["ratings"]), len(out["saved"]), out["watched"][0]["id"]), (2, 2, "d"))

    def test_a_channel_without_an_id_goes_by_its_name(self):
        lib = self.lib
        def old(id, **k): return video(id, channel="Old Talks", channel_id=None, **k)
        lib.save_search("alpha", "alpha q0", [old("x"), old("y"), video("z", channel=None, channel_id=None)], NOW)
        self.assertEqual([v["channel_id"] for v in lib.videos(["x", "y", "z"])], ["name:Old Talks"] * 2 + [None])
        self.assertEqual({v["channel_id"] for v in lib.rank_input(["alpha"])["videos"]}, {"name:Old Talks", None})
        lib.set_channel("name:Old Talks", "block")
        self.assertEqual((lib.personal_input()["block"], lib.find("x talk")), (["name:Old Talks"], []))
        self.refused(404, lib.set_channel, "name:Nobody", "follow")
        lib.save_search("alpha", "alpha q0", [video("x", channel="Old Talks", channel_id="UC_old"), old("y")], NOW)        # YouTube tells its id
        self.assertEqual([v["channel_id"] for v in lib.videos(["x", "y"])], ["UC_old"] * 2)
        self.assertEqual(lib.actions()["channels"], {"UC_old": {"rule": "block", "name": "Old Talks"}})
        lib.set_channel("name:Old Talks", None)                                # from a page that was still open
        self.assertEqual(lib.actions()["channels"], {})

    def test_a_rule_by_name_covers_new_videos_with_an_id(self):
        self.lib.save_search("alpha", "alpha q0", [video("x", channel="Old Talks", channel_id=None)], NOW)
        self.lib.set_channel("name:Old Talks", "follow")
        self.lib.save_search("alpha", "alpha q1", [video("new", channel="Old Talks", channel_id="UC_old")], NOW)
        self.assertEqual(self.lib.personal_input()["follow"], ["UC_old"])
        self.assertEqual(self.lib.videos(["x"])[0]["channel_id"], "UC_old")

    def test_a_newer_seed_adds_what_is_new_and_keeps_the_rest(self):
        folder = self.dir / "s"; folder.mkdir()
        lib = self.open(self.dir / "used.db", seed=seed(folder))
        lib.save_channel("UC_two", "Two", "@two", [video("chan0", channel="Two", channel_id="UC_two", views=77_777)], NOW + DAY)
        lib.rate("chan0", "alpha", True)
        before = lib.counts()["videos"]
        lib.close()
        path = folder / "seed.json"
        d = json.loads(path.read_text("utf8"))
        d["videos"].append(video("fresh", channel_id="UC_new"))
        d["channels"].append({"id": "UC_new", "name": "New", "handle": "@new", "at": NOW, "topics": [{"id": "beta", "source": "curated"}]})
        path.write_text(json.dumps(d), "utf8")
        lib = self.open(self.dir / "used.db", seed=path)
        self.assertEqual(lib.counts()["videos"], before + 1)
        self.assertEqual(lib.videos(["chan0"])[0]["views"], 77_777)
        self.assertEqual(([c["name"] for c in lib.channels_for("beta")], lib.actions()["ratings"]), (["New"], {"chan0": True}))

    def test_nights(self):
        lib = self.lib
        lib.save_search("alpha", "alpha q0", [video(i) for i in "abc"], NOW)
        pick = lambda id, **more: {"id": id, "topic": "alpha", "reasons": [f"Why {id}."], "catch": None, **more}
        last = lambda: [(n["night"], [p["id"] for p in n["picks"]]) for n in lib.nights()]
        lib.keep_night("2026-03-01", [pick("a")])
        lib.keep_night("2026-03-01", [pick("b")])                   # a second tab was later
        self.assertEqual(last(), [("2026-03-01", ["a"])])
        lib.keep_night("2026-03-01", [pick("a"), pick("b", topic="gone", catch=" Long.\n")])
        self.assertEqual({k: lib.nights()[0]["picks"][1][k] for k in ("title", "topic", "reasons", "catch")}, {"title": "b talk", "topic": None, "reasons": ["Why b."], "catch": "Long."})
        lib.keep_night("2026-03-01", [pick("a")])                   # the swap was undone
        for day in range(1, 32): lib.keep_night(f"2026-05-{day:02}", [pick("c")])
        self.assertEqual((len(last()), last()[0][0], last()[-1][0]), (30, "2026-05-31", "2026-05-02"))
        self.assertEqual(lib.export()["nights"], lib.nights())
        for night in (None, 5, "soon", "2026-02-30", "20260301", "9999-01-01"): self.refused(400, lib.keep_night, night, [pick("a")])
        for picks in (None, [], [pick("a")] * 3, ["a"], [{"id": "a"}]): self.refused(400, lib.keep_night, "2026-06-01", picks)
        self.refused(404, lib.keep_night, "2026-06-01", [pick("nope")])

    def test_usual_views(self):
        lib = self.lib
        lib.save_channel("UC_big", "Big", "@big", [video(f"v{n}", views=100 * n, channel_id="UC_big") for n in range(1, 9)], NOW)
        lib.save_channel("UC_few", "Few", "@few", [video(f"w{n}", channel_id="UC_few") for n in range(7)], NOW)
        self.assertEqual(lib.usual_views(lib.videos(["v1", "v2", "w1"])), {"UC_big": 450})
        self.assertEqual(lib.usual_views([]), {})

    def test_started_and_shown(self):
        lib, now = self.lib, time.time()
        for i in "abc": lib.started(i, True)
        lib.watched("a", True); lib.rate("b", "alpha", False)
        self.assertEqual([v["id"] for v in lib.actions()["started"]], ["c"])
        self.assertEqual(lib.personal_input()["watched"], ["a", "c"])
        for days in (0, 1, 1, 2, 29, 31): lib.shown(["d", "gone", "\ud800"], now - days * library.DAY)
        self.assertEqual(lib.personal_input()["seen"], {"d": 3})            # not today, not twice a day, not over a month ago
        lib.shown(["c"], now + 9 * library.DAY); lib.shown(["c"], -1e14)
        self.assertEqual(lib.personal_input()["seen"], {"d": 3})
        for bad in (("d", now), (["d"], None), ([1], now), (["d"] * 501, now)): self.refused(400, lib.shown, *bad)

    def test_a_library_from_version_1_keeps_everything(self):
        old = self.open()
        old.save_search("alpha", "alpha q0", [video(i) for i in "ab"], NOW)
        old.rate("a", "alpha", True)
        old.db.executescript("DROP TABLE started; DROP TABLE shown; PRAGMA user_version = 1;")
        old.close()
        lib = self.open()
        self.assertEqual(lib.actions()["ratings"], {"a": True})
        lib.started("b", True)
        self.assertEqual(lib.actions()["started"][0]["id"], "b")


    def test_refusals(self):
        lib = self.lib
        for bad in ("nope", 5, None, [], "\ud800", " a", "a\n"): self.refused(404, lib.rate, bad, "alpha", True)
        for good in ("yes", 1, {}): self.refused(400, lib.rate, "a", "alpha", good)
        for topic in ("nope", 5, []): self.refused(400, lib.rate, "a", topic, True)
        self.refused(400, lib.save, "a", "on")
        self.refused(404, lib.watched, "nope", True)
        self.refused(400, lib.set_channel, "UC_a", "love")
        self.refused(404, lib.set_channel, "UC_nope", "follow")
        self.refused(400, lib.set_channel, None, "follow")
        for bad in ({"length": "huge"}, {"length": []}, {"onboarded": 1}, {"tuning": {"match": "1"}}, {"tuning": {"x": 1}}, {"picks": "alpha"}, {"other": 1}, {"length": "long", "picks": 5}):
            self.refused(400, lib.save_settings, bad)
        self.assertEqual(lib.settings(), library.SETTINGS)
        path = {"steps": [{"name": "One", "videos": ["a"]}], "out": []}
        for topic in ("nope", 5, None): self.refused(404, lib.set_path, topic, path)
        for bad in ({}, [], {**path, "steps": []}, {**path, "out": None}, {**path, "steps": [{"videos": ["a"]}]}, {**path, "steps": [{"name": "One", "videos": [5]}]}): self.refused(400, lib.set_path, "alpha", bad)
        self.refused(404, lib.set_path, "alpha", {**path, "steps": [{"name": "One", "videos": ["nope"]}]})
        self.assertEqual(lib.paths(), {})

    def test_paths(self):
        """A path stays as it was made: its videos are kept, also when no topic leads to them any more."""
        lib = self.lib
        topic = lib.add_topic("Gamma rays")
        lib.save_search(topic["id"], topic["queries"][0], [video("p1"), video("p2")], NOW)
        lib.set_path("alpha", {"steps": [{"name": "One", "videos": ["p1", "gone"]}, {"name": "Two", "videos": ["gone"]}], "out": ["p2"]})
        lib.set_path(topic["id"], {"steps": [{"name": "One", "videos": ["p2"]}], "out": []})
        lib.delete_topic(topic["id"])
        self.assertEqual([v["id"] for v in lib.videos(["p1", "p2"])], ["p1"])
        paths = lib.paths()
        self.assertEqual((list(paths), paths["alpha"]["out"]), (["alpha"], ["p2"]))
        self.assertEqual([(s["name"], [(v["id"], v["topic"]) for v in s["videos"]]) for s in paths["alpha"]["steps"]], [("One", [("p1", "alpha")])])
        self.assertEqual(lib.export()["paths"], paths)

    def test_settings(self):
        lib = self.lib
        lib.save_settings({"picks": ["beta", "nope", "beta", 4, "alpha"], "length": "long"})
        self.assertEqual(lib.save_settings({"tuning": {"match": 9, "hype": -.5, "depth": None}, "onboarded": True}),
                         {"picks": ["beta", "alpha"], "length": "long", "tuning": {"match": 1, "hype": -.5}, "onboarded": True})
        lib.set_kv("budget", {"a": [1, 2]})
        self.assertEqual((lib.get_kv("budget", 0), lib.get_kv("other", 7)), ({"a": [1, 2]}, 7))


class File(LibraryCase):
    def test_damaged_file_is_set_aside(self):
        (self.dir / "library.db").write_bytes(b"not a database at all" * 100)
        self.assertEqual(self.open().counts()["videos"], 0)
        self.assertEqual(next(self.dir.glob("library.db.broken-*")).read_bytes()[:5], b"not a")
        self.assertIn("starts a new one", self.noise.getvalue())

    def test_newer_file_is_left_alone(self):
        self.open().close()
        db = sqlite3.connect(self.dir / "library.db")
        db.execute("PRAGMA user_version = 99")
        db.close()
        with self.assertRaises(SystemExit): self.open()
        self.assertFalse(list(self.dir.glob("*.broken-*")))

    def test_only_one_program_at_a_time(self):
        """Two servers on one library would each use the whole daily budget."""
        self.open()
        with mock.patch.object(library.sqlite3, "connect", lambda *a, **k: sqlite3.Connection(*a, **{**k, "timeout": .05})):
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"): self.open()
        self.assertFalse(list(self.dir.glob("*.broken-*")))

    def test_all_or_nothing(self):
        lib = self.open()
        lib.save_search("alpha", "alpha q0", [video("a")], NOW)
        with mock.patch.object(Library, "put_search", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            lib.save_search("alpha", "alpha q0", [video("b")], NOW)
        self.assertEqual(lib.counts()["videos"], 1)
        lib.save("a", True)
        lib.close()
        self.assertEqual(len(self.open().actions()["saved"]), 1)

    def test_many_threads(self):
        lib, problems = self.open(), []
        lib.save_search("alpha", "alpha q0", [video(f"v{n}") for n in range(40)], NOW)
        def work(k):
            try:
                for n in range(k, 40, 4):
                    lib.rate(f"v{n}", "alpha", True)
                    lib.rank_input(["alpha"])
                    lib.find("talk")
            except Exception as e: problems.append(e)
        threads = [threading.Thread(target=work, args=(k,)) for k in range(4)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual((problems, len(lib.ratings())), ([], 40))


if __name__ == "__main__": unittest.main()
