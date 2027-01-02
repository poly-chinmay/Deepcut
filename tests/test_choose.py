"""Tests for what is kept. Run: python3 -m unittest tests/test_choose.py"""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import parse
from choose import choose
from test_collect import html, list_page, uc

NOW, DAY = 1_800_000_000, 86400
TOPIC = {"id": "ice", "terms": ["glacier"]}
def video(i, title, **more):
    return {"id": i, "title": title, "channel": "C", "channel_id": "UCc", "views": 8000, "secs": 3000, "published_at": NOW - 900 * DAY, "snippet": None, **more}
def kept(videos, topics=(TOPIC,), focus=None, **personal): return [v["id"] for _, _, v in choose(videos, topics, personal, NOW, focus)]


class Choose(unittest.TestCase):
    def test_leaves_out_what_the_feed_would_not_show(self):
        rows = [video("good", "How a glacier moves"), video("clip", "A glacier in short", secs=60), video("unseen", "Glacier notes", views=20),
                video("off", "My new kitchen"), video("loud", "INSANE GLACIER SECRETS REVEALED 🔥", secs=500, published_at=NOW), video("ad", "Glacier film, official trailer")]
        self.assertEqual(kept(rows, focus={"ice": .4}), ["good"])

    def test_a_focused_channel_keeps_titles_without_the_topic(self):
        rows = [video(f"g{n}", f"Glacier talk {n}") for n in range(6)] + [video("quiet", "Forty years on the edge")]
        self.assertIn("quiet", kept(rows))
        self.assertNotIn("quiet", kept(rows, focus={"ice": .2}))         # another page showed that it is not focused

    def test_best_topic_wins_and_best_comes_first(self):
        rows = [video("a", "Glacier maps", secs=600), video("b", "Glacier songs")]
        found = choose(rows, [TOPIC, {"id": "song", "terms": ["songs"]}], {}, NOW)
        self.assertEqual([(t, v["id"]) for _, t, v in found], [("ice", "b"), ("ice", "a")])

    def test_what_you_told_counts(self):
        rows = [video("a", "How a glacier moves")]
        self.assertEqual(kept(rows, block=["UCc"]), [])
        self.assertEqual(kept(rows, watched=["a"]), [])
        self.assertEqual(kept([video("a", "Glacier", secs=300)], tuning={"min_secs": 200}), ["a"])
        self.assertEqual(kept(rows, tuning={"match": 0, "depth": 0, "niche": 0}), ["a"])      # the floor is for the usual weights


class Lists(unittest.TestCase):
    def test_reads_a_list(self):
        found = parse.parse_list(list_page(uc("ice"), count=2))
        self.assertEqual((found["id"], found["name"], found["handle"]), (uc("ice"), "Channel icexxx", "@x"))
        self.assertEqual([(v["views"], v["secs"], v["age_days"], v["channel_id"]) for v in found["videos"]], [(9200, 1500, 730, uc("ice"))] * 2)

    def test_no_list(self):
        self.assertEqual(parse.parse_list(html({"alerts": []}))["videos"], [])
        with self.assertRaises(parse.BadPage): parse.parse_list("<p>")

    def test_sign_in_wall(self):
        self.assertTrue(parse.asks_to_sign_in("<p>Sign in to confirm you’re not a bot</p>"))
        self.assertTrue(parse.asks_to_sign_in(r'"Sign in to confirm you\u2019re not a bot"'))
        self.assertFalse(parse.asks_to_sign_in("<p>Sign in</p>"))


if __name__ == "__main__": unittest.main()
