"""Candidates for the Ask screen: the videos of some topics, and those that have some words, all of a fitting length.

The app reads the request and chooses the three (app/mood.js), so the demo without a server does exactly the same.
"""
import math

PER_TOPIC, PER_SEARCH = 200, 100
MAX_WORDS = 16
ALL = 10_000                    # the length is checked after ranking, so nothing may be cut off before it
FOUND = {"id": "found", "terms": [], "by_channel": True, "tuning": {"niche_views": 50_000, "max_views": 1e12}}


def candidates(library, engine, topic_ids, words, low, high, most=None):
    """most: how many found videos are ranked at all, those that fit the words best. The time grows with its square.
    {feeds: {topicId: [card]}, found: [card + topic], counts: {word: videos that have it}}, best first. low and high are seconds; low is None when no length was asked for."""
    mine = library.personal_input()
    def rank(found):
        # A short video is no clip when a short one was asked for.
        topics = [{**t, "tuning": {**t.get("tuning", {}), "min_secs": min(low, 180)}} if low is not None and low < 480 else t for t in found["topics"]]
        return engine.feeds({**found, "topics": topics}, mine, n=ALL, per_channel=ALL)
    least = low or 0
    def cards(feed, videos, most):
        fits = [v for v in feed if least <= videos[v["id"]]["secs"] <= high][:most]
        return [{**{k: x for k, x in videos[v["id"]].items() if k != "hits"}, **v} for v in fits]

    picked = library.rank_input(topic_ids)
    videos = {v["id"]: v for v in picked["videos"]}
    feeds = {t: cards(feed, videos, PER_TOPIC) for t, feed in rank(picked).items()}

    # Each word, or short phrase, is looked up by itself. A rare word says more about what was meant than a common one.
    having = {w: library.find(w, 1000) for w in words[:MAX_WORDS]}
    worth = {}
    for listed in having.values():
        for v in listed: worth[v["id"]] = worth.get(v["id"], 0) + 1 / math.log(2 + len(listed))
    hits = {v["id"]: {**v, "hits": {"found": {"ranks": [], "channel": True}}} for listed in having.values() for v in listed if v["secs"] and least <= v["secs"] <= high}
    if most and len(hits) > most: hits = {id: hits[id] for id in sorted(hits, key=lambda id: -worth[id])[:most]}
    # The engine leaves out what the user has hidden or seen.
    found = rank({"topics": [FOUND], "videos": list(hits.values())})["found"] if hits else []
    found = sorted(found, key=lambda v: -worth[v["id"]])      # the engine's own list stays as it is
    return {"feeds": feeds, "found": library.with_topic(cards(found, hits, PER_SEARCH)),
            "counts": {w: len(listed) for w, listed in having.items()}}
