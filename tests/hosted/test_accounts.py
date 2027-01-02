"""Signing in with an emailed code, sessions, the walls around accounts, export and deletion."""
import json, threading, time, uuid
import psycopg, pytest
from psycopg.conninfo import make_conninfo
from hosted import accounts, legal, support
from hosted.db import PERSONAL, Busy, Database
from hosted.identity import CODE, SESSION, Person
from hosted.library import Library
from hosted.migrate import migrate
from conftest import ORIGIN, SECRET, TOPICS
from test_base import use_everything

ANN = "ann@example.com"
DAY = 86400
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"


@pytest.fixture
def mails(monkeypatch):
    """What the jobs part is asked to send."""
    sent = []
    def add(db, kind, payload, key=None): sent.append((kind, payload)); return True
    monkeypatch.setattr(accounts.jobs, "add", add)
    return sent

@pytest.fixture
def enter(client, mails):
    """enter(email) -> a new browser that is signed in."""
    def make(email=ANN, browser=None, **headers):
        c = browser or client()
        c.headers.update(headers)
        assert c.post("/api/account/code", json={"email": email}).status_code == 202
        r = c.post("/api/account/session", json={"email": email, "code": mails[-1][1]["values"]["code"], "agreed": legal.TERMS})
        assert r.status_code == 201, r.text
        return c
    return make

def wrong(code): return f"{(int(code) + 1) % 10 ** 8:08}"
def me(c): return c.get("/api/account").json()


# Signing in

def test_signing_in(client, mails, owner):
    c = client()
    r = c.post("/api/account/code", json={"email": ANN})
    assert (r.status_code, r.json()) == (202, {"ok": True, "invited_only": False})
    (kind, mail), = mails
    code = mail["values"]["code"]
    assert (kind, mail["to"], mail["template"]) == ("mail", ANN, "code_first") and len(code) == 8 and code.isdigit()
    assert c.get("/api/state").status_code == 401 and owner.execute("SELECT count(*) FROM people").fetchone() == (0,)      # asking makes no account
    r = c.post("/api/account/session", json={"email": "Ann@Example.com", "code": code, "agreed": legal.TERMS}, headers={"User-Agent": MAC})
    assert r.status_code == 201 and r.json() == {"account": {"email": "Ann@Example.com"}}
    cookie = next(x for x in r.headers.get_list("set-cookie") if x.startswith(SESSION + "="))
    for needed in ("Secure", "HttpOnly", "SameSite=lax", "Path=/"): assert needed in cookie
    assert "Domain" not in cookie and CODE not in c.cookies
    assert c.get("/api/state").json()["account"] == {"email": "Ann@Example.com"}
    (session,) = me(c)["sessions"]
    assert session["device"] == "Chrome on Mac" and session["current"] and abs(session["started_at"] - time.time()) < 5

def test_the_answer_does_not_tell_who_has_an_account(client, enter, mails):
    enter(ANN)
    known, unknown = (client().post("/api/account/code", json={"email": e}) for e in (ANN, "new@example.com"))
    assert (known.status_code, known.content) == (unknown.status_code, unknown.content)
    assert [k for k in known.headers if k != "x-request-id"] == [k for k in unknown.headers if k != "x-request-id"]
    assert [(m["to"], m["template"]) for _, m in mails[-2:]] == [(ANN, "code"), ("new@example.com", "code_first")]      # a welcome only once, and only the mail shows it

def test_the_same_account_again(enter, owner):
    a, b = enter("ann@example.com"), enter("ANN@example.com")
    assert me(a)["email"] == me(b)["email"] == ANN and len(me(a)["sessions"]) == 2 and owner.execute("SELECT count(*) FROM people").fetchone() == (1,)

def test_a_code_works_once(enter, mails):
    c = enter()
    r = c.post("/api/account/session", json={"email": ANN, "code": mails[-1][1]["values"]["code"]})
    assert r.status_code == 400 and "no longer" in r.json()["error"]

def test_five_tries(client, mails):
    c = client()
    c.post("/api/account/code", json={"email": ANN})
    code = mails[-1][1]["values"]["code"]
    for _ in range(5): assert "not the code" in c.post("/api/account/session", json={"email": ANN, "code": wrong(code)}).json()["error"]
    r = c.post("/api/account/session", json={"email": ANN, "code": code})
    assert r.status_code == 400 and "no longer" in r.json()["error"]

