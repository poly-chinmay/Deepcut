"""The queue, the worker, mail and the shared collector. Nothing here reaches YouTube or a real mail server."""
import json, re, socketserver, threading, time
from email import message_from_string, policy
import psycopg, pytest
import test_collect
from hosted import config, jobs, mail, worker
from hosted.db import Busy
from hosted.library import Library
from hosted.worker import Collecting, Lost, Worker
from conftest import TOPICS

CODE = {"to": "ann@example.com", "template": "code", "values": {"code": "12345678"}}


@pytest.fixture
def add(databases):
    def one(kind="mail", payload=CODE, key=None):
        with databases["api"].transaction() as db: return jobs.add(db, kind, payload, key)
    return one

@pytest.fixture
def take(databases):
    def some(kind="mail", n=1):
        with databases["worker"].transaction() as db: return jobs.take(db, kind, n)
    return some

@pytest.fixture
def ask(databases):
    """ask(function of jobs, ...) as the worker."""
    def call(what, *about):
        with databases["worker"].transaction() as db: return what(db, *about)
    return call

@pytest.fixture
def later(owner):
    """later(seconds): as if that much time had passed for the jobs and leases."""
    def pass_(seconds):
        owner.execute("UPDATE jobs SET added_at = added_at - %s, due_at = due_at - %s, expires_at = expires_at - %s", (seconds,) * 3)
        owner.execute("UPDATE leases SET until = until - %s", (seconds,))
    return pass_

def rows(owner): return owner.execute("SELECT kind, state, payload, tries_left, error FROM jobs ORDER BY id").fetchall()


# The queue

def test_a_job_is_saved_with_what_caused_it_or_not_at_all(databases, owner):
    with pytest.raises(RuntimeError), databases["api"].transaction() as db:
        jobs.add(db, "mail", CODE)
        raise RuntimeError
    assert rows(owner) == []

def test_the_same_waits_only_once(add, take, owner):
    assert add("collect", {"topics": ["alpha"]}, "alpha") and not add("collect", {"topics": ["alpha"]}, "alpha") and add("collect", {"topics": ["beta"]}, "beta")
    assert add() and add()                                           # without a key each counts
    take("collect", 9)
    assert add("collect", {"topics": ["alpha"]}, "alpha")            # asked during the work: needs to be done again
    assert len(rows(owner)) == 5

