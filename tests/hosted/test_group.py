"""Learning from the people who agreed: whose answers count, what comes out for made-up people, and what changes for everyone."""
import random
import psycopg, pytest
from hosted import group
from hosted.library import Library
from hosted.migrate import migrate
from psycopg.conninfo import make_conninfo
from rank import DEFAULTS, WEIGHTS
from conftest import SECRET, TOPICS

TODAY = dict(WEIGHTS)

def made_up(people, true, seed=1, answers=40, noise=.25):
    """People who like what scores high under the weights `true`, each with a taste of their own and a good deal of chance."""
    rng, said, parts = random.Random(seed), [], {}
    for v in range(300): parts[f"t{v % 10}", str(v)] = {k: rng.choice((.35, 1)) if k == "match" else rng.choice((0, 0, 0, .5)) if k == "hype" else rng.random() for k in WEIGHTS}
    def worth(w, v): return sum(w[k] * x for k, x in parts[f"t{int(v) % 10}", v].items())
    middle = sorted(worth(true, str(v)) for v in range(300))[150]
    for p in range(people):
        own = {k: w + rng.gauss(0, .1) for k, w in true.items()}
        said += [(f"p{p:02}", f"t{v % 10}", str(v), worth(own, str(v)) + rng.gauss(0, noise) > middle) for v in rng.sample(range(300), answers)]
    return said, parts


def test_learns_what_a_group_likes():
    true = {**TODAY, "depth": -.3, "niche": 0}
    found = group.check(*made_up(25, true), TODAY)
    assert found["better"] and found["after"] > found["before"] + .05 and found["weights"]["depth"] < .05 and found["weights"]["niche"] < .15
    assert sum(map(abs, found["weights"].values())) == pytest.approx(sum(map(abs, TODAY.values())), abs=.01)          # a score keeps its size

@pytest.mark.parametrize("true", [TODAY, dict.fromkeys(TODAY, 0)], ids=["today is right", "only chance"])
def test_changes_nothing_without_a_reason(true):
    assert sum(group.check(*made_up(25, true, seed), TODAY)["better"] for seed in range(8)) <= 1

def test_too_few_people_change_nothing():
    found = group.check(*made_up(9, {**TODAY, "depth": -1}), TODAY)
    assert (found["people"], found["weights"], found["better"]) == (9, None, False)

def test_one_person_cannot_decide_for_everyone():
    """Someone with 300 answers, all against long videos, beside ten with 50 who like them."""
    said, parts = made_up(10, TODAY, answers=50)
    loud = [("loud", t, v, parts[t, v]["depth"] < .5) for t, v in parts]
    found = group.check(said + loud, parts, TODAY)
    assert not found["better"] and found["weights"]["depth"] > .1


@pytest.fixture
def people(filled, owner, someone):
    """Six people who agreed and one who didn't. All rated the same three videos."""
    made = [someone(f"p{i}@example.com") for i in range(7)]
    owner.execute("UPDATE people SET helps_since = 1 WHERE email != 'p6@example.com'")
    videos = [r[0] for r in owner.execute("SELECT DISTINCT video FROM hits JOIN searches ON n = search WHERE topic = %s ORDER BY video LIMIT 3", (TOPICS[0]["id"],))]
    for who in made:
        mine = Library(filled["api"], who.id, TOPICS)
        for i, v in enumerate(videos): mine.rate(v, TOPICS[0]["id"], i > 0)
    return made, videos

def test_only_people_who_agreed(people, urls, owner):
    made, videos = people
    with psycopg.connect(urls["owner"]) as db:
        size, answers, _ = group.read(db)
        assert size == 6 and len(answers) == 18 and len({p for p, *_ in answers}) == 6
        assert not {p for p, *_ in answers} & {str(w.id) for w in made} and not {p for p, *_ in answers} & {p for p, *_ in group.read(db)[1]}
    owner.execute("UPDATE people SET helps_since = NULL WHERE email = 'p0@example.com'")
    owner.execute("DELETE FROM people WHERE email = 'p1@example.com'")
    with psycopg.connect(urls["owner"]) as db: assert group.read(db)[0] == 4 and len(group.read(db)[1]) == 12

