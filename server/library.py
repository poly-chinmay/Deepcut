"""Everything Deepcut remembers, in one SQLite file: videos, where they were found, your topics, and what you told it.

The public methods of Library are the interface that the collector and the server use. Each is one transaction.
"""
import contextlib, datetime, json, os, re, sqlite3, statistics, sys, threading, time, unicodedata
from pathlib import Path
import inside
from rank import LIMITS               # how far each tuning value can go

SCHEMA = 2
MAX_CUSTOM = 30
CUSTOM_GROUP = "Your topics"
DAY = 86400
FIELDS = ("id", "title", "channel", "channel_id", "views", "secs", "published_at", "snippet")
# About 1,400 older videos came without a channel id. Outside the videos table their channel goes by its name, so it can be
# followed and hidden like any other. When YouTube gives the id, learn_channel() moves everything over.
BY_NAME = "name:"
CHANNEL = f"coalesce(videos.channel_id, '{BY_NAME}' || videos.channel)"
COLUMNS = ", ".join(CHANNEL if f == "channel_id" else f"videos.{f}" for f in FIELDS)
# How exact YouTube's "3 months ago" is. A smaller unit replaces an estimate made from a bigger one.
NIGHTS = 30                          # picks of the night that are kept, so none comes back within that time
# How taste changes: a rating counts half after HALF_LIFE days and never less than LEAST, and so does what you did without rating.
HALF_LIFE, LEAST = 45, .2
HABITS = dict(test=.5, finished=.4, saved=.4, opened=.2)       # next to 1 for a rating. Set by hand
SKIPPED, SKIPS = -.1, 3              # on screen in the feed on this many earlier days and never touched
REMEMBER = 30                        # days a video counts as shown; after that it may come back to the top
UNITS = {"s": 1, "m": 60, "h": 3600, "d": DAY, "w": 7 * DAY, "mo": 30.4 * DAY, "y": 365 * DAY}

# What ranking needs to know about a topic. A section (see topics.json) has all of them, other topics only the first two.
FOR_ENGINE = ("id", "terms", "by_channel", "avoid", "max_secs", "tuning")

SETTINGS = {"picks": [], "length": "any", "tuning": {}, "onboarded": False}
LENGTHS = ("any", "short", "middle", "long")

STOP_WORDS = set("""a an the and or of in on at to for from by with without about into over under is are be how what why
when who which do does it its my your our this that as vs versus introduction intro basics guide tutorial best
video videos course lecture lectures""".split())
# Things people build, where "from scratch" finds good long videos.
BUILDABLE = set("""ai ml llm llms api compiler compilers interpreter parser database databases kernel engine engines
programming code coding software app apps web language languages model models network networks neural algorithm
algorithms agent agents robot robots robotics electronics keyboard keyboards python rust javascript java go linux
server servers game games""".split())

