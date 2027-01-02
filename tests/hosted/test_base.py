"""The walls between people, the border of the api, and what differs from the local version."""
import json, threading, time
import psycopg, pytest
from hosted import config
from hosted.db import PERSONAL, Busy, Database
from hosted.library import MAX_CUSTOM, WANTED, Library, Refused
from hosted.migrate import migrate
from conftest import ORIGIN, SECRET, TOPICS
from engine import Engine
from test_library import video


@pytest.fixture
def two(filled, someone):
    """Two people's libraries."""
    return [Library(filled["api"], someone(f"{n}@example.com").id, TOPICS) for n in ("ann", "bob")]


# Walls

def use_everything(lib):
    lib.rate("small00", "alpha", True); lib.save("small01", True); lib.watched("small02", True); lib.started("small03", True); lib.shown(["small04"], time.time())
    lib.set_channel("UC_two", "follow"); lib.save_settings({"picks": ["beta"]}); lib.put_test({"id": "t1", "answers": {"a": True}}); lib.add_topic("Bread ovens")
    lib.set_path("alpha", {"steps": [{"name": "One", "videos": ["small05"]}], "out": []})

def test_one_person_never_sees_another(two):
    ann, bob = two
    before = {k: v for k, v in bob.export().items() if k != "at"}
    use_everything(ann)
    assert {k: v for k, v in bob.export().items() if k != "at"} == before
    assert len(ann.export()["ratings"]) == 1 and ann.settings()["picks"] == ["beta"]
    bob.rate("small00", "alpha", False)                              # the same video, each with their own opinion
    assert ann.actions()["ratings"] == {"small00": True} and bob.actions()["ratings"] == {"small00": False}

def test_the_database_itself_keeps_them_apart(two, urls):
    """Even a statement that forgets to ask whose rows it wants."""
    ann, bob = two
    use_everything(ann)
    with psycopg.connect(urls["api"]) as db:
        for who, seen in ((bob.person, 0), ("", 0), (ann.person, 1)):
            db.execute("SELECT set_config('app.person', %s, false)", (str(who),))
            for table in PERSONAL: assert db.execute(f"SELECT count(*) > 0 FROM {table}").fetchone()[0] == bool(seen), (table, who)
        db.execute("SELECT set_config('app.person', %s, false)", (str(bob.person),))
        assert db.execute("DELETE FROM ratings").rowcount == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege): db.execute("INSERT INTO saved (video, at, person) VALUES ('small00', 1, %s)", (ann.person,))

def test_every_personal_table_has_a_wall(owner):
    personal = {r[0] for r in owner.execute("SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' AND column_name = 'person'")}
    assert set(PERSONAL) <= personal
    for table in PERSONAL:
        walls = owner.execute("SELECT policyname, cmd FROM pg_policies WHERE tablename = %s AND roles != ARRAY[current_user]", (table,)).fetchall()
        assert walls == [("own", "ALL")], table                      # the owner may have another way in, for hosted/group.py

def test_the_worker_can_not_read_about_people(urls):
    with psycopg.connect(urls["worker"], autocommit=True) as db:
        for table in (*PERSONAL, "people"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege): db.execute(f"SELECT * FROM {table}")

def test_the_api_can_not_change_what_is_shared(urls):
    with psycopg.connect(urls["api"], autocommit=True) as db:
        for table in ("videos", "hits", "channels", "links", "kv"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege): db.execute(f"DELETE FROM {table}")

def test_it_does_not_start_as_someone_who_sees_all(urls):
    strong = Database(urls["owner"]); strong.open()
    with pytest.raises(SystemExit): strong.check_walls()
    strong.close()

def test_deleting_someone_deletes_everything_about_them(two, owner):
    ann, bob = two
    use_everything(ann)
    bob.rate("small00", "alpha", True)
    owner.execute("DELETE FROM people WHERE id = %s", (ann.person,))
    for table in PERSONAL:
        assert owner.execute(f"SELECT count(*) FROM {table} WHERE person = %s", (ann.person,)).fetchone()[0] == 0
    assert bob.actions()["ratings"]


# Topics that people add

def test_a_topic_is_shared_but_not_who_added_it(two, filled, owner):
    ann, bob = two
    a, b = ann.add_topic("Bread Ovens"), bob.add_topic("bread ovens")
    assert a["id"] == b["id"] and (a["name"], b["name"]) == ("Bread Ovens", "bread ovens")
    worker = Library(filled["worker"], None, TOPICS)
    assert [t["name"] for t in worker.topics() if t["custom"]] == ["bread ovens"]
    ann.delete_topic(a["id"])
    assert a["id"] not in ann.all_topics() and b["id"] in bob.all_topics()
    assert ann.add_topic("C++")["id"] != ann.add_topic("C#")["id"]
    owner.execute("UPDATE shared_topics SET wanted_at = wanted_at - %s", (WANTED + 10,))
    assert not any(t["custom"] for t in worker.topics())             # nobody opened it for a month
    bob.want([b["id"]])
    assert [t["id"] for t in worker.topics() if t["custom"]] == [b["id"]]

