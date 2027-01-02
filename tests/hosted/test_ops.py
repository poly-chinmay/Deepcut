"""The whole setup of compose.yaml, used as people and as whoever runs it: signing in with a mailed code, losing the database and getting
it back from a backup, and bringing out a good and a broken release while someone uses Deepcut. Needs Docker, the image deepcut:latest and the ports 8443 and 8025:

    TEST_STACK=1 python -m pytest tests/hosted/test_ops.py
"""
import json, os, re, subprocess, threading, time, uuid
import httpx, pytest
from hosted import legal
from conftest import ROOT

if not os.environ.get("TEST_STACK"): pytest.skip("Set TEST_STACK=1, as this file says.", allow_module_level=True)
ORIGIN, PROJECT = "https://localhost:8443", "deepcut-drill"


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    settings = tmp_path_factory.mktemp("drill") / "env"
    env = {**os.environ, "COMPOSE_PROJECT_NAME": PROJECT, "DEEPCUT_ENV": str(settings), "DEPLOY_WAIT": "30"}
    def go(*command, ok=True, **more):
        r = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, **more)
        assert not ok or r.returncode == 0, f"{command}\n{r.stdout[-2000:]}\n{r.stderr[-3000:]}"
        return r
    go("docker", "compose", "up", "-d", "--no-build", "--wait")
    yield go
    go("docker", "compose", "down", "-v", "--timeout", "5")
    for release in ("drill-good", "drill-broken"): subprocess.run(["docker", "image", "rm", f"deepcut:{release}"], capture_output=True)


def sql(run, text, database="deepcut"): return run("docker", "compose", "exec", "-T", "postgres", "psql", "-U", "deepcut_owner", "-qAt", "-d", database, input=text).stdout.strip()

def person(email):
    """Signs in as a browser would: through the edge, with the code from the mail."""
    c = httpx.Client(base_url=ORIGIN, verify=False, headers={"X-Feed": "1", "Origin": ORIGIN}, timeout=20)
    assert c.post("/api/account/code", json={"email": email}).status_code == 202
    for _ in range(40):
        found = httpx.get("http://localhost:8025/api/v1/search", params={"query": f"to:{email}"}).json()["messages"]
        if found: break
        time.sleep(.25)
    code = re.search(r"\b\d{8}\b", found[0]["Snippet"])[0]
    asked = {"email": email, "code": code}
    assert c.post("/api/account/session", json=asked).status_code == 409
    assert c.post("/api/account/session", json={**asked, "agreed": legal.TERMS}).status_code == 201
    return c

def new(name): return f"{name}-{uuid.uuid4().hex[:6]}@example.com"

def fingerprints(run):
    """{table: a sum of everything in it}, without what belongs to people who are gone."""
    tables = sql(run, "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN ('jobs', 'leases', 'erased', 'codes', 'kv') ORDER BY 1").split()
    return dict(line.split("|") for line in sql(run, "\n".join(f"SELECT '{t}', md5(coalesce(string_agg(t::text, ',' ORDER BY t::text), '')) FROM {t} t;" for t in tables)).splitlines())


def test_signing_in_through_everything(run):
    c = person(new("ann"))
    state = c.get("/api/state")
    assert state.status_code == 200 and state.json()["account"]["email"].startswith("ann-")
    assert c.get("/readyz").status_code == 404 and httpx.get(ORIGIN + "/api/state", verify=False).status_code == 401
    for page in ("/", "/about.html", "/about/about.css", "/legal/privacy.html"): assert httpx.get(ORIGIN + page, verify=False).status_code == 200, page
    logs = run("docker", "compose", "logs", "api", "worker", "edge").stdout
    assert "ann-" not in logs and "127.0.0.1" not in logs.split("edge", 1)[-1].replace('"from":"127.0.0.0"', "")


def test_a_lost_database_comes_back(run, tmp_path):
    ann, bob = person(new("ann")), person(new("bob"))
    video = sql(run, "SELECT id FROM videos ORDER BY n LIMIT 1")
    for c in (ann, bob): assert c.post("/api/rate", json={"id": video, "good": True}).status_code == 200
    bobs = sql(run, "SELECT id FROM people WHERE email LIKE 'bob-%'")
    file = run("ops/backup.sh").stdout.strip()
    try:
        assert (ROOT / file).stat().st_mode & 0o077 == 0
        # Bob leaves after the backup, which still has him. Then everything is lost, and only the backup and the logs are left.
        assert bob.request("DELETE", "/api/account", json={"email": bob.get("/api/account").json()["email"]}).status_code == 200
        before = fingerprints(run)
        logs = run("docker", "compose", "logs", "--no-log-prefix", "api").stdout
        (tmp_path / "erased").write_text("\n".join(l for l in logs.splitlines() if '"erased"' in l))
        run("docker", "compose", "stop", "api", "worker", "pgbouncer")
        run("docker", "compose", "rm", "-sfv", "postgres"); run("docker", "volume", "rm", f"{PROJECT}_database")
        run("docker", "compose", "up", "-d", "--no-deps", "--wait", "postgres")
        began = time.time()
        said = run("ops/restore.sh", file, "--switch", "--erased", str(tmp_path / "erased")).stdout
        print(said, f"{time.time() - began:.0f} s")
        assert fingerprints(run) == before and bobs not in sql(run, "SELECT id FROM people").split()
        assert [r["id"] for r in ann.get("/api/taste").json()["ratings"]] == [video] and bob.get("/api/state").status_code == 401
        person(new("carol"))                                         # new people can join as well
    finally: (ROOT / file).unlink()


