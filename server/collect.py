"""Collects videos from YouTube in the background: one page at a time, with a daily budget, and a long rest after a block.

The library grows by finding new channels, because one page of a channel lists up to 100 videos for a single request. When
the searches of a topic are done, explore_queries() makes others, and every channel they bring that is new gets read once.
A channel that turns out to be about something else is dropped again.

Of what it reads it keeps what choose.py finds good: the best of each page at once, and the rest in a reserve. The reserve
fills each day up to GOAL, so a day with little to read, a block or a computer that was off doesn't leave a gap.
"""
import datetime, random, sys, threading, time
import parse
from choose import choose, on_topic
from library import day_of
from rank import MIN_VIEWS, fold, matcher

HOUR, DAY = 3600, 86400
LIMITS = {"search": 12, "channel": 60, "watch": 40}      # pages in 24 hours
PAUSE = (6, 10)                             # seconds between two requests
RESTS = (6, 48)                             # hours after the first block, and at most
OLD_SEARCH = 14 * DAY
FIRST_SEARCHES = 3                          # a new topic of the user gets these before anything else
MAX_FOUND = 400                             # found channels per topic
ENOUGH_UNREAD = 120                         # no exploring while this many new channels wait to be read
REVISIT = 4                                 # while there are new channels, every 4th page goes to one we know, for its new videos
ON_TOPIC, OFF_LIMITS = .1, .1               # a found channel needs this share of titles on topic, and at most this share to avoid
FORMS = ("lecture", "talk", "documentary", "explained", "interview", "full course")
GOAL = 1000                                 # new videos a day
AT_ONCE = 15                                # the best of one page are added right away, the others wait
FIRST_LOOK = 40                             # but a topic with nothing in it yet, or one the user asked for, gets this many
FRESH = 14 * DAY                            # a good video this new never waits
PER_CHANNEL = 10                            # the most one channel takes from the reserve at a time
RESERVE = 3000                              # with this many waiting, shared by the topics, only new uploads are read, which saves channels for later
NEED_HOLDS = 3 * DAY                        # without news from the online Deepcut for so long, all of GOAL is collected again, and only for topics picked here
OTHERS = .5                                 # a topic that is collected only for people online gets this share of what one picked here gets
MISSED = 3                                  # days whose gap the reserve still fills
FEW = 3                                     # a found channel with fewer good videos than this is dropped
ENOUGH_GOOD = 10                            # a channel with this many good new videos also gets its most watched ones read
WITHOUT_LISTS = 7 * DAY                     # if YouTube's lists of a channel's videos stop working, channel pages do for this long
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


POPULAR = "most watched of "                # before a channel's id: the page with its most watched videos

class NoList(parse.BadPage):
    """YouTube's list of a channel's videos could not be read. Its channel page may still be."""


