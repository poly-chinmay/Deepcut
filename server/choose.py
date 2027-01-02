"""Decides which videos on a page are worth keeping. The collector reads far more than it keeps.

A video is judged by the same rules as the feed (rank.py), so what is kept is what the feed would show: on topic, long enough,
watched by some people, not loud. Your ratings, follows and hidden channels count too.
"""
from rank import DEFAULTS, WEIGHTS, fold, matcher, rank

FLOOR = .55                     # a lower score means a weak match, or a title that shouts. About one in thirty shown videos was below
UNSURE = .1                     # asked on top when only the channel is about the topic, not the title
# Real uploads that are nothing to watch on their own.
NO_VIDEO = matcher(["trailer", "teaser", "giveaway", "channel update", "announcement", "livestream", "live stream", "promo", "coming soon",
                    "webinar", "merch", "black friday", "patreon + update|news|thank"])


def on_topic(videos, topic):
    """The share of these videos that have the topic in their title."""
    about = matcher(topic["terms"])
    return sum(about(fold(v["title"])) for v in videos) / len(videos) if videos else 0.0


def choose(videos, topics, personal, now, focus=None):
    """[(score, topic id, video)], best first, of the videos on one channel's page that are worth keeping for one of its topics.
    personal: Library.personal_input(). focus: {topic id: share on topic}, when another page of the channel told it better."""
    best = {}
    filters = {k: x for k, x in (personal.get("tuning") or {}).items() if k in DEFAULTS and k not in WEIGHTS}     # the floor is set for the usual weights
    real = [v for v in videos if not NO_VIDEO(fold(v["title"]))]
    for t in topics:
        about = (focus or {}).get(t["id"])
        about = on_topic(videos, t) if about is None else about
        request = {"now": int(now), "n": len(videos), "per_channel": len(videos),
                   "topics": [{**{k: t[k] for k in ("id", "terms", "by_channel", "avoid", "max_secs") if k in t}, "focus": {v["channel_id"]: about for v in real[:1]}}],
                   "videos": [{**v, "hits": {t["id"]: {"ranks": [], "channel": True}}} for v in real],
                   **{k: personal[k] for k in ("ratings", "habits", "watched", "follow", "block") if k in personal}, "tuning": {**filters, **(t.get("tuning") or {})}}
        for v in rank(request)["feeds"][t["id"]]:
            v["score"] += v["repeat"]                                          # a page is all one channel
            if v["score"] >= FLOOR + (UNSURE if v["parts"]["match"] < 1 else 0) and v["score"] > best.get(v["id"], (0,))[0]: best[v["id"]] = v["score"], t["id"]
    by_id = {v["id"]: v for v in real}
    return [(score, topic, by_id[i]) for i, (score, topic) in sorted(best.items(), key=lambda b: (-b[1][0], b[0]))]
