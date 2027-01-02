"""The hosted server: uvicorn --factory hosted.app:start. Keeps nothing between requests, so there can be any number of copies."""
import contextlib, json, logging, secrets, sys, time, traceback
from pathlib import Path
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from . import api, config, early, identity, legal, limits as limiting, receive
from .db import Busy, Database
from .jobs import Collector
from .library import Refused
from .limits import TooMany
from engine import Engine

ROOT = Path(__file__).resolve().parent.parent
ABOUT = ROOT / "hosted" / "about"
MAX_BODY = 20_000
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' https://i.ytimg.com; connect-src 'self'; "
                               "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "Strict-Transport-Security": "max-age=31536000", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "strict-origin-when-cross-origin",
    "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin", "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}
log = logging.getLogger("deepcut")


def sentence(status, text, **headers): return JSONResponse({"error": text}, status, headers)


class Border:
    """What holds for every request before any route sees it: its size, where a change comes from, its headers and one line of log."""
    def __init__(self, app, origin): self.app, self.origin = app, origin

    def refusal(self, scope, headers):
        if scope["method"] in ("GET", "HEAD"): return None
        # A cookie is sent along from anywhere, so a change must also show that it comes from our own page.
        if headers.get(b"x-feed") != b"1" or headers.get(b"origin", self.origin.encode()) != self.origin.encode(): return 403, "Only Deepcut can use this server."
        size = headers.get(b"content-length", b"0")
        if b"transfer-encoding" in headers or not size.isdigit(): return 411, "The request could not be read."
        return (413, "The request is too large.") if int(size) > MAX_BODY else None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http": return await self.app(scope, receive, send)
        began, code, started, headers = time.perf_counter(), 500, False, dict(scope["headers"])
        request_id = headers.get(b"x-request-id", b"").decode("ascii", "ignore")
        if not (8 <= len(request_id) <= 64 and request_id.replace("-", "").isalnum()): request_id = secrets.token_hex(8)
        scope.setdefault("state", {})["request_id"] = request_id

        async def answer(message):
            nonlocal code, started
            if message["type"] == "http.response.start":
                code, started = message["status"], True
                given = {k.lower() for k, _ in message["headers"]}
                private = scope["path"].startswith("/api") or scope["path"] in ("/healthz", "/readyz") or code >= 400
                more = {**HEADERS, "X-Request-Id": request_id, "Cache-Control": "private, no-store" if private else "public, max-age=300, stale-while-revalidate=86400"}
                message["headers"] = [*message["headers"], *((k.lower().encode(), v.encode()) for k, v in more.items() if k.lower().encode() not in given)]
            await send(message)

        try:
            refused = self.refusal(scope, headers)
            await (sentence(*refused) if refused else self.app)(scope, receive, answer)
        except Exception as e:                                       # where it happened, but not its message, which could hold someone's data
            log.error(json.dumps({"id": request_id, "error": type(e).__name__, "at": [f"{Path(f.filename).name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]}))
            if not started: await sentence(500, "Something went wrong in the server.")(scope, receive, answer)
        finally:
            route = getattr(scope.get("route"), "path", "-")         # the pattern, not the address, which could hold what someone looked for
            if not scope["path"].endswith("z"): log.info(json.dumps({"id": request_id, "method": scope["method"], "route": route, "status": code, "ms": round((time.perf_counter() - began) * 1000, 1)}))


def create_app(database, origin, topics, engine=None, static=ROOT / "app", limits=None, library_key="", invited_only=False, early_a_day=0):
    """Without limits nothing is counted. That is for tests: start() always gives them."""
    @contextlib.asynccontextmanager
    async def life(app):
        database.open()
        database.check_walls()
        yield
        database.close()

    app = FastAPI(title="Deepcut", docs_url=None, redoc_url=None, openapi_url=None, lifespan=life)
    app.state.database, app.state.topics, app.state.engine, app.state.collector, app.state.origin = database, topics, engine or Engine(), Collector(database), origin
    app.state.early_a_day, app.state.early_secret = early_a_day, limits.secret if limits else secrets.token_bytes(32)
    app.state.early = early.page(origin, topics)
    app.state.limits, app.state.library_key, app.state.invited_only = limits, library_key, invited_only

    @app.exception_handler(Refused)
    def refused(request, e): return sentence(e.status, str(e))
    @app.exception_handler(Busy)
    def busy(request, e): return sentence(503, str(e), **{"Retry-After": str(e.retry_after)})
    @app.exception_handler(TooMany)
    def too_many(request, e): return sentence(429, str(e), **{"Retry-After": str(e.retry_after)})
    @app.exception_handler(RequestValidationError)
    def not_valid(request, e): return sentence(400, "The request could not be read.")
    @app.exception_handler(HTTPException)
    def http(request, e): return sentence(e.status_code, "There is nothing at this address." if e.status_code == 404 else "This request isn't supported.")
    @app.get("/healthz")
    def healthz(): return {"ok": True}
    @app.get("/readyz")
    def readyz(): return {"ok": True} if database.ready() else sentence(503, "Not ready.", **{"Retry-After": "2"})

    app.include_router(identity.router)                              # before api.router, which answers everything else under /api
    app.include_router(receive.router)
    app.include_router(early.router)
    app.include_router(api.router)
    @app.api_route("/about.html", methods=["GET", "HEAD"])           # says what Deepcut does, to anyone
    def about(): return FileResponse(ABOUT / "index.html")
    app.mount("/about", StaticFiles(directory=ABOUT))
    app.mount("/early", StaticFiles(directory=early.HERE))
    app.mount("/legal", StaticFiles(directory=legal.PAGES))
    app.mount("/", StaticFiles(directory=static, html=True))
    app.add_middleware(Border, origin=origin)
    return app


def start():
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(message)s")
    legal.check(config.origin())
    return create_app(Database(config.address("DATABASE_URL"), config.number("DB_CONNECTIONS", 5, 1, 100)), config.origin(), json.loads((ROOT / "server" / "topics.json").read_text("utf8")), limits=limiting.start(), library_key=config.fingerprint("LIBRARY_FINGERPRINT"), invited_only=config.invited_only(), early_a_day=config.number("EARLY_A_DAY", 0, 0, 5000))
