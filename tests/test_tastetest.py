"""Taste test tests. No network. Run: python3 -m unittest tests/test_tastetest.py"""
import json, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "tests")]
import tastetest
from engine import Engine
from tastetest import TasteTest, overall, take_turns
from test_library import LibraryCase, NOW, seed, video


def outcome(deepcut, youtube): return {"deepcut": {"would_watch": deepcut, "of": 5}, "youtube": {"would_watch": youtube, "of": 5}}


class Sides(LibraryCase):
    def setUp(self):
        super().setUp()
        self.lib = self.open(seed=seed(self.dir))
        self.test = TasteTest(self.lib, Engine(self.dir / "no-program"))

    def sides(self): return self.lib.tests()[-1]["sides"]
    def answers(self, test, side): return {v["id"]: v["id"] in self.sides()[side] for v in test["videos"]}

    def test_turns(self):
        self.assertEqual(take_turns([["a", "b", "c"], ["a", "x", "d"], ["y"]], 5, {"x"}), ["a", "d", "y", "b", "c"])
        self.assertEqual(take_turns([["a", "b"], []], 5, set()), ["a", "b"])
        self.assertEqual(take_turns([], 5, set()), [])

    def test_what_each_side_picks(self):
        self.lib.save_settings({"tuning": {"niche_views": 1_000_000, "max_views": 1e9}})
        self.lib.set_channel("UC_small00", "block")
        test = self.test.start("alpha")
        self.assertEqual(self.sides()["youtube"], ["big00", "big10", "big20", "big30", "big01"])          # one from each search, no filter
        self.assertEqual(self.sides()["deepcut"], ["small00", "small10", "small20", "small30", "small01"])    # no tuning, no blocks
        self.assertEqual(len(test["videos"]), 10)

    def test_nothing_tells_the_source(self):
        test = self.test.start("alpha")
        self.assertEqual(set(test), {"id", "topic", "videos"})
        for v in test["videos"]: self.assertEqual(set(v), {"id", "title", "channel"})
        self.assertEqual(self.test.history()["sessions"], [])
        self.assertNotIn(test["id"], json.dumps(self.lib.export()))

    def test_order_is_random(self):
        """Over many tests, each side is first about as often, and the order differs each time."""
        topic, first, orders = self.lib.topics()[0], 0, set()
        for _ in range(300):
            record = self.test.make(topic, [])
            order = [v["id"] for v in record["videos"]]
            orders.add(tuple(order))
            first += order[0] in record["sides"]["deepcut"]
        self.assertGreater(len(orders), 290)
        self.assertTrue(90 < first < 210, first)

    def test_seen_videos_are_left_out(self):
        self.lib.rate("big00", "alpha", True)
        self.lib.watched("small00", True)
        first = self.test.start("alpha")
        self.assertEqual(self.test.start("alpha"), first)                                                 # not a new draw
        ids = {v["id"] for v in first["videos"]}
        self.assertFalse(ids & {"big00", "small00"})
        self.test.finish(first["id"], self.answers(first, "deepcut"))
        second = self.test.start("alpha")
        self.assertFalse(ids & {v["id"] for v in second["videos"]})
        self.assertNotEqual(first["id"], second["id"])

    def test_finish(self):
        test = self.test.start("alpha")
        good = self.answers(test, "deepcut")
        for bad in (None, [], {}, {**good, "extra": True}, dict(list(good.items())[1:]), {**good, test["videos"][0]["id"]: 1}): self.refused(400, self.test.finish, test["id"], bad)
        self.refused(404, self.test.finish, "nope", good)
        done = self.test.finish(test["id"], good)
        self.assertEqual((done["result"]["deepcut"], done["result"]["youtube"]), ({"would_watch": 5, "of": 5}, {"would_watch": 0, "of": 5}))
        self.assertEqual({v["id"]: v["sources"] == ["deepcut"] for v in done["result"]["videos"]}, good)
        self.assertEqual((done["overall"]["sessions"], done["overall"]["winner"]), (1, None))
        self.assertIn("too early", done["overall"]["message"])
        self.refused(409, self.test.finish, test["id"], good)
        self.assertEqual(self.test.history()["sessions"], [done["result"]])
        self.assertEqual(len(self.lib.export()["tastetests"]), 1)

    def test_a_video_on_both_sides_counts_for_both(self):
        self.lib.save_search("beta", "beta q0", [video(f"b{n}", f"Beta subject{n} lecture{n}") for n in range(5)], NOW)
        test = self.test.start("beta")
        self.assertEqual(len(test["videos"]), 5)
        result = self.test.finish(test["id"], {v["id"]: v["id"] in ("b0", "b1") for v in test["videos"]})["result"]
        self.assertEqual((result["deepcut"]["would_watch"], result["youtube"]["would_watch"]), (2, 2))
        self.assertEqual(result["videos"][0]["sources"], ["deepcut", "youtube"])

    def test_too_few_videos(self):
        self.refused(409, self.test.start, "gamma")
        for topic in ("nope", None, []): self.refused(404, self.test.start, topic)
        self.assertEqual(self.lib.tests(), [])


class Statistics(unittest.TestCase):
    def test_too_early(self):
        self.assertEqual((overall([])["sessions"], overall([])["deepcut"]), (0, None))
        seven = overall([outcome(5, 0)] * 7)
        self.assertEqual((seven["deepcut"], seven["youtube"], seven["difference"], seven["interval"], seven["winner"]), (1, 0, 1, None, None))
        self.assertIn("too early", seven["message"])

    def test_winner_only_when_zero_is_outside(self):
        for results, winner in (([outcome(4, 1)] * 6 + [outcome(3, 2)] * 4, "deepcut"), ([outcome(1, 4)] * 6 + [outcome(2, 3)] * 4, "youtube"),
                                ([outcome(4, 2), outcome(2, 4)] * 5, None), ([outcome(3, 3)] * 10, None), ([outcome(0, 0)] * 8, None), ([outcome(5, 0)] + [outcome(2, 2)] * 9, None)):
            o = overall(results)
            low, high = o["interval"]
            self.assertEqual(o["winner"], winner, o)
            self.assertEqual(winner is None, low <= 0 <= high, o)
            self.assertLessEqual(low, o["difference"])
            self.assertLessEqual(o["difference"], high)

    def test_false_alarms_are_rare(self):
        """With no real difference, a winner should be named in about 5% of cases, a little more with few tests."""
        import random
        rng, alarms = random.Random(1), 0
        with mock.patch.object(tastetest, "ROUNDS", 400):
            for _ in range(1000):
                draw = lambda: sum(rng.random() < .4 for _ in range(5))
                alarms += overall([outcome(draw(), draw()) for _ in range(tastetest.ENOUGH)])["winner"] is not None
        self.assertLess(alarms / 1000, .085)


if __name__ == "__main__": unittest.main()
