"""How good is the ranking? Run from the repo root: python3 server/eval.py

Uses the library Deepcut starts with (data/library.json) and one person's ratings (server/seed-ratings.json), and ranks
with the same engine as the app. Main measure is pairwise accuracy: take a liked and a disliked video from the same
topic, how often is the liked one higher? 0.5 is a coin flip.
"""
import json, random, statistics
from pathlib import Path
from engine import Engine, make_request
from library import Library

ROOT = Path(__file__).resolve().parent.parent
ROUNDS = 2000                                                               # bootstrap resamples
ALL = 1_000_000                                                             # no limit on the length of a feed


def load(path): return json.loads((ROOT / path).read_text("utf8"))

def best_places(searches):
    """Best position a video reached in any search of the topic, lower is better."""
    best = {}
    for found in searches:
        for i, video in enumerate(found): best[video] = min(i, best.get(video, i))
    return best

def credit(difference): return .5 if abs(difference) < 1e-9 else float(difference > 0)

def accuracy(pairs, wins): return sum(wins[p] for p in pairs) / len(pairs)

def interval(values):
    values = sorted(values)
    return values[int(.025 * len(values))], values[int(.975 * len(values)) - 1]


def main():
    ratings, seed = load("server/seed-ratings.json"), load("data/library.json")
    library, engine = Library(":memory:", load("server/topics.json"), {}, ROOT / "data/library.json"), Engine()
    topics = sorted({r["topic"] for r in ratings.values()} & {t["id"] for t in library.topics()})
    pool = {t: library.rank_input([t]) for t in topics}
    place = {t: best_places(library.search_order(t)) for t in topics}
    views = {v["id"]: v["views"] for t in topics for v in pool[t]["videos"]}

    def scores(t, known, **limits):
        """{videoId: score} in one topic, for someone with these ratings."""
        request = make_request(pool[t], now=seed["at"], ratings=known, **{"n": ALL, "per_channel": ALL, **limits})
        return {v["id"]: v["score"] + v["repeat"] for v in engine.rank(request)["feeds"][t]}

    base = {t: scores(t, {}) for t in topics}
    # Learns only from other topics, so never from a rating it is tested on.
    personal = {t: scores(t, {i: r for i, r in ratings.items() if r["topic"] != t}) for t in topics}
    in_library = {i for i, r in ratings.items() if r["topic"] in topics and i in place[r["topic"]]}
    rated = {t: [i for i in in_library if ratings[i]["topic"] == t and i in base[t] and i in personal[t]] for t in topics}
    for ids in rated.values(): ids.sort()
    pairs = [(t, a, b) for t in topics for a in rated[t] for b in rated[t] if ratings[a]["good"] and not ratings[b]["good"]]
    used = sum(map(len, rated.values()))
    print(f"Ranked with {engine.name}. {used} of {len(ratings)} ratings used, {len(topics)} topics, {len(pairs)} pairs.")
    print(f"Left out: {len(ratings) - len(in_library)} rated videos that are not in the library's searches, and {len(in_library) - used} that the ranking doesn't show.\n")
    if not pairs: raise SystemExit("There is nothing to measure.")

    wins = {
        "YouTube's order": {(t, a, b): credit(place[t][b] - place[t][a]) for t, a, b in pairs},
        "Fewest views first": {(t, a, b): credit(views[b] - views[a]) for t, a, b in pairs},
        "Base score": {(t, a, b): credit(base[t][a] - base[t][b]) for t, a, b in pairs},
        "With ratings of other topics": {(t, a, b): credit(personal[t][a] - personal[t][b]) for t, a, b in pairs},
    }

    # Pairs share videos, so resample videos (within each topic), not pairs.
    rng, samples = random.Random(0), []
    while len(samples) < ROUNDS:
        drawn = []
        for t in topics:
            ids = rng.choices(rated[t], k=len(rated[t])) if rated[t] else []
            drawn += [(t, a, b) for a in ids for b in ids if ratings[a]["good"] and not ratings[b]["good"]]
        if drawn: samples.append({name: accuracy(drawn, w) for name, w in wins.items()})

    print("Pairwise accuracy (0.5 is a coin flip)           95% interval")
    for name, w in wins.items():
        low, high = interval([s[name] for s in samples])
        print(f"  {name:<29}{accuracy(pairs, w):.2f}          {low:.2f} to {high:.2f}")
    print("\nDifference in accuracy                           95% interval")
    for a, b in (("Base score", "YouTube's order"), ("Base score", "Fewest views first"), ("With ratings of other topics", "Base score")):
        low, high = interval([s[a] - s[b] for s in samples])
        verdict = "" if low > 0 or high < 0 else "  (could be chance)"
        print(f"  {a + ' - ' + b:<47}{accuracy(pairs, wins[a]) - accuracy(pairs, wins[b]):+.2f}  {low:+.2f} to {high:+.2f}{verdict}")

    ours, theirs, shared = [], [], 0
    for t in topics:
        picks = list(scores(t, {}, n=10, per_channel=3))
        first = sorted(place[t], key=lambda i: (place[t][i], i))[:len(picks)]
        ours += library.videos(picks)
        theirs += library.videos(first)
        shared += len(set(picks) & set(first))
    print("\nTop 10 per topic, new user            Deepcut   YouTube's order")
    middle = lambda key: [statistics.median(v[key] or 0 for v in side) for side in (ours, theirs)]
    print("  Median views                     {:>10,.0f}{:>18,.0f}".format(*middle("views")))
    print("  Median minutes                   {:>10.0f}{:>18.0f}".format(*(s / 60 for s in middle("secs"))))
    print(f"  In both lists                    {shared} of {len(ours)}")

    print("""
Read this before quoting a number
- Selection bias: every rated video was picked by our first ranker. YouTube's order is compared only on those
  videos, not on the ones it ranks high and we dropped. This can't show that Deepcut beats YouTube overall.
  The taste test in the app is the fair comparison.
- The base score is not a clean test: depth was added after seeing these same ratings.
- One person, few ratings. Lower views and longer videos are what the score asks for, not proof of quality.
- YouTube's order is the best position in any of the topic's searches, a stand-in for one list.""")


if __name__ == "__main__": main()
