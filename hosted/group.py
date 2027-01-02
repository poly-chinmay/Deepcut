"""Learns from the people who agreed to it how much each part of the score should count for everyone. docs/learning.md says how to use it.

    docker compose run --rm migrate python -m hosted.group report|check|use|back

20 to 30 people are far too few to train a model. They are enough to see where the picks fail, and to move the six weights that
were set by hand. So that is all this does, and it changes nothing unless the new weights also do better for people they were not
learned from. The database gives it only ratings and taste tests, only of people who agreed, and without saying whose they are
(migrations/510_learning.sql).
"""
import json, math, secrets, statistics, sys, time
from collections import defaultdict
from .config import address
from .db import Database
from .library import GROUP as KEY, Library
from .migrate import ROOT
from engine import Engine, make_request      # from server/, which library.py put on the path
from rank import LIMITS, WEIGHTS
from tastetest import SIDES, overall, result, wider

# What it learned is in the shared kv under KEY: {weights, people, at, before}. library.py reads the weights from there.
NAMES = tuple(WEIGHTS)
FEW = 5                              # nothing is said about a topic, a channel or a kind of video from fewer people
ENOUGH = 10                          # people it takes to change anything
PAIRS = 10                           # liked and disliked pairs someone needs, to count as one of them
MOST = 60                            # answers of one person that count, and never more than most people gave, so nobody's taste becomes everybody's
SPREAD = .1                          # how far from today's value a weight is expected to be. Answers have to speak against that
BETTER = .02                         # a smaller gain isn't worth moving everybody's feed for
EVERYTHING = {"max_views": 1e12, "min_secs": 0}        # YouTube's picks in a taste test are often ones that Deepcut doesn't show
KINDS = (("Under 8 minutes", lambda v: v["secs"] < 480), ("8 to 45 minutes", lambda v: 480 <= v["secs"] < 2700), ("45 minutes or longer", lambda v: v["secs"] >= 2700),
         ("Under 10,000 views", lambda v: v["views"] < 10_000), ("10,000 to 100,000 views", lambda v: 10_000 <= v["views"] <= 100_000), ("Over 100,000 views", lambda v: v["views"] > 100_000))


# ---- learning. answers: [(person, topic, video, good)], parts: {(topic, video): {name: number}}

def pairs_of(answers, parts):
    """{person: [difference of parts between a liked and a disliked video of one topic]}"""
    sides = defaultdict(lambda: ([], []))
    for person, topic, video, good in answers:
        if found := parts.get((topic, video)): sides[person, topic][not good].append([found[k] for k in NAMES])
    out = defaultdict(list)
    for (person, _), (liked, not_liked) in sides.items(): out[person] += [[a - b for a, b in zip(x, y)] for x in liked for y in not_liked]
    return {p: d for p, d in out.items() if len(d) >= PAIRS}


def chance(x): return 1 / (1 + math.exp(-max(-30, min(30, x))))

def scale_of(rows, weights):
    """How sure a difference in score makes us of someone's choice. Found for today's weights, so that new ones keep the size of a score."""
    at = [(sum(w * x for w, x in zip(weights, d)), c) for d, c in rows]
    return max((k / 2 for k in range(1, 61)), key=lambda k: sum(c * math.log(chance(k * m)) for m, c in at))

def fit(pairs, size, today):
    """The weights under which people's choices are likeliest, held near today's. One weight at a time, each to its best place in its limits."""
    most = min(MOST, statistics.median(size[p] for p in pairs))
    rows = [(d, min(size[p], most) / len(found)) for p, found in pairs.items() for d in found]       # many pairs, but only so many answers
    start = [today[k] for k in NAMES]
    k, weights = scale_of(rows, start), start[:]
    sums = [sum(w * x for w, x in zip(weights, d)) for d, _ in rows]
    for _ in range(50):
        moved = 0
        for i, name in enumerate(NAMES):
            slope, bend = (start[i] - weights[i]) / SPREAD ** 2, 1 / SPREAD ** 2
            for (d, c), s in zip(rows, sums):
                if d[i]:
                    p = chance(k * s)
                    slope += c * k * d[i] * (1 - p)
                    bend += c * (k * d[i]) ** 2 * p * (1 - p)
            new = min(LIMITS[name][1], max(LIMITS[name][0], weights[i] + slope / bend))
            step, weights[i] = new - weights[i], new
            if step: sums = [s + step * d[i] for (d, _), s in zip(rows, sums)]
            moved = max(moved, abs(step))
        if moved < 1e-4: break
    grown = sum(map(abs, start)) / (sum(map(abs, weights)) or 1)    # taste, days seen and the floor for new videos are set for scores of this size
    return {name: round(min(LIMITS[name][1], max(LIMITS[name][0], w * grown)), 3) for name, w in zip(NAMES, weights)}


