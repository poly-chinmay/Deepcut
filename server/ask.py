"""Candidates for the Ask screen: the videos of some topics, and those that have some words, all of a fitting length.

The app reads the request and chooses the three (app/mood.js), so the demo without a server does exactly the same.
"""
PER_TOPIC, PER_SEARCH = 200, 100
MAX_WORDS = 8
ALL = 10_000                    # the length is checked after ranking, so nothing may be cut off before it
FOUND = {"id": "found", "terms": [], "by_channel": True, "tuning": {"niche_views": 50_000, "max_views": 1e12}}


def candidates(library, engine, topic_ids, words, low, high):
    """{feeds: {topicId: [card]}, found: [card + topic]}, best first. low and high are seconds; low is None when no length was asked for."""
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

    # Videos with every word first, then those with only one of them. The engine leaves out what the user has hidden or seen.
    words = words[:MAX_WORDS]
    hits = {v["id"]: v for text in ([" ".join(words)] + (words if len(words) > 1 else []) if words else []) for v in library.find(text, ALL if len(words) == 1 else 1000)}
    hits = {id: {**v, "hits": {"found": {"ranks": [], "channel": True}}} for id, v in hits.items() if v["secs"] and least <= v["secs"] <= high}
    found = rank({"topics": [FOUND], "videos": list(hits.values())})["found"] if hits else []
    full = lambda v: sum(w in f"{hits[v['id']]['title']} {hits[v['id']]['channel']} {hits[v['id']]['snippet']}".lower() for w in words)
    return {"feeds": feeds, "found": library.with_topic(cards(sorted(found, key=full, reverse=True), hits, PER_SEARCH))}
