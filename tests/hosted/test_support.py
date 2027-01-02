"""What support can do, the trial by invitation, and migrations that the release before can live with."""
import json, re
import psycopg, pytest
from psycopg.conninfo import make_conninfo
from hosted import legal, support
from hosted.library import Library
from hosted.migrate import migrate
from test_accounts import ANN, enter, mails                     # noqa: F401, fixtures
from conftest import ROOT, SECRET, TOPICS

def do(urls, *args): support.main(urls["owner"], args)
def count(owner, table, where="true", *values): return owner.execute(f"SELECT count(*) FROM {table} WHERE {where}", values).fetchone()[0]


def test_a_removed_video_stays_out(filled, urls, owner, tmp_path):
    worker = Library(filled["worker"], None, TOPICS)
    id, title = owner.execute("SELECT id, title FROM videos JOIN hits ON video = id LIMIT 1").fetchone()
    owner.execute("INSERT INTO removed (id) VALUES ('other')")
    before = count(owner, "videos")
    owner.execute("UPDATE videos SET id = 'abcdefghijk' WHERE id = %s", (id,)); owner.execute("UPDATE hits SET video = 'abcdefghijk' WHERE video = %s", (id,))
    do(urls, "remove", "https://www.youtube.com/watch?v=abcdefghijk&t=3")
    assert count(owner, "videos") == before - 1 and not count(owner, "hits", "video = 'abcdefghijk'")
    again = {"id": "abcdefghijk", "title": title, "channel": "X"}
    with worker.change(): worker.put_videos([again], 1000)
    assert count(owner, "videos") == before - 1
    do(urls, "allow", "abcdefghijk")
    with worker.change(): worker.put_videos([again], 1000)
    assert count(owner, "videos") == before

def test_a_removed_channel_takes_its_videos_along(filled, urls, owner):
    worker, id = Library(filled["worker"], None, TOPICS), "UC" + "a" * 22
    def put(video, **more):
        with worker.change(): worker.put_videos([{"id": video, "title": "T", "channel": "Gone", **more}], 1000)
    with worker.change(): worker.put_channel(id, "Gone", None, None)
    put("v1", channel_id=id); put("v2")
    do(urls, "remove", f"https://www.youtube.com/channel/{id}")
    assert not count(owner, "videos", "channel = 'Gone'") and not count(owner, "channels", "id = %s", id)
    put("v3", channel_id=id); put("v4")                              # v4: its channel isn't known yet
    with worker.change(): worker.put_channel(id, "Gone", None, None)
    assert [r[0] for r in owner.execute("SELECT id FROM videos WHERE channel = 'Gone'")] == ["v4"] and not count(owner, "channels", "id = %s", id)
    put("v4", channel_id=id)
    assert not count(owner, "videos", "channel = 'Gone'")

def test_an_old_video_of_a_removed_channel_stays_out(filled, urls, owner):
    """The saved videos that come with each release are read again, and older ones name their channel without its id."""
    worker, id = Library(filled["worker"], None, TOPICS), "UC" + "b" * 22
    def put():
        with worker.change(): worker.put_videos([{"id": "old1", "title": "T", "channel": "Gone"}], 1000)
    with worker.change(): worker.put_channel(id, "Gone", None, None)
    put(); do(urls, "remove", id); put()
    assert not count(owner, "videos", "id = 'old1'")
    do(urls, "allow", id); put()
    assert count(owner, "videos", "id = 'old1'") == 1 and not count(owner, "removed")

def test_a_video_in_a_playlist_is_the_video():
    assert support.target("https://www.youtube.com/watch?v=abcdefghijk&list=PLUC" + "c" * 30) == "abcdefghijk"
    assert support.target("https://www.youtube.com/channel/UC" + "c" * 22) == "UC" + "c" * 22

@pytest.mark.parametrize("text", ["", "x", "https://www.youtube.com/@someone", "https://example.com"])
def test_what_is_nothing_to_remove(urls, text):
    with pytest.raises(SystemExit): do(urls, "remove", text)


def test_support_deletes_an_account(enter, urls, owner):
    enter(); enter("bob@example.com")
    id = owner.execute("SELECT id FROM people WHERE email = %s", (ANN,)).fetchone()
    do(urls, "delete-account", ANN.upper())
    assert [r[0] for r in owner.execute("SELECT email FROM people")] == ["bob@example.com"] and count(owner, "sessions") == 1
    assert owner.execute("SELECT id FROM erased").fetchall() == [id]
    with psycopg.connect(urls["api"]) as db, pytest.raises(psycopg.errors.InsufficientPrivilege): db.execute("SELECT 1 FROM erased")

