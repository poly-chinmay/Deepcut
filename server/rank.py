"""Rank scraped videos per topic. Every part of the score is a plain number you can inspect."""
import math, re
from collections import defaultdict
NEWS = re.compile(r"\b(news|just (dropped|released|launched|announced)|announces?|breaking|this week|weekly|rumou?rs?|leaked|new model|20\d\d (update|roadmap))\b", re.I)
HYPE = re.compile(r"(insane|shocking|game.?chang|destroys?|kills?\b|is dead|mind.?blow|you won.?t believe|make money|\$\d|secret|\bfails?\b|nobody|highest.paying|up \d+%|say this|need to know|how to (pass|get it)|in \d+ (minutes|mins)|#\w+|🔥|🤯|🚀)", re.I)

def has(terms, s): return [t for t in terms if re.search(r"\b" + re.escape(t) + r"\b", s, re.I)]

def parts(v, terms, hits):
    title, snip = has(terms, v["title"]), has(terms, v["snippet"])
    match = 1.0 if title else 0.35 if snip else 0
    found = min(1, sum(1 / (1 + r / 5) for r in hits) / 1.5)          # how high, in how many searches
    x = math.log10(max(v["views"], 1))
    niche = math.exp(-((x - 3.9) ** 2) / (2 * 0.65 ** 2))             # best near 8k views, low for 50 or 1M
    lasting = min(1, v["age_days"] / 365) if not NEWS.search(v["title"]) else 0
    hype = min(1, len(HYPE.findall(v["title"])) * .5 + (sum(c.isupper() for c in v["title"]) > .5 * max(1, sum(c.isalpha() for c in v["title"]))) * .5)
    depth = min(1, max(0, v["secs"] / 60 - 8) / 37)                     # 0 at 8 min, full at 45 min and up
    return dict(match=match, found=found, niche=niche, lasting=lasting, depth=depth, hype=hype)

W = dict(match=.35, found=.25, niche=.25, lasting=.15, depth=.2, hype=-.3)   # depth added after the first 50 ratings: 14 of 15 videos over 45 min were liked

def why(v):
    p, out = v["parts"], ["Topic is in the title" if v["parts"]["match"] == 1 else "Topic is in the description"]
    if v["secs"] >= 2700: out.append("long and in-depth")
    if p["niche"] > .75: out.append("small audience")
    if p["lasting"] == 1: out.append("a year or more old and not news")
    return ", ".join(out)

def feed(rows, terms, skip=(), n=24):
    vids, hits = {}, defaultdict(list)
    for r in rows:
        for i, v in enumerate(r["videos"]):
            vids[v["id"]] = v; hits[v["id"]].append(i)
    out = []
    for id, v in vids.items():
        if id in skip: continue
        if not v["views"] or not 200 <= v["views"] <= 100_000 or not v["secs"] or v["secs"] < 480: continue
        p = parts(v, terms, hits[id])
        if not p["match"]: continue
        out.append({**v, "parts": {k: round(x, 2) for k, x in p.items()}, "score": round(sum(W[k] * p[k] for k in W), 3), "searches": len(hits[id])})
    out.sort(key=lambda v: -v["score"])
    picked, per = [], defaultdict(int)
    titles = []
    for v in out:
        w = set(re.findall(r"\w+", v["title"].lower()))
        if any(len(w & x) / len(w | x) > .7 for x in titles): continue   # same talk uploaded twice
        if per[v["channel"]] < 2: picked.append(v); titles.append(w); per[v["channel"]] += 1
        if len(picked) == n: break
    return [{**{k: v[k] for k in ("id", "title", "channel", "views", "published", "secs")}, "why": why(v)} for v in picked]