TABLES = """
CREATE TABLE videos (n INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, title TEXT NOT NULL, channel TEXT, channel_id TEXT,
    views INTEGER, secs INTEGER, published_at INTEGER, snippet TEXT, unit REAL);
CREATE INDEX videos_channel ON videos (channel_id);
CREATE TABLE searches (n INTEGER PRIMARY KEY, topic TEXT NOT NULL, query TEXT NOT NULL, at INTEGER NOT NULL, UNIQUE (topic, query));
CREATE TABLE hits (search INTEGER NOT NULL, video TEXT NOT NULL, rank INTEGER NOT NULL, PRIMARY KEY (search, video)) WITHOUT ROWID;
CREATE INDEX hits_video ON hits (video);
CREATE TABLE channels (id TEXT PRIMARY KEY, name TEXT, handle TEXT, at INTEGER, next_at INTEGER NOT NULL DEFAULT 0);
CREATE TABLE links (topic TEXT NOT NULL, channel TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY (topic, channel)) WITHOUT ROWID;
CREATE INDEX links_channel ON links (channel);
CREATE TABLE custom (n INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, topic TEXT NOT NULL);
CREATE TABLE ratings (video TEXT PRIMARY KEY, topic TEXT, good INTEGER NOT NULL, at INTEGER NOT NULL);
CREATE TABLE saved (n INTEGER PRIMARY KEY AUTOINCREMENT, video TEXT UNIQUE NOT NULL, at INTEGER NOT NULL);
CREATE TABLE watched (n INTEGER PRIMARY KEY AUTOINCREMENT, video TEXT UNIQUE NOT NULL, at INTEGER NOT NULL);
CREATE TABLE rules (channel TEXT PRIMARY KEY, rule TEXT NOT NULL, name TEXT);
CREATE TABLE tests (n INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, record TEXT NOT NULL);
CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
# Added in version 2. "started" holds videos that were opened but not finished, "shown" the days a video was on screen in the feed.
STARTED_AND_SHOWN = """
CREATE TABLE started (n INTEGER PRIMARY KEY AUTOINCREMENT, video TEXT UNIQUE NOT NULL, at INTEGER NOT NULL);
CREATE TABLE shown (video TEXT NOT NULL, day INTEGER NOT NULL, PRIMARY KEY (video, day)) WITHOUT ROWID;
"""
# Good videos that were found but not added yet, for days with little to read. An older Deepcut can ignore it, so it needs no new version.
WAITING = """CREATE TABLE IF NOT EXISTS waiting (id TEXT PRIMARY KEY, channel TEXT NOT NULL, topic TEXT NOT NULL, score REAL NOT NULL, at INTEGER NOT NULL, video TEXT NOT NULL)"""
# Chapters of videos whose own page was read: [{at, title}], empty if it has none. Made whenever it is missing, so it needs no new version.
INSIDE = "CREATE TABLE IF NOT EXISTS inside (video TEXT PRIMARY KEY, at INTEGER NOT NULL, source TEXT, chapters TEXT NOT NULL)"
FULL_TEXT = """
CREATE VIRTUAL TABLE words USING fts5(title, channel, snippet, content='videos', content_rowid='n', tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER words_add AFTER INSERT ON videos BEGIN
    INSERT INTO words(rowid, title, channel, snippet) VALUES (new.n, new.title, new.channel, new.snippet); END;
CREATE TRIGGER words_drop AFTER DELETE ON videos BEGIN
    INSERT INTO words(words, rowid, title, channel, snippet) VALUES ('delete', old.n, old.title, old.channel, old.snippet); END;
CREATE TRIGGER words_change AFTER UPDATE OF title, channel, snippet ON videos BEGIN
    INSERT INTO words(words, rowid, title, channel, snippet) VALUES ('delete', old.n, old.title, old.channel, old.snippet);
    INSERT INTO words(rowid, title, channel, snippet) VALUES (new.n, new.title, new.channel, new.snippet); END;
"""


class Refused(Exception):
    """A request we can't accept. Carries the HTTP status and a sentence for the user."""
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def clean(s, limit=300):
    """One line of text without control characters or broken unicode, which could not be saved."""
    s = "".join(c for c in s if c.isspace() or unicodedata.category(c) not in ("Cc", "Cs"))
    return " ".join(unicodedata.normalize("NFC", s).split())[:limit].strip()

def is_number(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < 1e15     # so not NaN either

def text_or_none(x, limit=300): return (clean(x, limit) or None) if isinstance(x, str) else None

def whole(x): return max(0, int(x)) if is_number(x) else None

def day_of(at):
    """The number of the day on this computer's calendar."""
    return datetime.date.fromtimestamp(at).toordinal()

def marks(items): return ",".join("?" * len(items))


# Custom topics

def both_forms(word):
    """A word with its simple English singular or plural. An odd extra form is harmless: it matches nothing."""
    if not re.fullmatch(r"[a-z]{3,}", word): return [word]
    if word.endswith(("ss", "us", "is")): return [word]
    if word.endswith("ies") and len(word) > 4: return [word, word[:-3] + "y"]
    if word.endswith(("ches", "shes", "xes", "sses")): return [word, word[:-2], word[:-1]]
    if word.endswith("s"): return [word, word[:-1]]
    if word.endswith(("x", "ch", "sh")): return [word, word + "es"]
    if re.search(r"[^aeiou]y$", word): return [word, word[:-1] + "ies"]
    return [word, word + "s"]

def name_words(name):
    """Lowercase words. Splitting on spaces keeps scripts whose letters don't all match \\w, and names like c++."""
    words = (w.strip(".,;:!?\"'()[]{}<>“”‘’«»&-–—/|*") for w in re.split(r"[\s/&,]+", name.lower()))
    return [w for w in words if w]

def make_terms(name):
    phrase, words = name.lower(), name_words(name)
    start = phrase[:len(phrase) - len(words[-1])] if words and phrase.endswith(words[-1]) else None
    terms = [start + w for w in both_forms(words[-1])] if start is not None else [phrase]
    telling = [both_forms(w) for w in words if w not in STOP_WORDS and not re.fullmatch(r"[a-z\d]", w)]
    if len(telling) == 1: terms += telling[0]
    elif telling: terms.append(" + ".join("|".join(forms) for forms in telling))   # all the words, in any order
    return list(dict.fromkeys(terms))

def make_queries(name):
    """Three searches. More would use up too much of a day's budget; the channels they find bring the rest."""
    last = "from scratch" if BUILDABLE & set(name_words(name)) else "full course"
    return [f"{name} {e}" for e in ("lecture", last, "deep dive", "explained", "conference talk") if e not in name.lower()][:3]

def make_id(name, taken):
    plain = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    base = "custom-" + (re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "topic")
    new, n = base, 2
    while new in taken: new, n = f"{base}-{n}", n + 1
    return new

def topics_ok(d):
    return isinstance(d, list) and all(isinstance(t, dict) and all(isinstance(t.get(k), str) for k in ("id", "name", "group"))
        and all(isinstance(t.get(k), list) and all(isinstance(s, str) for s in t[k]) for k in ("queries", "terms")) for t in d)


def next_visit(dates, at):
    """When a channel is due again: about when it should have posted something new, in 1 to 14 days."""
    newest = sorted((d for d in dates if d is not None), reverse=True)[:10]
    days = (at - newest[-1]) / DAY / len(newest) if newest else 14      # silence since the last video counts too
    return int(at + DAY * min(14, max(1, days)))


class Library:
    """Thread-safe. A method that changes things either saves all of its changes or none. hosted/library.py runs the same SQL on
    Postgres, so names in an ON CONFLICT clause say which table they are from."""
    WELCOME = "channel NOT IN (SELECT channel FROM rules WHERE rule = 'block')"      # which waiting videos may come in

    def __init__(self, path, topics, channels, seed=None):
        """topics: server/topics.json. channels: server/channels.json. seed: path of data/library.json, used only when empty."""
        self.built_in, self.lock = topics, threading.RLock()
        self.db = self.open_file(str(path))
        with self.change() as db:
            known = {t["id"]: t["queries"] for t in topics}
            for n, topic, query in db.execute("SELECT n, topic, query FROM searches").fetchall():
                if topic in known and query not in known[topic]: self.forget_search(n)        # reworded in a newer version
            for topic, listed in (channels or {}).items():
                for c in listed: self.link(topic, c.get("id") or c.get("handle"), c.get("name"), c.get("handle"), "curated")
            empty = not db.execute("SELECT 1 FROM videos LIMIT 1").fetchone()
        if seed: self.import_seed(seed, empty)

    def close(self):
        with self.lock: self.db.close()

    # The file

    def open_file(self, path):
        """A damaged file is set aside with a new name, and an empty library is started."""
        if path != ":memory:": Path(path).parent.mkdir(parents=True, exist_ok=True)
        try: return self.connect(path)
        except sqlite3.OperationalError: raise                      # such as a locked file or a full disk: not damaged
        except sqlite3.DatabaseError as e:
            aside = f"{path}.broken-{time.time_ns()}"
            for end in ("", "-wal", "-shm"):
                if os.path.exists(path + end): os.replace(path + end, aside + end)
            print(f"The library could not be read ({e}). It was moved to {aside}, and Deepcut starts a new one.", file=sys.stderr)
            return self.connect(path)

    def connect(self, path):
        db = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
        try:
            db.execute("PRAGMA locking_mode = EXCLUSIVE")           # two servers on one library would each use the whole daily budget
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("PRAGMA synchronous = NORMAL")
            bad = db.execute("PRAGMA quick_check(1)").fetchone()[0]
            if bad != "ok": raise sqlite3.DatabaseError(bad)
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA: raise SystemExit("This library was made by a newer version of Deepcut. Update Deepcut to use it.")
            if version == 1: db.executescript(f"BEGIN;{STARTED_AND_SHOWN}PRAGMA user_version = {SCHEMA};COMMIT;")
            if version < 1:
                db.executescript(f"BEGIN;{TABLES}{STARTED_AND_SHOWN}PRAGMA user_version = {SCHEMA};COMMIT;")
                try: db.executescript(f"BEGIN;{FULL_TEXT}COMMIT;")
                except sqlite3.OperationalError:                    # this SQLite was built without full text search
                    if db.in_transaction: db.execute("ROLLBACK")
            db.execute(WAITING)
            db.execute(INSIDE)
            self.full_text = bool(db.execute("SELECT 1 FROM sqlite_master WHERE name = 'words'").fetchone())
            return db
        except BaseException:
            db.close()
            raise

    @contextlib.contextmanager
    def change(self):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
                self.db.execute("COMMIT")
            except BaseException:
                if self.db.in_transaction: self.db.execute("ROLLBACK")
                raise

    def rows(self, sql, *values):
        with self.lock: return self.db.execute(sql, values).fetchall()

    def import_seed(self, path, empty=True):
        """The library that comes with Deepcut, so the first screen is never empty. A library that is in use takes what is new
        in a newer one, such as the channels of a new section, and keeps its own numbers. Trouble with it is not fatal."""
        try:
            stamp = os.stat(path)
            stamp = f"{stamp.st_size} {stamp.st_mtime_ns}"
            if not empty and self.get_kv("seed") == stamp: return        # not read at every start, because it is large
            seed = json.loads(Path(path).read_text("utf8"))
            at, videos = int(seed["at"]), {v["id"]: v for v in seed["videos"]}
            known = {r[0] for r in self.rows("SELECT id FROM videos")}
            read = {r[0] for r in self.rows("SELECT id FROM channels WHERE at IS NOT NULL")}
            searched = {tuple(r) for r in self.rows("SELECT topic, query FROM searches")}
            with self.change():
                self.put("seed", stamp)
                self.put_videos([v for v in videos.values() if v["id"] not in known], at)
                for s in seed["searches"]:
                    if (s["topic"], s["query"]) not in searched: self.put_search(s["topic"], s["query"], s["ids"], s.get("at") or at)
                for c in seed["channels"]:
                    self.put_channel(c["id"], c.get("name"), c.get("handle"), None if c["id"] in read else c.get("at"))
                    for t in c["topics"]: self.link(t["id"], c["id"], c.get("name"), c.get("handle"), t["source"])
                self.drop_loose_videos()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.DatabaseError) as e:
            print("No saved videos to start from:", repr(e), file=sys.stderr)

    # Writing videos. These run inside a change().

    def put_videos(self, videos, at, channel=(None, None)):
        """Add or update. Newer numbers win, and a missing value never erases one we have. Returns the ids, in order."""
        ids = []
        for v in videos:
            if not isinstance(v.get("id"), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", v["id"]): continue
            title, published = text_or_none(v.get("title")), whole(v.get("published_at"))
            if not title: continue
            # Without age_unit it follows from the age, because YouTube always shows the largest unit that fits.
            unit = None if published is None else UNITS.get(v.get("age_unit")) or max((u for u in UNITS.values() if u <= at - published + 60), default=1)
            channel_id, name = text_or_none(v.get("channel_id")) or channel[0], text_or_none(v.get("channel")) or text_or_none(channel[1])
            if channel_id: self.learn_channel(v["id"], channel_id, name)
            self.db.execute("""INSERT INTO videos (id, title, channel, channel_id, views, secs, published_at, snippet, unit) VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT (id) DO UPDATE SET title = excluded.title, channel = coalesce(excluded.channel, videos.channel),
                channel_id = coalesce(excluded.channel_id, videos.channel_id), views = coalesce(excluded.views, videos.views), secs = coalesce(excluded.secs, videos.secs),
                snippet = coalesce(excluded.snippet, videos.snippet),
                published_at = CASE WHEN videos.unit IS NULL OR excluded.unit < videos.unit THEN coalesce(excluded.published_at, videos.published_at) ELSE videos.published_at END,
                unit = CASE WHEN videos.unit IS NULL OR excluded.unit < videos.unit THEN coalesce(excluded.unit, videos.unit) ELSE videos.unit END""",
                (v["id"], title, name, channel_id,
                 whole(v.get("views")), whole(v.get("secs")), published, text_or_none(v.get("snippet"), 500), unit))
            ids.append(v["id"])
        return ids

    def learn_channel(self, video, channel_id, name):
        """A video we had without a channel id has one now: so has the rest of that channel, and what you said about it."""
        old = self.db.execute("SELECT channel FROM videos WHERE id = ? AND channel_id IS NULL AND channel IS NOT NULL", (video,)).fetchone()
        for known in {old and old[0], name} - {None}:
            ruled = self.db.execute("SELECT 1 FROM rules WHERE channel = ?", (BY_NAME + known,)).fetchone()
            if not ruled and not (old and known == old[0]): continue
            self.db.execute("UPDATE videos SET channel_id = ? WHERE channel = ? AND channel_id IS NULL", (channel_id, known))
            self.db.execute("INSERT OR IGNORE INTO rules SELECT ?, rule, name FROM rules WHERE channel = ?", (channel_id, BY_NAME + known))
            self.db.execute("DELETE FROM rules WHERE channel = ?", (BY_NAME + known,))

    def put_search(self, topic_id, query, ids, at):
        if query not in self.all_topics().get(topic_id, {}).get("queries", ()): return False
        self.db.execute("INSERT INTO searches (topic, query, at) VALUES (?,?,?) ON CONFLICT (topic, query) DO UPDATE SET at = excluded.at", (topic_id, query, int(at)))
        n = self.db.execute("SELECT n FROM searches WHERE topic = ? AND query = ?", (topic_id, query)).fetchone()[0]
        if ids:                                                     # finding nothing never replaces what was found before
            self.db.execute("DELETE FROM hits WHERE search = ?", (n,))
            self.db.executemany("INSERT OR IGNORE INTO hits SELECT ?, id, ? FROM videos WHERE id = ?", [(n, i, v) for i, v in enumerate(ids)])
        return True

    def put_channel(self, channel_id, name, handle, at, dates=None):
        """at is None for a channel whose page was not read yet. dates: when everything on its page came out, also what wasn't kept."""
        name, handle = text_or_none(name), text_or_none(handle)
        if handle and handle != channel_id:                         # known only by its handle until now
            for old in self.db.execute("SELECT id FROM channels WHERE id = ? COLLATE NOCASE", (handle,)).fetchall():
                self.db.execute("INSERT OR IGNORE INTO links SELECT topic, ?, source FROM links WHERE channel = ?", (channel_id, old[0]))
                self.db.execute("DELETE FROM links WHERE channel = ?", old)
                self.db.execute("DELETE FROM channels WHERE id = ?", old)
        dates = dates or [r[0] for r in self.db.execute("SELECT published_at FROM videos WHERE channel_id = ?", (channel_id,))]
        self.db.execute("""INSERT INTO channels (id, name, handle, at, next_at) VALUES (?,?,?,?,?) ON CONFLICT (id) DO UPDATE SET
            name = CASE WHEN excluded.at IS NULL THEN coalesce(channels.name, excluded.name) ELSE coalesce(excluded.name, channels.name) END,
            handle = CASE WHEN excluded.at IS NULL THEN coalesce(channels.handle, excluded.handle) ELSE coalesce(excluded.handle, channels.handle) END,
            at = coalesce(excluded.at, channels.at),
            next_at = CASE WHEN excluded.at IS NULL THEN channels.next_at ELSE excluded.next_at END""",
            (channel_id, name, handle, at and int(at), next_visit(dates, at) if at else 0))

    def link(self, topic_id, channel_id, name, handle, source):
        if not channel_id or topic_id not in self.all_topics(): return False
        # A curated channel listed by its handle may be known by its id by now.
        known = self.db.execute("SELECT id FROM channels WHERE handle = ? COLLATE NOCASE", (channel_id,)).fetchone()
        channel_id = known[0] if known else self.get_kv(f"handle {channel_id.lower()}", channel_id)
        self.put_channel(channel_id, name, handle, None)
        self.db.execute("""INSERT INTO links VALUES (?,?,?) ON CONFLICT (topic, channel) DO UPDATE SET source = excluded.source
            WHERE excluded.source = 'curated'""", (topic_id, channel_id, source))
        return True

    def forget_search(self, n):
        self.db.execute("DELETE FROM hits WHERE search = ?", (n,))
        self.db.execute("DELETE FROM searches WHERE n = ?", (n,))

    def drop_loose_videos(self):
        """Forget videos that no topic leads to any more, unless the user did something with them."""
        loose = self.rows("""SELECT id FROM videos WHERE id NOT IN (SELECT video FROM hits UNION SELECT video FROM ratings UNION SELECT video FROM saved
            UNION SELECT video FROM watched UNION SELECT video FROM started) AND (channel_id IS NULL OR channel_id NOT IN (SELECT channel FROM links))""")
        on_paths = {v for p in self.get_kv("paths", {}).values() for s in p["steps"] for v in s["videos"]}
        self.db.executemany("DELETE FROM videos WHERE id = ?", [(v,) for v, in loose if v not in on_paths])

    # Topics

    def all_topics(self):
        custom = [json.loads(r[0]) for r in self.rows("SELECT topic FROM custom ORDER BY n")]
        return {t["id"]: {**t, "custom": c} for listed, c in ((self.built_in, False), (custom, True)) for t in listed}

    def topics(self):
        """[{id, name, group, queries, terms, custom}]"""
        return list(self.all_topics().values())

    def topic_counts(self):
        """{topicId: {count, at}}: videos the library has for a topic, and when YouTube was last read for it."""
        found = {t: {"count": 0, "at": None} for t in self.all_topics()}
        counted = self.rows("""SELECT topic, count(*) FROM (SELECT topic, video FROM hits JOIN searches ON n = search
            UNION SELECT topic, id FROM links JOIN videos ON channel_id = links.channel) GROUP BY topic""")
        read = self.rows("SELECT topic, max(at) FROM (SELECT topic, at FROM searches UNION ALL SELECT topic, at FROM links JOIN channels ON id = channel) GROUP BY topic")
        linked = dict(self.rows("SELECT topic, count(*) FROM links JOIN videos ON channel_id = links.channel GROUP BY topic"))
        counted = [(t, linked.get(t, 0) if self.all_topics().get(t, {}).get("by_channel") else n) for t, n in counted]      # a section shows no others
        for key, listed in (("count", counted), ("at", read)):
            for topic, value in listed:
                if topic in found: found[topic][key] = value
        return found

    def add_topic(self, name):
        if not isinstance(name, str): raise Refused(400, "Give the topic a name.")
        name = clean(name, 1000)
        if not 2 <= len(name) <= 60 or not any(c.isalnum() for c in name): raise Refused(400, "Use a name of 2 to 60 characters.")
        with self.change() as db:
            topics = self.all_topics()
            if name.casefold() in {t["name"].casefold() for t in topics.values()}: raise Refused(409, "You already have that topic.")
            if sum(t["custom"] for t in topics.values()) >= MAX_CUSTOM: raise Refused(400, f"You can add up to {MAX_CUSTOM} topics. Delete one first.")
            topic = {"id": make_id(name, topics), "name": name, "group": CUSTOM_GROUP, "queries": make_queries(name), "terms": make_terms(name)}
            db.execute("INSERT INTO custom (id, topic) VALUES (?,?)", (topic["id"], json.dumps(topic)))
            return {**topic, "custom": True}

    def delete_topic(self, id):
        """Its name's id can be used again later, so nothing may still point to it."""
        with self.change() as db:
            topic = self.all_topics().get(id)
            if not topic: raise Refused(404, "That topic doesn't exist.")
            if not topic["custom"]: raise Refused(400, "Only topics you added can be deleted.")
            db.execute("DELETE FROM custom WHERE id = ?", (id,))
            for n, in db.execute("SELECT n FROM searches WHERE topic = ?", (id,)).fetchall(): self.forget_search(n)
            db.execute("DELETE FROM links WHERE topic = ?", (id,))
            db.execute("DELETE FROM channels WHERE id NOT IN (SELECT channel FROM links)")
            db.execute("UPDATE ratings SET topic = NULL WHERE topic = ?", (id,))
            self.put("settings", {**self.settings(), "picks": [p for p in self.settings()["picks"] if p != id]})
            self.put("paths", {t: p for t, p in self.get_kv("paths", {}).items() if t != id})
            self.drop_loose_videos()

    # For the collector

    def save_search(self, topic_id, query, videos, at):
        """videos in YouTube's order. False, and nothing saved, if the topic is gone or doesn't have this query."""
        with self.change():
            if query not in self.all_topics().get(topic_id, {}).get("queries", ()): return False
            self.put_search(topic_id, query, self.put_videos(videos, at), at)
            self.drop_loose_videos()
            return True

    def save_channel(self, channel_id, name, handle, videos, at, asked=None, dates=None, waiting=(), focus=None):
        """Also sets when the channel is due again. Videos that left its page are kept. asked is the @handle the page
        was asked for, which can differ from the channel's handle of today. waiting: [(score, topic id, video)] for add_waiting().
        focus: {topic id: share of its titles on topic}, which the kept videos alone can't tell. Returns how many videos are new."""
        with self.change():
            if asked and asked.startswith("@"):
                self.put_channel(channel_id, name, asked, None)
                self.put(f"handle {asked.lower()}", channel_id)     # channels.json keeps listing it this way
            before = self.db.execute("SELECT count(*) FROM videos").fetchone()[0]
            self.put_videos(videos, at, (channel_id, name))
            self.put_channel(channel_id, name, handle, at, dates)
            self.db.executemany("""INSERT INTO waiting VALUES (?,?,?,?,?,?) ON CONFLICT (id) DO UPDATE SET
                topic = excluded.topic, score = excluded.score, at = excluded.at, video = excluded.video""",
                [(v["id"], channel_id, t, score, int(at), json.dumps({**v, "channel_id": channel_id})) for score, t, v in waiting])
            self.db.execute("DELETE FROM waiting WHERE channel = ? AND id IN (SELECT id FROM videos)", (channel_id,))
            known = self.get_kv("focus", {})
            if focus: self.put("focus", {**known, **{t: {**known.get(t, {}), channel_id: round(x, 3)} for t, x in focus.items()}})
            return self.db.execute("SELECT count(*) FROM videos").fetchone()[0] - before

    def have(self, ids):
        """Those of these videos that are in the library."""
        return {v["id"] for v in self.videos(ids)}

    def waiting(self):
        """{topic id: good videos that wait to be added}"""
        return dict(self.rows("SELECT topic, count(*) FROM waiting GROUP BY topic"))

    def add_waiting(self, n, topics, per_channel):
        """Moves up to n waiting videos into the library: the best ones, one topic after the other. topics: {id: share}, where one
        with half the share gets half as many. Returns how many."""
        with self.change() as db:
            db.execute("DELETE FROM waiting WHERE id IN (SELECT id FROM videos) OR channel NOT IN (SELECT channel FROM links)")
            by_topic, count = {t: [] for t in topics}, {}
            for i, channel, topic in db.execute(f"SELECT id, channel, topic FROM waiting WHERE {self.WELCOME} ORDER BY score DESC, id"):
                if topic not in by_topic or count.get(channel, 0) >= per_channel: continue
                count[channel] = count.get(channel, 0) + 1
                by_topic[topic].append(i)
            turns = sorted(((place + 1) / topics[t], k, i) for k, (t, ids) in enumerate(by_topic.items()) for place, i in enumerate(ids))
            ids = [i for _, _, i in turns[:n]]
            for i in ids:
                at, video = db.execute("SELECT at, video FROM waiting WHERE id = ?", (i,)).fetchone()
                self.put_videos([json.loads(video)], at)
                db.execute("DELETE FROM waiting WHERE id = ?", (i,))
            return len(ids)

    def link_channel(self, topic_id, channel_id, name, handle, source):
        """source is "curated" or "found". Finding a curated channel leaves it curated. False if the topic is gone."""
        with self.change(): return self.link(topic_id, channel_id, name, handle, source)

    def unlink_channel(self, topic_id, channel_id):
        """For a found channel that turned out not to be about the topic."""
        with self.change() as db: db.execute("DELETE FROM links WHERE topic = ? AND channel = ? AND source = 'found'", (topic_id, channel_id))

    def linked(self, channel_id): return bool(self.rows("SELECT 1 FROM links WHERE channel = ? LIMIT 1", channel_id))

    def save_videos(self, videos, at):
        """Videos from a page that is no saved search. Returns how many of them are new."""
        with self.change() as db:
            before = db.execute("SELECT count(*) FROM videos").fetchone()[0]
            self.put_videos(videos, at)
            return db.execute("SELECT count(*) FROM videos").fetchone()[0] - before

    def channels_for(self, topic_id):
        """[{id, name, handle, source, fetched_at, next_at}], most overdue first. A channel that was never read has
        fetched_at None and next_at 0. Its id is its @handle if that is all channels.json gives."""
        return [dict(zip(("id", "name", "handle", "source", "fetched_at", "next_at"), r)) for r in self.rows(
            "SELECT id, name, handle, source, at, next_at FROM links JOIN channels ON id = channel WHERE topic = ? ORDER BY next_at, source, id", topic_id)]

    def searches_for(self, topic_id):
        """[{query, fetched_at}] for every query of the topic. fetched_at is None if it was never made."""
        done = dict(self.rows("SELECT query, at FROM searches WHERE topic = ?", topic_id))
        return [{"query": q, "fetched_at": done.get(q)} for q in self.all_topics().get(topic_id, {}).get("queries", ())]

    def want_inside(self, ids):
        """The videos whose chapters are worth reading, best first."""
        if ids != self.get_kv("want_inside"): self.set_kv("want_inside", ids)

    def unread_inside(self, n):
        """The first n wanted videos whose page was not read yet: [{id, title, ...}]."""
        wanted, read = self.get_kv("want_inside", []), {r[0] for r in self.rows("SELECT video FROM inside")}
        return self.videos([i for i in wanted if i not in read])[:n]

    def save_inside(self, video, chapters, source, at):
        """source is "creator", "youtube", or None without chapters."""
        secs = next((v["secs"] for v in self.videos([video])), None)
        kept = [{"at": whole(c["at"]), "title": clean(c["title"], 200)} for c in inside.trusted(chapters, secs, source)[:200]]
        with self.change() as db:
            db.execute("INSERT OR REPLACE INTO inside VALUES (?,?,?,?)", (video, int(at), source, json.dumps([c for c in kept if c["title"]], ensure_ascii=False)))

    def inside(self):
        """{videoId: [{at, title}]} for every video that has chapters."""
        return {v: json.loads(c) for v, c in self.rows("SELECT video, chapters FROM inside WHERE chapters != '[]'")}

    def put(self, key, value):
        self.db.execute("INSERT INTO kv VALUES (?,?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))

    def get_kv(self, key, default=None):
        found = self.rows("SELECT value FROM kv WHERE key = ?", key)
        return json.loads(found[0][0]) if found else default

    def set_kv(self, key, value):
        with self.change(): self.put(key, value)

    # For the engine

    def rank_input(self, topic_ids, searches_only=False):
        """{topics, videos}, as the engine wants them. searches_only leaves out what only a channel page gave."""
        with self.lock:
            topics = self.all_topics()
            ids = [t for t in dict.fromkeys(topic_ids) if t in topics]
            videos = {}
            def hit(video, topic): return videos.setdefault(video, {}).setdefault(topic, {"ranks": [], "channel": False})
            for topic, video, rank in self.rows(f"SELECT topic, video, rank FROM searches JOIN hits ON search = n WHERE topic IN ({marks(ids)}) ORDER BY n", *ids):
                hit(video, topic)["ranks"].append(rank)
            if not searches_only:
                for topic, video in self.rows(f"SELECT topic, id FROM links JOIN videos ON channel_id = links.channel WHERE topic IN ({marks(ids)})", *ids):
                    hit(video, topic)["channel"] = True
            focus = self.get_kv("focus", {})
            return {"topics": [{**{k: topics[t][k] for k in FOR_ENGINE if k in topics[t]}, **({"focus": focus[t]} if focus.get(t) else {})} for t in ids],
                    "videos": [{**v, "hits": videos[v["id"]]} for v in self.videos(sorted(videos))]}

    def search_order(self, topic_id):
        """[[videoId, ...], ...]: each search of the topic in YouTube's order."""
        lists = {}
        for n, video in self.rows("SELECT n, video FROM searches JOIN hits ON search = n WHERE topic = ? ORDER BY n, rank", topic_id): lists.setdefault(n, []).append(video)
        return list(lists.values())

    def videos(self, ids):
        """The videos we have, in the order asked."""
        found = {}
        for i in range(0, len(ids), 500):                           # older SQLite takes at most 999 values at once
            part = ids[i:i + 500]
            for row in self.rows(f"SELECT {COLUMNS} FROM videos WHERE id IN ({marks(part)})", *part): found[row[0]] = dict(zip(FIELDS, row))
        return [found[i] for i in ids if i in found]

    def usual_views(self, videos):
        """{channelId: views its videos usually get}, for channels of these videos with 8 or more in the library."""
        found = {}
        ids = sorted({v["channel_id"] for v in videos if v["channel_id"]})
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for c, n in self.rows(f"SELECT channel_id, views FROM videos WHERE channel_id IN ({marks(part)}) AND views > 0", *part): found.setdefault(c, []).append(n)
        return {c: int(statistics.median(n)) for c, n in found.items() if len(n) >= 8}

    def with_topic(self, videos):
        """Adds the topic whose searches found a video most often, or that has its channel. None if there is none."""
        topics = self.all_topics()
        def topic(v):
            found = self.rows("SELECT topic FROM hits JOIN searches ON n = search WHERE video = ? GROUP BY topic ORDER BY count(*) DESC, min(rank), topic", v["id"]) \
                or self.rows("SELECT topic FROM links WHERE channel = ? ORDER BY source, topic", v["channel_id"])
            return next((t for t, in found if t in topics), None)
        return [{**v, "topic": topic(v)} for v in videos]

    # What the user says

    def settings(self):
        """{picks, length, tuning, onboarded}"""
        return {**SETTINGS, **self.get_kv("settings", {})}

    def save_settings(self, changes):
        """Each setting given replaces the old one. Tuning values are brought into their range, and null means the default."""
        known, new = self.all_topics(), {}
        for key, value in changes.items():
            if key == "picks" and isinstance(value, list): new[key] = [t for t in dict.fromkeys(p for p in value if isinstance(p, str)) if t in known]
            elif key == "length" and value in LENGTHS: new[key] = value
            elif key == "onboarded" and isinstance(value, bool): new[key] = value
            elif key == "tuning" and isinstance(value, dict) and all(k in LIMITS and (x is None or is_number(x)) for k, x in value.items()):
                new[key] = {k: min(LIMITS[k][1], max(LIMITS[k][0], x)) for k, x in value.items() if x is not None}
            else: raise Refused(400, f"The setting {clean(str(key), 40)} isn't valid.")
        with self.change():
            settings = {**self.settings(), **new}
            self.put("settings", settings)
            return settings

    def need_video(self, id):
        if not isinstance(id, str) or clean(id) != id or not self.rows("SELECT 1 FROM videos WHERE id = ?", id): raise Refused(404, "That video isn't in the library.")

    def rate(self, id, topic, good):
        """good is true, false, or null to take a rating back. topic may be null, for a video whose topic was deleted."""
        if not (good is None or isinstance(good, bool)): raise Refused(400, "A rating is true, false or null.")
        with self.change() as db:
            self.need_video(id)
            if good is None: db.execute("DELETE FROM ratings WHERE video = ?", (id,))
            elif topic is not None and (not isinstance(topic, str) or topic not in self.all_topics()): raise Refused(400, "That topic doesn't exist.")
            else: db.execute("INSERT OR REPLACE INTO ratings VALUES (?,?,?,?)", (id, topic, good, int(time.time())))
            if good is False: db.execute("DELETE FROM started WHERE video = ?", (id,))

    def mark(self, table, id, on):
        if not isinstance(on, bool): raise Refused(400, "This is either on or off.")
        with self.change() as db:
            self.need_video(id)
            if on: db.execute(f"INSERT OR IGNORE INTO {table} (video, at) VALUES (?,?)", (id, int(time.time())))
            else: db.execute(f"DELETE FROM {table} WHERE video = ?", (id,))
            if table == "watched" and on: db.execute("DELETE FROM started WHERE video = ?", (id,))

    def watched(self, id, on): self.mark("watched", id, on)     # finished, so no longer started
    def started(self, id, on): self.mark("started", id, on)

    def shown(self, ids, at):
        """The feed had these videos on screen at this time. Ones that are gone by now are skipped."""
        if not (isinstance(ids, list) and len(ids) <= 500 and all(isinstance(i, str) for i in ids) and is_number(at)): raise Refused(400, "That isn't a list of videos and a time.")
        day = day_of(max(DAY, min(at, time.time())))
        known = {v["id"] for v in self.videos([i for i in ids if clean(i) == i])}
        with self.change() as db:
            db.executemany("INSERT OR IGNORE INTO shown VALUES (?,?)", [(i, day) for i in sorted(known)])
            db.execute("DELETE FROM shown WHERE day < ?", (day_of(time.time()) - REMEMBER,))

    def keep_night(self, night, picks):
        """Tonight's record: one video, or two when it was swapped, each with the case for it as the app worded it. The first
        pick of a night stands, so a second tab that picked at the same time shows the same one."""
        try: day = datetime.date.fromisoformat(night)
        except (TypeError, ValueError): day = None
        if not day or day.isoformat() != night or day.toordinal() > day_of(time.time()) + 1: raise Refused(400, "That night isn't valid.")
        if not (isinstance(picks, list) and 1 <= len(picks) <= 2 and all(isinstance(p, dict) and isinstance(p.get("reasons"), list) for p in picks)):
            raise Refused(400, "A night has one or two videos, each with its reasons.")
        with self.change():
            for p in picks: self.need_video(p.get("id"))
            topics = self.all_topics()
            kept = [{"id": p["id"], "topic": p["topic"] if isinstance(p.get("topic"), str) and p["topic"] in topics else None,
                     "reasons": [r for r in map(text_or_none, p["reasons"][:6]) if r], "catch": text_or_none(p.get("catch"))} for p in picks]
            nights = {n["night"]: n["picks"] for n in self.nights()}
            if night in nights and nights[night][0]["id"] != kept[0]["id"]: return
            nights[night] = kept
            self.put("nights", [{"night": n, "picks": [{k: p[k] for k in ("id", "topic", "reasons", "catch")} for p in nights[n]]}
                                for n in sorted(nights, reverse=True)[:NIGHTS]])

    def nights(self):
        """[{night, picks: [video + topic, reasons, catch]}], newest first. The last pick of a night is the one that counts."""
        kept = self.get_kv("nights", [])
        videos = {v["id"]: v for v in self.videos(list({p["id"] for n in kept for p in n["picks"]}))}
        found = [{"night": n["night"], "picks": [{**videos[p["id"]], **p} for p in n["picks"] if p["id"] in videos]} for n in kept]
        return [n for n in found if n["picks"]]

    def save(self, id, on): self.mark("saved", id, on)

    def set_channel(self, channel_id, rule):
        if rule not in ("follow", "block", None): raise Refused(400, "A channel can be followed, blocked or neither.")
        with self.change() as db:
            if not isinstance(channel_id, str) or clean(channel_id) != channel_id: raise Refused(400, "That channel isn't valid.")
            if channel_id.startswith(BY_NAME):                      # a page that was open for long may not know the id yet
                ids = [r[0] for r in db.execute("SELECT DISTINCT channel_id FROM videos WHERE channel = ?", (channel_id[len(BY_NAME):],))]
                if len(ids) == 1 and ids[0]: channel_id = ids[0]
            if rule is None:
                db.execute("DELETE FROM rules WHERE channel = ?", (channel_id,))
                return
            name = db.execute("""SELECT name FROM channels WHERE id = ?1 AND name IS NOT NULL UNION ALL
                SELECT channel FROM videos WHERE channel_id = ?1 UNION ALL
                SELECT channel FROM videos WHERE ?2 || channel = ?1 AND channel_id IS NULL LIMIT 1""", (channel_id, BY_NAME)).fetchone()
            if not name: raise Refused(404, "That channel isn't in the library.")
            db.execute("INSERT OR REPLACE INTO rules VALUES (?,?,?)", (channel_id, rule, name[0]))

    def set_path(self, topic, path):
        """Keeps a learning path as the app put it together: {steps: [{name, videos: [id]}], out: [id]}, or null to leave it. Videos that are gone by now are skipped."""
        def ids_ok(ids, most): return isinstance(ids, list) and len(ids) <= most and all(isinstance(i, str) and clean(i) == i for i in ids)
        if not isinstance(topic, str) or topic not in self.all_topics(): raise Refused(404, "That topic doesn't exist.")
        if path is not None:
            steps = path.get("steps") if isinstance(path, dict) else None
            if not (isinstance(steps, list) and 0 < len(steps) <= 20 and all(isinstance(s, dict) and text_or_none(s.get("name"), 80) and ids_ok(s.get("videos"), 20) for s in steps)
                    and ids_ok(path.get("out"), 500)): raise Refused(400, "That isn't a learning path.")
        with self.change():
            paths = self.get_kv("paths", {})
            old = paths.pop(topic, None)
            if path is not None:
                known = {v["id"] for v in self.videos([i for s in steps for i in s["videos"]])}
                steps = [{"name": clean(s["name"], 80), "videos": [i for i in s["videos"] if i in known]} for s in steps]
                if not any(s["videos"] for s in steps): raise Refused(404, "Those videos aren't in the library.")
                paths[topic] = {"at": old["at"] if old else int(time.time()), "steps": [s for s in steps if s["videos"]], "out": path["out"]}
            self.put("paths", paths)

    def paths(self):
        """{topicId: {at, steps: [{name, videos: [video + topic]}], out}}"""
        def full(topic, ids): return [{**v, "topic": topic} for v in self.videos(ids)]
        return {t: {**p, "steps": [{**s, "videos": full(t, s["videos"])} for s in p["steps"]]} for t, p in self.get_kv("paths", {}).items()}

    def actions(self):
        with self.lock:
            saved = self.videos([r[0] for r in self.rows("SELECT video FROM saved ORDER BY n DESC")])
            return {"ratings": {v: bool(g) for v, g in self.rows("SELECT video, good FROM ratings ORDER BY at, rowid")}, "saved": self.with_topic(saved),
                    "watched": [r[0] for r in self.rows("SELECT video FROM watched ORDER BY n")],
                    "started": self.with_topic(self.videos([r[0] for r in self.rows("SELECT video FROM started ORDER BY n DESC")])),
                    "channels": {c: {"rule": rule, "name": name} for c, rule, name in self.rows("SELECT channel, rule, name FROM rules ORDER BY name")},
                    "paths": self.paths(),
                    "nights": self.nights()}

    def personal_input(self):
        """{ratings, watched, follow, block, tuning, seen}: the personal part of an engine request. Started videos are left out of
        the feed like watched ones. Today doesn't count as seen, so the feed keeps its order for the day. Ratings and habits
        fade by whole days, for the same reason."""
        with self.lock:
            today = day_of(time.time())
            def faded(at): return max(LEAST, .5 ** (max(0, today - day_of(at)) / HALF_LIFE))
            rules = self.rows("SELECT channel, rule FROM rules ORDER BY channel")
            return {"ratings": {r["id"]: {**{k: r[k] for k in ("good", "title", "channel", "secs")}, "weight": round(faded(r["at"]), 2)} for r in self.ratings()},
                    "habits": self.habits(faded, today),
                    "watched": [r[0] for r in self.rows("SELECT video FROM (SELECT 1 AS k, n, video FROM watched UNION ALL SELECT 2, n, video FROM started) ORDER BY k, n")],
                    "seen": dict(self.rows("SELECT video, count(*) FROM shown WHERE day < ?1 AND day >= ?1 - ?2 GROUP BY video ORDER BY video", day_of(time.time()), REMEMBER)), "follow": [c for c, r in rules if r == "follow"],
                    "block": [c for c, r in rules if r == "block"], "tuning": self.settings()["tuning"]}

    def for_everyone(self):
        """{tuning, version}: what counts for people with no taste yet. The hosted version can learn it from many people."""
        return {"tuning": {}, "version": 0}

    def habits(self, faded, today):
        """{videoId: {weight, title, channel, secs}} for videos you did something with but didn't rate. The strongest counts."""
        found = {v: SKIPPED for v, in self.rows("SELECT video FROM shown WHERE day < ?1 AND day >= ?1 - ?2 GROUP BY video HAVING count(*) >= ?3", today, REMEMBER, SKIPS)}
        for what, table in (("opened", "started"), ("saved", "saved"), ("finished", "watched")):
            for video, at in self.rows(f"SELECT video, at FROM {table}"): found[video] = max(found.get(video, 0), HABITS[what] * faded(at))
        for test in self.tests():
            for video, yes in (test.get("answers") or {}).items():
                found[video] = HABITS["test"] * faded(test["done_at"]) * (1 if yes else -1)
        for rated, in self.rows("SELECT video FROM ratings"): found.pop(rated, None)
        return {v["id"]: {"weight": round(found[v["id"]], 2), **{k: v[k] for k in ("title", "channel", "secs")}} for v in self.videos(sorted(found))}

    def ratings(self):
        """[{id, title, channel, secs, good, topic, at}], newest first."""
        return [{**dict(zip(("id", "title", "channel", "secs", "good", "topic", "at"), r)), "good": bool(r[4])} for r in self.rows(
            "SELECT id, title, channel, secs, good, topic, at FROM ratings JOIN videos ON id = video ORDER BY at DESC, ratings.rowid DESC")]

    def find(self, text, n=40):
        """Videos with every word, best first, without blocked channels."""
        words = [w for w in re.findall(r"[^\W_]+", clean(text, 200)) if w] if isinstance(text, str) else []
        columns, allowed = COLUMNS, f"coalesce({CHANNEL}, '') NOT IN (SELECT channel FROM rules WHERE rule = 'block')"
        found = []
        if words and self.full_text:
            found = self.rows(f"""SELECT {columns} FROM words JOIN videos ON n = words.rowid WHERE words MATCH ? AND {allowed}
                ORDER BY bm25(words, 5, 3, 1), n LIMIT ?""", " ".join(f'"{w}"*' for w in words), n)
        if words and not found:                                     # also finds parts of words, for scripts without spaces
            every = " AND ".join("(title LIKE ? OR channel LIKE ? OR snippet LIKE ?)" for _ in words)
            found = self.rows(f"SELECT {columns} FROM videos WHERE {every} AND {allowed} ORDER BY title LIKE ? DESC, n LIMIT ?",
                              *(f"%{w}%" for w in words for _ in range(3)), f"%{words[0]}%", n)
        return [dict(zip(FIELDS, r)) for r in found]

    def find_moments(self, text, n=12):
        """Places inside videos: [{video, at, title}], where title is the chapter's."""
        words = re.findall(r"[^\W_]+", clean(text, 200)) if isinstance(text, str) else []
        rows = self.rows(f"""SELECT videos.id, videos.title, chapters FROM inside JOIN videos ON videos.id = video
            WHERE chapters != '[]' AND coalesce({CHANNEL}, '') NOT IN (SELECT channel FROM rules WHERE rule = 'block')""") if words else []
        found = inside.search(words, [(i, t, json.loads(c)) for i, t, c in rows], n)
        videos = {v["id"]: v for v in self.with_topic(self.videos(list(dict.fromkeys(f["id"] for f in found))))}
        return [{"video": videos[f["id"]], "at": f["at"], "title": f["title"]} for f in found]

    # Taste tests, as tastetest.py makes them

    def tests(self): return [json.loads(r[0]) for r in self.rows("SELECT record FROM tests ORDER BY n")]

    def put_test(self, record):
        with self.change() as db:
            db.execute("INSERT INTO tests (id, record) VALUES (?,?) ON CONFLICT (id) DO UPDATE SET record = excluded.record", (record["id"], json.dumps(record)))

    # The whole

    def counts(self):
        with self.lock: return {t: self.rows(f"SELECT count(*) FROM {t}")[0][0] for t in ("videos", "channels")}

    def export(self):
        """Everything personal. A taste test that isn't finished is left out, because it would tell the answers."""
        with self.lock:
            a = self.actions()
            return {"app": "Deepcut", "version": 2, "at": int(time.time()), "settings": self.settings(), "topics": [t for t in self.topics() if t["custom"]],
                    "ratings": self.ratings(), "saved": a["saved"], "watched": self.videos(a["watched"]), "started": a["started"], "channels": a["channels"], "nights": a["nights"], "paths": a["paths"],
                    "tastetests": [t for t in self.tests() if t.get("answers")]}