def test_guessing_at_once_gives_no_more_tries(filled, mails):
    browser = accounts.send_code(filled["api"], ANN)
    code, answers = mails[-1][1]["values"]["code"], []
    def guess():
        try: accounts.sign_in(filled["api"], browser, ANN, wrong(code), "x")
        except Exception as e: answers.append(str(e))
    crowd = [threading.Thread(target=guess) for _ in range(12)]
    for t in crowd: t.start()
    for t in crowd: t.join()
    assert sum("not the code" in a for a in answers) == 5 and len(answers) == 12

def test_the_right_code_twice_at_once_gives_one_session(filled, mails, owner):
    browser = accounts.send_code(filled["api"], ANN)
    code, got = mails[-1][1]["values"]["code"], []
    def go():
        try: got.append(accounts.sign_in(filled["api"], browser, ANN, code, "x", agreed=legal.TERMS))
        except accounts.Refused: pass
    crowd = [threading.Thread(target=go) for _ in range(4)]
    for t in crowd: t.start()
    for t in crowd: t.join()
    assert len(got) == 1 and owner.execute("SELECT count(*) FROM sessions").fetchone() == (1,)

def test_a_code_belongs_to_its_email_browser_and_time(client, mails, owner):
    c, other = client(), client()
    c.post("/api/account/code", json={"email": ANN})
    code = mails[-1][1]["values"]["code"]
    assert other.post("/api/account/session", json={"email": ANN, "code": code}).status_code == 400
    assert c.post("/api/account/session", json={"email": "bob@example.com", "code": code}).status_code == 400
    owner.execute("UPDATE codes SET expires_at = expires_at - 600")
    assert "no longer" in c.post("/api/account/session", json={"email": ANN, "code": code}).json()["error"]

def test_no_mail_no_code(client, monkeypatch, owner):
    def full(*_): raise Busy(7)
    monkeypatch.setattr(accounts.jobs, "add", full)
    r = client().post("/api/account/code", json={"email": ANN})
    assert r.status_code == 503 and r.headers["retry-after"] == "7" and "set-cookie" not in r.headers
    assert owner.execute("SELECT count(*) FROM codes").fetchone() == (0,)

@pytest.mark.parametrize("email", ["", "ann", "ann@", "@example.com", "ann@localhost", "ann@example.com\n", "ann@example.com\r\nBcc: bob@example.com", "Ann <ann@example.com>", "a@b.com,c@d.com", "a b@example.com", "ann@exa_mple.com", "ann@-x.com", "ann@example..com",
    "änn@example.com", "a" * 65 + "@example.com", "a@" + "b" * 250 + ".com", 5, None, ["ann@example.com"]])
def test_what_is_no_email(client, mails, email):
    assert client().post("/api/account/code", json={"email": email}).status_code == 400 and not mails

@pytest.mark.parametrize("code", ["1234567", "123456789", "1234567a", 12345678, "１２３４５６７８", "12345678\n", None])
def test_what_is_no_code(client, mails, code):
    c = client()
    c.post("/api/account/code", json={"email": ANN})
    assert c.post("/api/account/session", json={"email": ANN, "code": code}).json() == {"error": "The request could not be read."}

def test_only_our_own_page_may_sign_in_or_out(enter):
    c = enter()
    for method, path in (("POST", "/code"), ("POST", "/session"), ("DELETE", "/session"), ("DELETE", "")):
        assert c.request(method, "/api/account" + path, json={"email": ANN}, headers={"Origin": "https://evil.test"}).status_code == 403
    assert me(c)["email"] == ANN


# Agreeing to the terms

def start(c, mails, email=ANN):
    c.post("/api/account/code", json={"email": email})
    return {"email": email, "code": mails[-1][1]["values"]["code"]}

def test_nothing_is_made_before_agreeing(client, mails, owner):
    c = client()
    right = start(c, mails)
    wrong_code = c.post("/api/account/session", json={**right, "code": wrong(right["code"])})
    assert wrong_code.status_code == 400 and "needs" not in wrong_code.json()          # says nothing about the account to who only guesses
    for more in ({}, {"agreed": "2001-01-01"}, {"agreed": None}) * 3:                     # more often than there are tries
        r = c.post("/api/account/session", json={**right, **more})
        assert r.status_code == 409 and (r.json()["needs"], r.json()["version"]) == ("terms", legal.TERMS) and "set-cookie" not in r.headers
    assert owner.execute("SELECT (SELECT count(*) FROM people) + (SELECT count(*) FROM sessions)").fetchone() == (0,)
    assert c.post("/api/account/session", json={**right, "agreed": legal.TERMS}).status_code == 201 and me(c)["agreed"]["terms"] == legal.TERMS

