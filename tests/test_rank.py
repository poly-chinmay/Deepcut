import json
import random
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import rank


def video(id, title="How glaciers move", **changes):
    return {"id": id, "title": title, "channel": "Channel %s" % id, "views": 8000, "secs": 3000,
            "published": "1 year ago", "age_days": 365.0, "snippet": "", **changes}


def rows(*videos):
    return [{"topic": "t", "query": "q", "videos": list(videos)}]


def find(*videos, terms=("glacier",)):
    """Each video is first in its own search, so search position never decides."""
    return rank.candidates([r for v in videos for r in rows(v)], list(terms))


def rating(good, title="", channel="", secs=None):
    return {"good": good, "topic": "other", "title": title, "channel": channel, "secs": secs}


def ids(videos):
    return [v["id"] for v in videos]


class Candidates(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(rank.candidates([], ["glacier"]), [])
        self.assertEqual(rank.candidates([{"topic": "t", "query": "q", "videos": []}], ["glacier"]), [])
        self.assertEqual(find(video("a"), terms=[]), [])
        self.assertEqual(find(video("a"), terms=["", " "]), [])

    def test_drops_bad_videos(self):
        bad = [video("a", views=None), video("b", views=0), video("c", views=199), video("d", views=100_001),
               video("e", secs=None), video("f", secs=479), video("g", secs=10 * 3600), video("h", title="Bread"),
               video("i", title=None), video(None)]
        self.assertEqual(find(*bad), [])

    def test_missing_optional_fields(self):
        got = find({"id": "a", "title": "Glacier", "views": 8000, "secs": 3000})
        self.assertEqual(got[0]["parts"]["lasting"], 0)
        shown = rank.feed(got, {"b": {"good": True}})[0]
        self.assertIsNone(shown["channel"])
        self.assertNotIn("a year or more old", shown["why"])

    def test_merges_duplicates(self):
        got = rank.candidates(rows(video("a", views=None)) + rows(video("b"), video("a")), ["glacier"])
        self.assertEqual(sorted(ids(got)), ["a", "b"])
        self.assertEqual({v["id"]: v["searches"] for v in got}, {"a": 2, "b": 1})
        self.assertEqual({v["id"]: v["views"] for v in got}["a"], 8000)
        self.assertEqual(rank.candidates(rows(video("a"), video("a")), ["glacier"])[0]["searches"], 1)

    def test_later_search_fills_an_empty_snippet(self):
        """The reader gives "" for missing text, and each search shows a different snippet."""
        got = rank.candidates(rows(video("a", "Ice", channel="")) + rows(video("a", "Ice", snippet="a glacier")), ["glacier"])
        self.assertEqual([(v["snippet"], v["channel"]) for v in got], [("a glacier", "Channel a")])

    def test_deterministic_and_input_unchanged(self):
        videos = [video(str(i), "Glacier number %d" % i) for i in range(20)]
        given = [{"topic": "t", "query": str(i), "videos": [v]} for i, v in enumerate(videos)]
        before = json.dumps(given)
        first = rank.candidates(given, ["glacier"])
        self.assertEqual(json.dumps(given), before)
        random.Random(1).shuffle(given)
        self.assertEqual(rank.candidates(given, ["glacier"]), first)

    def test_prefers_small_long_lasting(self):
        good = video("good")
        for worse in (video("x", views=90_000), video("x", secs=500), video("x", age_days=5),
                      video("x", title="INSANE glacier secret 🔥"), video("x", title="Ice", snippet="a glacier")):
            self.assertEqual(ids(find(worse, good))[0], "good", worse)

    def test_parts_are_0_to_1(self):
        for v in find(video("a", age_days=-3), video("b", title="INSANE SHOCKING GLACIER SECRETS 🔥🔥🔥"), video("c", age_days=9e9)):
            self.assertTrue(all(0 <= x <= 1 for x in v["parts"].values()), v["parts"])

    def test_terms_match_words_in_any_script(self):
        for term, title in (("glacier", "GLACIERS of Peru"), ("dvorak", "Dvořák explained"), ("c++", "Learn C++ well"),
                            ("変圧器", "変圧器の仕組み"), ("История", "краткая история Рима"), ("संगीत", "भारतीय संगीत"),
                            ("موسيقى", "تاريخ الموسيقى"), ("음악", "음악의 역사")):
            self.assertEqual(len(find(video("a", title), terms=[term])), 1, title)
        self.assertEqual(find(video("a", "Storage of grain"), terms=["rag"]), [])

    def test_ordinary_titles_are_not_hype_or_news(self):
        for title in ("Beethoven Symphony #5", "Breaking bread in Georgia", "BM25 RRF HNSW"):
            got = find(video("a", title), terms=title.split())[0]["parts"]
            self.assertEqual((got["hype"], got["lasting"]), (0, 1), title)


class Feed(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(rank.feed([], {}), [])
        self.assertEqual(rank.feed([], {"a": rating(True)}), [])
        self.assertEqual(rank.feed(find(video("a")), {}, 0), [])

    def test_shape(self):
        got = rank.feed(find(video("a")), {})[0]
        self.assertEqual(set(got), {"id", "title", "channel", "views", "published", "secs", "score", "why", "parts"})

    def test_no_ratings_changes_nothing(self):
        found = find(*[video(str(i), "Glacier %s" % w, views=1000 * (i + 1)) for i, w in enumerate("ice snow rock".split())])
        self.assertEqual([v["score"] for v in rank.feed(found, {})], [v["score"] for v in found])

    def test_hides_disliked_keeps_liked(self):
        found = find(video("a", "Glacier ice"), video("b", "Glacier rock"))
        self.assertEqual(ids(rank.feed(found, {"a": rating(False), "b": rating(True)})), ["b"])

    def test_channel_cap(self):
        names = "ice snow rock water".split()
        same = [video(str(i), "Glacier " + w, channel=("Geo", "GEO")[i % 2]) for i, w in enumerate(names)]
        self.assertEqual(len(rank.feed(find(*same), {})), 2)
        unknown = [video(str(i), "Glacier " + w, channel=None) for i, w in enumerate(names)]
        self.assertEqual(len(rank.feed(find(*unknown), {})), 4)

    def test_near_duplicate_titles(self):
        talk = "How glaciers shape the mountains of Norway"
        self.assertEqual(len(rank.feed(find(video("a", talk), video("b", talk.upper() + "!")), {})), 1)
        self.assertEqual(len(rank.feed(find(video("a", talk + " part 1"), video("b", talk + " part 2")), {})), 2)
        japanese = find(video("a", "氷河の仕組みを学ぶ"), video("b", "氷河の仕組みを学ぶ!"), video("c", "氷河と山の歴史"), terms=["氷河"])
        self.assertEqual(len(rank.feed(japanese, {})), 2)

    def test_hidden_video_does_not_block_its_copy(self):
        found = find(video("a"), video("b"))
        self.assertEqual(ids(rank.feed(found, {"a": rating(False)})), ["b"])


class Taste(unittest.TestCase):
    def test_liked_channel_lifts_and_says_so(self):
        found = find(video("a", "Glacier ice", channel="Geo"), video("b", "Glacier rock", channel="Rocks"))
        got = rank.feed(found, {"old": rating(True, channel="Rocks")})
        self.assertEqual(ids(got), ["b", "a"])
        self.assertIn("from a channel you liked", got[0]["why"])
        self.assertNotIn("from a channel you liked", got[1]["why"])

    def test_disliked_channel_sinks(self):
        found = find(video("a", "Glacier ice", channel="Geo"), video("b", "Glacier rock", channel="Rocks"))
        got = rank.feed(found, {"old": rating(False, channel="Geo")})
        self.assertEqual(ids(got), ["b", "a"])
        self.assertNotIn("from a channel you liked", got[1]["why"])

    def test_own_like_is_not_evidence(self):
        found = find(video("a", channel="Geo"))
        got = rank.feed(found, {"a": rating(True, "How glaciers move", "Geo", 3000)})[0]
        self.assertEqual(got["score"], found[0]["score"])
        self.assertNotIn("from a channel you liked", got["why"])

    def test_bounded_even_with_many_ratings(self):
        liked = {"r%d" % i: rating(True, "Glacier ice", "Geo", 3000) for i in range(500)}
        hated = {k: {**r, "good": False} for k, r in liked.items()}
        found = find(video("a", "Glacier ice", channel="Geo"))
        limit = sum(rank.TASTE.values()) + .001
        for ratings in (liked, hated):
            self.assertLessEqual(abs(rank.feed(found, ratings)[0]["score"] - found[0]["score"]), limit)
        self.assertLess(2 * limit, .65 * rank.WEIGHTS["match"])

    def test_little_from_one_rating(self):
        found = find(video("a", "Glacier ice", channel="Geo"))
        got = rank.feed(found, {"old": rating(True, "Glacier ice", "Geo", 3000)})[0]
        self.assertLess(got["score"] - found[0]["score"], .03)

    def test_word_reason_names_a_shared_word(self):
        ratings = {str(i): rating(True, "Moraine field trip") for i in range(3)}
        got = rank.feed(find(video("a", "Glacier moraine walk"), video("b", "Glacier ice")), ratings)
        self.assertIn('shares "moraine" with videos you liked', got[0]["why"])
        self.assertFalse(any("shares" in w for w in got[1]["why"]))

    def test_length_reason_only_when_it_applies(self):
        ratings = {str(i): rating(True, secs=1800) for i in range(3)}
        found = find(video("a", "Glacier ice", secs=1500), video("b", "Glacier rock", secs=600), video("c", "Glacier snow"))
        said = {v["id"] for v in rank.feed(found, ratings) if "a length you often like" in v["why"]}
        self.assertEqual(said, {"a"})


class Why(unittest.TestCase):
    def test_reasons_are_true(self):
        got = rank.feed(find(video("a", "Ice", snippet="glacier", views=60_000, secs=900, age_days=20)), {})[0]
        self.assertEqual(got["why"], ["topic is in the description"])

    def test_at_most_four_strongest_first(self):
        found = rank.candidates(rows(video("a", channel="Geo")) + rows(video("a", channel="Geo")), ["glacier"])
        plain = rank.feed(found, {})[0]["why"]
        self.assertEqual(len(plain), 4)
        self.assertEqual(plain[0], "topic is in the title")
        personal = rank.feed(found, {"old": rating(True, channel="Geo")})[0]["why"]
        self.assertEqual(len(personal), 4)
        self.assertEqual(personal[-1], "from a channel you liked")


class Speed(unittest.TestCase):
    def test_fast_enough_for_every_get(self):
        found = find(*[video(str(i), "Glacier talk about %s and %s" % (i * 7, i * 13)) for i in range(90)])
        ratings = {"r%d" % i: rating(i % 3 > 0, "Glacier talk %d" % i, "Channel %d" % i, 60 * i) for i in range(200)}
        best = min(self.timed(found, ratings) for _ in range(3))
        self.assertLess(best, .05)

    def timed(self, found, ratings):
        start = time.perf_counter()
        rank.feed(found, ratings)
        return time.perf_counter() - start


class AllWords(unittest.TestCase):
    def test_a_joined_term_needs_every_word_in_any_order(self):
        found = rank.matcher(["vector search", "vector|vectors + search|searches"]).search
        for title in ("vector search at scale", "search engines and vectors", "a vector search"): self.assertTrue(found(title), title)
        for title in ("the search for exoplanets", "vector calculus", "research on vectors"): self.assertFalse(found(title), title)


if __name__ == "__main__":
    unittest.main()
