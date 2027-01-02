"""The library of server/library.py on Postgres, for one person, or without a person for the worker.

The statements are the same ones, translated where SQLite says it differently. None of them names a person: the database shows
each transaction only its person's rows, and fills in who a new row belongs to (migrations/002_personal.sql).
"""
import contextlib, functools, hashlib, json, re, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import library as local
from library import BY_NAME, CHANNEL, COLUMNS, CUSTOM_GROUP, DAY, FIELDS, LENGTHS, STOP_WORDS, Refused, both_forms, clean, make_queries, make_terms, marks, name_words

MAX_WORDS = 30                       # of one search. Each word can mean reading every video
MAX_CUSTOM = 5                       # a topic costs everybody's budget
BY_TITLE = 300                       # videos for a topic that someone added, at most
WANTED = 30 * DAY                    # a topic that nobody opened for this long is no longer collected for
GROUP = "group"                      # what group.py learned for everyone
PERSONAL_KEYS = ("settings", "nights", "paths", "early")
WORKER_LOCK = 1                      # any number: one change of the shared half at a time
# What INSERT OR REPLACE means for each table that it is used on.
REPLACE = {"ratings": ("person, video", ("topic", "good", "at")), "rules": ("person, channel", ("rule", "name")), "inside": ("video", ("at", "source", "chapters"))}


@functools.lru_cache(500)
def translate(sql):
    """SQLite's words in Postgres's. Only what server/library.py uses; anything else fails in tests, not silently."""
    sql = sql.replace("%", "%%").replace("IN ()", "IN (NULL)")
    sql = re.sub(r"(\w+) = \? COLLATE NOCASE", r"lower(\1) = lower(?)", sql)
    if "INSERT OR IGNORE INTO" in sql: sql = sql.replace("INSERT OR IGNORE INTO", "INSERT INTO") + " ON CONFLICT DO NOTHING"
    if found := re.match(r"\s*INSERT OR REPLACE INTO (\w+)", sql):
        key, columns = REPLACE[found[1]]
        sql = sql.replace("INSERT OR REPLACE INTO", "INSERT INTO") + f" ON CONFLICT ({key}) DO UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in columns)
    if re.search(r"\?\d", sql): return re.sub(r"\?(\d)", r"%(p\1)s", sql), True
    return sql.replace("?", "%s"), False


class Statements:
    """Looks like the sqlite3 connection that server/library.py expects."""
    def __init__(self, db): self.db = db

    def execute(self, sql, values=()):
        sql, numbered = translate(sql)
        return self.db.execute(sql, {f"p{i}": v for i, v in enumerate(values, 1)} if numbered else tuple(values))

    def executemany(self, sql, many):
        with self.db.cursor() as cursor: cursor.executemany(translate(sql)[0], [tuple(v) for v in many])


