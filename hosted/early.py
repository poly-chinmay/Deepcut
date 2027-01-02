"""Early access: the page at /early, where anyone can ask to be let in. support.py has the other side of it: who waits, and letting them in."""
import hashlib, hmac, html, secrets, time
from pathlib import Path
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import Field
from . import accounts, legal
from .api import Body, Id
from .identity import CODE, Email, keep
from .library import Refused
from .limits import limit
from library import clean

HERE = Path(__file__).resolve().parent / "early"
INKS = 7                             # as in app/cards.js
BITS = 18                            # how hard the sum is: a quarter of a million tries, so a second or so for a phone
HOUR = 3600


class Early(Body):
    email: Email; topics: Annotated[list[Id], Field(min_length=1, max_length=100)]; minutes: Literal[10, 15, 20, 30, 45, 60, 90, 120, 180]
    find: Annotated[str, Field(max_length=200)]; adult_and_agreed: Literal[True]
    site: Annotated[str, Field(max_length=200)]                      # nobody sees this field, so only a program fills it in
    answer: Annotated[str, Field(max_length=55)]                     # to the puzzle


router = APIRouter()


# Against programs, without asking another company: each form costs the sender a second of work, which a person doesn't notice. The puzzle is a
# time and a random number with our seal, so nothing is kept until it is answered.

def seal(app, text): return hmac.new(app.early_secret, text.encode(), hashlib.sha256).hexdigest()[:16]

@router.get("/api/early/puzzle", dependencies=[Depends(limit("read"))])
def puzzle(request: Request):
    text = f"{int(time.time())}.{secrets.token_hex(8)}"
    return {"puzzle": f"{text}.{seal(request.app.state, text)}", "bits": BITS}

def check(app, answer):
    found, _, number = answer.partition(":")
    text, _, sealed = found.rpartition(".")
    fits = answer.isascii() and hmac.compare_digest(seal(app, text), sealed) and time.time() - int(text.split(".")[0]) < HOUR
    if not fits or int.from_bytes(hashlib.sha256(answer.encode()).digest()[:4]) >> 32 - BITS or (app.limits and not app.limits.once(found, HOUR)):
        raise Refused(409, "That took too long. Press the button once more.")


@router.post("/api/early", dependencies=[Depends(limit("early")), Depends(limit("early_all"))], status_code=202)
def join(request: Request, response: Response, body: Early):
    app = request.app.state
    known = {t["id"] for t in app.topics}
    topics = [t for t in dict.fromkeys(body.topics) if t in known]
    if not topics: raise Refused(400, "Pick at least one topic.")
    check(app, body.answer)
    if app.limits: app.limits.count_email(body.email)                # so that nobody can have us write to someone again and again
    if body.site: return {"next": "wait"}
    with app.database.transaction() as db: has_room = db.execute("SELECT join_early(%s, %s, %s, %s, %s, %s)", (body.email, topics, body.minutes, clean(body.find, 200), legal.TERMS, app.early_a_day)).fetchone()[0]
    if not has_room: return {"next": "wait"}                         # the worker writes to them when there is room. Both answers are about the day and never about the email
    keep(response, CODE, accounts.send_code(app.database, body.email), accounts.CODE_LIFE, "strict")
    return {"next": "code"}


def page(origin, topics):
    """The page with the topics of today in it, and with its own address, which the preview of a link needs."""
    pills = "".join(f'<button type="button" aria-pressed="false" data-id="{html.escape(t["id"])}" data-ink="{i % INKS}">{html.escape(t["name"])}</button>' for i, t in enumerate(topics))
    return (HERE / "index.html").read_text("utf8").replace("{topics}", pills).replace("{terms}", legal.TERMS).replace("{origin}", html.escape(origin))

@router.api_route("/early", methods=["GET", "HEAD"])
@router.api_route("/early.html", methods=["GET", "HEAD"])
def show(request: Request): return HTMLResponse(request.app.state.early)