def test_an_added_topic_shows_what_the_library_has(two, filled):
    ann, bob = two
    worker = Library(filled["worker"], None, TOPICS)
    with worker.change(): worker.put_videos([{**video(f"oven{n}", title), "snippet": None} for n, title in enumerate(("Building a bread oven", "Ovens for bread, compared", "Bread only"))], int(time.time()))
    topic = ann.add_topic("Bread Ovens")["id"]
    assert ann.topic_counts()[topic]["count"] == 2
    found = ann.rank_input([topic, "alpha"])
    assert [v["id"] for v in found["videos"] if topic in v["hits"]] == ["oven0", "oven1"] and any("alpha" in v["hits"] for v in found["videos"])
    assert {v["id"] for v in Engine().feeds(found, ann.personal_input())[topic]} == {"oven0", "oven1"}
    empty = ann.add_topic("Cricket % ' \\ ?")["id"]
    assert ann.topic_counts()[empty]["count"] == 0 and not ann.rank_input([empty])["videos"]
    assert topic not in bob.topic_counts()

def test_few_topics_each(two):
    for n in range(MAX_CUSTOM): two[0].add_topic(f"Subject {n}")
    with pytest.raises(Refused): two[0].add_topic("One more")
    two[1].add_topic("One more")


# Two tabs, and too much at once

def test_two_changes_at_once_both_count(two):
    ann = two[0]
    def change(what): Library(ann.database, ann.person, TOPICS).save_settings(what)
    for _ in range(10):
        ann.save_settings({"length": "any", "onboarded": False})
        tabs = [threading.Thread(target=change, args=(c,)) for c in ({"length": "long"}, {"onboarded": True})]
        for t in tabs: t.start()
        for t in tabs: t.join()
        assert (ann.settings()["length"], ann.settings()["onboarded"]) == ("long", True)

def test_no_free_connection_is_a_quick_no(urls, monkeypatch):
    monkeypatch.setattr("hosted.db.WAIT", .2)
    small = Database(urls["api"], 1); small.open()
    with small.transaction():
        with pytest.raises(Busy): small.transaction().__enter__()
    with small.transaction() as db: assert db.execute("SELECT 1").fetchone()
    small.close()

def test_migrating_again_changes_nothing(urls): assert migrate(urls["owner"], {"deepcut_api": SECRET, "deepcut_worker": SECRET}) == []


# The border

def test_nothing_without_signing_in(client):
    c = client()
    paths = {(m, r.path.replace("{topic}", "x").replace("{test}", "x")) for r in c.app.routes if getattr(r, "path", "").startswith("/api") and "account" not in r.path and "{rest" not in r.path for m in r.methods}
    from hosted.api import router
    paths |= {(m, r.path.replace("{topic}", "x").replace("{test}", "x")) for r in router.routes if "{rest" not in r.path for m in r.methods}
    assert len(paths) > 20
    for method, path in paths:
        r = c.request(method, path, **({"json": {}} if method == "POST" else {}))
        assert r.status_code in (400, 401), (method, path, r.status_code)
        if method != "POST": assert r.status_code == 401, path

def test_a_visit(client, someone):
    c = client(someone("ann@example.com"))
    state = c.get("/api/state").json()
    assert state["account"] == {"email": "ann@example.com"} and state["counts"]["videos"] == 52 and state["topics"][0]["count"] == 52
    feed = c.get("/api/feed?topics=alpha").json()["feeds"]["alpha"]
    assert len(feed) > 10 and {"score", "why", "usual", "title"} <= set(feed[0])
    first = feed[0]["id"]
    assert c.post("/api/rate", json={"id": first, "topic": "alpha", "good": False}).json() == {"ok": True}
    assert c.post("/api/watched", json={"id": feed[1]["id"], "on": True}).status_code == 200
    assert feed[1]["id"] not in [v["id"] for v in c.get("/api/feed?topics=alpha").json()["feeds"]["alpha"]]
    assert c.get("/api/find?q=lecture subject").json()["videos"] and c.get("/api/taste").json()["ratings"][0]["id"] == first
    assert c.get("/api/ask?topics=alpha&words=workshop&min=600&max=9000").json()["found"]
    assert c.get("/api/path?topic=alpha").json()["videos"]
    test = c.post("/api/tastetest", json={"topic": "alpha"}).json()
    done = c.post("/api/tastetest/" + test["id"], json={"answers": {v["id"]: True for v in test["videos"]}})
    assert done.status_code == 200 and len(c.get("/api/tastetest").json()["sessions"]) == 1
    topic = c.post("/api/topics", json={"name": "Bread ovens"}).json()["topic"]
    assert c.delete("/api/topics/" + topic["id"]).json() == {"ok": True}
    export = c.get("/api/export")
    assert "attachment" in export.headers["content-disposition"] and export.json()["ratings"]