def test_agreeing_again_only_when_the_terms_change(enter, client, mails, monkeypatch, owner):
    old = enter()
    owner.execute("UPDATE people SET agreed_at = 1")
    assert client().post("/api/account/session", json=start(client(), mails)).status_code == 400        # not the browser that asked
    c = client()
    assert c.post("/api/account/session", json=start(c, mails)).status_code == 201
    enter()
    assert me(c)["agreed"]["at"] == 1                                # the first time counts
    monkeypatch.setattr(legal, "TERMS", "2028-01-01")
    d = client()
    right = start(d, mails)
    assert d.post("/api/account/session", json=right).status_code == 409
    assert d.post("/api/account/session", json={**right, "agreed": "2028-01-01"}).status_code == 201 and me(d)["agreed"]["terms"] == "2028-01-01"

def test_deleting_does_not_ask_to_agree_first(enter, mails, monkeypatch, owner):
    c, bob = enter(), enter("bob@example.com")
    monkeypatch.setattr(legal, "TERMS", "2028-01-01")
    owner.execute("UPDATE sessions SET started_at = started_at - 700")
    assert bob.post("/api/account/session", json=start(bob, mails)).status_code == 409                # signed in, but as someone else
    assert c.post("/api/account/session", json=start(c, mails)).status_code == 201
    assert c.request("DELETE", "/api/account", json={"email": ANN}).status_code == 200


# Sessions

def test_the_database_holds_no_secret(enter, client, mails, owner):
    c = enter()
    client().post("/api/account/code", json={"email": "bob@example.com"})
    everything = str(owner.execute("SELECT * FROM sessions").fetchall() + owner.execute("SELECT * FROM codes").fetchall())
    for secret in (c.cookies[SESSION], mails[-1][1]["values"]["code"], "bob@example.com"): assert secret not in everything

def test_signing_in_again_replaces_the_session(enter):
    c = enter()
    old, before = c.cookies[SESSION], me(c)["sessions"]
    enter(browser=c)
    assert c.cookies[SESSION] != old and len(me(c)["sessions"]) == 1 and me(c)["sessions"][0]["id"] != before[0]["id"]
    c.cookies.clear()
    assert c.get("/api/account", headers={"Cookie": f"{SESSION}={old}"}).status_code == 401

@pytest.mark.parametrize("started, seen, good", [(0, 0, True), (80, 29, True), (80, 31, False), (91, 0, False)])
def test_how_long_a_session_lasts(enter, owner, started, seen, good):
    c = enter()
    owner.execute("UPDATE sessions SET started_at = started_at - %s, seen_at = seen_at - %s", (started * DAY, seen * DAY))
    assert c.get("/api/state").status_code == (200 if good else 401)

def test_using_it_keeps_it(enter, owner):
    c = enter()
    def seen(): return owner.execute("SELECT s.seen_at, p.seen_at FROM sessions s JOIN people p ON p.id = s.person").fetchone()
    owner.execute("UPDATE sessions SET seen_at = seen_at - 100")
    before = seen(); c.get("/api/state")
    assert seen() == before                                          # not written down at every request
    owner.execute("UPDATE sessions SET seen_at = seen_at - 1000"); owner.execute("UPDATE people SET seen_at = 0")
    c.get("/api/state")
    assert all(abs(t - time.time()) < 5 for t in seen())

def test_signing_out_here_and_there(enter):
    a, b = enter(), enter()
    theirs = next(s["id"] for s in me(a)["sessions"] if not s["current"])
    assert a.delete("/api/account/sessions/" + theirs).json() == {"ok": True}
    assert b.get("/api/state").status_code == 401 and len(me(a)["sessions"]) == 1
    assert a.delete("/api/account/sessions/" + theirs).status_code == 404
    old = a.cookies[SESSION]
    assert a.delete("/api/account/session").json() == {"ok": True} and SESSION not in a.cookies
    assert a.get("/api/account", headers={"Cookie": f"{SESSION}={old}"}).status_code == 401

def test_nobody_signs_out_someone_else(enter):
    ann, bob = enter(), enter("bob@example.com")
    assert bob.delete("/api/account/sessions/" + me(ann)["sessions"][0]["id"]).status_code == 404
    assert bob.delete("/api/account/sessions/x").status_code == 400 and me(ann)["email"] == ANN

def test_no_endless_list_of_sessions(enter, monkeypatch, owner):
    monkeypatch.setattr(accounts, "MOST", 2)
    first = enter()
    owner.execute("UPDATE sessions SET seen_at = seen_at - 100")
    enter(); enter("bob@example.com")
    last = enter()
    assert first.get("/api/state").status_code == 401 and len(me(last)["sessions"]) == 2 and owner.execute("SELECT count(*) FROM sessions").fetchone() == (3,)

