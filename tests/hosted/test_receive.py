"""The videos of the owner's computer arrive in the hosted library: server/send.py, the api, the queue and the worker together."""
import hashlib, json
import pytest
import library as local
import send
from fastapi.testclient import TestClient
from hosted import config, jobs, receive
from hosted.app import create_app
from hosted.db import Database
from hosted.library import Library
from hosted.worker import Worker
from conftest import ORIGIN, TOPICS
from engine import Engine
from test_library import seed

KEY = "the-key-of-the-mac"
VIDEO = {"id": "abc", "title": "A talk", "channel": "One", "channel_id": "UC" + "a" * 22, "views": 5, "secs": 900, "published_at": 1_700_000_000, "age_unit": "mo", "snippet": None}


@pytest.fixture
def api(urls, databases, tmp_path):
    app = create_app(Database(urls["api"]), ORIGIN, TOPICS, engine=Engine(tmp_path / "no-program"), library_key=hashlib.sha256(KEY.encode()).hexdigest())
    with TestClient(app, base_url=ORIGIN, headers={"X-Feed": "1", "Authorization": f"Bearer {KEY}"}, raise_server_exceptions=False) as c: yield c

@pytest.fixture
def work(databases):
    w = Worker(databases["worker"], None, TOPICS)
    def all_(*_):
        while w.one(): pass
    return all_

@pytest.fixture
def mac(tmp_path):
    (tmp_path / "mac").mkdir()
    lib = local.Library(":memory:", TOPICS, {}, seed(tmp_path / "mac"))
    yield lib
    lib.close()

@pytest.fixture
def sender(mac, api, work, tmp_path):
    def online(settings):
        def talk(batch=None):
            r = api.post("/api/library", content=send.text(batch).encode(), headers={"Content-Type": "application/json"}) if batch else api.get("/api/library")
            if r.status_code == 503: raise send.Later(int(r.headers["retry-after"]))
            if r.status_code == 400: raise send.Refusal("400")
            assert r.status_code in (200, 202), r.text
            return r.json()
        return talk
    return send.Sender(mac, tmp_path, online, work)

def about(lib):
    """What people could notice of a library. The seed's links without topics don't count."""
    with lib.lock:
        return {"videos": sorted(lib.rows("SELECT id, title, channel, channel_id, views, secs, published_at, snippet, unit FROM videos")),
                "links": sorted(lib.rows("SELECT topic, channel, source FROM links")), "channels": sorted(lib.rows("SELECT id, name, handle, at FROM channels")),
                "hits": sorted(lib.rows("SELECT topic, query, at, video, rank FROM searches JOIN hits ON n = search")), "inside": sorted(lib.rows("SELECT video, source, chapters FROM inside")), "focus": lib.get_kv("focus", {})}

def test_both_libraries_end_up_the_same(mac, sender, databases, work):
    mac.save_inside("small00", [{"at": 0, "title": "Start"}, {"at": 300, "title": "An example"}], "creator", 1_700_000_000)
    mac.link_channel("alpha", "@kites", "Kites", "@kites", "found")
    mac.save_channel("UC" + "k" * 22, "Kites", "@kites", [{"id": "kite1", "title": "Kites; DROP TABLE videos; -- «é»", "views": 7, "secs": 1000, "published_at": 1_700_000_000, "age_unit": "h"}], 1_710_000_000, asked="@kites", focus={"alpha": .5})
    sent = sender.send({"to": "https://x"})
    there = Library(databases["worker"], None, TOPICS)
    assert sent["refused"] == 0 and sent["videos"] == 53 and about(there) == about(mac)
    mac.unlink_channel("alpha", "UC" + "k" * 22)                     # the collector found out that it is about something else
    sender.send({"to": "https://x"})
    assert there.channels_for("alpha") == mac.channels_for("alpha") == [c for c in mac.channels_for("alpha") if c["name"] != "Kites"]
    before = about(there)
    with mac.change() as db: db.execute("DELETE FROM sent")
    sender.send({"to": "https://x"})                                 # everything twice does no harm
    assert about(there) == before

def test_people_see_them(sender, client, someone, databases):
    sender.send({"to": "https://x"})
    with databases["worker"].transaction() as db: db.execute("INSERT INTO kv VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = excluded.value", (jobs.STATUS, json.dumps({**jobs.OFF, "at": 10 ** 11})))
    c = client(someone("ann@example.com"))
    said = c.get("/api/state").json()["collector"]
    assert said["by_itself"] and said["added_today"] == said["days"][-1]["count"] <= 52 and said["last_at"] and "off" not in said
    assert c.post("/api/collect", json={"topics": ["alpha"]}).json()["collector"] == said
    assert len(c.get("/api/feed?topics=alpha").json()["feeds"]["alpha"]) > 10

