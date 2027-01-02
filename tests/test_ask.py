"""Tests of server/ask.py through the server. Run: python3 -m unittest tests/test_ask.py"""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "tests")]
from test_library import NOW
from test_server import ServerCase as Base


class Ask(Base):
    def setUp(self):
        super().setUp()
        self.topic = self.lib.topics()[0]["id"]
        def video(id, title, secs, channel): return dict(id=id, title=title, channel=channel, channel_id="UC" + channel, views=9000, secs=secs, published_at=NOW - 10 ** 7, snippet=None)
        self.lib.save_channel("UCzoo", "zoo", None, [video("z1", "Walrus lecture", 2700, "zoo"), video("z2", "Walrus clip", 200, "zoo"), video("z3", "Seal and walrus night", 5000, "zoo"), video("z4", "Seal feeding", 2600, "zoo")], NOW)
        self.lib.link_channel(self.topic, "UCzoo", "zoo", None, "found")

    def found(self, query): return [v["id"] for v in self.get("ask?" + query)["found"]]

    def test_words_and_length(self):
        self.assertEqual(set(self.found("words=walrus")), {"z1", "z3"})                 # a clip only when a short one was asked for
        self.assertEqual(self.found("words=walrus&min=100&max=300"), ["z2"])
        self.assertEqual(self.found("words=walrus&min=2000&max=3000"), ["z1"])
        self.assertEqual(self.found("words=seal,walrus")[0], "z3")                      # both words come first
        self.assertEqual(self.found("words=zebra"), [])
        self.assertEqual(self.found("words=walrus,feeding")[0], "z4")                   # the rarer word counts for more
        self.assertEqual(self.get("ask?words=walrus,zebra,seal+feeding")["counts"], {"walrus": 3, "zebra": 0, "seal feeding": 1})

    def test_cards_and_topics(self):
        answer = self.get(f"ask?topics={self.topic},gone&words=walrus")
        self.assertEqual(set(answer["feeds"]), {self.topic})
        self.assertEqual(answer["found"][0]["topic"], self.topic)
        for v in answer["feeds"][self.topic] + answer["found"]:
            self.assertTrue({"id", "title", "channel", "secs", "score", "parts", "why"} <= set(v))
            self.assertNotIn("hits", v)

    def test_what_the_user_hid_stays_away(self):
        self.lib.rate("z1", None, False)
        self.assertEqual(self.found("words=walrus"), ["z3"])
        self.lib.set_channel("UCzoo", "block")
        self.assertEqual(self.found("words=walrus"), [])

    def test_odd_requests(self):
        self.assertEqual(self.get("ask"), {"feeds": {}, "found": [], "counts": {}})
        self.assertEqual(self.found("words=%22%27*"), [])
        self.assertEqual(self.call("GET", "/api/ask?min=long")[0], 400)

    def test_only_the_best_found_videos_are_ranked(self):
        """What a hosted server does, so that a request with many common words doesn't keep it busy."""
        from ask import candidates
        words = ["walrus", "seal"]
        full, few = (candidates(self.lib, self.server.engine, [], words, 0, 10 ** 5, most) for most in (None, 1))
        self.assertEqual(len(full["found"]), 4)
        self.assertEqual([v["id"] for v in few["found"]], ["z3"])        # the one with both words
        self.assertEqual(few["counts"], full["counts"])


del Base                # its own tests, if any, run in test_server.py

if __name__ == "__main__": unittest.main()
