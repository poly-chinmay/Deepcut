"""The sign-in and account screens in a browser, against the real hosted server. Needs node with playwright, and is skipped without."""
import contextlib, os, shutil, socket, subprocess, threading, time
from pathlib import Path
import pytest, uvicorn
from hosted import accounts
from hosted.app import create_app
from hosted.db import Database
from engine import Engine
from conftest import TOPICS

SECTIONS = [{"id": name.lower().replace(" ", "-"), "name": name, "group": "Sections", "section": True, "queries": [name], "terms": [name]} for name in ("Comedy", "While you eat", "History")]      # the widest header

HERE = Path(__file__).resolve().parent
FIND = "try { require('playwright') } catch { require('/opt/node-tools/node_modules/playwright') }"
ready = shutil.which("node") and subprocess.run(["node", "-e", FIND], cwd=HERE, capture_output=True).returncode == 0


@contextlib.contextmanager
def served(urls, tmp_path, monkeypatch, topics, **more):
    """The hosted server over HTTPS, as its origin. Each code goes to a file with the name of its email."""
    def add(db, kind, payload, key=None): (tmp_path / payload["to"]).write_text(payload["values"]["code"]); return True
    monkeypatch.setattr(accounts.jobs, "add", add)
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    origin, key, cert = f"https://localhost:{port}", str(tmp_path / "key.pem"), str(tmp_path / "cert.pem")      # Safari keeps the real cookies only with HTTPS, also on localhost
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost", "-keyout", key, "-out", cert], check=True, capture_output=True)
    server = uvicorn.Server(uvicorn.Config(create_app(Database(urls["api"]), origin, topics, engine=Engine(tmp_path / "no-program"), **more), host="127.0.0.1", port=port, log_level="warning", ssl_keyfile=key, ssl_certfile=cert))
    thread = threading.Thread(target=server.run); thread.start()
    try: yield origin
    finally: server.should_exit = True; thread.join()


@pytest.mark.skipif(not ready, reason="needs node and playwright")
def test_the_screens(urls, filled, owner, tmp_path, monkeypatch):
    """The browser test asks for changes in the database by making a file."""
    with served(urls, tmp_path, monkeypatch, TOPICS + SECTIONS) as origin: look(origin, owner, tmp_path)

def look(origin, owner, tmp_path):
    page = subprocess.Popen(["node", str(HERE / "account.e2e.js"), origin, str(tmp_path)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=dict(os.environ))
    try:
        said = []
        reader = threading.Thread(target=lambda: said.extend(page.stdout)); reader.start()
        for _ in range(1200):
            if page.poll() is not None: break
            for name, sql in (("make-old", "UPDATE sessions SET started_at = started_at - 700"), ("end-all", "DELETE FROM sessions")):
                if (tmp_path / name).exists(): owner.execute(sql); (tmp_path / name).unlink()
            time.sleep(.1)
        else: page.kill()
        reader.join()
        print("".join(said))
        assert page.returncode == 0, "".join(said)
        assert owner.execute("SELECT email FROM people").fetchall() == [("bob@example.com",)]
    finally:
        page.kill()
