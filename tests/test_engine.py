"""The Blood engine against server/rank.py and server/parse.py: same input, same answer. Skipped when it isn't built."""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "engine")]
import make_tables
import parse
import rank

PROGRAM = ROOT / "engine/deepcut-engine"
WASM = ROOT / "app/engine.wasm"
PAGES = Path(os.environ.get("DEEPCUT_PAGES", "/tmp/yt/pages"))      # saved pages, not in the repository
DAY = 86400
NOW = 1_798_797_038


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def run(args, data):
    if not isinstance(data, bytes):
        data = json.dumps(data, ensure_ascii=False).encode("utf-8", "replace")
    return subprocess.run([str(PROGRAM), *args], input=data, capture_output=True, timeout=60)


def library_request(**more):
    """The whole saved library as one request."""
    terms = {t["id"]: t["terms"] for t in load("server/topics.json")}
    videos = {}
    def hit(video, topic):
        return videos[video]["hits"].setdefault(topic, {"ranks": [], "channel": False})
    if (ROOT / "data/library.json").exists():
        library = load("data/library.json")
        videos = {v["id"]: {**v, "hits": {}} for v in library["videos"]}
        for s in library["searches"]:
            for i, id in enumerate(s["ids"]):
                if id in videos: hit(id, s["topic"])["ranks"].append(i)
        linked = {c["id"]: [t["id"] for t in c["topics"]] for c in library["channels"]}
        for v in videos.values():
            for topic in linked.get(v["channel_id"], []): hit(v["id"], topic)["channel"] = True
    else:
        for row in load("data/raw.json"):
            for i, v in enumerate(row["videos"]):
                videos.setdefault(v["id"], {**{k: v[k] for k in ("id", "title", "channel", "views", "secs", "snippet")}, "channel_id": None,
                                            "published_at": None if v["age_days"] is None else int(NOW - v["age_days"] * DAY), "hits": {}})
                hit(v["id"], row["topic"])["ranks"].append(i)
    ratings = {id: {k: r.get(k) for k in ("good", "title", "channel", "secs")} for id, r in load("server/seed-ratings.json").items()}
    return {"now": NOW, "n": 60, "per_channel": 2, "topics": [{"id": t, "terms": x} for t, x in terms.items()],
            "videos": list(videos.values()), "ratings": ratings, **more}


WORDS = """glacier Glaciers GLACIER'S ice the part 1 2 2026 update roadmap news NEWS weekly insane INSANE game-changer gamechanging
 destroyed is dead mindblowing $5 $ #ai #1x #_a secrets failsafe fails up 30% in 5 minutes mins minutest how to pass get it Dvořák ÉCOLE naïve
 ＦＵＬＬ 𝗕𝗼𝗹𝗱 𝐈𝐍𝐒𝐀𝐍𝐄 straße İstanbul ΣΟΦΟΣ История ЙОД संगीत موسيقى 氷河の仕組み 变压器 ภาษาไทย 음악 🔥 🤯🚀 👩‍🚀 ™ ½ x² _ a_b c++ C# \u200b \xa0 \t \n " \\ / {} vector
 vectors search searches introduction lecture moraine Nobody rumour's you won't believe won’t e\u0301te\u0301 \ufffd \u2028 ÀÉÎÕÜ ÅNGSTRÖM""".split(" ")
WORDS = [w.strip("\n") for w in WORDS if w != ""]
TERMS = ["glacier", "ice", "vector|vectors + search", "氷河", "संगीत", "c++", "dvořák", "история", "a + ", " | ", "", "search|moraine", "the",
         "موسيقى", "ФУ", "é", "İstanbul", "is dead + up", "+", " + ", "straße", "음악", "x", "$5", "ภาษา"]
NUMBERS = [None, 0, -1, 1, 199, 200, 479, 480, 1199, 1200, 2699, 2700, 8000, 24_999, 25_000, 99_999, 100_000, 100_001, 18_000, 18_001, 2**53 + 1,
           10**19, -10**19, 10**40, 1e-300, 3000.5]


