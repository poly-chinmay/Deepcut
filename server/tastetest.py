"""A blind comparison of Deepcut's top 5 with YouTube's top 5, from the same searches.

Who picked a video stays on the server until all answers are in. That also goes for what would give it away: Deepcut
never picks a video over 100,000 views or under 8 minutes, so the question shows only a title and a channel.
"""
import random, secrets, threading, time
from engine import make_request
from library import Refused

SIZE = 5                        # videos per side
ENOUGH = 8                      # finished tests before we say anything about who is better
ROUNDS = 4000                   # bootstrap resamples
SIDES = ("deepcut", "youtube")
SHOWN = ("id", "title", "channel")


def take_turns(searches, size, skip):
    """One video from each search in turn, in YouTube's order, without repeats."""
    queues, picked = [[v for v in s if v not in skip] for s in searches], []
    while any(queues) and len(picked) < size:
        for queue in queues:
            while queue and queue[0] in picked: queue.pop(0)
            if queue and len(picked) < size: picked.append(queue.pop(0))
    return picked


def result(record):
    """What came out of one finished test."""
    answers, sides = record["answers"], record["sides"]
    return {"id": record["id"], "topic": record["topic"], "name": record["name"], "at": record["done_at"],
            **{side: {"would_watch": sum(answers[v] for v in sides[side]), "of": len(sides[side])} for side in SIDES},
            "videos": [{**v, "answer": answers[v["id"]], "sources": [s for s in SIDES if v["id"] in sides[s]]} for v in record["videos"]]}


def wider(n):
    """A bootstrap of a few tests gives too narrow an interval. This is the usual correction: Student's t for n tests
    (a series that is right to 0.01 from 8 tests on) over the normal 1.96, and n / (n - 1) for the variance."""
    z, free = 1.96, n - 1
    return (z + (z**3 + z) / (4 * free) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * free**2)) / z * (n / free) ** .5


def overall(results):
    """Both rates, and a 95% interval for the difference. Answers within one test go together, so whole tests are resampled."""
    n = len(results)
    def rate(side, of): return sum(r[side]["would_watch"] for r in of) / sum(r[side]["of"] for r in of)
    def difference(of): return rate("deepcut", of) - rate("youtube", of)
    out = {"sessions": n, "needed": ENOUGH, "deepcut": None, "youtube": None, "difference": None, "interval": None, "winner": None}
    if not n: return {**out, "message": "You have not finished a taste test yet."}
    out.update({side: round(rate(side, results), 3) for side in SIDES}, difference=round(difference(results), 3))
    if n < ENOUGH: return {**out, "message": f"It is too early to tell. You have finished {n} of the {ENOUGH} tests it takes to say anything."}
    rng = random.Random(0)
    middle = difference(results)
    drawn = sorted(difference(rng.choices(results, k=n)) for _ in range(ROUNDS))
    low, high = (max(-1, min(1, middle + wider(n) * (x - middle))) for x in (drawn[int(.025 * ROUNDS)], drawn[int(.975 * ROUNDS) - 1]))
    tiny = 1e-9                                                     # a rounding error is not a difference
    alike = high - low < tiny                                       # identical tests say nothing about how much tests vary
    winner = None if alike else "deepcut" if low > tiny else "youtube" if high < -tiny else None
    message = {"deepcut": "So far, you would watch more of Deepcut's picks than of YouTube's. Chance alone is an unlikely explanation.",
               "youtube": "So far, you would watch more of YouTube's picks than of Deepcut's. Chance alone is an unlikely explanation.",
               None: "No clear difference so far. What you see could be chance."}[winner]
    return {**out, "interval": [round(low, 3), round(high, 3)], "winner": winner, "message": message}


class TasteTest:
    def __init__(self, library, engine):
        self.library, self.engine, self.lock = library, engine, threading.Lock()

    def start(self, topic_id):
        """{id, topic, videos}. An unfinished test of the topic is given again, so nobody can look for a nicer one."""
        with self.lock:
            topic = next((t for t in self.library.topics() if t["id"] == topic_id), None)
            if not topic: raise Refused(404, "That topic doesn't exist.")
            tests = self.library.tests()
            record = next((t for t in tests if t["topic"] == topic_id and t["name"] == topic["name"] and not t["answers"]), None)
            if not record:
                record = self.make(topic, tests)
                self.library.put_test(record)
            return {"id": record["id"], "topic": topic_id, "videos": record["videos"]}

    def make(self, topic, tests):
        personal = self.library.personal_input()
        skip = {*personal["ratings"], *personal["watched"], *(v["id"] for t in tests for v in t["videos"])}
        pool = self.library.rank_input([topic["id"]], searches_only=True)
        pool["videos"] = [v for v in pool["videos"] if v["id"] not in skip]
        everyone = self.library.for_everyone()
        feed = self.engine.rank(make_request(pool, n=SIZE, tuning=everyone["tuning"]))["feeds"][topic["id"]]
        sides = {"deepcut": [v["id"] for v in feed][:SIZE], "youtube": take_turns(self.library.search_order(topic["id"]), SIZE, skip)}
        if any(len(ids) < SIZE for ids in sides.values()): raise Refused(409, "There are not enough new videos for a fair test of this topic. Try another topic.")
        ids = sorted({*sides["deepcut"], *sides["youtube"]})
        random.SystemRandom().shuffle(ids)
        return {"id": secrets.token_hex(8), "topic": topic["id"], "name": topic["name"], "at": int(time.time()), "sides": sides, "answers": None,
                **({"version": everyone["version"]} if everyone["version"] else {}),          # so that results of other weights aren't mixed
                "videos": [{k: v[k] for k in SHOWN} for v in self.library.videos(ids)]}

    def finish(self, test_id, answers):
        """{result, overall}"""
        with self.lock:
            record = next((t for t in self.library.tests() if t["id"] == test_id), None)
            if not record: raise Refused(404, "That taste test doesn't exist.")
            if record["answers"]: raise Refused(409, "That taste test is already finished.")
            if not isinstance(answers, dict) or set(answers) != {v["id"] for v in record["videos"]} or not all(isinstance(a, bool) for a in answers.values()):
                raise Refused(400, "Answer yes or no for every video first.")
            record = {**record, "answers": answers, "done_at": int(time.time())}
            self.library.put_test(record)
        return {"result": result(record), "overall": self.history()["overall"]}

    def history(self):
        """{overall, sessions}, newest first. An unfinished test is not in it, because its answer isn't given away."""
        results = [result(t) for t in self.library.tests() if t["answers"]]
        return {"overall": overall(results), "sessions": results[::-1]}
