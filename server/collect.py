"""Collects videos from YouTube in the background: one page at a time, with a daily budget, and a long rest after a block.

The library grows by finding new channels, because one channel page brings about 30 videos for a single request. When the
searches of a topic are done, explore_queries() makes others, and every channel they bring that is new gets read once. A
channel that turns out to be about something else is dropped again.
"""
import random, sys, threading, time
import parse
from rank import fold, matcher

HOUR, DAY = 3600, 86400
LIMITS = {"search": 12, "channel": 90, "watch": 40}      # pages in 24 hours
PAUSE = (6, 10)                             # seconds between two requests
RESTS = (6, 48)                             # hours after the first block, and at most
OLD_SEARCH = 14 * DAY
FIRST_SEARCHES = 3                          # a new topic of the user gets these before anything else
MAX_FOUND = 400                             # found channels per topic
ENOUGH_UNREAD = 120                         # no exploring while this many new channels wait to be read
REVISIT = 4                                 # while there are new channels, every 4th page goes to one we know, for its new videos
ON_TOPIC, OFF_LIMITS = .1, .1               # a found channel needs this share of titles on topic, and at most this share to avoid
FORMS = ("lecture", "talk", "documentary", "explained", "interview", "full course")
NAP = 60                                    # the longest wait before it looks for work again


def found_channels(videos, terms, least=2, avoid=(), views=0):
    """{channel id: name} of the channels with this many videos about the topic that have these views, and none to avoid. Best first."""
    about, avoided, names, count, bad = matcher(terms), matcher(avoid), {}, {}, set()
    for v in videos:
        if not v["channel_id"]: continue
        if avoided(fold(v["title"])) or avoided(fold(v["channel"] or "")): bad.add(v["channel_id"])
        if about(fold(v["title"])) and (v.get("views") or 0) >= views:
            count[v["channel_id"]] = count.get(v["channel_id"], 0) + 1
            names.setdefault(v["channel_id"], v["channel"])
    return {c: names[c] for c, n in sorted(count.items(), key=lambda c: -c[1]) if n >= least and c not in bad}