def text(r, most=9):
    return None if r.random() < .05 else r.choice(["", " ", " "]) + " ".join(r.choice(WORDS) for _ in range(r.randint(0, most)))


def number(r, low, high):
    return r.choice(NUMBERS) if r.random() < .15 else r.randint(low, high)


def generated(r):
    """A request with everything odd that is still valid."""
    topics = [{"id": t, "terms": r.sample(TERMS, r.randint(0, 6)) + ["glacier"] * (r.random() < .7),
               **({"by_channel": r.choice([True, True, False, None]), "avoid": r.sample(TERMS, r.randint(0, 3)), "max_secs": number(r, 480, 6000)} if r.random() < .4 else {}),
               **({"focus": r.choice([None, {}, {"UC1": r.choice([0, .3, .5, 1, 7, -2]), "UCx": .6, "": 1}])} if r.random() < .5 else {})} for t in r.sample(["a", "b", "c c", "é", ""], r.randint(0, 4))]
    channels = [(r.choice([None, "", f"UC{i}"]), text(r, 2)) for i in range(5)] + [("UCx", "Geo"), ("UCy", " GÉO ")]
    ids = [r.choice(["", "x", "é", "🔥"]) + str(i) for i in range(40)]
    def video(id):
        channel_id, channel = r.choice(channels)
        hits = {t: r.choice([{"ranks": [number(r, 0, 20) or 0 for _ in range(r.randint(0, 4))], "channel": r.random() < .5}, {}, {"ranks": None, "channel": None},
                             {"channel": True}]) for t in ["a", "b", "c c", "é", "other"] if r.random() < .6}
        on_topic = r.choice(["", "", " glacier", "Glaciers ", " vector search"])
        v = {"id": id, "title": on_topic + (text(r) or "") if on_topic else text(r), "channel": channel, "channel_id": channel_id, "views": number(r, 200, 100_000), "secs": number(r, 480, 6000),
             "published_at": number(r, NOW - 900 * DAY, NOW + DAY), "snippet": text(r), "hits": hits}
        if r.random() < .1: del v[r.choice(list(v))]
        return v
    request = {"now": NOW, "topics": topics, "videos": [video(r.choice(ids)) for _ in range(r.randint(0, 40))]}
    some = lambda xs, n: r.sample(xs, r.randint(0, n))
    for key, make in dict(n=lambda: r.choice([0, 1, 5, 60, -3, 2.5]), per_channel=lambda: r.choice([0, 1, 2, 3]),
                          ratings=lambda: {id: {"good": r.choice([True, False, None]), "title": text(r), "channel": r.choice(channels)[1], "secs": number(r, 0, 6000),
                                                **({"weight": r.choice([None, 0, .2, .707, 1, 5, -1])} if r.random() < .5 else {})}
                                           for id in some(ids + ["r1", "r2"], 20)},
                          habits=lambda: {id: {"weight": r.choice([None, 0, .5, .25, -.1, 1, -1, 3, -9, .004, .005, .333]), "title": text(r), "channel": r.choice(channels)[1], "secs": number(r, 0, 6000)}
                                          for id in some(ids + ["r1", "h1", "h2"], 20)},
                          watched=lambda: some(ids, 5), follow=lambda: some(["UC0", "UC1", "UCx", ""], 3), block=lambda: some(["UC2", "UC3", "UCy", ""], 2),
                          seen=lambda: {id: r.choice([0, 1, 2, 3, 10, 11, -4, 2.5, 1e9]) for id in some(ids + ["r1"], 20)},
                          tuning=lambda: {k: r.choice([None, x, x * 2, -x, 0, 1e9, -1e9, x / 3]) for k, x in rank.DEFAULTS.items() if r.random() < .6}).items():
        if r.random() < .8: request[key] = make() if r.random() < .95 else None
    return request


