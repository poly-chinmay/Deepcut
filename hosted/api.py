"""The calls of docs/architecture.md for a signed-in person. Each does what server/server.py does, with the same Library."""
import datetime, time
from typing import Annotated, Any
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from . import accounts
from .identity import Person, person
from .library import Library, Refused
from .limits import limit, slots
import inside                        # from server/, which library.py put on the path
from ask import candidates
from engine import make_request
from rank import DEFAULTS, MAX_SECS
from tastetest import TasteTest

MAX_TOPICS = 100
ASK_MOST = 2000                      # found videos that are ranked for one request. 8,800 kept a copy busy for 6 seconds, for everybody
PATH = {"n": 300, "per_channel": 40}
PATH_TUNING = {"niche": .1, "max_views": 1e12}

Id = Annotated[str, Field(min_length=1, max_length=200)]
Video = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,20}$")]
Words = Annotated[str, Query(max_length=2000)]


class Body(BaseModel):
    """What a change may contain. Nothing else is let in, and nothing is turned into the right type."""
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

class Rating(Body): id: Video; topic: Id | None = None; good: bool | None
class Mark(Body): id: Video; on: bool
class Shown(Body): ids: Annotated[list[Video], Field(max_length=500)]; at: float
class Pick(Body): id: Video; topic: Id | None = None; reasons: Annotated[list[Annotated[str, Field(max_length=300)]], Field(max_length=6)]; catch: Annotated[str, Field(max_length=300)] | None = None
class Night(Body): night: Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d$")]; picks: Annotated[list[Pick], Field(min_length=1, max_length=2)]
class Step(Body): name: Annotated[str, Field(min_length=1, max_length=80)]; videos: Annotated[list[Video], Field(max_length=20)]
class Steps(Body): steps: Annotated[list[Step], Field(min_length=1, max_length=20)]; out: Annotated[list[Video], Field(max_length=500)]
class Path(Body): topic: Id; path: Steps | None
class Channel(Body): id: Id; rule: Annotated[str, Field(pattern="^(follow|block)$")] | None
class Settings(Body):
    picks: Annotated[list[Id], Field(max_length=MAX_TOPICS)] = []; length: Annotated[str, Field(max_length=10)] = "any"
    tuning: Annotated[dict[Annotated[str, Field(max_length=20)], float | None], Field(max_length=20)] = {}; onboarded: bool = False
class Topic(Body): name: Annotated[str, Field(max_length=200)]
class Collect(Body): topics: Annotated[list[Id], Field(min_length=1, max_length=MAX_TOPICS)]
class Start(Body): topic: Id
class Answers(Body): answers: Annotated[dict[Video, bool], Field(max_length=20)]


def library(request: Request, who: Annotated[Person, Depends(person)]) -> Library:
    return Library(request.app.state.database, who.id, request.app.state.topics)

Mine = Annotated[Library, Depends(library)]
READ, CHANGE, HEAVY = [Depends(limit("read"))], [Depends(limit("change"))], [Depends(limit("heavy")), Depends(slots("heavy"))]
router = APIRouter(prefix="/api")
OK = {"ok": True}


def split(text): return [x for x in text.split(",") if x][:MAX_TOPICS]
def bare(v): return {k: x for k, x in v.items() if k != "hits"}


@router.get("/state", dependencies=READ)
def state(request: Request, mine: Mine, who: Annotated[Person, Depends(person)]):
    with mine.together():
        counts = mine.topic_counts()
        topics = [{**{k: t[k] for k in ("id", "name", "group", "custom", "section", "about") if k in t}, **counts.get(t["id"], {"count": 0, "at": None})} for t in mine.topics()]
        answer = {"version": 2, "engine": request.app.state.engine.name, "topics": topics, "settings": mine.settings(), "actions": mine.actions(), "counts": mine.counts()}
    return {**answer, "collector": request.app.state.collector.status(), "account": {"email": who.email}}


# In everything that ranks, the database is done before the ranking starts, so a slow ranking holds no connection.

@router.get("/feed", dependencies=HEAVY)
def feed(request: Request, mine: Mine, topics: Words = ""):
    with mine.together():
        found, personal, chapters = mine.rank_input(split(topics)), mine.personal_input(), None
        mine.want([t["id"] for t in found["topics"]])
        chapters = mine.inside()
    feeds = inside.add(request.app.state.engine.feeds(found, personal), found["topics"], chapters)
    videos = {v["id"]: bare(v) for v in found["videos"]}
    usual = mine.usual_views([videos[v["id"]] for listed in feeds.values() for v in listed])
    for v in videos.values(): v["usual"] = usual.get(v["channel_id"])
    return {"feeds": {t: [{**videos[v["id"]], **v} for v in listed] for t, listed in feeds.items()}, "at": int(time.time())}


@router.get("/path", dependencies=HEAVY)
def path(request: Request, mine: Mine, topic: Words = ""):
    with mine.together(): found, block, tuning = mine.rank_input([topic]), mine.personal_input()["block"], mine.for_everyone()["tuning"]
    if not found["topics"]: raise Refused(404, "That topic doesn't exist.")
    videos = {v["id"]: bare(v) for v in found["videos"]}
    listed = request.app.state.engine.feeds(found, {"tuning": {**tuning, **PATH_TUNING}, "block": block}, **PATH)[topic]
    return {"videos": [{**videos[v["id"]], "score": v["score"], "parts": v["parts"], "topic": topic} for v in listed]}