def test_what_people_bring_is_needed_less(api, sender, owner, databases, mac):
    topics = lambda: api.get("/api/library").json()["topics"]
    assert sum(t["need"] for t in topics().values()) == jobs.GOAL == 1000
    sender.send({"to": "https://x"})
    assert sum(t["need"] for t in topics().values()) == 1000         # what the Mac brings itself changes nothing
    assert owner.execute("SELECT source, added_at > 0, count(*) FROM videos GROUP BY 1, 2").fetchall() == [("mac", True, 52)]
    ids = [r[0] for r in owner.execute("SELECT DISTINCT video FROM hits JOIN searches ON n = search WHERE topic = 'alpha' ORDER BY video LIMIT 14")]
    owner.execute("UPDATE videos SET source = 'people' WHERE id = ANY (%s)", (ids,))
    said = topics()["alpha"]
    assert said["goal"] - said["need"] == 2                          # 14 in a week are 2 a day
    with mac.change() as db: db.execute("DELETE FROM sent")
    sender.send({"to": "https://x"})
    assert owner.execute("SELECT count(*) FROM videos WHERE source = 'people'").fetchone()[0] == 14           # who was first stays
    owner.execute("UPDATE videos SET added_at = added_at - 8 * 86400")
    assert topics()["alpha"]["need"] == said["goal"]

def test_only_with_the_key(api, client, owner):
    for auth in ("", "Bearer", "Bearer wrong", f"Basic {KEY}", "Bearer " + hashlib.sha256(KEY.encode()).hexdigest()):
        assert api.get("/api/library", headers={"Authorization": auth}).status_code == 401
        assert api.post("/api/library", json={"videos": [VIDEO]}, headers={"Authorization": auth}).status_code == 401
    assert client().get("/api/library", headers={"Authorization": "Bearer "}).status_code == 401          # no key is set there
    assert owner.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0

@pytest.mark.parametrize("bad", [{"id": "a b"}, {"id": "a'; DROP TABLE videos"}, {"title": ""}, {"title": "two\nlines"}, {"title": "nul\0"}, {"title": "x" * 301}, {"views": -1}, {"views": "5"}, {"views": 10 ** 13}, {"channel_id": "javascript:x"}, {"age_unit": "ages"}, {"person": "x"}])
def test_every_entry_is_checked(api, owner, bad):
    assert api.post("/api/library", json={"videos": [{**VIDEO, "id": "good"}, {**VIDEO, **bad}]}).status_code == 400
    assert owner.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0

def test_other_shapes(api):
    for bad in ({}, {"videos": []}, {"ratings": []}, {"inside": [{"video": "a", "at": 1, "source": "me", "chapters": []}]}, {"channels": [{"id": "UC" + "a" * 22, "name": None, "handle": None, "at": None, "topics": [{"id": "alpha", "source": "mine", "focus": None}]}]}):
        assert api.post("/api/library", json=bad).status_code == 400, bad

def test_it_can_only_touch_our_own_topics(api, work, databases, owner):
    there = Library(databases["worker"], None, TOPICS)
    channel = {"id": VIDEO["channel_id"], "name": "One", "handle": None, "at": 1, "topics": [{"id": "alpha", "source": "found", "focus": .5}, {"id": "unknown", "source": "found", "focus": None}]}
    assert api.post("/api/library", json={"channels": [channel], "searches": [{"topic": "alpha", "query": "not ours", "at": 1, "ids": ["abc"]}]}).status_code == 202
    work()
    assert there.rows("SELECT topic FROM links") == [("alpha",)] and there.rows("SELECT * FROM searches") == []

def test_the_same_batch_waits_once_and_too_many_are_refused(api, owner):
    for _ in range(3): assert api.post("/api/library", json={"videos": [VIDEO]}).status_code == 202
    assert owner.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1
    for n in range(jobs.KINDS["library"].most - 1): assert api.post("/api/library", json={"videos": [{**VIDEO, "id": str(n)}]}).status_code == 202
    r = api.post("/api/library", json={"videos": [{**VIDEO, "id": "more"}]})
    assert r.status_code == 503 and r.headers["retry-after"]

def test_the_largest_batch_fits(api, work):
    rows = [(str(i), {**VIDEO, "id": f"v{i}", "title": "é" * 250, "snippet": "ж" * 400}) for i in range(60)]
    for batch in send.batches(rows): assert api.post("/api/library", content=send.text({"videos": [x for _, x in batch]}).encode(), headers={"Content-Type": "application/json"}).status_code == 202
    work()
    assert len(api.get("/api/library").json()["batches"]) == len(list(send.batches(rows)))

def test_the_fingerprint(monkeypatch):
    assert config.fingerprint("LIBRARY_FINGERPRINT") == ""
    monkeypatch.setenv("LIBRARY_FINGERPRINT", KEY)
    with pytest.raises(SystemExit): config.fingerprint("LIBRARY_FINGERPRINT")

def test_a_topic_that_only_people_here_picked_gets_new_videos(api, sender, mac, databases):
    """The owner's computer collects for it too, and hears nothing about who picked what."""
    from collect import Collector
    from test_collect import list_page
    mac.save_settings({"picks": ["alpha"]})
    other = next(t for t in TOPICS if t["id"] != "alpha")
    channel = "UC" + "b" * 22
    mac.link_channel(other["id"], channel, "New", None, "curated")
    page = list_page(channel, title=other["terms"][0].split("|")[0] + " talk").replace("b" * 22, "fresh")
    mac_collects = Collector(mac, lambda url: page)
    assert channel not in {job[1] for job in mac_collects.jobs()}      # not before this side says that it takes videos
    sender.send({"to": "https://x"})
    job = next(job for job in mac_collects.jobs() if job[1] == channel)
    assert mac_collects.save(*job[:3], page, True) == 3
    sender.send({"to": "https://x"})
    assert {"fresh_0", "fresh_1", "fresh_2"} <= Library(databases["worker"], None, TOPICS).have(["fresh_0", "fresh_1", "fresh_2"])
