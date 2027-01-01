"""How good is the ranking? Run from the repo root: python3 server/eval.py

Uses the saved searches (data/raw.json) and one person's ratings (server/seed-ratings.json). Main measure is
pairwise accuracy: take a liked and a disliked video from the same topic, how often is the liked one higher?
0.5 is a coin flip.
"""
import json
import random
import statistics
from pathlib import Path

import rank

ROOT = Path(__file__).resolve().parent.parent
ROUNDS = 2000                                                               # bootstrap resamples


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def youtube_order(rows):
    """Best position a video reached in any search of the topic, lower is better."""
    best = {}
    for row in rows:
        for i, video in enumerate(row["videos"]):
            best[video["id"]] = min(i, best.get(video["id"], i))
    return best


def credit(difference):
    return .5 if abs(difference) < 1e-9 else float(difference > 0)


def accuracy(pairs, wins):
    return sum(wins[p] for p in pairs) / len(pairs)


def interval(values):
    values = sorted(values)
    return values[int(.025 * len(values))], values[int(.975 * len(values)) - 1]


def main():
    ratings, raw = load("server/seed-ratings.json"), load("data/raw.json")
    terms = {t["id"]: t["terms"] for t in load("server/topics.json")}
    topics = sorted({r["topic"] for r in ratings.values()} & set(terms) & {r["topic"] for r in raw})
    rows = {t: [r for r in raw if r["topic"] == t] for t in topics}
    pool = {t: rank.candidates(rows[t], terms[t]) for t in topics}
    place = {t: youtube_order(rows[t]) for t in topics}
    videos = {(t, v["id"]): v for t in topics for v in pool[t]}
    rated = {t: [i for i, r in ratings.items() if r["topic"] == t and (t, i) in videos] for t in topics}
    pairs = [(t, a, b) for t in topics for a in rated[t] for b in rated[t] if ratings[a]["good"] and not ratings[b]["good"]]
    if not pairs:
        raise SystemExit("No rated videos found in data/raw.json, so there is nothing to measure.")

    def base(t, a, b, skip=None):
        return sum(w * (videos[t, a]["parts"][k] - videos[t, b]["parts"][k]) for k, w in rank.WEIGHTS.items() if k != skip)

    def personal(t, a, b, kept):
        """Learns only from the ratings in kept, which never include a or b."""
        votes = rank.learn(kept)
        return base(t, a, b) + rank.taste(videos[t, a], votes)[0] - rank.taste(videos[t, b], votes)[0]

    other_topics = {t: {i: r for i, r in ratings.items() if r["topic"] != t} for t in topics}
    wins = {
        "YouTube's order": {(t, a, b): credit(place[t][b] - place[t][a]) for t, a, b in pairs},
        "Fewest views first": {(t, a, b): credit(videos[t, b]["views"] - videos[t, a]["views"]) for t, a, b in pairs},
        "Base score": {(t, a, b): credit(base(t, a, b)) for t, a, b in pairs},
        "Base without depth": {(t, a, b): credit(base(t, a, b, "depth")) for t, a, b in pairs},
        "Personal, other topics only": {(t, a, b): credit(personal(t, a, b, other_topics[t])) for t, a, b in pairs},
        "Personal, all but the pair": {(t, a, b): credit(personal(t, a, b, {i: r for i, r in ratings.items() if i not in (a, b)}))
                                       for t, a, b in pairs},
    }

    # Pairs share videos, so resample videos (within each topic), not pairs.
    rng, samples = random.Random(0), []
    while len(samples) < ROUNDS:
        drawn = []
        for t in topics:
            ids = rng.choices(rated[t], k=len(rated[t])) if rated[t] else []
            drawn += [(t, a, b) for a in ids for b in ids if ratings[a]["good"] and not ratings[b]["good"]]
        if drawn:
            samples.append({name: accuracy(drawn, w) for name, w in wins.items()})

    used = sum(len(ids) for ids in rated.values())
    liked = sum(ratings[i]["good"] for ids in rated.values() for i in ids)
    print(f"{used} of {len(ratings)} ratings usable ({liked} liked, {used - liked} not), {len(topics)} topics, {len(pairs)} pairs\n")
    print("Pairwise accuracy (0.5 is a coin flip)           95% interval")
    for name, w in wins.items():
        low, high = interval([s[name] for s in samples])
        print(f"  {name:<29}{accuracy(pairs, w):.2f}          {low:.2f} to {high:.2f}")
    print("\nDifference in accuracy                           95% interval")
    for a, b in (("Base score", "YouTube's order"), ("Base score", "Fewest views first"),
                 ("Personal, other topics only", "Base score"), ("Personal, all but the pair", "Base score")):
        low, high = interval([s[a] - s[b] for s in samples])
        verdict = "" if low > 0 or high < 0 else "  (could be chance)"
        print(f"  {a + ' - ' + b:<47}{accuracy(pairs, wins[a]) - accuracy(pairs, wins[b]):+.2f}  {low:+.2f} to {high:+.2f}{verdict}")

    ours, theirs, shared = [], [], []
    for t in topics:
        found = {v["id"]: v for r in rows[t] for v in r["videos"]}
        picks = rank.feed(pool[t], {}, 10)
        first = sorted(found, key=lambda i: (place[t][i], i))[:len(picks)]
        ours += [(t, v) for v in picks]
        theirs += [(t, found[i]) for i in first]
        shared.append(len({v["id"] for v in picks} & set(first)))
    print(f"\nTop 10 per topic, new user            Deepcut   YouTube's order")
    views = [statistics.median(v["views"] or 0 for _, v in x) for x in (ours, theirs)]
    minutes = [statistics.median((v["secs"] or 0) / 60 for _, v in x) for x in (ours, theirs)]
    channels = [len({(t, v["channel"]) for t, v in x}) / len(x) for x in (ours, theirs)]
    print(f"  Median views                     {views[0]:>10,.0f}{views[1]:>18,.0f}")
    print(f"  Median minutes                   {minutes[0]:>10.0f}{minutes[1]:>18.0f}")
    print(f"  Different channels per video     {channels[0]:>10.2f}{channels[1]:>18.2f}")
    print(f"  In both lists                    {sum(shared)} of {len(ours)}")

    print("""
Read this before quoting a number
- Selection bias: every rated video was picked by our first ranker. YouTube's order is compared only on those
  videos, not on the ones it ranks high and we dropped. This can't show that Deepcut beats YouTube overall.
- The base score is not a clean test: depth was added after seeing these same ratings.
- The personal rows never learn from a rating they are tested on. With "all but the pair", other ratings of the
  same topic are used; with "other topics only", none are.
- One person, few ratings. Lower views and longer videos are what the score asks for, not proof of quality.
- YouTube's order is the best position in any of the topic's searches, a stand-in for one list.""")


if __name__ == "__main__":
    main()
