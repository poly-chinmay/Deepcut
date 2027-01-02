"""Limits per person, address and copy, counted in a real Redis.

    docker run -d --name deepcut-redis -p 127.0.0.1:56379:6379 redis:7-alpine
    TEST_REDIS_URL=redis://127.0.0.1:56379/0 TEST_DATABASE_URL=... python -m pytest tests/hosted/test_limits.py
"""
import json, os, threading, time, uuid
import pytest
from hosted import identity
from hosted.db import Busy
from hosted.limits import KNOWN, SIZES, Limits, TooMany, address, email_in, slots

NOWHERE = "redis://127.0.0.1:1/0"


@pytest.fixture
def limits():
    made = Limits(os.environ.get("TEST_REDIS_URL") or pytest.exit("Set TEST_REDIS_URL, as tests/hosted/test_limits.py says.", 2), {**SIZES, "few": (5, 2)})
    made.redis.flushdb()
    return made

def used(limits, name, who, times):
    """How many of these were let through."""
    done = 0
    for _ in range(times):
        try: limits.count(name, who); done += 1
        except TooMany: pass
    return done


# Counting

def test_each_person_has_their_own(limits):
    assert used(limits, "collect", "ann", 10) == 6 and used(limits, "collect", "bob", 1) == 1 and used(limits, "read", "ann", 1) == 1

def test_the_window_slides(limits):
    """At the limit, 5 in 2 seconds on average, without a second burst when a new window begins. And the promised wait is enough."""
    let, began = [], time.time()
    while time.time() - began < 6:
        try: limits.count("few", "ann"); let.append(time.time())
        except TooMany as e: assert 1 <= e.retry_after <= 4
        time.sleep(.01)
    assert all(b - a > .2 for a, b in zip(let, let[5:])) and all(b - a > 1.5 for a, b in zip(let, let[10:])) and 11 <= len(let) <= 20
    with pytest.raises(TooMany) as e: [limits.count("few", "ann") for _ in range(6)]
    time.sleep(e.value.retry_after)
    limits.count("few", "ann")

def test_copies_count_together_and_exactly(limits):
    copies, done = [Limits(os.environ["TEST_REDIS_URL"]) for _ in range(3)], []
    threads = [threading.Thread(target=lambda c=c: done.append(used(c, "heavy", "ann", 15))) for c in copies * 3]
    for t in threads: t.start()
    for t in threads: t.join()
    assert sum(done) == 60

def test_nothing_readable_and_nothing_forever_in_redis(limits):
    limits.count("sign_in_email", "ann@example.com"); limits.count("sign_in", "203.0.113.9")
    keys = [k.decode() for k in limits.redis.keys()]
    assert len(keys) == 2 and not any("ann" in k or "203" in k for k in keys) and all(0 < limits.redis.ttl(k) <= 7200 for k in keys)

def test_without_redis(caplog):
    gone = Limits(NOWHERE)
    began = time.perf_counter()
    for _ in range(200): gone.count("read", "ann")                   # let through, without waiting for Redis each time
    assert time.perf_counter() - began < 1 and len(caplog.records) == 1 and "ann" not in caplog.text
    with pytest.raises(Busy): gone.count("sign_in", "1.2.3.4")
    with pytest.raises(Busy): gone.count("sign_in_email", "a@b.c")

def test_redis_comes_back(limits):
    limits.redis.connection_pool.disconnect()
    limits.out_until = time.monotonic() + .2
    time.sleep(.25)
    assert used(limits, "collect", "ann", 10) == 6


# Who is counted

class Asked:
    def __init__(self, host="10.0.0.9", **headers):
        self.client, self.headers = type("Peer", (), {"host": host}), {k.replace("_", "-"): v for k, v in headers.items()}

@pytest.mark.parametrize("headers, expected", [({}, "10.0.0.9"), ({"x_deepcut_address": "203.0.113.9"}, "203.0.113.9"), ({"x_forwarded_for": "9.9.9.9"}, "10.0.0.9"), ({"x_deepcut_address": "odd"}, "10.0.0.9"),
    ({"x_deepcut_address": "::ffff:203.0.113.9"}, "203.0.113.9"), ({"x_deepcut_address": "2001:db8:1:2:aaaa::1"}, "2001:db8:1:2::/64"), ({"x_deepcut_address": "2001:db8:1:2:bbbb::9"}, "2001:db8:1:2::/64")])
def test_address(headers, expected): assert address(Asked(**headers)) == expected

@pytest.mark.parametrize("body, expected", [(b'{"email": " Ann@Example.com "}', "ann@example.com"), (b'{"email": 5}', None), (b"[1]", None), (b"{", None), (b"\xff", None), (b"", None), (b"5", None), (b"[" * 20000, None)])
def test_email(body, expected): assert email_in(body) == expected


# In the api

@pytest.fixture
def app(client, someone, limits, monkeypatch):
    """A client, and the people it can be signed in as: app.who = ann."""
    ann = someone("ann@example.com")
    c = client(ann)
    c.app.state.limits = limits
    c.who = ann
    monkeypatch.setattr(identity, "known", lambda request: c.who)
    return c

