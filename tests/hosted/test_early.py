"""Early access: asking for it at /early, letting people in, and what their new account begins with."""
import hashlib, re, subprocess, time
import psycopg, pytest
from hosted import early, legal, mail, support, worker
from test_accounts import ANN, enter, mails, me                 # noqa: F401, fixtures
from test_accounts_page import HERE, ready, served
from conftest import TOPICS

ASK = {"email": ANN, "topics": [TOPICS[0]["id"]], "minutes": 45, "find": "An oral history", "adult_and_agreed": True, "site": ""}
@pytest.fixture(autouse=True)
def easy(monkeypatch): monkeypatch.setattr(early, "BITS", 4)

def solve(given):
    """What the page's robot.js does."""
    return next(a for a in (f"{given['puzzle']}:{n}" for n in range(10 ** 7)) if int.from_bytes(hashlib.sha256(a.encode()).digest()[:4]) >> 32 - given["bits"] == 0)
def ask(c, **more): return c.post("/api/early", json={"answer": solve(c.get("/api/early/puzzle").json()), **ASK, **more})
def waiting(owner): return owner.execute("SELECT email, find FROM early ORDER BY email").fetchall()
def do(urls, *args): support.main(urls["owner"], args)


def test_the_page(client):
    c = client()
    page = c.get("/early")
    assert page.status_code == 200 and page.text == c.get("/early.html").text and page.headers["cache-control"].startswith("public") and "set-cookie" not in page.headers
    assert all(f'data-id="{t["id"]}"' in page.text for t in TOPICS) and 'content="https://deepcut.test/early/card.png"' in page.text and "{" not in re.sub(r"<script.*", "", page.text)
    for link in set(re.findall(r'(?:href|src)="(/[^"]*)"', page.text)) | {"/early/card.png"}: assert c.get(link).status_code == 200, link
    assert not re.search(r'<script>|style="|\son\w+="', page.text)                # nothing that our own Content-Security-Policy stops

def test_asking(client, owner):
    c = client()
    first = ask(c, find="  One \n line ")
    assert first.status_code == 202 and waiting(owner) == [(ANN, "One line")]
    again = ask(c, email=ANN.upper(), find="Someone else wrote this")
    assert (again.status_code, again.json()) == (202, {"next": "wait"}) and waiting(owner) == [(ANN, "One line")]
    assert ask(c, email="bot@example.com", site="https://spam.example").json() == first.json() and len(waiting(owner)) == 1

@pytest.mark.parametrize("more", [{"email": "no"}, {"topics": []}, {"topics": ["nothing"]}, {"minutes": 7}, {"find": "x" * 201}, {"adult_and_agreed": False}, {"more": 1}])
def test_what_is_refused(client, owner, more): assert ask(client(), **more).status_code == 400 and not waiting(owner)

def test_who_has_an_account_is_not_listed_and_nobody_learns_it(client, enter, owner):
    enter()
    assert ask(client()).json() == {"next": "wait"} and not waiting(owner)

def test_the_list_has_an_end(client, owner):
    owner.execute("INSERT INTO early SELECT 'p' || n || '@example.com', '{}', 10, '', '' FROM generate_series(1, 5000) n")
    assert ask(client()).status_code == 202 and owner.execute("SELECT count(*) FROM early").fetchone()[0] == 5000

def test_the_api_reads_nobody(client, urls, owner):
    ask(client())
    with psycopg.connect(urls["api"]) as db: assert not db.execute("SELECT * FROM arrive_early()").fetchall()
    for role, sql in (("api", "SELECT 1 FROM early"), ("api", "INSERT INTO early VALUES ('x', '{}', 1, '', '')"), ("api", "SELECT 1 FROM early_mails"), ("worker", "SELECT 1 FROM early"), ("worker", "SELECT join_early('a', '{}', 1, '', '', 0)"), ("api", "SELECT let_in_early(5)")):
        with psycopg.connect(urls[role]) as db, pytest.raises(psycopg.errors.InsufficientPrivilege): db.execute(sql)

def test_letting_people_in(client, urls, owner, capsys):
    c = client()
    for n in range(4): ask(c, email=f"p{n}@example.com"); owner.execute("UPDATE early SET at = %s WHERE email = %s", (n, f"p{n}@example.com"))
    do(urls, "early"); assert "4 waiting" in capsys.readouterr().out
    do(urls, "let-in", "2"); do(urls, "let-in", "P3@example.com")
    assert [r[0] for r in owner.execute("SELECT email FROM invited ORDER BY email")] == ["p0@example.com", "p1@example.com", "p3@example.com"]
    found = owner.execute("SELECT payload, expires_at - added_at FROM jobs ORDER BY id").fetchall()
    assert [p["to"] for p, _ in found] == ["p0@example.com", "p1@example.com", "p3@example.com"] and all(s >= 86000 for _, s in found)
    capsys.readouterr(); do(urls, "let-in", "P3@example.com"); assert "Nobody" in capsys.readouterr().out
    assert "https://deepcut.test" in mail.write(**found[0][0], origin="https://deepcut.test")[1]
    do(urls, "forget", "p0@example.com"); assert owner.execute("SELECT count(*) FROM invited WHERE email = 'p0@example.com'").fetchone()[0] == 0

