"""Ranks with the Blood program when it is built and works, and otherwise with rank.py. Both give the same answer."""
import collections, hashlib, json, os, subprocess, sys, threading, time
from pathlib import Path
import rank as python_rank

PROGRAM = Path(__file__).resolve().parent.parent / "engine" / ("deepcut-engine.exe" if os.name == "nt" else "deepcut-engine")
TIMEOUT = 8                     # seconds; the app waits 15, which leaves time for Python
REST = 300                      # seconds without Blood after it failed, so a broken program doesn't slow every request
KEEP = 24                       # answers remembered


def check(answer, request):
    """Raise unless the answer has the shape that the server relies on."""
    known = {v["id"] for v in request["videos"]}
    if set(answer["feeds"]) != {t["id"] for t in request["topics"]}: raise ValueError("wrong topics")
    for feed in answer["feeds"].values():
        for v in feed:
            if v["id"] not in known or not isinstance(v["score"], (int, float)) or not isinstance(v["parts"], dict) or not isinstance(v["why"], list):
                raise ValueError("wrong videos")
    if not all(isinstance(answer["taste"][k], list) for k in ("channels", "words", "lengths")): raise ValueError("wrong taste")
    return answer


class Engine:
    def __init__(self, program=PROGRAM, timeout=TIMEOUT):
        self.program, self.timeout, self.lock = Path(program), timeout, threading.Lock()
        self.cache, self.rest_until = collections.OrderedDict(), 0

    @property
    def name(self):
        """What ranks now: "Blood" or "Python"."""
        return "Blood" if time.monotonic() >= self.rest_until and self.program.exists() else "Python"

    def rank(self, request):
        """The answer to a request in docs/architecture.md, plus engine: "Blood" or "Python". Treat it as read only."""
        raw = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf8", "replace")
        key = hashlib.sha256(raw).digest()
        with self.lock:                                             # two equal requests at once are also computed once
            if key not in self.cache:
                self.cache[key] = self.compute(request, raw)
                if len(self.cache) > KEEP: self.cache.popitem(last=False)
            self.cache.move_to_end(key)
            return self.cache[key]

    def feeds(self, found, personal, **more):
        """{topicId: feed} for Library.rank_input. Topics with the same tuning of their own go in one request."""
        groups, out = {}, {}
        for t in found["topics"]: groups.setdefault(json.dumps(t.get("tuning") or {}, sort_keys=True), []).append({k: x for k, x in t.items() if k != "tuning"})
        for own, topics in groups.items():
            ids = {t["id"] for t in topics}
            videos = found["videos"] if len(groups) == 1 else [v for v in found["videos"] if ids & set(v["hits"])]
            mine = {**personal, "tuning": {**(personal.get("tuning") or {}), **json.loads(own)}}
            out.update(self.rank(make_request({"topics": topics, "videos": videos}, **mine, **more))["feeds"])
        return out

    def compute(self, request, raw):
        if self.name == "Blood":
            try:
                done = subprocess.run([str(self.program), "rank"], input=raw, capture_output=True, timeout=self.timeout, check=True)
                return {**check(json.loads(done.stdout), request), "engine": "Blood"}
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
                self.rest_until = time.monotonic() + REST
                print("The Blood engine failed, so Python ranks for the next few minutes:", repr(e)[:500], file=sys.stderr, flush=True)
        return {**python_rank.rank(request), "engine": "Python"}


def make_request(videos, n=60, now=None, ratings=None, habits=None, watched=(), follow=(), block=(), tuning=None, seen=None, per_channel=3):
    """videos: from Library.rank_input. The time is rounded to an hour, so an unchanged library gives an equal request."""
    now = int(time.time()) if now is None else int(now)
    return {"now": now - now % 3600, "n": n, "per_channel": per_channel, **videos, "ratings": ratings or {}, "habits": habits or {}, "watched": list(watched),
            "follow": list(follow), "block": list(block), "tuning": tuning or {}, "seen": seen or {}}