def test_each_job_goes_to_one_worker(add, take, ask, databases, owner):
    with databases["api"].transaction() as db: jobs.add_all(db, "mail", [CODE] * 300)
    got, start = [], threading.Barrier(5)
    def work():
        start.wait()
        while found := take(n=7):
            got.extend(j.id for j in found)
            for j in found: ask(jobs.finish, j)
    threads = [threading.Thread(target=work) for _ in range(5)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert len(got) == len(set(got)) == 300 and rows(owner) == []

def test_full_is_a_clear_no_and_leaves_room_for_other_kinds(add, take, ask, owner, client, someone, monkeypatch):
    monkeypatch.setitem(jobs.KINDS, "collect", jobs.Kind(2, 3, 30, 60, 1000))
    assert add("collect", {"topics": ["a"]}, "a") and add("collect", {"topics": ["b"]}, "b")
    with pytest.raises(Busy) as e: add("collect", {"topics": ["c"]}, "c")
    assert e.value.retry_after == 30 and add()
    c = client(someone("ann@example.com"))
    r = c.post("/api/collect", json={"topics": ["alpha"]})
    assert r.status_code == 503 and r.headers["retry-after"] == "30" and r.json()["error"]
    ask(jobs.finish, take("collect")[0])
    assert c.post("/api/collect", json={"topics": ["alpha"]}).status_code == 202

def test_together_the_kinds_have_10000_places(): assert sum(k.most for k in jobs.KINDS.values()) == 10_000

def test_a_mistake_shows_when_the_job_is_added(add, owner):
    for bad in ({"to": "a@x.com, b@x.com"}, {"to": "a@x.com\nBcc: b@x.com"}, {"to": "nobody"}, {"template": "other"}, {"values": {}}, {"values": {"code": 5}}):
        with pytest.raises(ValueError): add(payload={**CODE, **bad})
    assert rows(owner) == []

def test_the_api_can_not_read_what_is_in_a_job(add, urls):
    add()
    with psycopg.connect(urls["api"], autocommit=True) as db:
        for sql in ("SELECT payload FROM jobs", "SELECT * FROM jobs", "DELETE FROM jobs", "UPDATE jobs SET state = 'failed'", "INSERT INTO jobs (kind, payload, expires_at, tries_left) VALUES ('mail', '{}', 1, 1) RETURNING payload", "SELECT * FROM leases"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege): db.execute(sql)

def test_trying_again_waits_longer_each_time_and_ends(add, take, ask, later, owner):
    add()
    waits = []
    for _ in range(jobs.KINDS["mail"].tries):
        job = take()[0]
        assert take() == []
        waits.append(ask(jobs.fail, job, "Broken"))
        later(200)
        owner.execute("UPDATE jobs SET expires_at = expires_at + 200, added_at = added_at + 200")       # only the waiting is over
    assert waits[-1] is None and all(4 * 3 ** n <= w <= 6 * 3 ** n for n, w in enumerate(waits[:-1])) and sum(waits[:-1]) < 600
    assert rows(owner) == [("mail", "failed", {}, 0, "Broken")] and take() == []

def test_a_second_ask_replaces_one_that_failed(add, take, ask, owner):
    add("collect", {"topics": ["alpha"]}, "alpha")
    job = take("collect")[0]
    add("collect", {"topics": ["alpha"]}, "alpha")
    ask(jobs.fail, job, "Broken")
    assert [r[1] for r in rows(owner)] == ["waiting"]

def test_a_dead_worker_loses_its_job_to_another(add, take, ask, later, owner):
    add()
    first = take()[0]
    later(jobs.KINDS["mail"].lease + 1)
    second = take()[0]
    assert second.id == first.id and second.tries_left == first.tries_left - 1
    assert not ask(jobs.finish, first) and rows(owner)               # the first one wakes up again, and may not end it
    ask(jobs.fail, first, "Late")
    assert rows(owner)[0][1] == "running" and ask(jobs.finish, second) and rows(owner) == []

def test_a_job_that_kills_every_worker_ends(add, take, ask, later, owner):
    add("sweep", {})
    for _ in range(3): assert take("sweep"); ask(jobs.tidy); later(601)
    assert take("sweep") == [] and ask(jobs.tidy) == 1
    assert rows(owner) == [("sweep", "failed", {}, 0, "WorkerDied")]

def test_a_late_code_is_not_sent_and_its_address_is_gone(add, take, ask, later, owner):
    add(); later(601)
    assert take() == [] and ask(jobs.tidy) == 1
    assert rows(owner) == [("mail", "failed", {}, 5, "Expired")]
    later(jobs.KEEP_FAILED)
    assert ask(jobs.forget_failed) == 1 and rows(owner) == []


# The worker

def test_jobs_are_done_and_trouble_is_survived(databases, add, later, owner, caplog):
    sent, broken = [], [True]
    def send(job_id, **mail):
        if broken: broken.pop(); raise OSError("ann@example.com could not be reached")
        sent.append((job_id, mail))
    w = Worker(databases["worker"], send)
    add()
    with caplog.at_level("INFO", "deepcut.worker"):
        assert w.one() and not w.one() and not sent                  # the second try comes later
        later(10)
        assert w.one() and sent[0][1] == CODE and rows(owner) == []
    assert "ann@" not in caplog.text and "12345678" not in caplog.text and "OSError" in caplog.text

def test_some_trouble_is_not_worth_another_try(databases, add, owner):
    def send(*_, **__): raise mail.GiveUp from ValueError("no such address")
    add(); Worker(databases["worker"], send).one()
    assert rows(owner) == [("mail", "failed", {}, 4, "ValueError")]

def test_one_sweep_an_hour_however_many_workers(databases, later, owner, caplog):
    workers = [Worker(databases["worker"], None) for _ in range(3)]
    with caplog.at_level("INFO", "deepcut.worker"):
        for w in workers: w.look_after()
    said = json.loads(caplog.messages[-1]); age = said["oldest_job_s"]         # a slow computer may need a second or more
    assert 0 <= age < 30 and said == {"jobs_waiting": 1, "oldest_job_s": age, "by_kind": {"sweep": {"waiting": 1, "oldest": age}}}
    assert [r[0] for r in rows(owner)] == ["sweep"]
    assert workers[1].one() and rows(owner) == []
    for w in workers: w.look_after()
    assert rows(owner) == []
    later(3601); workers[2].look_after()
    assert len(rows(owner)) == 1

def test_the_sweep_uses_the_accounts_part_without_seeing_it(databases, owner, caplog):
    made = not owner.execute("SELECT to_regprocedure('public.sweep_accounts()') IS NOT NULL").fetchone()[0]
    if made: owner.execute("CREATE FUNCTION sweep_accounts() RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS 'SELECT count(*) FROM people'")
    try:
        with caplog.at_level("INFO", "deepcut.worker"): Worker(databases["worker"], None).sweep()
        assert json.loads(caplog.messages[-1])["swept"]["accounts"] == 0
    finally:
        if made: owner.execute("DROP FUNCTION sweep_accounts()")

def test_it_runs_and_stops(databases, add, owner, monkeypatch, tmp_path):
    """All threads for real, through a moment without the database."""
    monkeypatch.setattr(worker, "ALIVE", tmp_path / "alive"); monkeypatch.setattr(worker, "POLL", .02); monkeypatch.setattr(worker, "AFTER_TROUBLE", .05)
    sent, real, away = [], databases["worker"].transaction, [True] * 6
    def transaction(person=None):
        if away: away.pop(); raise Busy()
        return real(person)
    monkeypatch.setattr(databases["worker"], "transaction", transaction)
    c = Collecting(databases["worker"], TOPICS, False)
    t = threading.Thread(target=worker.run, args=(Worker(databases["worker"], lambda i, **m: (time.sleep(.05), sent.append(i))), c, c.stop))
    t.start()
    assert not worker.check()
    for _ in range(20): add()
    end = time.time() + 10
    while (len(sent) < 20 or not owner.execute("SELECT 1 FROM leases WHERE name = 'collector'").fetchone()) and time.time() < end: time.sleep(.02)
    c.stop.set(); t.join(5)
    assert not t.is_alive() and len(set(sent)) == len(sent) == 20
    assert owner.execute("SELECT count(*) FROM leases WHERE name = 'collector'").fetchone()[0] == 0        # the next worker needn't wait


# Mail

class MailServer(socketserver.ThreadingTCPServer):
    """Understands just enough SMTP. answers: {command: answer} to differ from a friendly one."""
    allow_reuse_address = daemon_threads = True
    def __init__(self, **answers):
        self.answers, self.mails, self.said = answers, [], []
        super().__init__(("127.0.0.1", 0), self.Talk)
        threading.Thread(target=self.serve_forever, args=(.02,), daemon=True).start()
        self.url = f"smtp://127.0.0.1:{self.server_address[1]}"
    class Talk(socketserver.StreamRequestHandler):
        def say(self, line): self.wfile.write(line.encode() + b"\r\n")
        def handle(self):
            self.say("220 hello")
            while line := self.rfile.readline().decode().strip():
                word = line.split()[0].upper()
                self.server.said.append(line)
                if word == "DATA" and "DATA" not in self.server.answers:
                    self.say("354 go on"); text = b""
                    while not text.endswith(b"\r\n.\r\n"): text += self.rfile.readline()
                    self.server.mails.append(text.decode().replace("\r\n..", "\r\n."))      # SMTP doubles a dot that begins a line
                self.say(self.server.answers.get(word, "221 bye" if word == "QUIT" else "250 ok"))
                if word == "QUIT": return

@pytest.fixture
def mail_server():
    opened = []
    def make(**answers): opened.append(MailServer(**answers)); return opened[-1]
    yield make
    for s in opened: s.shutdown(); s.server_close()

def mailer(server, more="?starttls=never"): return mail.Mailer(server.url + more, "", "Deepcut <no-reply@deepcut.test>", "https://deepcut.test")

def test_the_mail(mail_server):
    s = mail_server()
    mailer(s).send("7.1", **CODE)
    text = s.mails[0]
    assert "12345678" in text and "https://deepcut.test" in text and "To: ann@example.com" in text and "From: Deepcut <no-reply@deepcut.test>" in text
    assert "Message-ID: <7.1@deepcut.test>" in text and "12345678" not in text.split("\r\n\r\n")[0]        # not in the subject, which a locked phone shows
    assert text.isascii()

@pytest.mark.parametrize("name", ["code", "code_first"])
def test_the_letter(mail_server, name):
    """The same mail in colour: everything it shows is inside it, and nothing in it can be followed or counted."""
    s = mail_server()
    mailer(s).send("7.1", **{**CODE, "template": name})
    m = message_from_string(s.mails[0], policy=policy.default)
    assert m.get_content_type() == "multipart/alternative" and [p.get_content_type() for p in m.iter_parts()] == ["text/plain", "multipart/related"]
    page, *pictures = m.get_payload()[1].iter_parts()
    page = page.get_content()
    assert "12345678" in page and "https://deepcut.test" in page and not re.search(r"{\w+}", page)
    assert set(re.findall(r'src="(.*?)"', page)) == {"cid:" + p["Content-ID"][1:-1] for p in pictures} and all(p.get_content_disposition() == "inline" for p in pictures)
    assert not re.search(r"<a\b|href|url\(|<script|@import", page) and page.count("http") == 1      # the address of Deepcut, as text
    assert len(page) < 100_000 and len(s.mails[0]) < 1_000_000                                     # Gmail cuts a longer page off

def test_a_template_without_a_letter_is_plain_text(mail_server, monkeypatch):
    monkeypatch.setitem(mail.TEMPLATES, "bare", ("Hello", "{code}"))
    s = mail_server()
    mailer(s).send("1", **{**CODE, "template": "bare"})
    assert "multipart" not in s.mails[0]

def test_a_template_of_a_newer_version_waits_for_the_new_worker(add, mail_server, databases, owner, later, monkeypatch):
    s = mail_server()
    with monkeypatch.context() as newer:
        newer.setitem(mail.TEMPLATES, "later", ("Hello", "{code}"))
        add(payload={**CODE, "template": "later"})
    w = Worker(databases["worker"], mailer(s).send)
    assert w.one() and not s.said and [r[1] for r in rows(owner)] == ["waiting"]
    monkeypatch.setitem(mail.TEMPLATES, "later", ("Hello", "{code}"))
    later(60)
    assert w.one() and len(s.mails) == 1 and rows(owner) == []

def test_nothing_is_sent_without_encryption(mail_server):
    s = mail_server()                                                # offers no STARTTLS
    with pytest.raises(Exception): mailer(s, "").send("1", **CODE)
    assert not s.mails and not any(x.startswith(("MAIL", "RCPT")) for x in s.said)

@pytest.mark.parametrize("word, answer, again", [("RCPT", "550 nobody", False), ("RCPT", "450 later", True), ("DATA", "554 no", False), ("DATA", "451 later", True), ("MAIL", "421 busy", True)])
def test_only_a_final_no_is_final(mail_server, word, answer, again):
    with pytest.raises(Exception) as e: mailer(mail_server(**{word: answer})).send("1", **CODE)
    assert isinstance(e.value, mail.GiveUp) != again

def test_what_only_looks_like_an_address_is_given_up(mail_server):
    s = mail_server()
    for to in ("a..b@example.com", ".a@example.com"):
        with pytest.raises(mail.GiveUp): mailer(s).send("1", **{**CODE, "to": to})
    assert not s.said

@pytest.mark.parametrize("url, password, sender", [("http://x", "", "a@b"), ("smtp://u:p@x", "", "a@b"), ("smtp://u@x", "", "a@b"), ("smtp://x", "p", "a@b"), ("smtp://u@x?starttls=never", "p", "a@b"), ("smtp://x", "", "Deepcut")])
def test_mail_settings_that_can_not_be_meant(url, password, sender):
    with pytest.raises(config.Missing): mail.Mailer(url, password, sender, "https://x")


def test_signing_in_with_the_code_from_the_mail(mail_server, client, databases, owner):
    """Api, queue, worker and mail server together."""
    from hosted import legal
    c, s = client(), mail_server()
    assert c.post("/api/account/code", json={"email": "ann@example.com"}).status_code == 202
    w = Worker(databases["worker"], mailer(s).send)
    assert w.one() and rows(owner) == []
    code = re.search(r"^ +(\d{8})\r?$", s.mails[0], re.M)[1]
    assert c.post("/api/account/session", json={"email": "ann@example.com", "code": code, "agreed": legal.TERMS}).status_code == 201
    w.look_after()
    assert w.one()                                                   # the sweep leaves a session in use alone
    assert c.get("/api/account").json()["email"] == "ann@example.com"


# The shared collector

class Youtube:
    """Made up pages, a made up clock, and a count of who asked."""
    def __init__(self): self.asked, self.answer, self.clock = [], None, time.time()
    def download(self, url):
        self.asked.append(url)
        if isinstance(self.answer, Exception): raise self.answer
        return test_collect.list_page("UC" + url.split("UULF")[-1][:22]) if "/playlist" in url else test_collect.search_page("alpha q0")

CHANNELS = {"alpha": [{"id": test_collect.uc(f"alpha{n}"), "name": f"alpha {n}"} for n in range(3)]}

@pytest.fixture
def youtube(): return Youtube()

@pytest.fixture
def collecting(databases, youtube):
    from engine import Engine
    Library(databases["worker"], None, test_collect.TOPICS).prepare(CHANNELS)
    def make(on=True): return Collecting(databases["worker"], test_collect.TOPICS, on, youtube.download, Engine("/no-program"), lambda: youtube.clock)
    return make

def test_off_means_off(collecting, youtube, databases, add, owner):
    c, seen = collecting(on=False), jobs.Collector(databases["api"])
    assert seen.status()["message"].endswith("paused right now.")    # no worker has said anything yet
    c.tick()
    add("collect", {"topics": ["alpha"]}, "alpha")
    c.tick()
    assert youtube.asked == [] and rows(owner) == []
    said = seen.ask(["alpha"])
    assert said == seen.status() == {k: v for k, v in jobs.OFF.items() if k != "off"} and rows(owner) == []       # and no job is left for nothing

def test_what_the_api_sees(collecting, youtube, databases, owner):
    c, seen = collecting(), jobs.Collector(databases["api"])
    c.tick()
    assert len(youtube.asked) == 1 and seen.status()["state"] == "working" and {"days", "goal", "added_today"} <= set(seen.status())
    assert seen.ask(["alpha", "beta"])["state"] == "working" and seen.ask(["alpha"]) and len(rows(owner)) == 2
    c.tick()
    assert rows(owner) == [] and set(c.collector.kept["asked"]) == {"alpha", "beta"}
    owner.execute("UPDATE kv SET value = (value::jsonb || '{\"at\": 5}')::text WHERE key = %s", (jobs.STATUS,))
    assert "paused" in seen.status()["message"]                      # the worker is silent

def test_a_hundred_clicks_are_no_extra_page(collecting, youtube, databases):
    c, seen = collecting(), jobs.Collector(databases["api"])
    for _ in range(100): seen.ask(["alpha"]); c.tick()
    assert len(youtube.asked) == 1                                   # the pause between two pages isn't over

def test_clicks_do_not_shorten_a_wait(collecting, youtube, databases):
    c, seen = collecting(), jobs.Collector(databases["api"])
    for problem in (test_collect.parse.Blocked("x"), test_collect.parse.Offline("x")):
        youtube.answer = problem; youtube.clock += 20; c.next = 0
        c.tick(); before = len(youtube.asked)
        for _ in range(5): youtube.clock += 20; seen.ask(["alpha"]); c.tick()
        assert len(youtube.asked) == before
        youtube.clock += 7 * 3600; youtube.answer = None
        if isinstance(problem, test_collect.parse.Blocked): assert c.collector.kept["rest_hours"] == 6
        c.next = 0; c.tick()
        assert len(youtube.asked) == before + 1

def test_only_one_worker_collects(collecting, youtube, later):
    a, b = collecting(), collecting()
    for _ in range(4): a.tick(); b.tick(); youtube.clock += 20
    assert len(youtube.asked) == 4 and b.collector is None
    later(worker.LEASE + 1)                                          # the first one is gone
    b.tick()
    assert len(youtube.asked) == 5 and len(b.collector.kept["log"]["channel"]) + len(b.collector.kept["log"]["search"]) == 5      # the budget goes on
    youtube.clock += 20
    with pytest.raises(Lost): a.collector.step()                     # it wakes up and doesn't know yet
    assert len(youtube.asked) == 5
    a.tick()
    assert a.collector is None and len(youtube.asked) == 5

def test_a_new_worker_keeps_the_rest(collecting, youtube):
    a = collecting(); youtube.answer = test_collect.parse.Blocked("x"); a.tick(); a.release()
    b = collecting(); youtube.clock += 3600; b.tick()
    assert len(youtube.asked) == 1 and b.collector.status()["state"] == "resting"

def test_it_looks_inside_the_best_without_knowing_anyone(collecting, youtube, filled, monkeypatch):
    c = Collecting(filled["worker"], TOPICS, True, youtube.download, None, lambda: youtube.clock)
    c.tick()
    wanted = c.library.get_kv("want_inside")
    assert 10 <= len(wanted) <= 40 and all(c.library.videos([v]) for v in wanted)
