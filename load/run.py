#!/usr/bin/env python3
"""Measures how much the hosted Deepcut can take, on this computer only.

    python load/run.py --copies 1 --rates 0.5,1,2,3 --seconds 20 --out load/results

Starts N copies of the api, each on one processor core of its own like one container in the cloud, behind nginx and pgbouncer, and sends
visits with k6. Nothing asks YouTube for anything. Needs nginx, pgbouncer, redis-server, k6, the built engine, hosted/requirements.txt,
and a Postgres that may be filled and emptied, in TEST_DATABASE_URL as for the tests.
"""
import argparse, hashlib, json, os, platform, random, secrets, shutil, subprocess, sys, tempfile, time, uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
import ssl
import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "server")]
from hosted.db import Database
from hosted.library import Library
from hosted.migrate import fill, migrate, read

SECRET = "only-for-the-load-test"
VISIT = 6                                                                       # seconds that most visits take
FRONT, POOL, REDIS, FIRST = 18443, 16432, 16379, 18001
ANY = ssl._create_unverified_context()


def address(url, **new):
    """Another user, password, host or database in the same address."""
    p = urlsplit(url)
    user, password, host, port = (new.get(k, v) for k, v in (("user", p.username), ("password", p.password), ("host", p.hostname), ("port", p.port or 5432)))
    return urlunsplit((p.scheme, f"{user}{':' + password if password else ''}@{host}:{port}", "/" + new.get("name", p.path.lstrip("/")), "", ""))