def malformed():
    good = {"now": NOW, "topics": [{"id": "a", "terms": ["x"]}], "videos": [{"id": "v", "title": "x", "hits": {"a": {"ranks": [0]}}}]}
    yield from ({}, [], None, 7, {**good, "now": None}, {**good, "now": "1"}, {**good, "topics": None}, {**good, "topics": [None]}, {**good, "topics": [{"terms": []}]},
                {**good, "topics": [{"id": 1}]}, {**good, "topics": [{"id": "a", "terms": "x"}]}, {**good, "topics": [{"id": "a", "terms": [1]}]},
                {**good, "videos": {}}, {**good, "videos": [3]}, {**good, "n": "9"}, {**good, "n": True}, {**good, "watched": "v"}, {**good, "watched": [1]},
                {**good, "follow": {}}, {**good, "ratings": []}, {**good, "ratings": {"v": None}}, {**good, "ratings": {"v": {"good": 1}}},
                {**good, "tuning": []}, {**good, "tuning": {"match": "1"}}, {**good, "now": 10**400})
    for change in ({"id": 5}, {"title": 5}, {"views": "9"}, {"views": True}, {"secs": []}, {"hits": []}, {"hits": {"a": None}}, {"hits": {"a": {"ranks": 1}}},
                   {"hits": {"a": {"ranks": [None]}}}, {"hits": {"a": {"channel": 1}}}, {"snippet": {}}, {"published_at": "now"}, {"channel_id": 1}):
        yield {**good, "videos": [{**good["videos"][0], **change}]}


def page(data):
    return f"<script>var ytInitialData = {json.dumps(data)};</script>".encode()