def test_too_many_requests(app, limits, someone):
    limits.sizes = {**SIZES, "read": (3, 60)}
    assert [app.get("/api/find?q=x").status_code for _ in range(4)] == [200, 200, 200, 429]
    r = app.get("/api/state")
    assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 120 and r.json()["error"].endswith(".")
    assert app.post("/api/save", json={"id": "small00", "on": True}).status_code == 200      # changes have a count of their own
    app.who = someone("bob@example.com")
    assert app.get("/api/state").status_code == 200
    app.who = None                                                   # nobody is signed in, so the address counts
    assert [app.get("/api/find?q=x", headers={"X-Deepcut-Address": "203.0.113.9"}).status_code for _ in range(4)][-1] == 429
    assert app.get("/api/find?q=x", headers={"X-Deepcut-Address": "203.0.113.10"}).status_code == 200

def test_sign_in_counts_email_and_address(limits, client):
    from fastapi import Depends
    from hosted.limits import limit
    c = client()
    c.app.state.limits = limits
    c.app.router.routes.insert(0, __import__("fastapi").routing.APIRoute("/api/test/code", lambda: {"ok": True}, methods=["POST"], dependencies=[Depends(limit("sign_in"))]))
    def ask(email, ip): return c.post("/api/test/code", json={"email": email}, headers={"X-Deepcut-Address": ip})
    assert [ask("ann@example.com", f"203.0.113.{n}").status_code for n in range(6)] == [200] * 5 + [429]
    assert ask(" ANN@example.com", "203.0.113.99").status_code == 429
    late = [ask(f"p{n}@example.com", "198.51.100.7") for n in range(21)]
    assert [r.status_code for r in late] == [200] * 20 + [429] and int(late[-1].headers["retry-after"]) > 60 and "later" in late[-1].json()["error"]
    c.app.state.limits = Limits(NOWHERE)
    assert ask("new@example.com", "192.0.2.1").status_code == 503

def test_strangers_cannot_use_up_the_codes_of_someone_who_was_here(limits, client):
    from hosted import accounts, legal
    mine, sent = client(), []
    mine.app.state.limits = limits
    add, accounts.jobs.add = accounts.jobs.add, lambda db, kind, payload, key=None: sent.append(payload["values"]["code"]) or True
    def ask(browser, ip, email="ann@example.com"): return browser.post("/api/account/code", json={"email": email}, headers={"X-Deepcut-Address": ip}).status_code
    try:
        assert ask(mine, "203.0.113.1") == 202
        r = mine.post("/api/account/session", json={"email": "ann@example.com", "code": sent[-1], "agreed": legal.TERMS})
        cookie = next(x for x in r.headers.get_list("set-cookie") if x.startswith(KNOWN))
        assert all(w in cookie for w in ("Secure", "HttpOnly", "SameSite=strict", "Max-Age=31536000")) and "ann" not in cookie
        value = mine.cookies[KNOWN]
        mine.delete("/api/account/session")
        other = client()
        other.app.state.limits = limits
        assert [ask(other, f"198.51.100.{n}") for n in range(6)][-1] == 429                    # a stranger uses up Ann's codes
        assert [ask(mine, "203.0.113.1", e) for e in ["ANN@example.com"] * 6] == [202] * 5 + [429]      # she still gets hers, and not without end
        other.cookies.set(KNOWN, value, domain="deepcut.test", path="/")
        assert [ask(other, f"192.0.2.{n}", "bob@example.com") for n in range(6)][-1] == 429       # it is worth nothing for another email
        for made_up in ("", ".", "x.y", "0" * 32 + "." + "0" * 64, "\u00e9.\u00e9"): assert limits.remembers(made_up, "ann@example.com") is None
    finally: accounts.jobs.add = add

def test_the_early_form_cannot_use_up_the_codes_of_people_with_an_account(limits, client, monkeypatch, owner):
    """The form has mail of its own, and a flood with someone's email doesn't touch the browser that they signed in with."""
    from hosted import early
    from test_early import ask
    monkeypatch.setattr(early, "BITS", 4); monkeypatch.setattr(early.accounts.jobs, "add", lambda *a, **k: True)
    c = client(); c.app.state.limits, c.app.state.early_secret, c.app.state.early_a_day = limits, limits.secret, 3
    limits.sizes = {**SIZES, "sign_in_all_day": (1, 86400)}
    assert [ask(c, email=f"p{n}@example.com").json()["next"] for n in range(5)] == ["code"] * 3 + ["wait"] * 2
    assert [ask(c, email="ann@example.com").status_code for _ in range(6)] == [202] * 5 + [429]
    here = client(); here.app.state.limits = limits; here.cookies.set(KNOWN, limits.remember("ann@example.com"), domain="deepcut.test")
    assert here.post("/api/account/code", json={"email": "ann@example.com"}).status_code == 202
    assert here.post("/api/account/code", json={"email": "new-device@example.com"}).status_code == 202      # the one of the day is still there