def test_only_our_own_page_may_change_things(client, someone):
    c = client(someone("ann@example.com"))
    good = {"id": "small00", "good": True}
    assert c.post("/api/rate", json=good, headers={"Origin": ORIGIN}).status_code == 200
    for bad in ({"Origin": "https://evil.test"}, {"Origin": "null"}, {"X-Feed": "0"}): assert c.post("/api/rate", json=good, headers=bad).status_code == 403

@pytest.mark.parametrize("path, body", [("rate", {"id": "small00", "good": "yes"}), ("rate", {"id": "small00", "good": 1}), ("rate", {"id": "small00", "good": True, "person": "x"}), ("rate", {"id": "a'; DROP TABLE videos;--", "good": True}),
    ("rate", []), ("shown", {"ids": ["small00"] * 501, "at": 1}), ("settings", {"length": "x" * 50}), ("settings", {"other": 1}), ("tonight", {"night": "tonight", "picks": []}), ("topics", {"name": 5}), ("collect", {"topics": []})])
def test_odd_input_is_refused(client, someone, path, body):
    r = client(someone("ann@example.com")).post("/api/" + path, json=body)
    assert r.status_code == 400 and r.json()["error"].endswith(".")

@pytest.mark.parametrize("text", ["' OR 1=1 --", "a & | ! :* <->", "%", "_", "\\", "\0", "';SELECT pg_sleep(9)--", "ab\ud7ffc", "('"])
def test_searching_for_odd_things(client, someone, text):
    assert client(someone("ann@example.com")).get("/api/find", params={"q": text}).status_code == 200

def test_size_and_shape(client, someone):
    c = client(someone("ann@example.com"))
    assert c.post("/api/topics", content=b"x" * 20_001).status_code == 413
    assert c.post("/api/topics", content=iter([b"{}"])).status_code == 411          # a body that doesn't say how long it is
    assert c.post("/api/topics", content=b"{").status_code == 400
    assert c.get("/api/nothing").status_code == 404 and c.put("/api/rate", json={}).status_code == 405

def test_headers_and_files(client):
    c = client()
    page, api = c.get("/"), c.get("/api/state")
    assert "<title>Deepcut" in page.text and "public" in page.headers["cache-control"] and page.headers["etag"]
    assert c.get("/", headers={"If-None-Match": page.headers["etag"]}).status_code == 304
    assert api.headers["cache-control"] == "private, no-store"
    for r in (page, api): assert "default-src 'none'" in r.headers["content-security-policy"] and "max-age" in r.headers["strict-transport-security"]
    for path in ("/../hosted/app.py", "/%2e%2e/hosted/app.py", "/.secret", "/docs", "/openapi.json"): assert c.get(path).status_code == 404

def test_health(client, monkeypatch):
    c = client()
    assert c.get("/healthz").status_code == c.get("/readyz").status_code == 200 and c.get("/readyz").headers["cache-control"] == "private, no-store"
    monkeypatch.setattr(c.app.state.database, "ready", lambda: False)
    assert c.get("/readyz").status_code == 503

def test_logs_hold_nothing_personal(client, someone, caplog):
    c = client(someone("ann@example.com"))
    with caplog.at_level("INFO", "deepcut"): c.get("/api/find?q=secretword"); c.delete("/api/topics/secretword")
    lines = [json.loads(r.message) for r in caplog.records if r.name == "deepcut"]
    assert [x["status"] for x in lines] == [200, 404] and lines[0]["id"]
    assert all(word not in json.dumps(lines) for word in ("secretword", "ann@"))

def test_a_bug_tells_nothing(client, someone, monkeypatch, caplog):
    def broken(*_): raise RuntimeError("ann@example.com likes this")
    monkeypatch.setattr(Library, "settings", broken)
    r = client(someone("ann@example.com")).get("/api/state")
    assert r.status_code == 500 and "ann@" not in r.text and "x-request-id" in r.headers and "ann@" not in caplog.text and "RuntimeError" in caplog.text


# Settings

def test_settings(monkeypatch, tmp_path):
    (tmp_path / "p").write_text("p@ss/word\n")
    monkeypatch.setenv("SOME_URL", "postgresql://me@db:6432/deepcut?sslmode=verify-full")
    with pytest.raises(SystemExit): config.address("SOME_URL")
    monkeypatch.setenv("SOME_URL_PASSWORD_FILE", str(tmp_path / "p"))
    assert config.address("SOME_URL") == "postgresql://me:p%40ss%2Fword@db:6432/deepcut?sslmode=verify-full"
    monkeypatch.setenv("PUBLIC_ORIGIN", "http://deepcut.example")
    with pytest.raises(SystemExit): config.origin()
