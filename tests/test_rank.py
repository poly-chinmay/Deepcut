import copy
import json
import random
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import rank

NOW = 1_800_000_000
YEAR = 365 * 86400


def video(id, title="How glaciers move", ranks=(0,), linked=False, **changes):
    """A good video, first in one search."""
    return {"id": id, "title": title, "channel": f"Channel {id}", "channel_id": f"UC{id}", "views": 8000, "secs": 3000,
            "published_at": NOW - YEAR, "snippet": None, "hits": {"t": {"ranks": list(ranks), "channel": linked}}, **changes}


def ask(*videos, terms=("glacier",), **more):
    return rank.rank({"now": NOW, "topics": [{"id": "t", "terms": list(terms)}], "videos": list(videos), **more})


def feed(*videos, **more):
    return ask(*videos, **more)["feeds"]["t"]


def rating(good, title="", channel="", secs=None):
    return {"good": good, "title": title, "channel": channel, "secs": secs}


def ids(videos):
    return [v["id"] for v in videos]


class Choice(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(rank.rank({"now": NOW, "topics": [], "videos": []}), {"feeds": {}, "taste": {"channels": [], "words": [], "lengths": []}})
        for terms in ([], ["", " "], ["|", " + "]): self.assertEqual(feed(video("a"), terms=terms), [])

    def test_drops_bad_videos(self):
        bad = [video("a", views=None), video("b", views=0), video("c", views=199), video("d", views=100_001), video("e", secs=None), video("f", secs=479),
               video("g", secs=10 * 3600), video("h", "Bread"), video("i", None), video(None), video("j", hits={}), video("k", hits={"other": {"ranks": [0]}})]
        self.assertEqual(feed(*bad), [])

    def test_only_what_is_needed(self):
        shown = feed({"id": "a", "title": "Glacier", "views": 8000, "secs": 3000, "hits": {"t": {}}})[0]
        self.assertEqual((shown["parts"]["lasting"], shown["parts"]["found"], shown["taste"]), (0, 0, 0))
        self.assertNotIn("a year or more old", shown["why"])

    def test_same_answer_in_any_order_and_input_unchanged(self):
        videos = [video(str(i), f"Glacier number {i}") for i in range(20)]
        before = copy.deepcopy(videos)
        first = ask(*videos)
        self.assertEqual(videos, before)
        random.Random(1).shuffle(videos)
        self.assertEqual(ask(*videos), first)
        json.dumps(first)

    def test_prefers_small_long_lasting(self):
        for worse in (video("x", views=90_000), video("x", secs=500), video("x", published_at=NOW), video("x", "INSANE glacier secret 🔥"),
                      video("x", "Ice", snippet="a glacier"), video("x", "Glacier news"), video("x", ranks=[15])):
            self.assertEqual(ids(feed(worse, video("good", "Glacier talk")))[0], "good", worse)

    def test_parts_are_0_to_1_and_add_up(self):
        for v in feed(video("a", published_at=NOW + YEAR), video("b", "INSANE SHOCKING GLACIER SECRETS 🔥🔥🔥"), video("c", "Glacier", published_at=0, ranks=[0] * 9)):
            self.assertTrue(all(0 <= x <= 1 for x in v["parts"].values()), v["parts"])
            self.assertAlmostEqual(v["score"], sum(rank.WEIGHTS[k] * x for k, x in v["parts"].items()) + v["taste"], delta=.01)

    def test_terms_match_words_in_any_script(self):
        for term, title in (("glacier", "GLACIERS of Peru"), ("dvorak", "Dvořák explained"), ("c++", "Learn C++ well"), ("bold", "𝗕𝗼𝗹𝗱 type"),
                            ("変圧器", "変圧器の仕組み"), ("История", "краткая история Рима"), ("संगीत", "भारतीय संगीत"), ("موسيقى", "تاريخ الموسيقى"), ("음악", "음악의 역사")):
            self.assertEqual(len(feed(video("a", title), terms=[term])), 1, term)
        for term, title in (("rag", "Dragon storage"), ("os", "Lost cause"), ("glacier", "Glacierland"), ("c", "a_c_b")):
            self.assertEqual(feed(video("a", title), terms=[term]), [], term)

    def test_a_joined_term_needs_every_word_in_any_order(self):
        found = rank.matcher(["vector search", "vector|vectors + search|searches"])
        for title in ("vector search at scale", "search engines and vectors", "a vector search"): self.assertTrue(found(title), title)
        for title in ("the search for exoplanets", "vector calculus", "research on vectors"): self.assertFalse(found(title), title)

    def test_hype(self):
        for title, hype in (("Glacier", 0), ("Glacier secrets", .5), ("Glacier #ice 🔥", 1), ("GLACIERS MOVE SLOWLY", .5), ("Glacier in 5 minutes", .5), ("NASA glacier", 0)):
            self.assertEqual(feed(video("a", title))[0]["parts"]["hype"], hype, title)


class Limits(unittest.TestCase):
    def test_two_per_channel(self):
        names = ["ice", "rock", "snow", "water"]
        same = [video(str(i), "Glacier " + w, channel_id="UCx") for i, w in enumerate(names)]
        self.assertEqual(len(feed(*same)), 2)
        self.assertEqual(len(feed(*same, per_channel=3)), 3)
        self.assertEqual(len(feed(*[{**v, "channel_id": None, "channel": "Geo"} for v in same])), 2)
        self.assertEqual(len(feed(*[{**v, "channel_id": None, "channel": None} for v in same])), 4)

    def test_n(self):
        self.assertEqual(len(feed(*[video(str(i), f"Glacier {i}") for i in range(9)], n=4)), 4)

    def test_near_duplicate_titles(self):
        talk = "How glaciers shape the mountains of Norway"
        self.assertEqual(len(feed(video("a", talk), video("b", talk.upper() + "!"))), 1)
        self.assertEqual(len(feed(video("a", talk + " part 1"), video("b", talk + " part 2"))), 2)
        self.assertEqual(len(feed(video("a", "氷河の仕組みを学ぶ"), video("b", "氷河の仕組みを学ぶ!"), video("c", "氷河と山の歴史"), terms=["氷河"])), 2)

    def test_hidden_video_does_not_block_its_copy(self):
        self.assertEqual(ids(feed(video("a"), video("b"), ratings={"a": rating(False)})), ["b"])
        self.assertEqual(ids(feed(video("a"), video("b"), watched=["a"])), ["b"])
        self.assertEqual(ids(feed(video("a"), video("b"), block=["UCa"])), ["b"])


class Channels(unittest.TestCase):
    def channel(self, *titles, **changes):
        return [video(str(i), t, ranks=[], linked=True, channel_id="UCgeo", **changes) for i, t in enumerate(titles)]

    def test_focus(self):
        """Two of three titles are on topic, so the third one is probably too."""
        got = {v["id"]: v for v in feed(*self.channel("Glacier ice", "Glacier rock", "A walk in Norway"), per_channel=9)}
        self.assertEqual(got["0"]["parts"]["found"], .67)
        self.assertEqual(got["2"]["parts"]["match"], .35)
        self.assertEqual(sum(w == "from a channel about this topic" for w in got["2"]["why"]), 1)
        self.assertNotIn("topic is in the description", got["2"]["why"])

    def test_no_focus(self):
        self.assertEqual(ids(feed(*self.channel("Glacier ice", "A walk in Norway"))), ["0"])                         # only two videos
        self.assertEqual(ids(feed(*self.channel("Glacier ice", "A walk", "Bread", "Cheese"))), ["0"])                # a quarter
        unlinked = [{**v, "hits": {"t": {"ranks": [9]}}} for v in self.channel("Glacier ice", "Glacier rock", "A walk in Norway")]
        self.assertEqual(len(feed(*unlinked, per_channel=9)), 2)

    def test_videos_not_shown_count_for_focus(self):
        big = self.channel("Glacier ice", "Glacier rock", views=10**7)
        self.assertEqual(ids(feed(*big, video("w", "A walk", ranks=[], linked=True, channel_id="UCgeo"))), ["w"])

    def test_seen(self):
        def both(days): return feed(video("a", "Glacier ice"), video("b", "Glacier rock"), seen={"a": days})
        for days, lost in ((0, 0), (1, .08), (3, .24), (10, .8), (500, .8)):
            got = {v["id"]: v for v in both(days)}
            self.assertAlmostEqual(got["b"]["score"] - got["a"]["score"], lost)
            self.assertEqual((got["a"]["seen"], got["b"]["seen"]), (lost, 0))
        self.assertEqual(ids(both(1)), ["b", "a"])

    def test_follow(self):
        got = feed(video("a", "Glacier ice"), video("b", "Glacier rock"), follow=["UCb"])
        self.assertEqual(ids(got), ["b", "a"])
        self.assertAlmostEqual(got[0]["score"] - got[1]["score"], .1)
        self.assertIn("from a channel you follow", got[0]["why"])


class Tuning(unittest.TestCase):
    def test_limits(self):
        short, big = video("short", "Glacier ice", secs=300), video("big", "Glacier rock", views=900_000)
        self.assertEqual(feed(short, big), [])
        self.assertEqual(ids(feed(short, big, tuning={"min_secs": 60})), ["short"])
        self.assertEqual(ids(feed(short, big, tuning={"max_views": 1e6})), ["big"])

    def test_weights_and_peak(self):
        small, large = video("small", "Glacier ice", views=300), video("large", "Glacier rock", views=90_000)
        self.assertEqual(ids(feed(small, large, tuning={"niche_views": 300}))[0], "small")
        self.assertEqual(ids(feed(small, large, tuning={"niche_views": 90_000}))[0], "large")
        self.assertEqual(feed(small, tuning={"niche": 0, "depth": None})[0]["score"], feed(large, tuning={"niche": 0})[0]["score"])

    def test_clamped(self):
        self.assertEqual(feed(video("a"), tuning={k: 1e9 for k in rank.WEIGHTS}), feed(video("a"), tuning={k: rank.LIMITS[k][1] for k in rank.WEIGHTS}))
        self.assertEqual(feed(video("a"), tuning={"nonsense": 5}), feed(video("a")))


class Taste(unittest.TestCase):
    def two(self, ratings):
        return feed(video("a", "Glacier ice", channel="Geo"), video("b", "Glacier rock", channel="Rocks"), ratings=ratings)

    def test_liked_channel_lifts_and_says_so(self):
        got = self.two({"old": rating(True, channel="Rocks")})
        self.assertEqual(ids(got), ["b", "a"])
        self.assertIn("from a channel you liked", got[0]["why"])
        self.assertNotIn("from a channel you liked", got[1]["why"])

    def test_disliked_channel_sinks(self):
        got = self.two({"old": rating(False, channel="Geo")})
        self.assertEqual(ids(got), ["b", "a"])
        self.assertNotIn("from a channel you liked", got[1]["why"])

    def test_own_like_is_not_evidence(self):
        got = feed(video("a", channel="Geo"), ratings={"a": rating(True, "How glaciers move", "Geo", 3000)})[0]
        self.assertEqual(got["taste"], 0)
        self.assertNotIn("from a channel you liked", got["why"])

    def test_bounded_even_with_many_ratings(self):
        for good in (True, False):
            many = {f"r{i}": rating(good, "Glacier ice", "Geo", 3000) for i in range(500)}
            self.assertLessEqual(abs(feed(video("a", "Glacier ice", channel="Geo"), ratings=many)[0]["taste"]), sum(rank.TASTE.values()))
        self.assertLess(2 * sum(rank.TASTE.values()), .65 * rank.WEIGHTS["match"])

    def test_little_from_one_rating(self):
        self.assertLess(feed(video("a", "Glacier ice", channel="Geo"), ratings={"old": rating(True, "Glacier ice", "Geo", 3000)})[0]["taste"], .03)

    def test_word_reason_names_a_shared_word(self):
        got = feed(video("a", "Glacier moraine walk"), video("b", "Glacier ice"), ratings={str(i): rating(True, "Moraine field trip") for i in range(3)})
        self.assertIn('shares "moraine" with videos you liked', got[0]["why"])
        self.assertFalse(any("shares" in w for w in got[1]["why"]))

    def test_length_reason_only_when_it_applies(self):
        got = feed(video("a", "Glacier ice", secs=1500), video("b", "Glacier rock", secs=600), video("c", "Glacier snow"),
                   ratings={str(i): rating(True, secs=1800) for i in range(3)})
        self.assertEqual({v["id"] for v in got if "a length you often like" in v["why"]}, {"a"})

    def test_recent_ratings_count_more(self):
        old = {f"o{i}": {**rating(True, channel="Geo"), "weight": .2} for i in range(3)}
        self.assertEqual(ids(self.two({**old, "new": rating(True, channel="Rocks")})), ["b", "a"])

    def test_habits_count_less_than_a_rating_and_hide_nothing(self):
        pair = video("a", "Glacier ice", channel="Geo"), video("b", "Glacier rock", channel="Rocks")
        did = lambda weight, channel: {**rating(True, channel=channel), "weight": weight}
        got = feed(*pair, habits={"x": did(.4, "Rocks")})
        self.assertEqual(ids(got), ["b", "a"])
        self.assertIn("from a channel you chose before", got[0]["why"])
        self.assertEqual(ids(feed(*pair, habits={"x": did(.4, "Rocks")}, ratings={"y": rating(True, channel="Geo")})), ["a", "b"])
        self.assertEqual(ids(feed(*pair, habits={"a": did(-.1, "Geo"), "x": did(-.1, "Geo")})), ["b", "a"])
        learned = ask(habits={"x": did(.4, "Rocks")}, ratings={"x": rating(False, channel="Geo")})["taste"]["channels"]
        self.assertEqual([c["name"] for c in learned], ["Geo"])      # a rating replaces what was guessed from the same video

    def test_one_channel_does_not_fill_the_top(self):
        same = [video(f"a{i}", f"Glacier {w}", channel="Geo", channel_id="UCg") for i, w in enumerate(["ice", "moraine", "valley"])]
        got = feed(*same, video("b", "Glacier rock", channel="Rocks", channel_id="UCr", views=3000), n=3)
        self.assertEqual(ids(got)[:2], ["a0", "b"])
        self.assertEqual([v["repeat"] for v in got], [0, 0, .1])
        self.assertEqual([v["score"] for v in got], sorted((v["score"] for v in got), reverse=True))

    def test_what_was_learned(self):
        ratings = {"1": rating(True, "Moraine walk", "Geo", 600), "2": rating(True, "Moraine talk", " GEO", 700), "3": rating(False, "Lava walk", "Fire", 9000)}
        taste = ask(ratings=ratings)["taste"]
        self.assertEqual(taste["channels"], [dict(name="GEO", effect=.5, good=2, bad=0, habits=0), dict(name="Fire", effect=-.33, good=0, bad=1, habits=0)])
        self.assertEqual([w["name"] for w in taste["words"]], ["moraine", "lava"])                                   # "walk" is even, "talk" is common
        self.assertEqual([x["name"] for x in taste["lengths"]], ["short", "long"])
        many = ask(ratings={str(i): rating(True, f"word{i}", f"Channel {i}") for i in range(50)})["taste"]
        self.assertEqual((len(many["channels"]), len(many["words"])), (12, 12))


class Why(unittest.TestCase):
    def test_reasons_are_true(self):
        got = feed(video("a", "Ice", snippet="glacier", views=60_000, secs=900, published_at=NOW - 20 * 86400))[0]
        self.assertEqual(got["why"], ["topic is in the description"])

    def test_at_most_four_strongest_first(self):
        twice = video("a", ranks=[0, 0], channel="Geo")
        plain = feed(twice)[0]["why"]
        self.assertEqual(len(plain), 4)
        self.assertEqual(plain[0], "topic is in the title")
        self.assertIn("found in 2 searches", plain)
        personal = feed(twice, ratings={"old": rating(True, channel="Geo")})[0]["why"]
        self.assertEqual(len(personal), 4)
        self.assertEqual(personal[-1], "from a channel you liked")


class Robust(unittest.TestCase):
    def test_malformed(self):
        for request in (None, [], {}, {"now": NOW}, {"now": "1", "topics": [], "videos": []}, {"now": NOW, "topics": {}, "videos": []},
                        {"now": float("nan"), "topics": [], "videos": []}, {"now": NOW, "topics": [], "videos": [1]}):
            with self.assertRaises(ValueError, msg=request): rank.rank(request)

    def test_fast_enough_for_every_get(self):
        videos = [video(str(i), f"Glacier talk about {i * 7} and {i * 13}") for i in range(90)]
        ratings = {f"r{i}": rating(i % 3 > 0, f"Glacier talk {i}", f"Channel {i}", 60 * i) for i in range(200)}
        times = []
        for _ in range(3):
            start = time.perf_counter()
            feed(*videos, ratings=ratings)
            times.append(time.perf_counter() - start)
        self.assertLess(min(times), .1)


if __name__ == "__main__":
    unittest.main()