def right(found, weights):
    """How often the liked one of a pair has the higher score. .5 is a coin flip."""
    sums = [sum(weights[k] * x for k, x in zip(NAMES, d)) for d in found]
    return sum(.5 if abs(s) < 1e-9 else s > 0 for s in sums) / len(sums)

def check(answers, parts, today):
    """{people, weights, before, after, gain, interval, better}. after: for each person, with weights learned from all the others."""
    pairs, size = pairs_of(answers, parts), defaultdict(int)
    for person, topic, video, _ in answers: size[person] += (topic, video) in parts
    out = {"people": len(pairs), "needed": ENOUGH, "weights": None, "before": None, "after": None, "gain": None, "interval": None, "better": False}
    if len(pairs) < ENOUGH: return out
    people = sorted(pairs)
    parted = [people[i::min(len(people), 20)] for i in range(min(len(people), 20))]
    before, after = [], []
    for out_now in parted:
        weights = fit({p: d for p, d in pairs.items() if p not in out_now}, size, today)
        before += [right(pairs[p], today) for p in out_now]
        after += [right(pairs[p], weights) for p in out_now]
    gains = [b - a for a, b in zip(before, after)]
    gain, half = statistics.mean(gains), 1.96 * wider(len(gains)) * statistics.pstdev(gains) / len(gains) ** .5
    return {**out, "weights": fit(pairs, size, today), "before": statistics.mean(before), "after": statistics.mean(after), "gain": gain,
            "interval": (gain - half, gain + half), "better": gain >= BETTER and gain - half > 0}


# ---- what people said

def read(db):
    """(how many agreed, [(person, topic, video, good)], [(person, result of a finished taste test)]). A rating counts over a test's answer."""
    run = secrets.token_hex(16)
    db.execute("SELECT set_config('app.helping', 'on', true)")       # opens the rows of those who agreed, until this transaction ends
    tests = [(p, json.loads(record)) for p, record in db.execute("SELECT * FROM group_tests(%s)", (run,))]
    said = {(p, t["topic"], v): good for p, t in tests for v, good in (t["answers"] or {}).items()}
    said.update({(p, topic, video): good for p, topic, video, good in db.execute("SELECT * FROM group_ratings(%s)", (run,))})
    return db.execute("SELECT group_size()").fetchone()[0], sorted((*k, good) for k, good in said.items()), [(p, {**result(t), "version": t.get("version", 0)}) for p, t in tests if t["answers"]]


def parts_of(library, engine, answers):
    """{(topic, video): parts} as the ranking sees them today, also for videos it wouldn't show. One topic at a time, because the server is small."""
    out, topics = {}, library.all_topics()
    for topic in sorted({t for _, t, _, _ in answers} & set(topics)):
        wanted = {v for _, t, v, _ in answers if t == topic}
        found = library.rank_input([topic])
        found["topics"] = [{k: x for k, x in t.items() if k != "tuning"} for t in found["topics"]]
        feed = engine.rank(make_request(found, n=1_000_000, per_channel=1_000_000, tuning=EVERYTHING))["feeds"][topic]
        out.update({(topic, v["id"]): v["parts"] for v in feed if v["id"] in wanted})
    return out


def watched(results):
    """{people, deepcut, youtube, interval}: how many of each side's picks people would watch. Whole people are drawn again, not answers."""
    each = defaultdict(lambda: {s: {"would_watch": 0, "of": 0} for s in SIDES})
    for p, r in results:
        for s in SIDES:
            for k in r[s]: each[p][s][k] += r[s][k]
    return {"people": len(each), "tests": len(results), **{k: x for k, x in overall(list(each.values())).items() if k in (*SIDES, "interval", "winner")}}