@pytest.mark.parametrize("value", ["", "x", "a" * 43, "a" * 44, "'; DROP TABLE people;--", "a" * 5000])
def test_odd_cookies(client, value):
    assert client().get("/api/state", headers={"Cookie": f"{SESSION}={value}"}).status_code == 401

@pytest.mark.parametrize("agent, name", [(MAC, "Chrome on Mac"), ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Mobile/15E148 Safari/604.1", "Safari on iPhone"),
    ("Mozilla/5.0 (Windows NT 10.0) Chrome/143.0 Safari/537.36 Edg/143.0", "Edge on Windows"), ("<script>", "Unknown device"), ("", "Unknown device")])
def test_devices(enter, agent, name): assert me(enter(**{"User-Agent": agent}))["sessions"][0]["device"] == name


# Walls

def test_the_database_keeps_accounts_apart(enter, urls):
    """Even a statement that forgets to ask whose rows it wants."""
    enter(); enter("bob@example.com")
    with psycopg.connect(urls["api"]) as db:
        for table in ("people", "sessions", "codes"): assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        db.execute("SELECT set_config('app.email', %s, false)", (ANN,))
        ann = db.execute("SELECT id, email FROM people").fetchall()
        assert [e for _, e in ann] == [ANN]
        db.execute("SELECT set_config('app.email', '', false), set_config('app.person', %s, false)", (str(ann[0][0]),))
        assert db.execute("SELECT count(*) FROM people").fetchone() == db.execute("SELECT count(*) FROM sessions").fetchone() == (1,)
        db.execute("DELETE FROM people")
        assert db.execute("UPDATE sessions SET seen_at = 0").rowcount == 0
        db.rollback()

def test_what_the_worker_may(enter, client, urls, owner):
    c = enter(); enter("bob@example.com"); client().post("/api/account/code", json={"email": ANN})
    owner.execute("UPDATE sessions SET seen_at = seen_at - %s WHERE person = (SELECT id FROM people WHERE email = %s)", (31 * DAY, ANN))
    with psycopg.connect(urls["worker"], autocommit=True) as db:
        for table in ("people", "sessions", "codes"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege): db.execute(f"SELECT 1 FROM {table}")
        assert db.execute("SELECT sweep_accounts()").fetchone() == (1,)
        owner.execute("UPDATE codes SET expires_at = expires_at - 600")
        assert db.execute("SELECT sweep_accounts()").fetchone() == (1,) and db.execute("SELECT sweep_accounts()").fetchone() == (0,)
    assert owner.execute("SELECT count(*) FROM people").fetchone() == (2,) and c.get("/api/state").status_code == 401
    with psycopg.connect(urls["api"]) as db, pytest.raises(psycopg.errors.InsufficientPrivilege): db.execute("SELECT sweep_accounts()")

def test_it_works_for_an_owner_who_is_not_a_superuser(urls, mails):
    """As in the cloud. There, row level security holds for the owner too, also while sweeping and deleting."""
    name = f"deepcut_plain_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(urls["owner"], autocommit=True) as db:
        db.execute(f"CREATE ROLE {name} LOGIN CREATEROLE PASSWORD '{SECRET}'")
        db.execute(f"GRANT deepcut_api, deepcut_worker TO {name} WITH ADMIN OPTION")
        db.execute(f"CREATE DATABASE {name} OWNER {name}")
    try:
        plain, api, worker = (make_conninfo(urls["owner"], dbname=name, user=u, password=SECRET) for u in (name, "deepcut_api", "deepcut_worker"))
        migrate(plain, {"deepcut_api": SECRET, "deepcut_worker": SECRET})
        database = Database(api); database.open()
        try:
            who = {}
            for email in (ANN, "bob@example.com"):
                browser = accounts.send_code(database, email)
                secret, _ = accounts.sign_in(database, browser, email, mails[-1][1]["values"]["code"], "x", agreed=legal.TERMS)
                who[email] = Person(*accounts.find(database, secret))
                Library(database, who[email].id, TOPICS).save_settings({"length": "long"})
            accounts.delete(database, who[ANN], ANN)
            with database.transaction(who[ANN].id) as db: assert db.execute("SELECT count(*) FROM personal_kv").fetchone() == (0,)
            with database.transaction(who["bob@example.com"].id) as db:
                assert db.execute("SELECT count(*) FROM personal_kv").fetchone() == (1,)
                db.execute("UPDATE sessions SET seen_at = 0")
        finally: database.close()
        with psycopg.connect(worker, autocommit=True) as db: assert db.execute("SELECT sweep_accounts()").fetchone() == (1,)
        support.main(plain, ["invite", "carol@example.com"]); support.main(plain, ["uninvite", "carol@example.com"])
        support.main(plain, ["erase-again", str(who["bob@example.com"].id)])
        with psycopg.connect(plain) as db: assert db.execute("SELECT count(*) FROM erased").fetchone() == (2,) and db.execute("SELECT count(*) FROM personal_kv").fetchone() == (0,)
    finally:
        with psycopg.connect(urls["owner"], autocommit=True) as db:
            db.execute(f"DROP DATABASE {name} WITH (FORCE)")
            db.execute(f"DROP OWNED BY {name}"); db.execute(f"DROP ROLE {name}")