def test_a_puzzle_works_once(limits, client, monkeypatch):
    from hosted import early
    from test_early import ask, solve
    monkeypatch.setattr(early, "BITS", 4)
    c = client(); c.app.state.limits = limits; answer = solve(c.get("/api/early/puzzle").json())
    assert [ask(c, answer=answer, email=f"{n}@example.com").status_code for n in (1, 2)] == [202, 409]

def test_all_codes_together_have_a_ceiling(limits, caplog):
    limits.sizes = {**limits.sizes, "sign_in_all": (3, 3600)}
    for n in range(9): limits.count_mail(f"s{n}@example.com", "", False)                          # no mail goes out to these, so they take no one's place
    for n in range(3): limits.count_mail(f"p{n}@example.com", "", True)
    for sent in (True, False):                                                                   # the same answer, so it doesn't say who is invited
        with pytest.raises(TooMany, match="Too many people"): limits.count_mail("p9@example.com", "", sent)
    assert '"too_many_codes": 3' in caplog.text and "example.com" not in caplog.text
    limits.count_mail("ann@example.com", limits.remember("ann@example.com"), True)               # who was here before still gets in

def test_codes_have_a_ceiling_for_a_day(limits, monkeypatch):
    from hosted import limits as module
    limits.sizes = {**limits.sizes, "sign_in_all_day": (2, 86400), "sign_in_email": (100, 3600)}
    for n in range(2): limits.count_mail(f"p{n}@example.com", "", True)
    with pytest.raises(TooMany, match="Too many people"): limits.count_mail("p9@example.com", "", True)
    assert [limits.count_code(f"10.0.0.{n}", "ann@example.com", "") for n in range(15)] and pytest.raises(TooMany, limits.count_code, "10.0.1.1", "ann@example.com", "")
    monkeypatch.setattr(module.config, "address", lambda name: NOWHERE)
    monkeypatch.setenv("CODES_AN_HOUR", "40"); assert module.start().sizes["sign_in_all_day"] == (960, 86400)
    monkeypatch.setenv("CODES_A_DAY", "60"); assert module.start().sizes["sign_in_all_day"] == (60, 86400)

def test_every_call_has_a_limit():
    from hosted.api import router
    for r in (*router.routes, *identity.router.routes):
        if "{rest" not in r.path: assert any("limit" in d.call.__qualname__ for d in r.dependant.dependencies), r.path


# Heavy work

def nobody(host):
    asked = Asked(host)
    asked.state = type("State", (), {"person": None})
    return asked

def test_one_person_never_has_every_slot():
    take, held = slots("heavy"), []
    def go(host):
        gen = take(nobody(host)); next(gen); held.append(gen)
    for _ in range(3): go("203.0.113.1")
    with pytest.raises(Busy): go("203.0.113.1")
    go("203.0.113.2")
    next(held.pop(0), None)
    with pytest.raises(Busy): go("203.0.113.2"); go("203.0.113.1"); go("203.0.113.1")
    while held: next(held.pop(), None)
    for _ in range(3): go("203.0.113.1")                            # everything was given back

def test_topics_of_one_day(app, limits):
    """Every added topic is collected for, also after it was deleted, so adding and deleting must not go on for ever."""
    made = []
    for n in range(12):
        r = app.post("/api/topics", json={"name": f"topic number {n}"})
        made.append(r.status_code)
        if r.status_code == 201: app.delete("/api/topics/" + r.json()["topic"]["id"])
    assert made == [201] * 10 + [429] * 2 and "tomorrow" in r.json()["error"]

def test_an_email_that_cannot_be_written_down(client, limits):
    c = client()
    c.app.state.limits = limits
    assert c.post("/api/account/code", content=rb'{"email": "\ud800@example.com"}', headers={"Content-Type": "application/json"}).status_code == 400

def test_slots():
    take, inside, done = slots("heavy"), [], []
    asked = [nobody(f"203.0.113.{n}") for n in range(10)]           # ten people
    def work():
        gen = take(asked.pop())
        try: next(gen)
        except Busy as e: return done.append(("busy", e.retry_after))
        inside.append(1); time.sleep(.3); done.append(("ok", len(inside))); inside.pop()
        next(gen, None)
    threads = [threading.Thread(target=work) for _ in range(10)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert sum(d[0] == "ok" for d in done) == 6 and [d for d in done if d[0] == "busy"] == [("busy", 2)] * 4 and max(d[1] for d in done if d[0] == "ok") == 4

def test_a_slot_comes_back_after_a_fault(app, monkeypatch):
    def broken(*_, **__): raise RuntimeError
    monkeypatch.setattr(app.app.state.engine, "feeds", broken)
    assert {app.get("/api/feed?topics=alpha").status_code for _ in range(12)} == {500}
    monkeypatch.undo()
    assert app.get("/api/feed?topics=alpha").status_code == 200
