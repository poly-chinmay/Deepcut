"""Sends the videos this computer collects to the online Deepcut. Off until an address is set.

python3 server/send.py https://deepcut.example    start sending there. Makes a key, and says what to set online
python3 server/send.py                            say how it is going
python3 server/send.py off                        stop

While Deepcut runs it looks once an hour for what is new or different since the last time, so days without internet are caught up
by themselves. Only videos, channels, searches and chapters of Deepcut's own topics are sent. Nothing that you did, rated or set,
and nothing of topics that you added.
"""
import hashlib, json, os, secrets, ssl, sys, threading, time, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from library import UNITS, marks

EVERY, AFTER_TROUBLE, LOOK = 3600, 600, 60      # seconds
MOST = 18_000                                   # bytes in one batch. The online side takes 20,000 in one request
VALUES = 1_000                                  # and the firewall there looks at 1,200 single values at most
ODD = 50                                        # so many refused entries in one go mean that something else is wrong
WINDOW = 10                                     # batches on their way at once
PATIENCE = 120                                  # seconds for the other side to save them
TABLE = "CREATE TABLE IF NOT EXISTS sent (item TEXT PRIMARY KEY, hash TEXT NOT NULL)"
NAMES = {seconds: name for name, seconds in UNITS.items()}
KINDS = ("videos", "channels", "searches", "inside")       # in this order: a search can only point to videos that are there


class Trouble(Exception):
    """Sending stopped. It goes on later where it was."""

class Refusal(Trouble):
    """The other side says that something in the batch is not right."""