def test_a_restored_account_is_deleted_again(enter, urls, owner):
    enter(); enter("bob@example.com")
    id = owner.execute("SELECT id FROM people WHERE email = %s", (ANN,)).fetchone()[0]
    owner.execute("INSERT INTO kv VALUES ('received', '{\"id\": \"old\", \"batches\": [\"b\"], \"days\": {\"1\": 2}}')")
    do(urls, "erase-again", str(id), "0f8fad5b-d9cb-469f-a165-70867728950e")
    assert [r[0] for r in owner.execute("SELECT email FROM people")] == ["bob@example.com"]
    got = json.loads(owner.execute("SELECT value FROM kv WHERE key = 'received'").fetchone()[0])
    assert got["id"] != "old" and got["batches"] == [] and got["days"] == {"1": 2}      # so the Mac sends again
    with pytest.raises(SystemExit): do(urls, "erase-again", "1 OR 1=1")

def test_everybody_is_signed_out_also_by_an_owner_who_is_no_superuser(urls):
    """In the cloud the owner isn't one, so the walls hold for it too. Everything support does must still work."""
    root, role = make_conninfo(urls["owner"], dbname="deepcut_test_cloud"), {"deepcut_api": SECRET, "deepcut_worker": SECRET}
    with psycopg.connect(urls["owner"], autocommit=True) as db:
        db.execute("CREATE ROLE cloud_owner LOGIN CREATEROLE PASSWORD 'x'"); db.execute("GRANT deepcut_api, deepcut_worker TO cloud_owner WITH ADMIN OPTION")
        db.execute("CREATE DATABASE deepcut_test_cloud OWNER cloud_owner")
    try:
        url = make_conninfo(root, user="cloud_owner", password="x")
        migrate(url, role)
        with psycopg.connect(root) as db:
            for name in ("ann", "bob"):
                db.execute("WITH p AS (INSERT INTO people (email, created_at, seen_at) VALUES (%s, 0, 0) RETURNING id) INSERT INTO sessions (hash, person, device, started_at, seen_at) SELECT sha256(%s), id, 'x', unix_now(), unix_now() FROM p", (name + "@example.com", name.encode()))
        with psycopg.connect(url) as db: assert db.execute("SELECT count(*) FROM sessions").fetchone() == (0,)      # by itself it sees none
        support.main(url, ["sign-out", "everyone"]); support.main(url, ["delete-account", "ann@example.com"])
        with psycopg.connect(root) as db: assert db.execute("SELECT (SELECT count(*) FROM sessions), (SELECT string_agg(email, ',') FROM people)").fetchone() == (0, "bob@example.com")
    finally:
        with psycopg.connect(urls["owner"], autocommit=True) as db:
            db.execute("DROP DATABASE deepcut_test_cloud WITH (FORCE)"); db.execute("DROP OWNED BY cloud_owner CASCADE"); db.execute("DROP ROLE cloud_owner")

def test_only_invited_people_get_in(client, mails, urls, owner):
    def go(email, between=None):
        c = client(); c.app.state.invited_only = True
        before = len(mails)
        r = c.post("/api/account/code", json={"email": email})
        assert r.status_code == 202 and r.json() == {"ok": True, "invited_only": True} and "__Host-deepcut-code" in r.cookies        # the same for everyone
        if len(mails) == before: return None                         # but only who is invited gets mail
        if between: between()
        return c.post("/api/account/session", json={"email": email, "code": mails[-1][1]["values"]["code"], "agreed": legal.TERMS})
    do(urls, "invite", ANN, "old@example.com")
    owner.execute("UPDATE invited SET at = at - 61 * 86400 WHERE email = 'old@example.com'")
    assert go("bob@example.com") is None and go("old@example.com") is None
    do(urls, "invite", "carol@example.com")
    assert go("carol@example.com", lambda: do(urls, "uninvite", "carol@example.com")).status_code == 403 and count(owner, "people") == 0
    assert go("ANN" + ANN[3:]).status_code == 201 and count(owner, "invited", "email = %s", ANN) == 0
    assert go(ANN).status_code == 201                                # has an account now
    with psycopg.connect(urls["worker"]) as db: assert db.execute("SELECT sweep_accounts()").fetchone() == (1,)   # the old invitation


def test_migrations_only_add():
    """ops/deploy.sh --back and copies of two releases at once need a database that the release before can use. 1xx and older were never out."""
    for file in sorted((ROOT / "hosted" / "migrations").glob("*.sql")):
        text = re.sub(r"--.*", "", file.read_text("utf8"))
        assert not re.search(r"\b(DROP\s+(TABLE|COLUMN|FUNCTION)|RENAME|ALTER\s+COLUMN)\b", text, re.I), f"{file.name}: first stop using it in one release, then drop it in a later one"
