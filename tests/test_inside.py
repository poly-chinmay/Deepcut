"""Tests for what is inside a video. No network. Run: python3 -m unittest tests/test_inside.py"""
import json, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "tests")]
import collect, inside, parse
from rank import matcher
from test_collect import CollectorCase, DAY, TOPICS
from test_parse import watch_page
from test_server import ServerCase

def rows(*titles): return [{"at": i * 300, "title": t} for i, t in enumerate(titles)]
RICH = rows("Introduction", "What evals measure", "Building a test set", "A worked example", "Judging with a model", "Common mistakes", "Results on real data", "Q&A")
POOR = rows("Intro", "Sponsor", "My week", "Outro")


class Score(unittest.TestCase):
    def test_more_substance_scores_higher(self):
        self.assertGreater(inside.substance(RICH), .8)
        self.assertLess(inside.substance(POOR), .3)
        self.assertIsNone(inside.substance(rows("One thing", "Another thing")))

    def test_filler_is_short_titles_only(self):
        self.assertEqual([c["title"] for c in inside.telling(rows("Intro", "Introduction to the query planner in Postgres", "12", "Thanks!"))],
                         ["Introduction to the query planner in Postgres"])

    def test_times_that_cannot_be_right(self):
        self.assertEqual(len(inside.trusted(RICH, 1000, "youtube")), 4)       # the rest starts after the end
        self.assertEqual(inside.trusted(RICH, 9000, "youtube"), [])           # all in the first quarter
        self.assertEqual(inside.trusted(RICH, 9000, "creator"), RICH)
        self.assertEqual(inside.trusted(RICH, None, "youtube"), RICH)

    def test_moment(self):
        self.assertEqual(inside.moment(RICH, matcher(["test set"])), {"at": 600, "title": "Building a test set"})
        self.assertIsNone(inside.moment(POOR, matcher(["evals"])))
        self.assertIsNone(inside.moment(rows("How evals work", "My dog", "My cat"), matcher(["evals"])))      # it is where the video starts anyway

    def test_feeds(self):
        feed = [{"id": "poor", "score": .6}, {"id": "unknown", "score": .58}, {"id": "rich", "score": .55}]
        topics = [{"id": "a", "terms": ["evals"]}, {"id": "fun", "terms": ["x"], "by_channel": True}]
        out = inside.add({"a": feed, "fun": feed}, topics, {"rich": RICH, "poor": POOR})
        self.assertEqual([v["id"] for v in out["a"]], ["rich", "unknown", "poor"])
        self.assertNotIn("inside", out["a"][1])
        self.assertEqual(out["fun"], feed)
        self.assertEqual(feed[0], {"id": "poor", "score": .6})                 # the engine's answer is kept and must not change
        self.assertEqual(inside.to_read({"a": feed, "fun": feed}, topics, 2), ["poor", "unknown"])

    def test_search(self):
        videos = [("v1", "RAG from scratch", RICH), ("v2", "Cooking", rows("Evals", "Eval tools", "Evaluation of evals"))]
        find = lambda *words: [(f["id"], f["at"]) for f in inside.search(words, videos)]
        self.assertEqual(find("rag", "worked"), [("v1", 900)])
        self.assertEqual(find("rag"), [])                                     # only in the title of the video
        self.assertEqual(find("eval")[:2], [("v2", 0), ("v2", 300)])
        self.assertEqual(len([v for v, _ in find("eval") if v == "v2"]), 2)
        self.assertEqual(find("orked"), [])
        self.assertEqual(find(), [])


class Reading(CollectorCase):
    def setUp(self):
        super().setUp()
        self.library.save_channel("UCa", "A", None, [{"id": f"vid{n}", "title": f"Alpha {n}", "secs": 2000} for n in range(50)], self.clock)
        self.library.want_inside([f"vid{n}" for n in range(50)])
        self.pages = []

    def download(self, url):
        if "/watch?" not in url: return super().download(url)
        self.pages.append(url)
        if isinstance(self.answer, Exception): raise self.answer
        return self.answer or watch_page([("auto-chapters", [("0:00", "Start here"), ("12:40", "Alpha examples"), ("20:00", "More")])])

    def test_best_first_within_the_daily_limit(self):
        self.run_for(DAY - 60)
        self.assertEqual(len(self.pages), collect.LIMITS["watch"])
        self.assertIn("v=vid0&", self.pages[0])
        self.assertEqual(len(self.library.inside()), 40)
        self.run_for(DAY)
        self.assertEqual(len(self.pages), 50)                                 # none is read twice

    def test_a_bot_check_rests_everything(self):
        self.answer = watch_page(status={"status": "LOGIN_REQUIRED", "reason": "Sign in to confirm you\u2019re not a bot"})
        self.run_for(5 * 3600)
        self.assertEqual(len(self.pages), 1)
        self.assertEqual(self.status("state"), "resting")
        self.assertEqual(self.library.inside(), {})


class Api(ServerCase):
    def test_feed_and_find(self):
        self.post("settings", {"picks": ["alpha"]})
        last = self.feed()[-1]["id"]
        self.assertIn(last, {v["id"] for v in self.lib.unread_inside(100)} | {v["id"] for v in self.feed()})
        self.assertEqual(len(self.lib.unread_inside(100)), min(20, len(self.feed())))
        first = self.feed()[0]["id"]
        self.lib.save_inside(first, rows("Hello", "Alpha by example", "Worked results", "Alpha in depth"), "creator", 5)
        card = next(v for v in self.feed() if v["id"] == first)
        self.assertEqual(card["inside"]["moment"]["title"], "Alpha by example")
        self.assertNotIn(first, [v["id"] for v in self.lib.unread_inside(100)])
        asked = self.get("ask?topics=alpha&words=alpha&min=0")
        for cards in (asked["feeds"]["alpha"], asked["found"]): self.assertEqual(next(v for v in cards if v["id"] == first)["inside"]["moment"]["title"], "Alpha by example")
        found = self.get("find?q=worked")
        self.assertEqual([(m["video"]["id"], m["at"], m["title"]) for m in found["moments"]], [(first, 600, "Worked results")])
        self.assertIn("topic", found["moments"][0]["video"])
        self.assertEqual(self.get("find?q=")["moments"], [])


if __name__ == "__main__": unittest.main()