def test_looking_at_a_backup_changes_nothing(run):
    file = run("ops/backup.sh").stdout.strip()
    try:
        before = fingerprints(run)
        assert "nothing uses it" in run("ops/restore.sh", file).stdout
        assert fingerprints(run) == before and sql(run, "SELECT count(*) FROM videos", "deepcut_restored") == sql(run, "SELECT count(*) FROM videos")
    finally: (ROOT / file).unlink()


def test_going_back_keeps_what_was_ended_and_removed(run):
    """A stolen phone that was signed out, and a video that had to go, must not come back with a backup."""
    eve, fay = person(new("eve")), person(new("fay"))
    gone, back = sql(run, "SELECT id FROM videos WHERE length(id) = 11 ORDER BY n DESC LIMIT 2").split()
    def support(*args): return run("docker", "compose", "run", "--rm", "-T", "migrate", "python", "-m", "hosted.support", *args).stdout
    support("remove", back)
    file = run("ops/backup.sh").stdout.strip()
    try:
        assert eve.request("DELETE", "/api/account/session").status_code == 200
        support("remove", gone); support("allow", back)
        run("ops/restore.sh", file, "--switch")
        assert fay.get("/api/account").status_code == 200
        assert sql(run, "SELECT count(*) FROM sessions WHERE person = (SELECT id FROM people WHERE email LIKE 'eve-%')") == "0"
        assert sql(run, f"SELECT count(*) FROM videos WHERE id = '{gone}'") == "0" and sql(run, "SELECT id FROM removed") == gone
        run("ops/restore.sh", file, "--switch", "--sign-out")
        assert fay.get("/api/account").status_code == 401
    finally: (ROOT / file).unlink()


def releases(run):
    ids = run("docker", "compose", "ps", "-q", "api", "worker").stdout.split()
    return sorted(run("docker", "inspect", "-f", "{{.Config.Image}}", *ids).stdout.split())

@pytest.fixture
def using(run):
    """Someone who looks and changes something all the time. Gives the list of what went wrong."""
    c, stop, wrong, done, waits = person(new("dan")), threading.Event(), [], [], []
    def go():
        n = 0
        while not stop.wait(.1):
            n += 1
            for again in (2, 1, 0):                                  # a 503 that says when to try again is tried twice more, as app/api.js does
                try: r = c.get("/api/account") if n % 2 else c.post("/api/settings", json={"length": "long"})
                except httpx.HTTPError as e: wrong.append(type(e).__name__); break
                if r.status_code == 200: done.append(200); break
                if r.status_code != 503 or not again: wrong.append(r.status_code); break
                waits.append(503); time.sleep(int(r.headers["Retry-After"]))
    t = threading.Thread(target=go); t.start()
    yield wrong, done, waits
    stop.set(); t.join()

def test_releases(run, using):
    wrong, done, waits = using
    def image(name, *lines): run("docker", "build", "-q", "-t", f"deepcut:{name}", "-", input="\n".join(["FROM deepcut:latest", *lines]))
    image("drill-good", "LABEL release=good"); image("drill-broken", 'CMD ["python", "-c", "raise SystemExit(1)"]')
    assert releases(run) == ["deepcut:latest"] * 3
    run("ops/deploy.sh", "drill-good")
    assert releases(run) == ["deepcut:drill-good"] * 3
    failed = run("ops/deploy.sh", "drill-broken", ok=False)
    assert failed.returncode == 1 and "goes on as before" in failed.stderr and releases(run) == ["deepcut:drill-good"] * 3
    began = time.time()
    run("ops/deploy.sh", "--back")
    print(f"back in {time.time() - began:.0f} s, {len(done)} requests answered, {len(waits)} after a wait, wrong: {wrong}")
    assert releases(run) == ["deepcut:latest"] * 3 and len(done) > 50 and not wrong and len(waits) < len(done) / 20