def report(library, answers, tests, version):
    """Where the picks fail. Leaves out whatever fewer than FEW people said something about."""
    videos = {v["id"]: v for v in library.videos(sorted({v for _, _, v, _ in answers}))}
    names = {t["id"]: t["name"] for t in library.topics()}
    now = [(p, r) for p, r in tests if r["version"] == version]      # tests of earlier weights say nothing about today's
    topics, channels, kinds = defaultdict(list), defaultdict(list), defaultdict(list)
    for p, r in now: topics[r["topic"]].append((p, r))
    for p, _, v, good in answers:
        if v in videos: channels[videos[v]["channel"]].append((p, good))
    for p, r in tests:                                               # ratings are only of videos that Deepcut chose, tests also of others
        for v in r["videos"]:
            for name, fits in KINDS:
                if v["id"] in videos and fits(videos[v["id"]]): kinds[name].append((p, v["answer"]))
    def enough(said): return len({p for p, _ in said}) >= FEW
    def share(said): return {"people": len({p for p, _ in said}), "answers": len(said), "yes": sum(good for _, good in said) / len(said)}
    return {"all": watched(now) if enough(now) else None,
            "topics": sorted(({"name": names[t], **watched(said)} for t, said in topics.items() if t in names and enough(said)), key=lambda r: r["deepcut"] - r["youtube"]),
            "channels": sorted(({"name": c, **share(said)} for c, said in channels.items() if c and enough(said)), key=lambda r: r["yes"]),
            "kinds": [{"name": name, **share(kinds[name])} for name, _ in KINDS if enough(kinds[name])]}


# ---- what the person who runs Deepcut sees

def percent(x): return f"{round(100 * x)}%"
def points(low, high): return f"{round(100 * low):+d} to {round(100 * high):+d} points"

def show_report(size, found, pairs, version):
    lines = [f"{size} people agreed to help. {len(pairs)} of them gave enough answers to learn from, and it takes {ENOUGH}."]
    if not found["all"]: lines.append(f"Taste tests: fewer than {FEW} people finished one with today's weights.")
    else:
        a = found["all"]
        lines.append(f"Taste tests ({a['tests']} by {a['people']} people): they would watch {percent(a['deepcut'])} of Deepcut's picks and {percent(a['youtube'])} of YouTube's."
                     + (f" Difference: {points(*a['interval'])}, {'more than chance explains' if a['winner'] else 'which can be chance'}." if a["interval"] else " Too few people to compare."))
    for title, rows, row in (("Topics, the worst first", found["topics"], lambda r: f"Deepcut {percent(r['deepcut'])}, YouTube {percent(r['youtube'])}, {r['people']} people"),
                             ("Channels, the least liked first", found["channels"], lambda r: f"{percent(r['yes'])} of {r['answers']} answers, {r['people']} people"),
                             ("Kinds of video, in taste tests", found["kinds"], lambda r: f"{percent(r['yes'])} of {r['answers']} answers, {r['people']} people")):
        if rows: lines += ["", title] + [f"  {r['name']}: {row(r)}" for r in rows[:15]]
    return "\n".join(lines + ["", f"Left out: everything that fewer than {FEW} people said something about. Few answers can mislead, so look before you change anything."])

def show_check(c, today):
    if c["people"] < ENOUGH: return f"Nothing to learn yet: {c['people']} people gave enough answers, and it takes {ENOUGH}."
    lines = ["", f"{'':10}{'now':>8}{'learned':>9}"] + [f"  {k:8}{today[k]:8.2f}{c['weights'][k]:9.2f}" for k in NAMES]
    said = (f"Of two videos in a topic, one liked and one not, today's weights put the liked one first {percent(c['before'])} of the time. Weights learned from the others do so "
            f"{percent(c['after'])} of the time, for {c['people']} people. Difference: {points(*c['interval'])}.")
    return "\n".join([said, "Better for people they were not learned from." if c["better"] else "Not clearly better, so today's weights stay."] + lines)


def main(url, args, engine=None):
    if len(args) != 1 or args[0] not in ("report", "check", "use", "back"): raise SystemExit("Use: python -m hosted.group report|check|use|back")
    database = Database(url, 1)
    database.open()
    try:
        library = Library(database, None, json.loads((ROOT / "server" / "topics.json").read_text("utf8")))
        kept = library.get_kv(KEY) or {}
        today, version = {**WEIGHTS, **kept.get("weights", {})}, kept.get("at", 0)
        if args[0] == "back":
            if not kept: return print("The weights set by hand are in use. There is nothing to go back to.")
            library.set_kv(KEY, kept["before"])
            return print("The weights before are in use again.")
        with library.together() as db:
            db.execute("SET TRANSACTION READ ONLY")
            size, answers, tests = read(db.db)
        if args[0] == "report": return print(show_report(size, report(library, answers, tests, version), pairs_of(answers, {(t, v): dict.fromkeys(NAMES, 0) for _, t, v, _ in answers}), version))
        found = check(answers, parts_of(library, engine or Engine(), answers), today)
        print(show_check(found, today))
        if args[0] == "check" or not found["better"]: return
        library.set_kv(KEY, {"weights": found["weights"], "people": found["people"], "at": int(time.time()), "before": kept or None})
        print("\nIn use for everyone from now on. Undo it with: back")
    finally: database.close()


if __name__ == "__main__": main(address("OWNER_DATABASE_URL"), sys.argv[1:])