def fits(videos, name, topic):
    """Whether a found channel is about the topic, going by the titles on its page."""
    about, avoided = matcher(topic["terms"]), matcher(topic.get("avoid") or [])
    titles = [fold(v["title"]) for v in videos]
    if sorted(v.get("views") or 0 for v in videos)[len(videos) // 2] < topic.get("found_views", 0) / 4: return False
    return not avoided(fold(name or "")) and sum(map(about, titles)) >= topic.get("found_share", ON_TOPIC) * len(titles) and sum(map(avoided, titles)) <= OFF_LIMITS * len(titles)


def explore_queries(topic):
    """More searches for a topic, to find channels: its own list, or its words in different forms."""
    if topic.get("explore"): return topic["explore"]
    words = [" ".join(part.split("|")[0].strip() for part in t.split(" + ")).strip() for t in topic["terms"]]
    words = [w if " " in w or w.lower() in topic["name"].lower() else f"{topic['name']} {w}" for w in dict.fromkeys(words) if w]
    return [f"{w} {form}" for form in FORMS for w in words]


def in_words(seconds):
    """A wait in words, such as "about 3 hours"."""
    for size, name in ((HOUR, "hour"), (60, "minute")):
        n = round(seconds / size)
        if n >= 1: return f"about {n} {name}{'s' if n > 1 else ''}"
    return "a moment"


class Collector:
    """start() runs one thread that calls step() again and again. Each step reads at most one page.

    What must outlive a restart is in the library under "collector":
    log: times of the requests of the last 24 hours    rest_until, rest_hours: set by a block
    asked: {topic id: time}                            skip: {page: don't ask for it before this time}
    explored: {topic id: searches made to explore}     misfits: {topic id: [found channels that don't fit]}
    added: [[time, new videos]] of the last 24 hours
    """
    def __init__(self, library, download=parse.download, now=time.time, sleep=None, grow=True):
        self.library, self.download, self.now, self.grow = library, download, now, grow
        self.wake = threading.Event()
        self.sleep = sleep or self.wait
        self.lock = threading.RLock()                                    # for self.kept and everything below
        self.kept = {"log": {}, "rest_until": 0, "rest_hours": 0, "asked": {}, "skip": {}, "last_at": None, "explored": {}, "misfits": {}, "added": [], **(library.get_kv("collector", None) or {})}
        self.pause, self.failed, self.done = random.uniform(*PAUSE), 0, 0
        self.offline_until, self.offline_wait, self.offline_why = 0, 0, ""
        self.reading = None                                              # a sentence, while a page is being read
        self.unsaved = False                                             # self.kept has news that could not be saved yet
        self.thread, self.ended = None, threading.Event()

    # The thread

    def start(self):
        if self.thread and self.thread.is_alive() and not self.ended.is_set(): return
        self.ended = threading.Event()
        self.thread = threading.Thread(target=self.run, args=(self.ended,), name="collector", daemon=True)
        self.thread.start()

    def stop(self):
        """Returns quickly. A page that is still being read is thrown away."""
        self.ended.set()
        self.wake.set()
        if self.thread and self.thread is not threading.current_thread(): self.thread.join(1)

    def wait(self, seconds):
        self.wake.wait(seconds)
        self.wake.clear()

    def run(self, ended):
        while not ended.is_set():
            try:
                seconds = self.step(ended)
            except Exception as e:                                       # a full disk, for example: wait, don't spin
                if not ended.is_set(): print(f"Collector: {type(e).__name__}: {e}", file=sys.stderr)
                seconds = NAP
            if not ended.is_set(): self.sleep(seconds)

    # What to read next

    def jobs(self):
        """Every page worth reading now, in order of need: (kind, page, topics, sentence)."""
        settings = self.library.settings()
        now, picks = self.now(), set(settings.get("picks") or [])
        if settings.get("onboarded"): picks |= {t["id"] for t in self.library.topics() if t.get("section")}
        asked = self.kept["asked"]
        when = lambda at: at if at and at <= now + DAY else 0            # a later time comes from a clock that was wrong
        rows = [(t, self.library.channels_for(t["id"]), self.library.searches_for(t["id"]))
                for t in self.library.topics() if t["id"] in picks or t["id"] in asked or t.get("custom")]
        empty, wanted, new, due, old = [], [], [], [], []
        for t, channels, searches in rows:
            read = {s["query"]: s["fetched_at"] for s in searches if when(s["fetched_at"])}
            pages = sorted((when(c["fetched_at"]), c["id"], c["name"]) for c in channels)
            queries = sorted((read.get(q, 0), q) for q in t["queries"])
            first = [q for q in t["queries"][:FIRST_SEARCHES] if q not in read] if t.get("custom") else []
            for q in first: empty.append(self.job("search", q, t))
            if not first and not read and not any(at for at, *_ in pages):
                empty += [self.job("channel", c, t, name) for _, c, name in pages] + [self.job("search", q, t) for _, q in queries]
            if t["id"] in asked:                                         # a click gets channels older than 6 hours, and one search
                since = asked[t["id"]]
                wanted += [self.job("channel", c, t, name) for at, c, name in pages if at < since - 6 * HOUR]
                if all(at < since - DAY for at, _ in queries): wanted += [self.job("search", q, t) for _, q in queries[:1]]
            turn = 0                                                     # so that one topic's finds don't hold up the others
            for c in channels:
                job = self.job("channel", c["id"], t, c["name"])
                if not when(c["fetched_at"]): new.append(((c["source"] != "curated", turn), job)); turn += 1
                elif (c["next_at"] or 0) <= now: due.append((c["next_at"] or 0, job))
            old += [(at, self.job("search", q, t)) for at, q in queries if at <= now - OLD_SEARCH]
        by_time = lambda rows: [job for _, job in sorted(rows, key=lambda r: r[0])]
        new, due, more = by_time(new), by_time(due), []
        if new and due and len(self.kept["log"].get("channel", [])) % REVISIT == REVISIT - 1: due, new = due[:1] + new, due[1:]
        else: due, new = new, due
        if self.grow and len({job[1] for job in new + due}) < ENOUGH_UNREAD:
            explored = self.kept["explored"]
            more = [(explored.get(t["id"], 0), self.job("explore", q[explored.get(t["id"], 0) % len(q)], t)) for t, *_ in rows for q in [explore_queries(t)] if q]
        ready, seen = [], set()
        watch = [("watch", v["id"], None, f"Looking inside “{v['title']}”.") for v in self.library.unread_inside(LIMITS["watch"])]
        for job in empty + wanted + due + new + by_time(old) + by_time(more) + watch:
            key = self.key(job)
            if key in seen or self.kept["skip"].get(key, 0) > now: continue
            seen.add(key)
            ready.append(job)
        return ready

    @staticmethod
    def job(kind, page, topic, name=None):
        return kind, page, topic, f"Reading the channel {name or page}." if kind == "channel" else f"Searching YouTube for “{page}”."

    @staticmethod
    def key(job):
        kind, page, topic, _ = job                                       # "explore" is a search that is not saved as one
        return f"{kind} {page}" if kind in ("channel", "watch") else f"{kind} {topic['id']} {page}"

    @staticmethod
    def budget(kind): return kind if kind in LIMITS else "search"

    def left(self, kind):
        kind = self.budget(kind)
        return max(0, LIMITS[kind] - len(self.kept["log"].get(kind, [])))

    def tidy(self):
        """Forget what is over. Times ahead of now come from a clock that was wrong: those pages
        were read, so they still count, but they must not block us for good."""
        k, now = self.kept, self.now()
        k["log"] = {kind: [min(t, now) for t in k["log"].get(kind, []) if now - DAY < t] for kind in LIMITS}
        k["skip"] = {key: t for key, t in k["skip"].items() if now < t <= now + 7 * DAY}
        k["added"] = [[min(t, now), n] for t, n in k["added"] if now - DAY < t]
        k["asked"] = {i: t for i, t in k["asked"].items() if now - DAY < t <= now + NAP}
        k["rest_until"] = min(k["rest_until"], int(now + k["rest_hours"] * HOUR))
        if self.offline_until > now + HOUR: self.offline_until = now

    def keep(self):
        self.unsaved = True
        self.library.set_kv("collector", self.kept)
        self.unsaved = False

    def step(self, ended=None):
        """Read at most one page. Returns the seconds to wait before the next step."""
        with self.lock:
            self.tidy()
            if self.unsaved: self.keep()                                 # such as a rest: a restart must not forget it
            now, k = self.now(), self.kept
            last = max((t for times in k["log"].values() for t in times), default=0)
            for until in (k["rest_until"], self.offline_until, last + self.pause):
                if until > now: return min(until - now, NAP)
            jobs = self.jobs()
            job = next((j for j in jobs if self.left(j[0])), None)
            if not job:
                if not jobs: self.done = 0
                return NAP
            kind, page, topic, self.reading = job
            k["log"][self.budget(kind)].append(now)                                   # before the request, so a crash can't lose count
            k["skip"][self.key(job)] = now + HOUR                        # whatever happens, no page is asked for twice in a row
            self.pause = random.uniform(*PAUSE)
            try:
                self.keep()
            except Exception:                                            # nothing will be asked for, so nothing counts
                k["log"][self.budget(kind)].remove(now)
                del k["skip"][self.key(job)]
                self.reading = None
                raise
        try:
            problem = None
            try:
                html = self.download({"channel": parse.channel_url, "watch": parse.watch_url}.get(kind, parse.search_url)(page))
                if ended and ended.is_set(): return 0
                before = self.library.counts()["videos"]
                self.save(kind, page, topic, html)
                with self.lock: k["added"].append([now, max(0, self.library.counts()["videos"] - before)])
            except parse.PageError as e:
                problem = e
            if ended and ended.is_set() and not isinstance(problem, parse.Blocked): return 0      # a block counts, also when we stop
            with self.lock:
                self.after(job, problem, now)
                self.keep()
        finally:
            self.reading = None
        return self.pause

    def save(self, kind, page, topic, html):
        at = int(self.now())
        if kind == "watch":
            found = parse.parse_watch(html)
            self.library.save_inside(page, found["chapters"], found["chapters_by"], at)
        elif kind != "channel":
            videos = parse.parse_search(html)["videos"]
            if not videos and not parse.nothing_found(html): raise parse.BadPage(parse.UNREADABLE)
            if kind == "search": self.library.save_search(topic["id"], page, parse.dated(videos, at), at)
            else: self.kept["explored"][topic["id"]] = self.kept["explored"].get(topic["id"], 0) + 1
            known = {c["id"]: c["source"] for c in self.library.channels_for(topic["id"])}
            room = MAX_FOUND - list(known.values()).count("found")
            misfits = self.kept["misfits"].get(topic["id"], [])
            found = found_channels(videos, topic["terms"], 1 if self.grow else 2, topic.get("avoid") or [], topic.get("found_views", 0))
            new = [c for c in found.items() if c[0] not in known and c[0] not in misfits][:max(0, room)]
            for channel, name in new: self.library.link_channel(topic["id"], channel, name, None, "found")
            if kind == "explore": self.library.save_videos(parse.dated([v for v in videos if v["channel_id"] in dict(new)], at), at)
        else:
            info, videos = parse.channel_info(html), parse.watchable(parse.parse_channel(html)["videos"])
            if not videos: raise parse.BadPage(parse.UNREADABLE)         # a channel without videos, or a changed layout
            channel = info["id"] if page.startswith("@") else page
            found = [(t, c) for t in self.library.topics() for c in self.library.channels_for(t["id"]) if c["id"] == channel and c["source"] == "found"] if self.grow else []
            for t in [t for t, c in found if not c["fetched_at"] and not fits(videos, info["name"], t)]:
                self.library.unlink_channel(t["id"], channel)
                self.kept["misfits"].setdefault(t["id"], []).append(channel)
            if found and not self.library.linked(channel): return            # nothing leads to it any more
            self.library.save_channel(channel, info["name"], info["handle"], parse.dated(videos, at), at, asked=page)

    def after(self, job, problem, asked_at):
        """Decide what one page means for the next ones."""
        k, now = self.kept, self.now()
        if isinstance(problem, parse.Offline):
            self.offline_wait = min(HOUR, self.offline_wait * 2 or 300)
            self.offline_until, self.offline_why = now + self.offline_wait, str(problem)
            k["skip"].pop(self.key(job), None)
            if str(problem) != parse.SLOW and asked_at in k["log"][self.budget(job[0])]: k["log"][self.budget(job[0])].remove(asked_at)     # it never reached YouTube
            return
        self.offline_until = self.offline_wait = 0
        if isinstance(problem, parse.BadPage):                           # one odd page is skipped, three in a row are our cue to stop
            k["skip"][self.key(job)] = now + 7 * DAY
            if job[0] == "explore": k["explored"][job[2]["id"]] = k["explored"].get(job[2]["id"], 0) + 1       # go on with the next one
            self.failed += 1
        if isinstance(problem, parse.Blocked) or self.failed >= 3:
            self.failed = 0
            k["rest_hours"] = min(RESTS[1], max(RESTS[0], k["rest_hours"] * 2))
            k["rest_until"] = int(now + k["rest_hours"] * HOUR)
        elif not problem:
            self.failed = k["rest_hours"] = k["rest_until"] = 0
            k["last_at"] = int(now)
            self.done += 1

    # For the server

    def ask(self, topic_ids):
        """Put these topics first. During a rest this only takes note."""
        with self.lock:
            known = {t["id"] for t in self.library.topics()}
            self.kept["asked"].update({i: self.now() for i in topic_ids if i in known})
            self.offline_until = 0
            self.keep()
        self.wake.set()
        return self.status()

    def status(self):
        with self.lock:
            self.tidy()
            now, k, jobs = self.now(), self.kept, self.jobs()
            open_jobs = [j for j in jobs if self.left(j[0])]
            resting = k["rest_until"] > now
            if resting: state, message = "resting", f"YouTube asked for a break, so Deepcut is resting for {in_words(k['rest_until'] - now)}."
            elif self.offline_until > now: state, message = "offline", self.offline_why
            elif self.reading: state, message = "working", self.reading
            elif open_jobs: state, message = "working", "Waiting a few seconds before the next page."
            elif jobs:
                first = min(t for kind in {self.budget(j[0]) for j in jobs} for t in k["log"][kind])
                state, message = "idle", f"Deepcut has read enough for today and continues in {in_words(first + DAY - now)}."
            else: state, message = "idle", "Everything is up to date."
            return {"state": state, "message": message, "resting_until": k["rest_until"] if resting else None,
                    "searches_left": self.left("search"), "pages_left": self.left("channel"),
                    "added_today": sum(n for _, n in k["added"]), "queued": len(jobs), "done": self.done, "last_at": k["last_at"]}
