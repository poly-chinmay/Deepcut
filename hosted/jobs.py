"""Work that is done later, by the worker (docs/hosted.md). A job is a row in Postgres, so it is saved together with what
caused it, or not at all, and outlives a restart.

A job is done at least once: if its worker dies in the middle, another one takes it. So doing one twice must do no harm.
"""
import dataclasses, datetime, json, random, time, uuid
import psycopg
from .db import Busy
from .mail import write

DAY = 86400


@dataclasses.dataclass(frozen=True)
class Kind:
    most: int                        # so many may wait or run. More are refused, so a worker that is behind is noticed at once and not hours later
    tries: int
    wait: int                        # seconds before the second try. Each further wait is 3 times as long
    lease: int                       # seconds after which a worker that says nothing counts as dead
    useful: int                      # seconds after which it isn't worth doing any more

# Each kind has its own room, so a flood of one never keeps out another. Together 10,000.
KINDS = {
    "mail": Kind(9000, 5, 5, 120, 600),         # a code works for 10 minutes
    "library": Kind(50, 5, 5, 120, DAY),        # a batch of videos from the owner's computer, which has 10 on their way at most
    "collect": Kind(940, 3, 30, 60, DAY),
    "sweep": Kind(10, 3, 60, 600, DAY),
}
RETRY_AFTER = 30
KEEP_FAILED = 7 * DAY


@dataclasses.dataclass(frozen=True)
class Job:
    id: int; kind: str; payload: dict; tries_left: int; added_at: int


# For the api

def add(db, kind, payload, key=None, useful=None):
    """Inside the caller's transaction. False: one with this key already waits. Raises Busy when too many wait."""
    return add_all(db, kind, {key: payload} if key else [payload], useful) == 1


def add_all(db, kind, payloads, useful=None):
    """payloads: {key: payload}, or a list for jobs without a key. useful: seconds, where it isn't what KINDS says. Returns how many were new."""
    limits = KINDS[kind]
    keys = sorted(payloads) if isinstance(payloads, dict) else [None] * len(payloads)      # sorted: two at once must not wait for each other
    listed = [payloads[k] for k in keys] if isinstance(payloads, dict) else payloads
    if kind == "mail":
        for p in listed: write(**p, origin="")
    waiting = count(db, kind)
    if waiting >= limits.most: raise Busy(RETRY_AFTER)
    return db.execute("""INSERT INTO jobs (kind, key, payload, expires_at, tries_left)
        SELECT %s, k, p::jsonb, unix_now() + %s, %s FROM unnest(%s::text[], %s::text[]) WITH ORDINALITY AS t (k, p, n) ORDER BY n LIMIT %s ON CONFLICT DO NOTHING""",
        (kind, useful or limits.useful, limits.tries, keys, [json.dumps(p) for p in listed], limits.most - waiting)).rowcount


def count(db, kind):
    """Jobs that wait or are being done. Those added in the same moment don't see each other, so the limit isn't exact."""
    return db.execute("SELECT count(*) FROM jobs WHERE kind = %s AND state != 'failed'", (kind,)).fetchone()[0]


# For the worker

def take(db, kind, n=1):
    """The jobs that are due, for this worker alone. Each must be finished or failed within the lease of its kind."""
    return [Job(*r) for r in db.execute("""UPDATE jobs SET state = 'running', tries_left = tries_left - 1, due_at = unix_now() + %s
        WHERE id = ANY (ARRAY(SELECT id FROM jobs WHERE kind = %s AND state != 'failed' AND due_at <= unix_now() AND tries_left > 0 AND expires_at > unix_now()
            ORDER BY due_at, id LIMIT %s FOR UPDATE SKIP LOCKED))
        RETURNING id, kind, payload, tries_left, added_at""", (KINDS[kind].lease, kind, n)).fetchall()]


# tries_left says whose turn it was: a worker that took too long must not end what another one is doing by now.
MINE = "id = %s AND state = 'running' AND tries_left = %s"

def finish(db, job):
    """Done jobs are deleted, and with them the address in a mail."""
    return db.execute(f"DELETE FROM jobs WHERE {MINE}", (job.id, job.tries_left)).rowcount == 1


