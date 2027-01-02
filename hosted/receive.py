"""Takes in the videos that the owner's own computer collected (server/send.py), instead of collecting from a cloud server.

The api checks the key and every entry, and leaves a job, because it may not change the shared library. The worker saves it.
The same batch twice changes nothing.
"""
import hashlib, hmac, json, time, uuid
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Request
from pydantic import AfterValidator, Field, model_validator
from . import jobs
from .api import Body, Id, Video
from .library import Library, Refused
from .limits import limit
from library import UNITS, clean, day_of

RECEIVED = "received"                # in kv: {id of this library, at, batches: the last ones, days: {day: new videos}}
WEEK = 7
REMEMBERED = 200                     # batches. The sender has at most 10 on their way


def text(most):
    """One line as our own library cleans it. Anything else didn't come from there."""
    def check(s):
        if clean(s, most) != s or not s: raise ValueError("not clean")
        return s
    return Annotated[str, Field(max_length=most), AfterValidator(check)]

Count = Annotated[int, Field(ge=0, le=10 ** 12)]
Time = Annotated[int, Field(ge=0, le=10 ** 10)]
Channel = Annotated[str, Field(pattern=r"^(UC[A-Za-z0-9_-]{1,30}|@[^\s/?#@]{1,60})$")]
Many = Field(default=[], max_length=500)

class OneVideo(Body):
    id: Video; title: text(300); channel: text(300) | None; channel_id: Channel | None; views: Count | None; secs: Count | None
    published_at: Time | None; age_unit: Literal[tuple(UNITS)] | None; snippet: text(500) | None
class Link(Body): id: Id; source: Literal["curated", "found"]; focus: Annotated[float, Field(ge=0, le=1)] | None
class OneChannel(Body): id: Channel; name: text(300) | None; handle: text(300) | None; at: Time | None; topics: Annotated[list[Link], Field(max_length=100)]
class OneSearch(Body): topic: Id; query: text(300); at: Time; ids: Annotated[list[Video], Field(max_length=100)]
class Chapter(Body): at: Count; title: text(200)
class OneInside(Body): video: Video; at: Time; source: Literal["creator", "youtube"] | None; chapters: Annotated[list[Chapter], Field(max_length=200)]

class Batch(Body):
    videos: Annotated[list[OneVideo], Many]; channels: Annotated[list[OneChannel], Many]; searches: Annotated[list[OneSearch], Many]; inside: Annotated[list[OneInside], Many]

    @model_validator(mode="after")
    def something(self):
        if not (self.videos or self.channels or self.searches or self.inside): raise ValueError("empty")
        return self


def ours(request: Request):
    """The owner's computer has the key, and this side only its SHA-256, so nothing stolen here opens it."""
    known, (kind, _, key) = request.app.state.library_key, request.headers.get("authorization", "").partition(" ")
    if not known or kind != "Bearer" or not hmac.compare_digest(hashlib.sha256(key.encode()).hexdigest(), known): raise Refused(401, "This needs the key of Deepcut's own computer.")


router = APIRouter(prefix="/api/library")

@router.get("", dependencies=[Depends(limit("read")), Depends(ours)])
def arrived(request: Request):
    with request.app.state.database.transaction() as db: found, wanted = read(db), needs(db, [t["id"] for t in request.app.state.topics])
    return {"id": found.get("id"), "batches": found.get("batches", []), "topics": wanted}

@router.post("", dependencies=[Depends(limit("change")), Depends(ours)], status_code=202)
def take(request: Request, body: Batch):
    batch = body.model_dump()
    name = hashlib.sha256(json.dumps(batch, sort_keys=True).encode()).hexdigest()[:32]
    with request.app.state.database.transaction() as db: jobs.add(db, "library", {"batch": name, **batch}, name)
    return {"batch": name}


def needs(db, topics):
    """{topic: {goal, need}}: how many new videos a day each topic should get, and how many of them the owner's computer still has to bring.
    The goals add up to jobs.GOAL. What people brought, as a day's average of the last week, is taken off."""
    brought = dict(db.execute("""WITH new AS (SELECT id, channel_id FROM videos WHERE source = 'people' AND added_at > unix_now() - %s)
        SELECT topic, count(*) FROM (SELECT topic, id FROM new JOIN hits ON video = id JOIN searches ON n = search UNION SELECT topic, id FROM new JOIN links ON channel = channel_id) x GROUP BY topic""", (WEEK * jobs.DAY,)).fetchall())
    each, more = divmod(jobs.GOAL, len(topics) or 1)
    goals = {t: each + (i < more) for i, t in enumerate(topics)}
    return {t: {"goal": g, "need": max(0, g - round(brought.get(t, 0) / WEEK))} for t, g in goals.items()}


def read(db):
    found = db.execute("SELECT value FROM kv WHERE key = %s", (RECEIVED,)).fetchone()
    return json.loads(found[0]) if found else {}


def save(library, batch):
    """For the worker: all of it, or nothing."""
    at = int(time.time())
    with library.change() as db:
        topics, ids = library.all_topics(), [v["id"] for v in batch["videos"]]
        fresh = set(ids) - library.have(ids)
        library.put_videos(batch["videos"], at)
        db.execute("UPDATE videos SET source = 'mac', added_at = ? WHERE id = ANY (?)", (at, list(fresh)))      # who brought it first stays
        focus = library.get_kv("focus", {})
        for c in batch["channels"]:
            linked = [t for t in c["topics"] if t["id"] in topics]
            if linked: library.put_channel(c["id"], c["name"], c["handle"], c["at"])
            for t in linked:
                library.link(t["id"], c["id"], c["name"], c["handle"], t["source"])
                if t["focus"] is not None: focus.setdefault(t["id"], {})[c["id"]] = t["focus"]
            for t, in db.execute("SELECT topic FROM links WHERE channel = ? AND source = 'found'", (c["id"],)).fetchall():      # it turned out to be about something else
                if t not in {x["id"] for x in linked} and not topics.get(t, {}).get("custom"): db.execute("DELETE FROM links WHERE topic = ? AND channel = ?", (t, c["id"]))
        if batch["channels"]: library.put("focus", focus)
        for s in batch["searches"]: library.put_search(s["topic"], s["query"], s["ids"], s["at"])
        for i in batch["inside"]: library.save_inside(i["video"], i["chapters"], i["source"], i["at"])
        known, today = library.get_kv(RECEIVED, {}), day_of(at)
        days = {d: n for d, n in known.get("days", {}).items() if int(d) > today - 30}
        if fresh: days[str(today)] = days.get(str(today), 0) + len(fresh)
        library.put(RECEIVED, {"id": known.get("id") or uuid.uuid4().hex, "at": at, "days": days, "batches": [*(b for b in known.get("batches", []) if b != batch["batch"]), batch["batch"]][-REMEMBERED:]})
    return len(fresh)