def people(url, n):
    """People who have used Deepcut for a while: 5 topics, 60 ratings, 40 watched, a week of videos shown. Each is signed in already,
    because signing in is limited to a few tries an hour, and that shouldn't be turned off for anything."""
    rng, topics = random.Random(7), [t for t in read("server/topics.json")]
    sections, plain = [t["id"] for t in topics if t.get("section")], [t["id"] for t in topics if not t.get("section")]
    made = []
    with psycopg.connect(url, autocommit=True) as db:
        videos = [r[0] for r in db.execute("SELECT id FROM videos ORDER BY id")]
        for i in range(n): made.append({"id": str(db.execute("INSERT INTO people (email, created_at, seen_at) VALUES (%s, 0, 0) RETURNING id", (f"load{i}@example.com",)).fetchone()[0])})
    database, now = Database(address(url, user="deepcut_api", password=SECRET)), int(time.time())
    database.open()
    for p in made:
        picks, some = rng.sample(plain, 5), rng.sample(videos, 60)
        p["cookie"] = f"__Host-deepcut={(secret := secrets.token_urlsafe(32))}"
        p["topics"] = picks + sections                                          # what the app asks for
        with database.transaction(p["id"]) as db, db.cursor() as c:
            c.execute("INSERT INTO sessions (hash, person, device, started_at, seen_at) VALUES (%s, %s, 'load test', %s, %s)", (hashlib.sha256(secret.encode()).digest(), p["id"], now, now))
            c.executemany("INSERT INTO ratings (video, topic, good, at) VALUES (%s, %s, %s, %s)", [(v, picks[0], rng.random() < .7, now) for v in some])
            c.executemany("INSERT INTO watched (video, at) VALUES (%s, %s)", [(v, now) for v in some[:40]])
            c.executemany("INSERT INTO shown (video, day) VALUES (%s, %s)", [(v, now // 86400 - d) for d in range(1, 8) for v in rng.sample(videos, 24)])
        Library(database, uuid.UUID(p["id"]), topics).save_settings({"picks": picks, "onboarded": True})
    database.close()
    return made


class Stack:
    """Everything between k6 and Postgres."""
    def __init__(self, owner):
        self.folder, self.started, self.owner, self.name = Path(tempfile.mkdtemp(prefix="deepcut-load-")), [], owner, f"deepcut_load_{uuid.uuid4().hex[:8]}"

    def up(self, copies, cores, n_people):
        owner = self.owner
        with psycopg.connect(owner, autocommit=True) as db: db.execute(f"CREATE DATABASE {self.name}")
        url = address(owner, name=self.name)
        migrate(url, {"deepcut_api": SECRET, "deepcut_worker": SECRET})
        fill(url)
        self.people = self.folder / "people.json"
        self.people.write_text(json.dumps(people(url, n_people)))
        with psycopg.connect(url, autocommit=True) as db:
            db.execute("ANALYZE")
            self.videos = db.execute("SELECT count(*) FROM videos").fetchone()[0]
        host = urlsplit(url)
        (self.folder / "users").write_text(f'"deepcut_api" "{SECRET}"\n')
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "2", "-subj", "/CN=localhost",
                        "-keyout", self.folder / "tls.key", "-out", self.folder / "tls.crt"], check=True, capture_output=True)
        ini = (ROOT / "hosted" / "pgbouncer.ini").read_text()
        ours = {"deepcut": f"host={host.hostname} port={host.port or 5432} dbname={self.name}", "listen_addr": "127.0.0.1", "listen_port": POOL, "auth_file": self.folder / "users",
                "unix_socket_dir": "", "client_tls_key_file": self.folder / "tls.key", "client_tls_cert_file": self.folder / "tls.crt"}
        # The pool's own settings stay. Only the way to this computer's Postgres isn't encrypted.
        lines = [l for l in ini.splitlines() if l.split(" =")[0] not in {*ours, "server_tls_sslmode", "server_tls_ca_file"}]
        at = lines.index("[pgbouncer]")
        (self.folder / "pgbouncer.ini").write_text("\n".join([*lines[:at], f"deepcut = {ours.pop('deepcut')}", "[pgbouncer]", *(f"{k} = {v}" for k, v in ours.items()), *lines[at + 1:]]))
        upstream = "".join(f"server 127.0.0.1:{FIRST + i} max_fails=0;" for i in range(copies))
        (self.folder / "nginx.conf").write_text(f"""daemon off; worker_processes 1; error_log stderr error; pid {self.folder}/nginx.pid; events {{ worker_connections 4096; }}
http {{ access_log off; client_body_temp_path {self.folder}/b; proxy_temp_path {self.folder}/p; fastcgi_temp_path {self.folder}/f; uwsgi_temp_path {self.folder}/u; scgi_temp_path {self.folder}/s;
upstream api {{ least_conn; {upstream} keepalive 64; }}
server {{ listen 127.0.0.1:{FRONT} ssl; ssl_certificate {self.folder}/tls.crt; ssl_certificate_key {self.folder}/tls.key;
location / {{ proxy_pass https://api; proxy_http_version 1.1; proxy_set_header Connection ""; proxy_set_header X-Deepcut-Address $remote_addr; proxy_next_upstream off; }} }} }}""")
        others = ",".join(map(str, range(copies, cores)))
        pooler = ["pgbouncer", *(["-u", "nobody"] if os.getuid() == 0 else []), self.folder / "pgbouncer.ini"]
        if os.getuid() == 0: subprocess.run(["chown", "-R", "nobody", self.folder], check=True)
        self.start(pooler, others)
        self.start(["redis-server", "--port", REDIS, "--bind", "127.0.0.1", "--save", "", "--requirepass", SECRET, "--dir", self.folder], others)
        env = {**os.environ, "PUBLIC_ORIGIN": f"https://127.0.0.1:{FRONT}", "DATABASE_URL": f"postgresql://deepcut_api@127.0.0.1:{POOL}/deepcut?sslmode=require", "DATABASE_URL_PASSWORD": SECRET,
               "REDIS_URL": f"redis://127.0.0.1:{REDIS}/0", "REDIS_URL_PASSWORD": SECRET, "PYTHONPATH": str(ROOT)}
        # The image's own command with these certificates, so the limits are the ones of the release.
        command = json.loads((ROOT / "hosted" / "Dockerfile").read_text().rsplit("CMD ", 1)[1])
        for flag, value in (("--host", "127.0.0.1"), ("--ssl-keyfile", self.folder / "tls.key"), ("--ssl-certfile", self.folder / "tls.crt")): command[command.index(flag) + 1] = value
        self.api = []
        for i in range(copies):
            command[command.index("--port") + 1] = str(FIRST + i)
            self.api.append(self.start([sys.executable, "-m", *command], str(i), env=env))
        self.start(["nginx", "-c", self.folder / "nginx.conf"], others)
        for i in range(copies): self.wait(FIRST + i)
        self.wait(FRONT)
        self.others = others

    def start(self, command, cores, **more):
        name = Path(str(command[0])).name
        p = subprocess.Popen(["taskset", "-c", cores, *map(str, command)], stdout=open(self.folder / f"{name}-{len(self.started)}.log", "w"), stderr=subprocess.STDOUT, cwd=ROOT, **more)
        self.started.append(p)
        return p

    def wait(self, port):
        for _ in range(100):
            try: return urlopen(f"https://127.0.0.1:{port}/readyz", context=ANY, timeout=2).read()
            except OSError: time.sleep(.2)
            if any(p.poll() is not None for p in self.started): break
        logs = "\n".join(f"{f.name}: {f.read_text()[-600:]}" for f in self.folder.glob("*.log"))
        raise SystemExit(f"Port {port} doesn't answer.\n{logs}")

    def used(self):
        """Seconds of processor time of each copy so far, with the ranking programs it ran, and its largest memory in MB."""
        tick, out = os.sysconf("SC_CLK_TCK"), []
        for p in self.api:
            fields = Path(f"/proc/{p.pid}/stat").read_text().rsplit(")", 1)[1].split()
            peak = next(int(l.split()[1]) / 1024 for l in Path(f"/proc/{p.pid}/status").read_text().splitlines() if l.startswith("VmHWM"))
            out.append((sum(map(int, fields[11:15])) / tick, peak))
        return out

    def faults(self):
        """The last answers that were neither right nor a request to wait, from the logs of the copies. They name routes, not people."""
        lines = [l for f in sorted(self.folder.glob("python*.log")) for l in f.read_text().splitlines()]
        return [l for l in lines if '"error"' in l or ('"status": ' in l and not any(f'"status": {c}' in l for c in ("2", "429", "503")))][-10:]

    def stop(self):
        for p in reversed(self.started): p.terminate()
        for p in self.started:
            try: p.wait(25)
            except subprocess.TimeoutExpired: p.kill()
        with psycopg.connect(self.owner, autocommit=True) as db: db.execute(f"DROP DATABASE IF EXISTS {self.name} WITH (FORCE)")
        shutil.rmtree(self.folder, ignore_errors=True)


def step(stack, rate, seconds):
    summary, began = stack.folder / "k6.json", time.monotonic()
    k6 = subprocess.Popen(["taskset", "-c", stack.others, "k6", "run", "--quiet", "--no-usage-report", "--summary-export", str(summary), str(ROOT / "load" / "visits.js")], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                          env={**os.environ, "BASE": f"https://127.0.0.1:{FRONT}", "PEOPLE": str(stack.people), "RATE": str(rate), "SECONDS": str(seconds)})
    time.sleep(min(VISIT, seconds / 2))                                         # the processor is measured while visits are in every stage
    before, since = stack.used(), time.monotonic()
    time.sleep(seconds - (since - began))
    after, window = stack.used(), time.monotonic() - since
    errors = k6.communicate()[1]
    if not summary.exists(): raise SystemExit(errors[-2000:])
    for line in sorted(set(errors.splitlines()))[:5]: print("       ", line[:300])
    took, m = time.monotonic() - began, json.loads(summary.read_text())["metrics"]
    count = lambda name: m.get(name, {}).get("count", 0)
    def route(r):
        d = m.get(f"http_req_duration{{route:{r},expected_response:true}}", {})
        return {"requests": count(f"http_reqs{{route:{r}}}"), **{k: round(d.get(v, 0), 1) for k, v in (("median_ms", "med"), ("p95_ms", "p(95)"), ("p99_ms", "p(99)"))}}
    return {"visits_per_second": rate, "requests": count("http_reqs"), "requests_per_second": round(count("http_reqs") / took, 1), "told_to_wait": count("told_to_wait"), "broken": count("broken"), "visits_not_started": count("dropped_iterations"),
            "cpu_of_each_copy": [round((b[0] - a[0]) / window, 2) for a, b in zip(before, after)], "memory_mb": [round(b[1]) for b in after],
            "routes": {r: route(r) for r in ("state", "feed", "find", "ask", "taste", "shown", "started", "rate", "save")}}


def machine():
    cpu = next((l.split(":")[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines() if l.startswith("model name")), platform.machine())
    memory = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30)
    return f"{cpu}, {os.cpu_count()} cores, {memory} GB, {platform.system()} {platform.release()}, Python {platform.python_version()}"


if __name__ == "__main__":
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--copies", type=int, default=1)
    ask.add_argument("--rates", default="0.5,1,2", help="visits a second, one step each")
    ask.add_argument("--seconds", type=int, default=20)
    ask.add_argument("--people", type=int, default=200)
    ask.add_argument("--out", help="a folder for the numbers as JSON")
    ask.add_argument("--check", action="store_true", help="fail if any answer was wrong, for CI")
    a = ask.parse_args()
    cores = os.cpu_count()
    if a.copies >= cores: raise SystemExit(f"{a.copies} copies need more than {a.copies} cores: the database and k6 need some too.")
    missing = [x for x in ("nginx", "pgbouncer", "redis-server", "k6", "taskset", "openssl") if not shutil.which(x)]
    if missing: raise SystemExit("Not installed: " + ", ".join(missing))
    stack, steps = Stack(os.environ["TEST_DATABASE_URL"]), []
    try:
        stack.up(a.copies, cores, a.people)
        step(stack, .5, 5)                                                      # warm up, not counted
        for rate in a.rates.split(","):
            s = step(stack, float(rate), a.seconds)
            steps.append(s)
            f = s["routes"]["feed"]
            print(f"{rate:>5} visits/s  {s['requests_per_second']:>6} requests/s  feed median {f['median_ms']:>7} ms, p95 {f['p95_ms']:>7} ms  cpu {s['cpu_of_each_copy']}  told to wait {s['told_to_wait']}  broken {s['broken']}", flush=True)
        if any(s["broken"] for s in steps): print("\n".join(stack.faults()))
    finally: stack.stop()
    answer = {"machine": machine(), "copies": a.copies, "videos": stack.videos, "people": a.people, "seconds": a.seconds, "commit": subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(), "steps": steps}
    if a.out:
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / f"copies-{a.copies}.json").write_text(json.dumps(answer, indent=1) + "\n")
    if a.check and any(s["broken"] for s in steps): raise SystemExit("Some answers were neither right nor a request to wait.")