@unittest.skipUnless(PROGRAM.exists(), "engine/deepcut-engine is not built")
class Engine(unittest.TestCase):
    maxDiff = 2000

    def same(self, request, note=""):
        done = run(["rank"], request)
        self.assertEqual(done.returncode, 0, (note, done.stderr))
        mine, python = json.loads(done.stdout), rank.rank(request)
        if mine != python:
            Path(tempfile.gettempdir(), "deepcut-differs.json").write_text(json.dumps(request))
        self.assertEqual(mine, python, note)
        return mine

    def test_library(self):
        request = library_request()
        self.assertGreater(sum(map(len, self.same(request)["feeds"].values())), 300)
        channels = sorted({v["channel_id"] for v in request["videos"] if v["channel_id"]})
        self.same({**request, "ratings": {}, "per_channel": 1})
        self.same({**request, "follow": channels[::3], "block": channels[1::3], "watched": [v["id"] for v in request["videos"][::5]], "seen": {v["id"]: n % 13 for n, v in enumerate(request["videos"][::3])},
                   "tuning": dict(match=.6, niche=.1, hype=-1, niche_views=900, min_secs=1200, max_views=1_000_000)})

    def test_edges(self):
        v = {"id": "v", "title": "Glacier", "views": 8000, "secs": 3000, "hits": {"a": {"ranks": [0]}}}
        base = {"now": NOW, "topics": [{"id": "a", "terms": ["glacier"]}], "videos": [v]}
        self.assertEqual(len(self.same(base)["feeds"]["a"]), 1)
        self.same({"now": 0, "topics": [], "videos": []})
        for x in NUMBERS:
            for key in ("views", "secs", "published_at"): self.same({**base, "videos": [{**v, key: x}]}, (key, x))
            self.same({**base, "now": x or 0, "n": x, "per_channel": x}, x)
            self.same({**base, "tuning": {k: x for k in rank.DEFAULTS}}, x)
        for title in WORDS: self.same({**base, "videos": [{**v, "title": title + " glacier " + title}]}, title)

    def test_every_character(self):
        def video(id, topic, title): return {"id": id, "title": title, "views": 8000, "secs": 3000, "hits": {topic: {}}}
        # Folding: each topic asks for what Python makes of one character.
        # In parts, because Python looks at every video for every topic.
        def parts(codes, size): return [codes[i:i + size] for i in range(0, len(codes), size)]
        for codes in parts(sorted(rank.FOLD), 200):
            got = self.same({"now": NOW, "topics": [{"id": str(c), "terms": [f"k{rank.FOLD[c]}k"]} for c in codes],
                             "videos": [video(str(c), str(c), f"k{chr(c)}k") for c in codes]})
            self.assertEqual([c for c in codes if len(got["feeds"][str(c)]) != 1], [])
        # Edges of words: "glacier" is found in "glacier-" but not in "glaciera".
        codes = [*range(1, 0xd800), *range(0xe000, 0x10000), *range(0x1d400, 0x1d800), *range(0x1f000, 0x1fc00)]
        found = 0
        for some in parts(codes, 2000):
            got = self.same({"now": NOW, "n": 1000, "topics": [{"id": str(t), "terms": ["glacier"]} for t in range(40)],
                             "videos": [video(f"{c:x}", str(i // 50), f"glacier{chr(c)} q{c:x}") for i, c in enumerate(some)]})
            found += sum(map(len, got["feeds"].values()))
        self.assertGreater(found, 5000)

    def test_generated(self):
        for seed in range(400):
            self.same(generated(random.Random(seed)), f"seed {seed}")

    def test_malformed(self):
        for request in malformed():
            self.assertEqual(run(["rank"], request).returncode, 1, str(request)[:300])
            with self.assertRaises(ValueError, msg=str(request)[:300]): rank.rank(request)
        whole = json.dumps(generated(random.Random(1))).encode()
        for cut in (b"", b"{", b"\xff\xfe", b"nope", whole[:-1], whole[:len(whole) // 2], whole + b"x", b"[" * 100_000, b'{"a":' * 100_000):
            done = run(["rank"], cut)
            self.assertEqual((done.returncode, done.stdout), (1, b""), cut[:50])

    def test_wrong_commands(self):
        for args in ([], ["nope"], ["parse"], ["parse", "home"], ["rank", "x"]):
            self.assertEqual(run(args, b"{}").returncode, 2, args)

    def test_tables_are_current(self):
        self.assertEqual((ROOT / "engine/tables.blood").read_text(encoding="utf-8"), make_tables.tables(), "Run python3 engine/make_tables.py")

    @unittest.skipUnless(shutil.which("node") and WASM.exists(), "needs node and app/engine.wasm")
    def test_web_version(self):
        requests = [library_request()] + [generated(random.Random(seed)) for seed in range(150)] + [{"now": 1}] + [generated(random.Random(7))]
        script = """
            import fs from "node:fs";
            const { loadEngine } = await import("data:text/javascript;base64," + fs.readFileSync(process.argv[1]).toString("base64"));
            const engine = await loadEngine(fs.readFileSync(process.argv[2]));
            const out = JSON.parse(fs.readFileSync(0)).map(r => { try { return engine.rank(r) } catch (e) { return e.message } });
            process.stdout.write(JSON.stringify(out));"""
        done = subprocess.run(["node", "--input-type=module", "-e", script, str(ROOT / "app/engine.js"), str(WASM)],
                              input=json.dumps(requests).encode(), capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr.decode()[:2000])
        answers = json.loads(done.stdout)
        self.assertEqual(answers[-2], "The engine could not read the request.")
        for i, request in enumerate(requests):
            if i != len(requests) - 2: self.assertEqual(answers[i], json.loads(run(["rank"], request).stdout), i)


@unittest.skipUnless(PROGRAM.exists(), "engine/deepcut-engine is not built")
class Pages(unittest.TestCase):
    def same(self, kind, html, note=""):
        """Both give the same videos, or both refuse the page. Returns the videos, or None."""
        done = run(["parse", kind], html)
        try: python = getattr(parse, "parse_" + kind)(html.decode("utf-8", "replace"))
        except parse.BadPage: python = None
        self.assertEqual(done.returncode, 0 if python else 1, (note, done.stderr))
        mine = json.loads(done.stdout) if python else None
        self.assertEqual(mine, python, note)
        return mine and mine["videos"]

    def old(self, r, i):
        v = {"videoId": r.choice([f"id{i}", "é", ""]), "title": {"runs": [{"text": r.choice(WORDS)}, {"text": " b"}, {}]}, "lengthText": {"simpleText": r.choice(["1:02:03", "9:59", "LIVE", ""])},
             "ownerText": {"runs": [{"text": "Me", "navigationEndpoint": {"browseEndpoint": {"browseId": f"UC{i}"}}}]},
             "viewCountText": {"simpleText": r.choice(["1,234 views", "No views", "12 watching"])}, "publishedTimeText": {"simpleText": r.choice(AGES)},
             "detailedMetadataSnippets": [{"snippetText": {"runs": [{"text": r.choice(WORDS)}]}}, {}]}
        for k in r.sample(list(v), r.randint(0, 2)): v[k] = {}
        if r.random() < .5: del v[r.choice(list(v))]
        if v.get("videoId") == {}: del v["videoId"]
        if v.get("detailedMetadataSnippets") == {}: del v["detailedMetadataSnippets"]
        if r.random() < .1: v["more"] = [{"videoRenderer": {"videoId": "inner"}}]
        return {"videoRenderer": v}

    def lockup(self, r, i):
        cells = [{"text": {"content": r.choice(AGES + NUMBER_TEXTS)}} for _ in range(r.randint(0, 4))]
        badges = [{"thumbnailBadgeViewModel": {"text": r.choice(["12:34", "LIVE", "1:00:00", "New"])}} for _ in range(r.randint(0, 2))]
        return {"lockupViewModel": {"contentId": f"id{i}", "contentType": r.choice(["LOCKUP_CONTENT_TYPE_VIDEO"] * 4 + ["LOCKUP_CONTENT_TYPE_PLAYLIST"]),
                "contentImage": {"a": [badges]}, "metadata": {"lockupMetadataViewModel": {"title": {"content": r.choice(WORDS)}, "metadata": {"rows": [{"parts": cells}]}}}}}

    def test_generated(self):
        for seed in range(300):
            r = random.Random(seed)
            self.same("search", page([self.old(r, i) for i in range(6)] + [{"x": {"y": [self.old(r, 9)]}}]), seed)
            make = self.lockup if r.random() < .7 else self.old
            tabs = [{"tabRenderer": {"title": t, "selected": t == r.choice(["Videos", "Home"]), "content": [make(r, i) for i in range(4)]}} for t in ("Home", "Videos")]
            about = {"channelMetadataRenderer": {"title": r.choice(WORDS), "externalId": "UCme"}}
            self.same("channel", page({"contents": tabs, "metadata": about if r.random() < .9 else {}}), seed)

    def test_broken_pages(self):
        html = page({"videoRenderer": {"videoId": "é", "title": {"simpleText": "é"}}})
        for cut in range(0, len(html), 3):
            self.same("search", html[:cut], cut)
        for data in ({"videoRenderer": None}, {"videoRenderer": {"videoId": "a", "title": 5}}, {"tabRenderer": {}}, []):
            for kind in ("search", "channel"): self.same(kind, page(data), data)

    @unittest.skipUnless(PAGES.is_dir(), "no saved pages")
    def test_saved_pages(self):
        found = 0
        for path in sorted(PAGES.glob("*.html")):
            html = path.read_bytes()
            for kind in ("search", "channel"):
                found += len(self.same(kind, html, path.name) or [])
        self.assertGreater(found, 0)


AGES = ["7mo ago", "Streamed 2 years ago", "3\xa0days ago", "5 minutes ago", "30 seconds ago", "1h ago", "2w ago", "Part 3, 2 weeks ago", "", "ago", "1 decade ago"]
NUMBER_TEXTS = ["9.2K", "1,234 views", "1.55M views", "2.5", "3.5", "1B", "No views", "9.K", "CppCon and 2 more", "1 view", "12K watching", "1,", ",1"]

if __name__ == "__main__":
    unittest.main()
