"""Who is asking, and everything under /api/account (docs/hosted.md). accounts.py has the database's side of it."""
import dataclasses, re, uuid
from typing import Annotated
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from . import accounts, legal
from .library import Refused
from .limits import KNOWN, limit                # limits.py needs known(), and has to import it inside a function, because this line comes first

# __Host-: a browser takes it only over HTTPS, and never from or for another name, such as a subdomain.
SESSION, CODE = "__Host-deepcut", "__Host-deepcut-code"
SECRET = re.compile(r"[A-Za-z0-9_-]{43}")
BROWSERS = (("Edg", "Edge"), ("OPR/", "Opera"), ("Firefox|FxiOS", "Firefox"), ("Chrome|CriOS", "Chrome"), ("Safari", "Safari"))
SYSTEMS = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Macintosh", "Mac"), ("CrOS", "Chromebook"), ("Linux", "Linux"))


@dataclasses.dataclass(frozen=True)
class Person:
    id: uuid.UUID
    email: str
    session: str                     # the session's id, not its secret


def secret(request, name):
    value = request.cookies.get(name, "")
    return value if SECRET.fullmatch(value) else None

def known(request: Request) -> Person | None:
    """The person, or None. Asks the database once for each request."""
    if not hasattr(request.state, "person"):
        value = secret(request, SESSION)
        found = value and accounts.find(request.app.state.database, value)
        request.state.person = Person(*found) if found else None
    return request.state.person

def person(request: Request) -> Person:
    if who := known(request): return who
    raise Refused(401, "Sign in first.")


def device(request):
    """Enough to recognise one's own devices. The rest of what a browser says about itself isn't kept."""
    agent = request.headers.get("user-agent", "")
    browser, system = (next((name for pattern, name in names if re.search(pattern, agent)), None) for names in (BROWSERS, SYSTEMS))
    return " on ".join(filter(None, (browser, system))) or "Unknown device"

def keep(response, name, value, seconds, samesite): response.set_cookie(name, value, max_age=seconds, path="/", secure=True, httponly=True, samesite=samesite)
def forget(response, name): keep(response, name, "", 0, "lax")


PART = "[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
Email = Annotated[str, Field(max_length=254, pattern=rf"^[A-Za-z0-9.!#$%&'*+/=?^_`{{|}}~-]{{1,64}}@(?:{PART}\.)+{PART}$")]

class Body(BaseModel): model_config = ConfigDict(extra="forbid", strict=True)
class Address(Body): email: Email
class SignIn(Body): email: Email; code: Annotated[str, Field(pattern=r"^[0-9]{8}$")]; agreed: Annotated[str, Field(max_length=40)] | None = None; helps: bool = False


router = APIRouter(prefix="/api/account")
Me = Annotated[Person, Depends(person)]
READ, CHANGE = [Depends(limit("read"))], [Depends(limit("change"))]
OK = {"ok": True}


@router.post("/code", dependencies=[Depends(limit("sign_in"))], status_code=202)
def send_code(request: Request, response: Response, body: Address):
    app = request.app.state
    mail = not app.invited_only or accounts.may_have_code(app.database, body.email)
    if app.limits: app.limits.count_mail(body.email, request.cookies.get(KNOWN, ""), mail)
    keep(response, CODE, accounts.send_code(app.database, body.email, mail), accounts.CODE_LIFE, "strict")
    return {**OK, "invited_only": app.invited_only}                  # the same for everyone, so nobody learns who is invited

@router.post("/session", dependencies=CHANGE, status_code=201)
def sign_in(request: Request, response: Response, body: SignIn):
    try: value, email = accounts.sign_in(request.app.state.database, secret(request, CODE), body.email, body.code, device(request), secret(request, SESSION), body.agreed, request.app.state.invited_only, body.helps)
    except accounts.MustAgree: return JSONResponse({"error": "Agree to the terms first.", "needs": "terms", "version": legal.TERMS}, 409)
    keep(response, SESSION, value, 90 * 86400, "lax")                # the database decides when it is over, which can be sooner
    forget(response, CODE)
    if limits := request.app.state.limits: keep(response, KNOWN, limits.remember(email), 365 * 86400, "strict")        # stays after signing out: limits.py says why
    return {"account": {"email": email}}

@router.get("", dependencies=READ)
def account(request: Request, who: Me): return accounts.about(request.app.state.database, who)

@router.post("/helping", dependencies=CHANGE)
def help_out(request: Request, who: Me):
    accounts.help_out(request.app.state.database, who, True)
    return OK

@router.delete("/helping", dependencies=CHANGE)
def stop_helping(request: Request, who: Me):
    accounts.help_out(request.app.state.database, who, False)
    return OK

@router.delete("/session", dependencies=CHANGE)
def sign_out(request: Request, response: Response, who: Me):
    accounts.sign_out(request.app.state.database, who, who.session)
    forget(response, SESSION)
    return OK

@router.delete("/sessions/{session}", dependencies=CHANGE)
def sign_out_there(request: Request, who: Me, session: uuid.UUID):
    accounts.sign_out(request.app.state.database, who, session)
    return OK

@router.delete("", dependencies=CHANGE)
def delete(request: Request, response: Response, who: Me, body: Address):
    accounts.delete(request.app.state.database, who, body.email)
    forget(response, SESSION)
    forget(response, KNOWN)
    return OK