class Library(local.Library):
    """One object for one request, or for the worker."""
    WELCOME = "TRUE"                 # the worker can't know whom anyone has hidden

    def __init__(self, database, person=None, topics=()):
        self.database, self.person, self.built_in = database, person, topics
        self.now, self.full_text = threading.local(), True           # the open transaction belongs to the thread that opened it

    def prepare(self, channels=None, seed=None):
        """What the local library does at every start. Here migrate.py does it once per release."""
        with self.change() as db:
            known = {t["id"]: t["queries"] for t in self.built_in}
            for n, topic, query in db.execute("SELECT n, topic, query FROM searches").fetchall():
                if topic in known and query not in known[topic]: self.forget_search(n)
            for topic, listed in (channels or {}).items():
                for c in listed: self.link(topic, c.get("id") or c.get("handle"), c.get("name"), c.get("handle"), "curated")
            empty = not db.execute("SELECT 1 FROM videos LIMIT 1").fetchone()
        if seed: self.import_seed(seed, empty)

    # Transactions

    db = property(lambda self: getattr(self.now, "db", None), lambda self, db: setattr(self.now, "db", db))
    known_topics = property(lambda self: getattr(self.now, "topics", None), lambda self, topics: setattr(self.now, "topics", topics))

    @contextlib.contextmanager
    def together(self):
        """Everything inside sees and uses one transaction. Can be nested."""
        if self.db: yield self.db; return
        with self.database.transaction(self.person) as db:
            self.db = Statements(db)
            try: yield self.db
            finally: self.db = self.known_topics = None

    @property
    def lock(self): return self.together()                           # where the local library locks, it wants one consistent view

    @contextlib.contextmanager
    def change(self):
        """One change at a time for each person, so that two tabs don't undo each other's settings."""
        with self.together() as db:
            if self.person: db.execute("SELECT pg_advisory_xact_lock(hashtextextended(?, 0))", (str(self.person),))
            else: db.execute("SELECT pg_advisory_xact_lock(?)", (WORKER_LOCK,))
            yield db

    def rows(self, sql, *values):
        with self.together() as db: return db.execute(sql, values).fetchall()

    def close(self): pass

    # Settings, nights and learning paths are personal. The rest of kv is the collector's.

    def put(self, key, value):
        if key not in PERSONAL_KEYS: return super().put(key, value)
        self.db.execute("INSERT INTO personal_kv (key, value) VALUES (?,?) ON CONFLICT (person, key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))

    def get_kv(self, key, default=None):
        if key not in PERSONAL_KEYS: return super().get_kv(key, default)
        found = self.rows("SELECT value FROM personal_kv WHERE key = ?", key) if self.person else []
        return json.loads(found[0][0]) if found else default

    def settings(self):
        """Without a person: every built-in topic is collected for."""
        return super().settings() if self.person else {**local.SETTINGS, "picks": [t["id"] for t in self.built_in if not t.get("section")], "onboarded": True}

    def personal_input(self):
        if not self.person: return {"ratings": {}, "watched": [], "seen": {}, "follow": [], "block": [], "tuning": self.for_everyone()["tuning"]}
        with self.together():
            self.learn_rules()
            mine = super().personal_input()
            return {**mine, "tuning": {**self.for_everyone()["tuning"], **mine["tuning"]}}        # what someone set for themselves counts

    def for_everyone(self):
        kept = self.get_kv(GROUP) or {}
        return {"tuning": kept.get("weights", {}), "version": kept.get("at", 0)}

    def actions(self):
        with self.together():
            self.learn_rules()
            return super().actions()

    def learn_rules(self):
        """A channel that was followed or hidden by its name may have an id by now. The worker, which learns it, can't see who did that."""
        for channel, rule, name in self.rows("SELECT channel, rule, name FROM rules WHERE channel LIKE ?", BY_NAME + "%"):
            ids = self.rows("SELECT DISTINCT channel_id FROM videos WHERE channel = ? LIMIT 2", channel[len(BY_NAME):])
            if len(ids) != 1 or not ids[0][0]: continue
            self.db.execute("INSERT OR IGNORE INTO rules (channel, rule, name) VALUES (?,?,?)", (ids[0][0], rule, name))
            self.db.execute("DELETE FROM rules WHERE channel = ?", (channel,))

    def learn_channel(self, video, channel_id, name):
        """A video we had without a channel id has one now, and so has the rest of that channel. Locally a name alone is enough
        only for a channel with a rule. The worker can't see rules, so here it always is."""
        old = self.db.execute("SELECT channel FROM videos WHERE id = ? AND channel_id IS NULL AND channel IS NOT NULL", (video,)).fetchone()
        for known in {old and old[0], name} - {None}: self.db.execute("UPDATE videos SET channel_id = ? WHERE channel = ? AND channel_id IS NULL", (channel_id, known))

    def drop_loose_videos(self): """Nobody here can tell whether someone saved one, and a video is a small row, so all stay."""

    # Topics

    def all_topics(self):
        if self.known_topics is None:
            if self.person: added = [{**json.loads(t), "name": name} for t, name in self.rows("SELECT s.topic, m.name FROM my_topics m JOIN shared_topics s ON s.id = m.topic ORDER BY m.n")]
            else: added = [json.loads(t) for t, in self.rows("SELECT topic FROM shared_topics WHERE wanted_at > ? ORDER BY n", int(time.time()) - WANTED)]
            found = {t["id"]: {**t, "custom": c} for listed, c in ((self.built_in, False), (added, True)) for t in listed}
            if not self.db: return found
            self.known_topics = found                                # until the transaction ends
        return self.known_topics

    def add_topic(self, name):
        if not isinstance(name, str): raise Refused(400, "Give the topic a name.")
        name = clean(name, 1000)
        if not 2 <= len(name) <= 60 or not any(c.isalnum() for c in name): raise Refused(400, "Use a name of 2 to 60 characters.")
        with self.change() as db:
            topics = self.all_topics()
            if name.casefold() in {t["name"].casefold() for t in topics.values()}: raise Refused(409, "You already have that topic.")
            if sum(t["custom"] for t in topics.values()) >= MAX_CUSTOM: raise Refused(400, f"You can add up to {MAX_CUSTOM} topics. Delete one first.")
            plain = name.casefold()                                  # the same for everyone who adds it, so it is collected once
            id = f"{local.make_id(plain, ())}-{hashlib.sha256(plain.encode()).hexdigest()[:10]}"
            topic = {"id": id, "name": plain, "group": CUSTOM_GROUP, "queries": make_queries(plain), "terms": make_terms(plain)}
            db.execute("INSERT OR IGNORE INTO shared_topics (id, topic, wanted_at) VALUES (?,?,?)", (id, json.dumps(topic), int(time.time())))
            db.execute("UPDATE shared_topics SET wanted_at = ? WHERE id = ?", (int(time.time()), id))
            db.execute("INSERT INTO my_topics (topic, name) VALUES (?,?)", (id, name))
            self.known_topics = None
            return {**topic, "name": name, "custom": True}

    def want(self, topic_ids):
        """Someone opened these topics. Noted once a day."""
        mine = [t for t in topic_ids if self.all_topics().get(t, {}).get("custom")]
        now = int(time.time())
        if mine and self.rows(f"SELECT 1 FROM shared_topics WHERE wanted_at < ? AND id IN ({marks(mine)})", now - DAY, *mine):
            with self.together() as db: db.execute(f"UPDATE shared_topics SET wanted_at = ? WHERE id IN ({marks(mine)})", (now, *mine))

    # Nobody searches YouTube for a topic that someone added here (receive.py), so it gets what the library already has on it, and what comes later.

    def about(self, topic, what="id"):
        """SQL and its values for the videos that have every telling word of the topic's name in their title, channel or description. The ranking then judges them."""
        words = name_words(topic["name"])[:MAX_WORDS]
        forms = [both_forms(w) for w in words if w not in STOP_WORDS] or [[w] for w in words]
        every = " AND ".join("words @@ (" + " || ".join("plainto_tsquery('simple', plain(?))" for _ in f) + ")" for f in forms)
        return f"SELECT {what} FROM videos WHERE {every}", [w for f in forms for w in f]

    def rank_input(self, topic_ids, searches_only=False):
        with self.together():
            found, topics = super().rank_input(topic_ids, searches_only), self.all_topics()
            added = [t["id"] for t in found["topics"] if topics[t["id"]]["custom"]]
            if not self.person or searches_only or not added: return found
            hits = {v["id"]: v["hits"] for v in found["videos"]}
            for t in added:
                sql, words = self.about(topics[t])
                for video, in self.rows(f"{sql} ORDER BY n DESC LIMIT {BY_TITLE}", *words): hits.setdefault(video, {}).setdefault(t, {"ranks": [], "channel": False})
            return {**found, "videos": [{**v, "hits": hits[v["id"]]} for v in self.videos(sorted(hits))]}

    def topic_counts(self):
        with self.together():
            found = super().topic_counts()
            for id, topic in self.all_topics().items():
                if self.person and topic["custom"] and not found[id]["count"]:
                    sql, words = self.about(topic, "count(*)")
                    found[id]["count"] = min(BY_TITLE, self.rows(sql, *words)[0][0])
            return found

    def delete_topic(self, id):
        with self.change() as db:
            topic = self.all_topics().get(id)
            if not topic: raise Refused(404, "That topic doesn't exist.")
            if not topic["custom"]: raise Refused(400, "Only topics you added can be deleted.")
            db.execute("DELETE FROM my_topics WHERE topic = ?", (id,))
            db.execute("UPDATE ratings SET topic = NULL WHERE topic = ?", (id,))
            self.put("settings", {**self.settings(), "picks": [p for p in self.settings()["picks"] if p != id]})
            self.put("paths", {t: p for t, p in self.get_kv("paths", {}).items() if t != id})
            self.known_topics = None

    # Reading

    def with_topic(self, videos):
        """The same answer as the local one, in one question instead of one for each video."""
        with self.together() as db:
            topics, best = self.all_topics(), {}
            ids, channels = [v["id"] for v in videos], list({v["channel_id"] for v in videos if v["channel_id"]})
            for video, topic in db.execute("SELECT video, topic FROM hits JOIN searches ON n = search WHERE video = ANY(?) GROUP BY video, topic ORDER BY video, count(*) DESC, min(rank), topic", (ids,)):
                best.setdefault(video, []).append(topic)
            linked = {}
            for channel, topic in db.execute("SELECT channel, topic FROM links WHERE channel = ANY(?) ORDER BY channel, source, topic", (channels,)): linked.setdefault(channel, []).append(topic)
            return [{**v, "topic": next((t for t in best.get(v["id"]) or linked.get(v["channel_id"], ()) if t in topics), None)} for v in videos]

    def find(self, text, n=40):
        words = list(dict.fromkeys(re.findall(r"[^\W_]+", clean(text, 200))))[:MAX_WORDS] if isinstance(text, str) else []
        if not words: return []
        allowed = f"coalesce({CHANNEL}, '') NOT IN (SELECT channel FROM rules WHERE rule = 'block')" if self.person else "TRUE"
        # Each word is quoted after plain(), which can turn a letter into a quote or a bracket: "\u0149" becomes "'n".
        asked = r"SELECT to_tsquery('simple', string_agg('''' || translate(plain(w), '\''', '  ') || ''':*', ' & ')) AS q FROM unnest(?::text[]) w"
        found = self.rows(f"""SELECT {COLUMNS} FROM videos, ({asked}) asked WHERE words @@ q AND {allowed}
            ORDER BY ts_rank('{{0.1, 0.2, 0.6, 1.0}}', words, q, 1) DESC, n LIMIT ?""", words, n)
        if not found:                                               # also finds parts of words, for scripts without spaces
            every = " AND ".join("(title ILIKE ? OR channel ILIKE ? OR snippet ILIKE ?)" for _ in words)
            found = self.rows(f"SELECT {COLUMNS} FROM videos WHERE {every} AND {allowed} ORDER BY title ILIKE ? DESC, n LIMIT ?",
                              *(f"%{w}%" for w in words for _ in range(3)), f"%{words[0]}%", n)
        return [dict(zip(FIELDS, r)) for r in found]