def test_the_database_itself_keeps_the_others_out(urls):
    """In the cloud the owner is no superuser, so the walls hold for it too."""
    root, role = make_conninfo(urls["owner"], dbname="deepcut_test_group"), {"deepcut_api": SECRET, "deepcut_worker": SECRET}
    with psycopg.connect(urls["owner"], autocommit=True) as db:
        db.execute("CREATE ROLE group_owner LOGIN CREATEROLE PASSWORD 'x'"); db.execute("GRANT deepcut_api, deepcut_worker TO group_owner WITH ADMIN OPTION")
        db.execute("CREATE DATABASE deepcut_test_group OWNER group_owner")
    try:
        url = make_conninfo(root, user="group_owner", password="x")
        migrate(url, role)
        with psycopg.connect(root) as db:
            for email, since in (("ann@example.com", 1), ("bob@example.com", None)):
                db.execute("WITH p AS (INSERT INTO people (email, created_at, seen_at, helps_since) VALUES (%s, 0, 0, %s) RETURNING id) INSERT INTO ratings (video, topic, good, at, person) SELECT 'v', 't', true, 0, id FROM p", (email, since))
        def count(db, table): return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        with psycopg.connect(url) as db:
            assert count(db, "ratings") == count(db, "people") == count(db, "group_ratings('x')") == 0          # by itself it sees none
            size, answers, _ = group.read(db)
            assert size == len(answers) == 1 and count(db, "ratings") == count(db, "people") == 1               # not even by asking the tables
            db.rollback()
            assert count(db, "ratings") == 0
        group.main(url, ["report"]); group.main(url, ["check"])
    finally:
        with psycopg.connect(urls["owner"], autocommit=True) as db:
            db.execute("DROP DATABASE deepcut_test_group WITH (FORCE)"); db.execute("DROP OWNED BY group_owner CASCADE"); db.execute("DROP ROLE group_owner")

def test_nobody_else_can_ask(people, filled):
    for role in ("api", "worker"):
        for what in ("group_ratings('x')", "group_tests('x')"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), filled[role].transaction() as db: db.execute(f"SELECT * FROM {what}")
        with filled["api"].transaction() as db:
            db.execute("SELECT set_config('app.helping', 'on', true)")
            assert db.execute("SELECT count(*) FROM ratings").fetchone() == (0,)

def test_the_report_leaves_out_small_groups(people, urls, owner, capsys):
    _, videos = people
    title, channel = owner.execute("SELECT title, channel FROM videos WHERE id = %s", (videos[0],)).fetchone()
    group.main(urls["owner"], ["report"])
    said = capsys.readouterr().out
    assert "6 people agreed" in said and channel in said and "@" not in said
    owner.execute("UPDATE people SET helps_since = NULL WHERE email IN ('p0@example.com', 'p1@example.com')")
    group.main(urls["owner"], ["report"])
    assert channel not in capsys.readouterr().out


def test_learned_weights_count_for_everyone_until_taken_back(people, client, urls, monkeypatch, capsys):
    made, _ = people
    learned = {**TODAY, "depth": 0, "niche": .45}
    monkeypatch.setattr(group, "check", lambda *_: {"people": 12, "weights": learned, "before": .6, "after": .7, "interval": (.05, .15), "better": True})
    topic, c, own = TOPICS[0]["id"], client(made[6]), client(made[5])
    own.post("/api/settings", json={"tuning": {"depth": .9}})
    def scores(): return {v["id"]: v["score"] for v in c.get("/api/feed", params={"topics": topic}).json()["feeds"][topic]}
    before = scores()
    group.main(urls["owner"], ["check"])
    assert scores() == before and c.get("/api/taste").json()["defaults"] == DEFAULTS
    group.main(urls["owner"], ["use"])
    assert scores() != before and c.get("/api/taste").json()["defaults"] == {**DEFAULTS, **learned}
    assert Library(own.app.state.database, made[5].id, TOPICS).personal_input()["tuning"] == {**learned, "depth": .9}
    group.main(urls["owner"], ["back"])
    assert scores() == before and c.get("/api/taste").json()["defaults"] == DEFAULTS

def test_a_test_says_which_weights_it_was_made_with(people, filled, urls, owner):
    made, _ = people
    Library(filled["worker"]).set_kv("group", {"weights": {**TODAY, "depth": 0}, "at": 77, "people": 12, "before": None})
    from engine import Engine
    from tastetest import TasteTest
    asked = []
    class Spy(Engine):
        def rank(self, request): asked.append(request["tuning"]); return super().rank(request)
    mine = Library(filled["api"], made[0].id, TOPICS)
    TasteTest(mine, Spy()).start(TOPICS[0]["id"])
    assert asked[0]["depth"] == 0 and mine.tests()[0]["version"] == 77