class Collector:
    """start() runs one thread that calls step() again and again. Each step reads at most one page.

    What must outlive a restart is in the library under "collector":
    log: times of the requests of the last 24 hours    rest_until, rest_hours: set by a block
    asked: {topic id: time}                            skip: {page: don't ask for it before this time}
    explored: {topic id: searches made to explore}     misfits: {topic id: [found channels that don't fit]}
    days: {day number: new videos}, the last 30         lists: {channel: good videos in its list, or -1 when its list is done}
    reads: {topic id: channel pages read for it}         others: [topics collected for people online]
    no_list: [channels without one]                    lists_off: no lists before this time    list_fails: in a row
    """
    def __init__(self, library, download=parse.download, now=time.time, sleep=None, grow=True):
        self.library, self.download, self.now, self.grow = library, download, now, grow
        self.wake = threading.Event()
        self.sleep = sleep or self.wait
        self.lock = threading.RLock()                                    # for self.kept and everything below
        self.kept = {"log": {}, "rest_until": 0, "rest_hours": 0, "asked": {}, "skip": {}, "last_at": None, "explored": {}, "misfits": {}, "days": {}, "lists": {}, "reads": {}, "others": [], "no_list": [], "lists_off": 0, "list_fails": 0, **(library.get_kv("collector", None) or {})}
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
        now, asked, active, needed = self.now(), self.kept["asked"], self.active(), self.needed()
        when = lambda at: at if at and at <= now + DAY else 0            # a later time comes from a clock that was wrong
        rows = [(t, self.library.channels_for(t["id"]), self.library.searches_for(t["id"]))
                for t in self.library.topics() if t["id"] in active]
        by_time = lambda rows: [job for _, job in sorted(rows, key=lambda r: r[0])]
        empty, wanted, new, due, old, deep = [], [], [], [], [], []
        lists, reads, waiting = self.kept["lists"], self.kept["reads"], self.library.waiting()
        growing = {t["id"] for t, *_ in rows if self.grow and waiting.get(t["id"], 0) < RESERVE / len(rows) and needed.get(t["id"], 1)}
        for t, channels, searches in rows:
            share = active[t["id"]]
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
            turn, catalogue = reads.get(t["id"], 0), []                  # the topic with the fewest pages so far goes first
            for c in channels:
                job = self.job("channel", c["id"], t, c["name"])
                if not when(c["fetched_at"]):
                    if not self.grow or t["id"] in growing: new.append(((c["source"] != "curated", turn / share), job)); turn += 1
                elif (c["next_at"] or 0) <= now: due.append((c["next_at"] or 0, job))
                if t["id"] in growing and when(c["fetched_at"]) and self.listed(c["id"]):     # its catalogue: the newest 100, then the 100 most watched
                    good = lists.get(c["id"])
                    if good is None: catalogue.append((-ENOUGH_GOOD, job))
                    elif good >= ENOUGH_GOOD: catalogue.append((-good, self.job("channel", POPULAR + c["id"], t, c["name"])))
            deep += [(n / share, job) for n, job in enumerate(by_time(catalogue), reads.get(t["id"], 0))]
            old += [((at, reads.get(t["id"], 0)), self.job("search", q, t)) for at, q in queries if at <= now - OLD_SEARCH / share]
        new, due, deep, more = by_time(new), by_time(due), by_time(deep), []
        turn = len(self.kept["log"].get("channel", [])) % REVISIT         # new uploads, catalogues and new channels all get their turn
        pages = due + deep + new if turn == REVISIT - 1 else deep + new + due if turn == 1 else new + deep + due
        if growing and len({job[1] for job in new}) < ENOUGH_UNREAD:
            explored = self.kept["explored"]
            more = [(explored.get(t["id"], 0) / active[t["id"]], self.job("explore", q[explored.get(t["id"], 0) % len(q)], t)) for t, *_ in rows if t["id"] in growing for q in [explore_queries(t)] if q]
        ready, seen = [], set()
        watch = [("watch", v["id"], None, f"Looking inside “{v['title']}”.") for v in self.library.unread_inside(LIMITS["watch"])]
        for job in empty + wanted + pages + by_time(old) + by_time(more) + watch:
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
        k["days"] = {d: n for d, n in k["days"].items() if day_of(now) - 30 < int(d) <= day_of(now)}
        k.pop("added", None)                                             # from an older version
        k["asked"] = {i: t for i, t in k["asked"].items() if now - DAY < t <= now + NAP}
        k["rest_until"] = min(k["rest_until"], int(now + k["rest_hours"] * HOUR))
        if self.offline_until > now + HOUR: self.offline_until = now

    def keep(self):
        self.unsaved = True
        self.library.set_kv("collector", self.kept)
        self.unsaved = False

    # How many to keep

    def needed(self):
        """{topic id: 0 to 1}: how much of its new videos this computer still has to find, as the online Deepcut said in the last days
        (send.py). Less than 1 when people bring some themselves. A topic that isn't in it needs all."""
        said = self.library.get_kv("needed") or {}
        return {t: min(1, max(0, need)) for t, need in said["topics"].items()} if said.get("at", 0) > self.now() - NEED_HOLDS else {}

    def goal(self):
        active, needed = self.active(), self.needed()
        return round(GOAL * sum(needed.get(t, 1) for t in active) / len(active)) if active else GOAL

    def missing(self):
        """Videos until today's goal, plus what the last days fell short of it."""
        today, goal = day_of(self.now()), self.goal()
        counts = {int(d): n for d, n in self.kept["days"].items()}
        past = range(max(min(counts, default=today), today - MISSED), today)
        return max(0, goal + min(goal, max(0, sum(goal - counts.get(d, 0) for d in past))) - counts.get(today, 0))

    def count(self, n):
        today = str(day_of(self.now()))
        self.kept["days"][today] = self.kept["days"].get(today, 0) + n

    def fill(self):
        """When there is nothing to read, the reserve brings today's count up to the goal."""
        if not self.grow: return
        with self.library.lock: n = self.missing()
        if not n: return
        needed = self.needed()
        got = self.library.add_waiting(n, {t: share for t, share in self.active().items() if needed.get(t, 1)}, PER_CHANNEL)
        if got: self.count(got); self.keep()

    def active(self):
        """{topic id: its share of the pages and videos} for the topics that are collected for: 1 for those picked here. While videos are
        sent to an online Deepcut (send.py), all others that come with Deepcut get OTHERS. What people there picked is never asked."""
        settings = self.library.settings()
        picks = set(settings.get("picks") or []) | set(self.kept["asked"])
        online = {t for t, need in self.needed().items() if need} if self.grow else ()
        mine = lambda t: t["id"] in picks or t.get("custom") or t.get("section") and settings.get("onboarded")
        return {t["id"]: 1 if mine(t) else OTHERS for t in self.library.topics() if mine(t) or t["id"] in online}

    def welcome_others(self):
        """A topic that is new among the others starts level with the ones picked here. With no pages read yet it would get all of them for days."""
        active, k = self.active(), self.kept
        others, mine = [t for t, share in active.items() if share < 1], [k["reads"].get(t, 0) for t, share in active.items() if share == 1]
        for t in set(others) - set(k["others"]): k["reads"][t] = max(k["reads"].get(t, 0), int(min(mine, default=0) * OTHERS))
        k["others"] = others

    def step(self, ended=None):
        """Read at most one page. Returns the seconds to wait before the next step."""
        with self.lock:
            self.tidy()
            if self.unsaved: self.keep()                                 # such as a rest: a restart must not forget it
            now, k = self.now(), self.kept
            last = max((t for times in k["log"].values() for t in times), default=0)
            for until in (k["rest_until"], self.offline_until, last + self.pause):
                if until > now:
                    if until != last + self.pause: self.fill()
                    return min(until - now, NAP)
            with self.library.lock:                                      # one look at everything, which on Postgres is also much faster
                if k["others"] or self.needed(): self.welcome_others()
                jobs = self.jobs()
            job = next((j for j in jobs if self.left(j[0])), None)
            if not job:
                self.fill()
                if not jobs: self.done = 0
                return NAP
            kind, page, topic, self.reading = job
            if kind == "channel": k["reads"][topic["id"]] = k["reads"].get(topic["id"], 0) + 1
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
            problem, url = None, self.url(kind, page)
            try:
                html = self.download(url)
                if ended and ended.is_set(): return 0
                new = self.save(kind, page, topic, html, "/playlist?" in url)
                with self.lock: self.count(new)
            except parse.PageError as e:
                problem = e
                if isinstance(e, parse.BadPage) and "/playlist?" in url: problem = NoList(str(e))
            if ended and ended.is_set() and not isinstance(problem, parse.Blocked): return 0      # a block counts, also when we stop
            with self.lock:
                self.after(job, problem, now)
                self.keep()
        finally:
            self.reading = None
        return self.pause

    def listed(self, channel): return channel.startswith("UC") and channel not in self.kept["no_list"] and self.kept["lists_off"] <= self.now()

    def url(self, kind, page):
        if kind == "watch": return parse.watch_url(page)
        if kind != "channel": return parse.search_url(page)
        if page.startswith(POPULAR): return parse.list_url(page[len(POPULAR):], popular=True)
        return parse.list_url(page) if self.listed(page) else parse.channel_url(page)

    def save(self, kind, page, topic, html, listed=False):
        """Returns how many new videos the library has now."""
        at = int(self.now())
        if kind == "watch":
            found = parse.parse_watch(html)
            self.library.save_inside(page, found["chapters"], found["chapters_by"], at)
            return 0
        if kind != "channel":
            videos = parse.parse_search(html)["videos"]
            if not videos and not parse.nothing_found(html): raise parse.BadPage(parse.UNREADABLE)
            known, about = self.library.have([v["id"] for v in videos]), matcher(topic["terms"])
            if kind == "search": self.library.save_search(topic["id"], page, parse.dated(videos, at), at)
            else: self.kept["explored"][topic["id"]] = self.kept["explored"].get(topic["id"], 0) + 1
            channels = {c["id"]: c["source"] for c in self.library.channels_for(topic["id"])}
            room = MAX_FOUND - list(channels.values()).count("found")
            misfits = self.kept["misfits"].get(topic["id"], [])
            found = found_channels(videos, topic["terms"], 1 if self.grow else 2, topic.get("avoid") or [], topic.get("found_views", 0))
            new = [c for c in found.items() if c[0] not in channels and c[0] not in misfits][:max(0, room)]
            for channel, name in new: self.library.link_channel(topic["id"], channel, name, None, "found")
            if kind == "explore": return 0                               # its channels are read, then their videos are judged
            return sum(v["id"] not in known and about(fold(v["title"])) and (v["views"] or 0) >= MIN_VIEWS for v in videos)     # all are saved, for YouTube's order
        info = parse.parse_list(html) if listed else {**parse.channel_info(html), **parse.parse_channel(html)}
        videos = parse.dated(parse.watchable(info["videos"]), at)
        if not videos and parse.asks_to_sign_in(html): raise parse.Blocked(parse.BLOCKED)
        if not videos: raise parse.BadPage(parse.UNREADABLE)             # a channel without videos, or a changed layout
        popular = page.startswith(POPULAR)
        channel = page[len(POPULAR):] if popular else info["id"] if page.startswith("@") else page
        ids = {page, channel}                                            # until now it may be known by its handle only
        links = [(t, c) for t in self.library.topics() for c in self.library.channels_for(t["id"]) if c["id"] in ids]
        name = info["name"] or next((c["name"] for _, c in links), None)
        for v in videos: v["channel"], v["channel_id"] = name, channel
        personal, known = self.library.personal_input(), self.library.have([v["id"] for v in videos])
        focus = {t["id"]: on_topic(videos, t) for t, _ in links}
        if popular: focus = {**focus, **{t: shares[channel] for t, shares in self.library.get_kv("focus", {}).items() if channel in shares}}
        active = set(self.active())                                      # a video waits for a topic that is collected for, if it fits one
        good = choose(videos, [t for t, _ in links if t["id"] in active] or [t for t, _ in links], personal, at, focus)
        for t, c in links if self.grow else []:
            if c["source"] != "found" or c["fetched_at"]: continue
            if fits(videos, name, t) and len(choose(videos, [t], personal, at, focus)) >= FEW: continue
            self.library.unlink_channel(t["id"], channel)
            self.kept["misfits"].setdefault(t["id"], []).append(channel)
            good = [g for g in good if g[1] != t["id"]]
        if links and not self.library.linked(channel) and not self.library.linked(page): return 0        # nothing leads to it any more
        fresh = lambda v: at - (v["published_at"] or 0) < FRESH
        new = sorted((g for g in good if g[2]["id"] not in known), key=lambda g: not fresh(g[2]))        # stays best first within both
        if listed: self.kept["lists"][channel] = -1 if popular or len(info["videos"]) < 90 or self.kept["lists"].get(channel) == -1 else len(new)
        counts = self.library.topic_counts()
        first = topic["id"] in self.kept["asked"] or not counts.get(topic["id"], {}).get("count")
        most = FIRST_LOOK if first or not self.grow else min(AT_ONCE, self.missing())
        now = [g for i, g in enumerate(new) if i < most or fresh(g[2])]
        later = [g for g in new if g not in now] if self.grow else []
        keep = [v for v in videos if v["id"] in known] + [v for _, _, v in now]
        return self.library.save_channel(channel, name, info["handle"], keep, at, asked=page, dates=[v["published_at"] for v in videos], waiting=later, focus=focus)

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
        if isinstance(problem, NoList):                                  # the channel page is read instead, in a moment
            page = job[1]
            if page.startswith(POPULAR): k["lists"][page[len(POPULAR):]] = -1
            else:
                k["no_list"].append(page)
                k["skip"].pop(self.key(job), None)
            k["list_fails"] += 1
            if k["list_fails"] >= 3:                                     # not the channels, then, but the lists
                k["lists_off"], k["list_fails"], k["no_list"] = int(now + WITHOUT_LISTS), 0, k["no_list"][:-3]
            return
        if not problem and job[0] == "channel" and self.listed(job[1]): k["list_fails"] = 0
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
            now, k, jobs, active = self.now(), self.kept, self.jobs(), self.active()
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
                    "added_today": k["days"].get(str(day_of(now)), 0), "goal": self.goal(), "waiting": sum(n for t, n in self.library.waiting().items() if t in active),
                    "days": [{"day": datetime.date.fromordinal(d).isoformat(), "count": k["days"].get(str(d), 0)} for d in range(day_of(now) - 6, day_of(now) + 1)], "queued": len(jobs), "done": self.done, "last_at": k["last_at"]}