@router.get("/find", dependencies=READ)
def find(mine: Mine, q: Words = ""):
    with mine.together(): return {"videos": mine.with_topic(mine.find(q)), "moments": mine.find_moments(q)}


@router.get("/ask", dependencies=HEAVY)
def ask(request: Request, mine: Mine, topics: Words = "", words: Words = "", low: Annotated[int | None, Query(alias="min", ge=0)] = None, high: Annotated[int, Query(alias="max", ge=0)] = MAX_SECS):
    answer = candidates(mine, request.app.state.engine, split(topics), split(words), None if low is None else min(MAX_SECS, low), min(MAX_SECS, high), ASK_MOST)
    with mine.together(): return inside.add_to_ask(answer, mine.topics(), mine.inside())


@router.get("/taste", dependencies=HEAVY)
def taste(request: Request, mine: Mine):
    with mine.together(): personal, ratings, tuning, everyone = mine.personal_input(), mine.ratings(), mine.settings()["tuning"], mine.for_everyone()["tuning"]
    learned = request.app.state.engine.rank(make_request({"topics": [], "videos": []}, **personal))["taste"]
    return {"taste": learned, "tuning": tuning, "defaults": {**DEFAULTS, **everyone}, "ratings": [{k: r[k] for k in ("id", "title", "channel", "good", "topic")} for r in ratings]}


@router.get("/export", dependencies=READ)
def export(request: Request, mine: Mine, who: Annotated[Person, Depends(person)]):
    with mine.together():
        shown = [{"id": video, "day": str(datetime.date.fromordinal(day))} for video, day in mine.rows("SELECT video, day FROM shown ORDER BY day, video")]
        everything = {**mine.export(), "shown": shown, "early_access": mine.get_kv("early")}
    return JSONResponse({**everything, "account": accounts.about(request.app.state.database, who)}, headers={"Content-Disposition": f'attachment; filename="deepcut-{time.strftime("%Y-%m-%d")}.json"'})


@router.post("/rate", dependencies=CHANGE)
def rate(mine: Mine, body: Rating): mine.rate(body.id, body.topic, body.good); return OK

@router.post("/save", dependencies=CHANGE)
def save(mine: Mine, body: Mark): mine.save(body.id, body.on); return OK

@router.post("/started", dependencies=CHANGE)
def started(mine: Mine, body: Mark): mine.started(body.id, body.on); return OK

@router.post("/watched", dependencies=CHANGE)
def watched(mine: Mine, body: Mark): mine.watched(body.id, body.on); return OK

@router.post("/shown", dependencies=CHANGE)
def shown(mine: Mine, body: Shown): mine.shown(body.ids, body.at); return OK

@router.post("/tonight", dependencies=CHANGE)
def tonight(mine: Mine, body: Night): mine.keep_night(body.night, [p.model_dump() for p in body.picks]); return OK

@router.post("/path", dependencies=CHANGE)
def keep_path(mine: Mine, body: Path): mine.set_path(body.topic, body.path and body.path.model_dump()); return OK

@router.post("/channel", dependencies=CHANGE)
def channel(mine: Mine, body: Channel): mine.set_channel(body.id, body.rule); return OK

@router.post("/settings", dependencies=CHANGE)
def settings(mine: Mine, body: Settings): return {"settings": mine.save_settings(body.model_dump(exclude_unset=True))}

@router.post("/topics", dependencies=[*CHANGE, Depends(limit("topic"))], status_code=201)
def add_topic(mine: Mine, body: Topic):
    topic = mine.add_topic(body.name)
    return {"topic": {**{k: topic[k] for k in ("id", "name", "group", "custom")}, "count": 0, "at": None}}

@router.delete("/topics/{topic}", dependencies=CHANGE)
def delete_topic(mine: Mine, topic: str): mine.delete_topic(topic); return OK


@router.post("/collect", dependencies=[Depends(limit("collect"))], status_code=202)
def collect(request: Request, mine: Mine, body: Collect):
    known = mine.all_topics()
    ids = [t for t in dict.fromkeys(body.topics) if t in known]
    if not ids: raise Refused(400, "Pick at least one topic to update.")
    return {"collector": request.app.state.collector.ask(ids)}


@router.post("/tastetest", dependencies=HEAVY, status_code=201)
def start_test(request: Request, mine: Mine, body: Start): return TasteTest(mine, request.app.state.engine).start(body.topic)

@router.post("/tastetest/{test}", dependencies=CHANGE)
def finish_test(request: Request, mine: Mine, test: str, body: Answers): return TasteTest(mine, request.app.state.engine).finish(test, body.answers)

@router.get("/tastetest", dependencies=READ)
def tests(request: Request, mine: Mine): return TasteTest(mine, request.app.state.engine).history()


@router.api_route("/{rest:path}", methods=["GET", "POST", "DELETE"], include_in_schema=False)
def nothing(rest: str): raise Refused(404, "There is nothing at this address.")