def text(x): return json.dumps(x, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
def short(x): return hashlib.sha256(text(x).encode()).hexdigest()[:24]


# Settings: one file that only this user can read, because it has the key

def read_settings(folder):
    try: s = json.loads((Path(folder) / "send.json").read_text("utf8"))
    except (OSError, ValueError): return None
    return s if isinstance(s, dict) and isinstance(s.get("to"), str) and isinstance(s.get("key"), str) and address_ok(s["to"]) else None

def address_ok(url):
    try: parts = urlsplit(url); parts.port
    except ValueError: return False
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username and parts.path in ("", "/") and not parts.query

def write_private(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    if temp.exists(): temp.unlink()
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8") as f: json.dump(value, f)
    os.replace(temp, path)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key goes to the address that was set and nowhere else."""
    def redirect_request(self, *a): return None


class Online:
    """The other side."""
    def __init__(self, settings):
        self.url, self.key = settings["to"].rstrip("/") + "/api/library", settings["key"]
        self.opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=settings.get("ca"))))

    def __call__(self, batch=None):
        """Sends a batch, or asks what has arrived."""
        headers = {"Authorization": f"Bearer {self.key}", "User-Agent": "Deepcut", "Accept": "application/json", "X-Feed": "1", **({"Content-Type": "application/json"} if batch else {})}
        try:
            with self.opener.open(urllib.request.Request(self.url, text(batch).encode() if batch else None, headers), timeout=20) as r: return json.loads(r.read(1_000_000))
        except urllib.error.HTTPError as e:
            e.close()
            if e.code in (429, 503):
                wait = e.headers.get("Retry-After", "")
                raise Later(min(PATIENCE, int(wait)) if wait.isdigit() else 30) from e
            if e.code == 401: raise Trouble("The online Deepcut doesn't know this key. Set what `python3 server/send.py` says there.") from e
            if e.code in (400, 403, 413): raise Refusal(f"The online Deepcut refused a batch ({e.code}).") from e
            raise Trouble(f"The online Deepcut answered with {e.code}.") from e
        except (OSError, ValueError) as e: raise Trouble(f"The online Deepcut can't be reached ({type(getattr(e, 'reason', e)).__name__}).") from e


class Later(Exception):
    def __init__(self, seconds): super().__init__(seconds); self.seconds = seconds


# What there is to send

def items(library, topics):
    """{kind: {item: what to send}}: all that these topics lead to, which are topics that come with Deepcut."""
    topics = sorted(set(topics) & {t["id"] for t in library.topics() if not t.get("custom")})
    m, out = marks(topics), {k: {} for k in KINDS}
    with library.lock:                                               # one moment, not a mix of two
        for id, title, channel, channel_id, views, secs, published_at, snippet, unit in library.rows(f"""SELECT id, title, channel, channel_id, views, secs, published_at, snippet, unit FROM videos
                WHERE id IN (SELECT video FROM hits JOIN searches ON n = search WHERE topic IN ({m})) OR channel_id IN (SELECT channel FROM links WHERE topic IN ({m}))""", *topics, *topics):
            out["videos"]["v " + id] = {"id": id, "title": title, "channel": channel, "channel_id": channel_id, "views": views, "secs": secs,
                                        "published_at": published_at, "age_unit": NAMES.get(unit), "snippet": snippet}
        focus, channels = library.get_kv("focus", {}), out["channels"]
        for topic, source, id, name, handle, at in library.rows(f"SELECT topic, source, id, name, handle, at FROM links JOIN channels ON id = channel WHERE topic IN ({m}) ORDER BY topic", *topics):
            channels.setdefault("c " + id, {"id": id, "name": name, "handle": handle, "at": at, "topics": []})["topics"].append({"id": topic, "source": source, "focus": focus.get(topic, {}).get(id)})
        # Channels that turned out to be about something else. They may have been sent before, or have come with Deepcut.
        misfits = (library.get_kv("collector", None) or {}).get("misfits", {})
        gone = {c for t in topics for c in misfits.get(t, [])} | {i[2:] for i, in library.rows("SELECT item FROM sent WHERE item LIKE 'c %'")}
        for id in sorted(gone): channels.setdefault("c " + id, {"id": id, "name": None, "handle": None, "at": None, "topics": []})
        found = {}
        for topic, query, at, video in library.rows(f"SELECT topic, query, at, video FROM searches LEFT JOIN hits ON n = search WHERE topic IN ({m}) ORDER BY n, rank", *topics):
            s = found.setdefault((topic, query), {"topic": topic, "query": query, "at": at, "ids": []})
            if video: s["ids"].append(video)
        out["searches"] = {f"s {t} {q}": s for (t, q), s in found.items()}
        for video, at, source, chapters in library.rows("SELECT video, at, source, chapters FROM inside"):
            if "v " + video in out["videos"]: out["inside"]["i " + video] = {"video": video, "at": at, "source": source, "chapters": json.loads(chapters)}
    return out


def count(x): return sum(map(count, x.values() if isinstance(x, dict) else x)) if isinstance(x, (dict, list)) else 1


def batches(listed):
    """Lists of (item, what to send), each small enough. One that is too large by itself is left to be refused here."""
    now, size, values = [], 0, 0
    for item, what in listed:
        n, v = len(text(what).encode()) + 1, count(what)
        if now and (size + n > MOST or values + v > VALUES): yield now; now, size, values = [], 0, 0
        now.append((item, what)); size += n; values += v
    if now: yield now


class Sender:
    def __init__(self, library, folder, online=Online, sleep=None):
        self.library, self.folder, self.online = library, Path(folder), online
        self.ended = threading.Event()
        self.sleep, self.thread = sleep or self.ended.wait, None
        self.next, self.last = 0, None

    def start(self):
        self.thread = threading.Thread(target=self.run, name="sender", daemon=True)
        self.thread.start()

    def stop(self):
        self.ended.set()
        if self.thread: self.thread.join(1)

    def run(self):
        while not self.ended.wait(LOOK):
            try: self.look()
            except Exception as e:                                   # such as a full disk. Deepcut itself goes on
                if not self.ended.is_set(): print(f"Sending: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    def look(self):
        """Once a minute, so a new address works without a restart. Sends when it is time."""
        settings = read_settings(self.folder)
        if not settings: self.last = None; return
        if settings == self.last and time.time() < self.next <= time.time() + EVERY: return
        self.last, self.next = settings, time.time() + AFTER_TROUBLE
        try:
            counts = self.send(settings)
            self.next = time.time() + EVERY
            said = {"ok": True, **counts}
            if any(counts.values()): print(f"Sent to {settings['to']}:", ", ".join(f"{n} {k}" for k, n in counts.items() if n), file=sys.stderr, flush=True)
        except Trouble as e:
            said = {"ok": False, "message": str(e)}
            if not self.ended.is_set(): print(f"Sending: {e}", file=sys.stderr, flush=True)
        write_private(self.folder / "send-status.json", {**said, "at": int(time.time())})

    def send(self, settings):
        """All that is new or different. Returns how many of each kind arrived, and how many were refused."""
        online = self.online(settings)
        with self.library.change() as db: db.execute(TABLE)
        there = self.patiently(online)
        self.know(settings["to"], there["id"])
        self.library.set_kv("needed", {"at": int(time.time()), "topics": {t: x["need"] / x["goal"] if x["goal"] else 0 for t, x in there["topics"].items()}})      # for collect.py
        counts = {**dict.fromkeys(KINDS, 0), "refused": 0}
        for kind, all_of_it in items(self.library, there["topics"]).items():
            sent = dict(self.library.rows("SELECT item, hash FROM sent"))
            waiting = list(batches([(i, x) for i, x in all_of_it.items() if sent.get(i) != short(x)]))
            while waiting:
                here, waiting = waiting[:WINDOW], waiting[WINDOW:]
                away = {}
                for batch in here:
                    if self.ended.is_set(): raise Trouble("Deepcut was closed.")
                    body = {kind: [x for _, x in batch]}
                    try: away[self.patiently(online, body)["batch"]] = batch
                    except Refusal:                                  # one odd entry must not hold up the others
                        if len(batch) > 1: waiting[:0] = [batch[:len(batch) // 2], batch[len(batch) // 2:]]; continue
                        counts["refused"] += 1
                        if counts["refused"] > ODD: raise
                        self.note(batch)                             # not again, unless it changes
                there = self.arrived(online, set(away))
                self.know(settings["to"], there["id"])
                for batch in away.values(): self.note(batch); counts[kind] += len(batch)
        return counts

    def patiently(self, online, batch=None):
        """A busy server is asked again when it says so."""
        for _ in range(5):
            try: return online(batch)
            except Later as e: self.sleep(e.seconds)
            if self.ended.is_set(): break
        raise Trouble("The online Deepcut is busy.")

    def arrived(self, online, wanted):
        """Waits until all of these are saved there. To be taken is not enough: only what is saved counts as sent."""
        for _ in range(PATIENCE):
            there = self.patiently(online)
            if wanted <= set(there["batches"]): return there
            self.sleep(1)
            if self.ended.is_set(): break
        raise Trouble("The online Deepcut took videos but didn't save them yet.")

    def know(self, to, id):
        """If the library there isn't the one we sent to, for example because it was made anew, all is sent again."""
        known = self.library.get_kv("sent_to")
        if known == [to, id]: return
        with self.library.change() as db:
            if known != [to, None]: db.execute("DELETE FROM sent")   # None: it had nothing yet, and got its id with our first batch
            self.library.put("sent_to", [to, id])

    def note(self, batch):
        with self.library.change() as db: db.executemany("INSERT OR REPLACE INTO sent VALUES (?,?)", [(i, short(x)) for i, x in batch])


def main(args, folder):
    settings, file = read_settings(folder), folder / "send.json"
    if args == ["off"]:
        for f in (file, folder / "send-status.json"):
            if f.exists(): f.unlink()
        return "Nothing is sent any more. What was sent stays online."
    if args:
        ca = None
        if len(args) == 3 and args[1] == "--ca": ca = str(Path(args[2]).resolve())        # for a test on this computer, whose certificate nobody else knows
        elif len(args) != 1: sys.exit(__doc__)
        to = args[0].rstrip("/")
        if not address_ok(to): sys.exit("The address must look like https://deepcut.example")
        if not settings or settings["to"] != to: settings = {"to": to, "key": secrets.token_urlsafe(32)}      # a new address never gets an old key
        settings = {**{k: settings[k] for k in ("to", "key")}, **({"ca": ca} if ca else {})}
        write_private(file, settings)
    if not settings: return "Off. Nothing is sent. To start: python3 server/send.py https://the-address"
    try: said = json.loads((folder / "send-status.json").read_text("utf8"))
    except (OSError, ValueError): said = None
    when = said and time.strftime("%d %b %H:%M", time.localtime(said["at"]))
    return "\n".join([f"Sends to {settings['to']} once an hour while Deepcut runs.",
        "Not sent yet. It begins within a minute if Deepcut is running." if not said or args else f"Last time, {when}: " + (said.get("message") or ", ".join(f"{said[k]} {k}" for k in (*KINDS, "refused") if said.get(k)) or "nothing new."),
        f"The online Deepcut needs this setting, which is not secret: LIBRARY_FINGERPRINT={hashlib.sha256(settings['key'].encode()).hexdigest()}"])


if __name__ == "__main__": print(main(sys.argv[1:], Path(os.environ.get("STATE_DIR") or Path(__file__).resolve().parent / "state")))