def fail(db, job, error, again=True):
    """Later again, or never. error: one word, because messages can hold addresses. Returns the seconds until the next try, or None."""
    if not again or not job.tries_left:
        db.execute(f"UPDATE jobs SET state = 'failed', payload = '{{}}', error = %s WHERE {MINE}", (error, job.id, job.tries_left))
        return None
    kind = KINDS[job.kind]
    wait = round(kind.wait * 3 ** (kind.tries - job.tries_left - 1) * random.uniform(.8, 1.2))         # not all at the same moment
    try:
        with db.transaction(): db.execute(f"UPDATE jobs SET state = 'waiting', due_at = unix_now() + %s, error = %s WHERE {MINE}", (wait, error, job.id, job.tries_left))
    except psycopg.errors.UniqueViolation: finish(db, job)           # the same was asked for again meanwhile, and that one is still to come
    return wait


def tidy(db):
    """Ends what is too old, or what broke its worker every time."""
    return db.execute("""UPDATE jobs SET state = 'failed', payload = '{}', error = CASE WHEN expires_at <= unix_now() THEN 'Expired' ELSE 'WorkerDied' END
        WHERE state != 'failed' AND (expires_at <= unix_now() OR tries_left = 0) AND (state = 'waiting' OR due_at <= unix_now())""").rowcount


def forget_failed(db): return db.execute("DELETE FROM jobs WHERE state = 'failed' AND added_at < unix_now() - %s", (KEEP_FAILED,)).rowcount


def backlog(db):
    """{kind: {waiting, oldest}}: what tells whether the workers keep up. oldest: seconds that the first one is late."""
    return {k: {"waiting": n, "oldest": late} for k, n, late in db.execute("""SELECT kind, count(*), greatest(0, unix_now() - min(due_at))
        FROM jobs WHERE state != 'failed' GROUP BY kind ORDER BY kind""")}


def lease(db, name, seconds, holder=None):
    """True if the holder may do this until then, and nobody else. Without a holder it is free again only after that time."""
    return db.execute("""INSERT INTO leases (name, holder, until) VALUES (%s, %s, unix_now() + %s) ON CONFLICT (name) DO UPDATE
        SET holder = excluded.holder, until = excluded.until WHERE leases.until <= unix_now() OR leases.holder = excluded.holder""",
        (name, holder or uuid.uuid4().hex, seconds)).rowcount == 1


# The collector, as the api sees it

STATUS = "collector_status"          # in kv: what the worker last said about it, with the time
SILENT = 300                         # seconds without news from the worker
NOTHING = {"state": "idle", "resting_until": None, "searches_left": 0, "pages_left": 0, "queued": 0, "done": 0, "last_at": None}
OFF = {**NOTHING, "message": "Getting new videos is turned off.", "off": True}
GOAL = 1000                          # new videos a day, as in server/collect.py
PAUSED = {**NOTHING, "message": "Getting new videos is paused right now."}


class Collector:
    """Same answers as the local one (docs/architecture.md), but it only leaves a job and reads what the worker wrote."""
    def __init__(self, database): self.database = database

    def read(self, db):
        found = db.execute("SELECT value FROM kv WHERE key = %s", (STATUS,)).fetchone()
        said = json.loads(found[0]) if found else {"at": 0}
        if said.pop("at") <= time.time() - SILENT: return dict(PAUSED)
        return {**said, **self.sent(db)} if said.get("off") else said

    def sent(self, db):
        """When the videos come from the owner's own computer (receive.py), the app shows when they last did."""
        found = db.execute("SELECT value FROM kv WHERE key = 'received'").fetchone()
        if not found: return {}
        got, today = json.loads(found[0]), datetime.datetime.now(datetime.timezone.utc).date().toordinal()
        return {"message": "New videos come in by themselves.", "by_itself": True, "last_at": got["at"], "added_today": got["days"].get(str(today), 0), "goal": GOAL,
                "days": [{"day": datetime.date.fromordinal(d).isoformat(), "count": got["days"].get(str(d), 0)} for d in range(today - 6, today + 1)]}

    def status(self):
        with self.database.transaction() as db: said = self.read(db)
        said.pop("off", None)
        return said

    def ask(self, topic_ids):
        """One job for each topic. When a hundred people ask for the same one, it still waits only once."""
        with self.database.transaction() as db:
            said = self.read(db)
            if not said.pop("off", False):
                add_all(db, "collect", {t: {"topics": [t]} for t in topic_ids})
                if said["state"] == "idle" and (said["searches_left"] or said["pages_left"]): said |= {"state": "working", "message": "Your topics are next in line."}
        return said