# One's own data

def person_id(owner, email=ANN): return owner.execute("SELECT id FROM people WHERE email = %s", (email,)).fetchone()[0]

def fill(c, owner):
    library = Library(c.app.state.database, person_id(owner), TOPICS)
    use_everything(library)
    return library

def test_the_export_has_everything(enter, owner):
    c = enter()
    library = fill(c, owner)
    library.keep_night("2027-01-01", [{"id": "small06", "topic": "alpha", "reasons": ["Small"], "catch": None}])
    for table in PERSONAL: assert owner.execute(f"SELECT count(*) FROM {table}").fetchone()[0], table      # so nothing below is empty by chance
    r = c.get("/api/export")
    data = r.json()
    for part in ("settings", "topics", "ratings", "saved", "watched", "started", "shown", "channels", "nights", "paths", "tastetests"): assert data[part], part
    assert data["shown"][0]["id"] == "small04" and data["shown"][0]["day"] == time.strftime("%Y-%m-%d", time.gmtime())
    assert data["account"]["agreed"]["terms"] == legal.TERMS and abs(data["account"]["agreed"]["at"] - time.time()) < 9
    assert data["account"]["email"] == ANN and data["account"]["sessions"][0]["device"]
    assert c.cookies[SESSION] not in r.text

def test_deleting_an_account(enter, owner):
    ann, phone, bob = enter(), enter(), enter("bob@example.com")
    fill(ann, owner)
    person = str(person_id(owner))
    assert ann.request("DELETE", "/api/account", json={"email": "bob@example.com"}).status_code == 400 and me(ann)["email"] == ANN
    assert ann.request("DELETE", "/api/account", json={"email": "ANN@example.com"}).json() == {"ok": True}
    assert SESSION not in ann.cookies and phone.get("/api/state").status_code == 401 and me(bob)["email"] == "bob@example.com"
    for table, in owner.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename != 'erased'").fetchall():
        for row in owner.execute(f"SELECT t::text FROM {table} t").fetchall(): assert person not in row[0] and ANN not in row[0], table
    fresh = enter()
    assert fresh.get("/api/export").json()["ratings"] == []          # the same email starts again with nothing

def test_deleting_needs_a_fresh_sign_in(enter, owner):
    c = enter()
    owner.execute("UPDATE sessions SET started_at = started_at - 601")
    assert c.request("DELETE", "/api/account", json={"email": ANN}).status_code == 403
    enter(browser=c)
    assert c.request("DELETE", "/api/account", json={"email": ANN}).status_code == 200

def test_every_personal_table_goes_with_its_person(owner):
    """A table that someone adds later must follow too, and must have a wall."""
    tables = {r[0] for r in owner.execute("SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' AND column_name = 'person'")}
    follows = {r[0] for r in owner.execute("SELECT conrelid::regclass::text FROM pg_constraint WHERE contype = 'f' AND confrelid = 'people'::regclass AND confdeltype = 'c'")}
    walled = {r[0] for r in owner.execute("SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity")}
    assert tables == follows == {*PERSONAL, "sessions"} and {*tables, "people", "codes"} <= walled

def test_logs_hold_no_email_code_or_session(enter, mails, caplog):
    with caplog.at_level("INFO", "deepcut"):
        c = enter()
        c.request("DELETE", "/api/account/sessions/" + me(c)["sessions"][0]["id"])
    lines = [json.loads(r.message) for r in caplog.records if r.name == "deepcut"]
    assert "/api/account/sessions/{session}" in [x["route"] for x in lines]
    for word in (ANN, mails[-1][1]["values"]["code"], c.cookies.get(SESSION) or "-----"): assert word not in json.dumps(lines)
