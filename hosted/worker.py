"""Does the jobs and collects videos: python -m hosted.worker. `python -m hosted.worker check` tells whether one on this machine is well.

More than one may run. They share the jobs, but only one of them collects (docs/hosted.md).
"""
import contextlib, json, logging, os, random, signal, sys, threading, time, traceback, uuid
from pathlib import Path
from . import config, jobs, mail, receive
from .db import Busy, Database
from .library import Library
import inside, parse                 # from server/, which library.py put on the path
from collect import Collector
from engine import Engine

THREADS = 4                          # jobs at once
POLL = 1                             # seconds between looking for jobs. Being told by Postgres (LISTEN) doesn't work behind pgbouncer
ROUND = 60                           # seconds between looking after the queue
SWEEP = 3600
AFTER_TROUBLE = 15
LEASE = 300                          # seconds. Longer than reading and saving one page can take
CHOOSE = 6 * 3600                    # how often it is decided which videos to look inside
ALIVE = Path("/tmp/deepcut-worker")
log = logging.getLogger("deepcut.worker")


def say(**what): log.info(json.dumps(what))

def trouble(where, e):
    """Where it happened, but not the message, which could hold someone's address."""
    log.error(json.dumps({"trouble": where, "error": type(e).__name__, "at": [f"{Path(f.filename).name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]}))


class Worker:
    def __init__(self, database, send, topics=(), early_a_day=0):
        self.database, self.topics, self.early_a_day = database, topics, early_a_day
        self.does = {"mail": lambda job: send(f"{job.added_at}.{job.id}", **job.payload), "sweep": lambda job: self.sweep(),
                     "library": lambda job: say(new_videos=receive.save(Library(database, None, self.topics), job.payload))}

    def one(self):
        """Does one job. False if none is due."""
        with self.database.transaction() as db: job = next((j for kind in self.does for j in jobs.take(db, kind)), None)
        if not job: return False
        began, result = time.perf_counter(), {}
        try: self.does[job.kind](job)
        except Exception as e:
            error, again = type(e.__cause__ or e).__name__, not isinstance(e, mail.GiveUp)
            with self.database.transaction() as db: wait = jobs.fail(db, job, error, again)
            result = {"error": error, "again_in": wait}
        else:
            with self.database.transaction() as db: jobs.finish(db, job)
        say(job=job.id, kind=job.kind, ms=round((time.perf_counter() - began) * 1000), **result)
        return True

    def sweep(self):
        """Deletes what is over: old failures here, and expired sessions and codes by a function of the accounts part, because this role can't see them."""
        with self.database.transaction() as db:
            failed = jobs.forget_failed(db)
            known = db.execute("SELECT to_regprocedure('public.sweep_accounts()') IS NOT NULL").fetchone()[0]
            accounts = db.execute("SELECT public.sweep_accounts()").fetchone()[0] if known else 0
        say(swept={"failed": failed, "accounts": accounts})

    def look_after(self):
        """Once a minute. Each step may be done by several workers at once."""
        with self.database.transaction() as db:
            if ended := jobs.tidy(db): say(given_up=ended)
            if jobs.lease(db, "sweep", SWEEP): jobs.add(db, "sweep", {}, "sweep")
            if self.early_a_day:                                     # who asked at /early on a day when the mail had run out
                for (email,) in db.execute("SELECT let_in_early(%s)", (self.early_a_day,)).fetchall(): jobs.add(db, "mail", {"to": email, "template": "welcome", "values": {}}, useful=jobs.DAY)
            behind = jobs.backlog(db)
        # Also when nothing waits: no line means no worker. The cloud's alarms look at the first two.
        say(jobs_waiting=sum(k["waiting"] for k in behind.values()), oldest_job_s=max((k["oldest"] for k in behind.values()), default=0), by_kind=behind)


class Lost(Exception):
    """Another worker collects by now."""


class Fenced(Library):
    """The shared library, but only for the worker that may collect at this moment. The collector saves that it will read a page
    before it reads it, so a worker that lost its turn without noticing can't read one more."""
    def __init__(self, database, topics, holder):
        super().__init__(database, None, topics)
        self.holder = holder

    @contextlib.contextmanager
    def change(self):
        with super().change() as db:
            if not db.execute("SELECT 1 FROM leases WHERE name = 'collector' AND holder = ? AND until > unix_now() FOR SHARE", (self.holder,)).fetchone(): raise Lost
            yield db


class Shared(Collector):
    """The collector of server/collect.py for everybody: same budget, same pauses, same rest after a block."""
    def jobs(self):
        with self.library.together(): return super().jobs()          # one transaction instead of hundreds

    def save(self, *about):
        with self.library.together(): return super().save(*about)    # a page is saved whole or not at all

    def ask(self, topic_ids):
        """Locally a click also tries a connection that failed again at once. Here someone always clicks."""
        with self.lock:
            until = self.offline_until
            try: return super().ask(topic_ids)
            finally: self.offline_until = until


class Collecting:
    """The one place that talks to YouTube. tick() is called every second or so."""
    def __init__(self, database, topics, on, download=parse.download, engine=None, now=time.time):
        self.database, self.on, self.download, self.engine, self.now = database, on, download, engine, now
        self.holder, self.stop = uuid.uuid4().hex, threading.Event()
        self.library = Fenced(database, topics, self.holder)
        self.collector, self.next, self.choose_at = None, 0, 0

    def tick(self):
        with self.database.transaction() as db:
            if not jobs.lease(db, "collector", LEASE, self.holder):
                self.collector, self.next = None, 0
                return
            asked = jobs.take(db, "collect", 100)
        if self.on and not self.collector: self.collector, self.choose_at = Shared(self.library, self.download, self.now), 0       # with what the last one saved
        if asked:
            if self.collector: self.collector.ask([t for job in asked for t in job.payload["topics"]])
            with self.database.transaction() as db:
                for job in asked: jobs.finish(db, job)
        elif self.now() < self.next: return
        seconds, said = ROUND, jobs.OFF
        if self.collector:
            if self.now() >= self.choose_at: self.choose()
            seconds = self.collector.step(self.stop)
            with self.library.together(): said = self.collector.status()
        self.library.set_kv(jobs.STATUS, {**said, "at": int(time.time())})
        self.next = self.now() + seconds

    def choose(self):
        """Which videos to look inside: the best of each topic by the ranking that everybody starts with. Nobody's taste is known here."""
        found = self.library.rank_input([t["id"] for t in self.library.topics()])
        self.library.want_inside(inside.to_read((self.engine or Engine()).feeds(found, self.library.personal_input()), found["topics"]))
        self.choose_at = self.now() + CHOOSE

    def release(self):
        """So that the next worker needn't wait."""
        with self.database.transaction() as db: db.execute("DELETE FROM leases WHERE name = 'collector' AND holder = %s", (self.holder,))


def again_and_again(name, stop, do, pause):
    """Trouble, such as a database that is away for a moment, never ends the thread."""
    while not stop.is_set():
        try: wait = 0 if do() else pause
        except Exception as e:
            if not isinstance(e, Lost): trouble(name, e)
            wait = AFTER_TROUBLE
        stop.wait(wait * random.uniform(.8, 1.2))


def run(worker, collecting, stop, threads=THREADS):
    """Until stop is set. What was begun is finished first."""
    def collect():
        try: collecting.tick()
        except Exception: collecting.collector = None; raise          # goes on with what was saved
    running = [threading.Thread(target=again_and_again, args=a) for a in [("jobs", stop, worker.one, POLL)] * threads + [("collector", stop, collect, POLL)]]
    for t in running: t.start()
    def round():
        worker.look_after()
        if all(t.is_alive() for t in running): ALIVE.touch()
    again_and_again("queue", stop, round, ROUND)
    for t in running: t.join()
    collecting.release()


def check():
    try: return time.time() - ALIVE.stat().st_mtime < 3 * ROUND
    except OSError: return False


def main():
    os.environ["TZ"] = "UTC"; time.tzset()                          # a day is a UTC day
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(message)s")
    on = config.setting("COLLECT", "off")
    if on not in ("on", "off"): raise config.Missing("COLLECT must be on or off.")
    database, send = Database(config.address("DATABASE_URL"), THREADS + 2), mail.from_settings().send
    topics = json.loads((Path(__file__).resolve().parent.parent / "server" / "topics.json").read_text("utf8"))
    collecting = Collecting(database, topics, on == "on")
    stop = collecting.stop
    for s in (signal.SIGTERM, signal.SIGINT): signal.signal(s, lambda *_: stop.set())
    database.open()
    say(started=True, collect=on)
    try: run(Worker(database, send, topics, config.number("EARLY_A_DAY", 0, 0, 5000)), collecting, stop)
    finally: database.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]: sys.exit(not check())
    main()