def test_everyone_gets_a_code_until_the_day_is_full(client, enter, mails, owner):
    c = client(); c.app.state.invited_only, c.app.state.early_a_day = True, 3
    def come(email): return ask(c, email=email).json()["next"]
    assert [come(f"{x}@example.com") for x in "aabcd"] == ["code"] * 3 + ["wait"] * 2       # each mail counts, also a second one for the same person
    assert [m["to"] for _, m in mails] == ["a@example.com", "a@example.com", "b@example.com"]
    r = c.post("/api/account/session", json={"email": "b@example.com", "code": mails[-1][1]["values"]["code"], "agreed": legal.TERMS})
    assert r.status_code == 201 and [e for e, _ in waiting(owner)] == ["a@example.com", "c@example.com", "d@example.com"]
    c.post("/api/account/code", json={"email": "b@example.com"}); assert len(mails) == 4              # who has an account gets one on a full day too
    assert come("b@example.com") == "wait" and len(mails) == 4

def test_who_waited_is_let_in_by_the_worker(client, databases, owner):
    c = client(); c.app.state.early_a_day = 0
    for n in range(4): ask(c, email=f"p{n}@example.com"); owner.execute("UPDATE early SET at = %s WHERE email = %s", (n, f"p{n}@example.com"))
    w = worker.Worker(databases["worker"], None, early_a_day=4)
    def written(): w.look_after(); return [r[0] for r in owner.execute("SELECT payload ->> 'to' FROM jobs WHERE payload ->> 'template' = 'welcome' ORDER BY id")]
    assert written() == written() == ["p0@example.com", "p1@example.com"]                       # half of a day's mail
    assert owner.execute("SELECT min(expires_at - added_at) >= 86000 FROM jobs WHERE kind = 'mail'").fetchone()[0]
    owner.execute("UPDATE early_mails SET at = at - 86401")
    assert len(written()) == 4 and owner.execute("SELECT count(*) FROM invited").fetchone()[0] == 4

def test_who_comes_back_on_a_full_day_is_written_to(client, owner):
    c = client(); c.app.state.early_a_day = 1
    assert [ask(c).json()["next"], ask(c).json()["next"]] == ["code", "wait"]
    assert owner.execute("SELECT let_in_at FROM early").fetchone()[0] is None

def test_the_puzzle(client, owner, monkeypatch):
    c = client(); given = c.get("/api/early/puzzle").json(); right = solve(given)
    assert len(given["puzzle"]) + 9 <= 55                                                     # robot.js can't do more
    def status(answer): return ask(c, answer=answer).status_code
    n = next(n for n in range(99) if int.from_bytes(hashlib.sha256(f"{given['puzzle']}:{n}".encode()).digest()[:4]) >> 28)
    for bad in ("", ":", "x.y.z:1", "1.é:1", f"{given['puzzle']}:{n}", "9" + right[1:]): assert status(bad) == 409, bad
    assert status(right) == 202
    now = time.time(); monkeypatch.setattr(early.time, "time", lambda: now + 3700); assert status(right) == 409

def test_mail_is_left_for_codes(client, urls, owner):
    owner.execute("INSERT INTO early SELECT 'p' || n || '@example.com', '{}', 10, '', '' FROM generate_series(1, 40) n")
    with pytest.raises(SystemExit): do(urls, "let-in", "31")
    do(urls, "let-in", "30")
    with pytest.raises(SystemExit): do(urls, "let-in", "1")
    assert owner.execute("SELECT count(*) FROM jobs").fetchone()[0] == 30

def test_the_first_visit_has_their_topics(client, enter, owner):
    ask(client()); ask(client(), email="bob@example.com")
    c = enter()
    assert waiting(owner) == [("bob@example.com", "An oral history")]
    settings = c.get("/api/state").json()["settings"]
    assert settings["picks"] == ASK["topics"] and settings["onboarded"] is True
    assert c.get("/api/export").json()["early_access"]["find"] == "An oral history" and enter("new@example.com").get("/api/export").json()["early_access"] is None

def test_helping_is_a_choice(client, enter, mails):
    c = enter()
    assert me(c)["helps_since"] is None
    assert c.post("/api/account/helping").status_code == 200 and me(c)["helps_since"]
    assert c.delete("/api/account/helping").status_code == 200 and me(c)["helps_since"] is None
    c = client(); c.post("/api/account/code", json={"email": "bob@example.com"})
    c.post("/api/account/session", json={"email": "bob@example.com", "code": mails[-1][1]["values"]["code"], "agreed": legal.TERMS, "helps": True})
    assert me(c)["helps_since"]

def test_the_list_is_swept(urls, owner):
    owner.execute("INSERT INTO early (email, topics, minutes, find, agreed, at) VALUES ('old@example.com', '{}', 10, '', '', unix_now() - 181 * 86400), ('new@example.com', '{}', 10, '', '', unix_now() - 179 * 86400)")
    with psycopg.connect(urls["worker"]) as db: db.execute("SELECT sweep_accounts()")
    assert waiting(owner) == [("new@example.com", "")]


@pytest.mark.skipif(not ready, reason="needs node and playwright")
def test_from_the_form_to_the_feed(urls, filled, owner, tmp_path, monkeypatch):
    with served(urls, tmp_path, monkeypatch, TOPICS, invited_only=True, early_a_day=2) as origin:
        done = subprocess.run(["node", str(HERE / "early.e2e.js"), origin, str(tmp_path)], capture_output=True, text=True, timeout=110)
    assert done.returncode == 0, done.stdout + done.stderr
    assert [r[0] for r in owner.execute("SELECT email FROM people ORDER BY email")] == ["ann@example.com", "bob@example.com"] and waiting(owner) == [("cleo@example.com", "Union select explained")]
