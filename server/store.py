"""Everything the server remembers, as JSON files in one folder: feeds, ratings and custom topics."""
import json, os, re, sys, threading, time, unicodedata
from pathlib import Path
import rank

MAX_CUSTOM = 30
CUSTOM_GROUP = "Your topics"
KEEP = 60                       # candidates kept per topic

STOP_WORDS = set("""a an the and or of in on at to for from by with without about into over under is are be how what why
when who which do does it its my your our this that as vs versus introduction intro basics guide tutorial best
video videos course lecture lectures""".split())
# Things people build, where "from scratch" finds good long videos.
BUILDABLE = set("""ai ml llm llms api compiler compilers interpreter parser database databases kernel engine engines
programming code coding software app apps web language languages model models network networks neural algorithm
algorithms agent agents robot robots robotics electronics keyboard keyboards python rust javascript java go linux
server servers game games""".split())


class Refused(Exception):
    """A request we can't accept. Carries the HTTP status and a sentence for the user."""
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def clean(s, limit=300):
    """One line of text without control characters or broken unicode, which could not be saved."""
    s = "".join(c for c in s if c.isspace() or unicodedata.category(c) not in ("Cc", "Cs"))
    return " ".join(unicodedata.normalize("NFC", s).split())[:limit].strip()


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
    words = name_words(name)
    last = "from scratch" if BUILDABLE & set(words) else "full course"
    endings = ["lecture", "deep dive", "explained", "conference talk", last, "documentary"]
    return [f"{name} {e}" for e in endings if e not in name.lower()][:5]

def make_id(name, taken):
    plain = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    base = "custom-" + (re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "topic")
    new, n = base, 2
    while new in taken: new, n = f"{base}-{n}", n + 1
    return new


# Files

def write_json(path, data):
    """Write beside the file and then swap, so a crash never leaves half a file."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    for wait in (.05, .1, .2, .4, None):
        try: return os.replace(tmp, path)
        except PermissionError:             # on Windows, a virus scanner may hold the file for a moment
            if wait is None: raise
            time.sleep(wait)

def read_json(path, looks_right, default):
    """A file we can't use is set aside with a new name, and the default is used instead."""
    if not path.exists(): return default
    try:
        data = json.loads(path.read_text("utf8"))
        if looks_right(data): return data
    except (ValueError, RecursionError): pass
    aside = path.with_name(f"{path.stem}.broken-{time.time_ns()}.json")
    os.replace(path, aside)
    print(f"{path.name} could not be read. A copy is in {aside.name}, and the server starts that part again.", file=sys.stderr)
    return default

def is_number(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < 1e15     # so not NaN either

def text_or_none(x): return x is None or isinstance(x, str)

def number_or_none(x): return x is None or is_number(x)

def candidate_ok(c):
    """Has all that rank.feed reads. Files from a version with other score parts are not usable."""
    return (isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(c.get("title"), str) and text_or_none(c.get("channel"))
        and all(is_number(c.get(k)) for k in ("score", "views", "secs")) and number_or_none(c.get("age_days")) and is_number(c.get("searches", 1))
        and isinstance(c.get("parts"), dict) and all(is_number(c["parts"].get(k)) for k in rank.WEIGHTS))

def feeds_ok(d):
    return isinstance(d, dict) and all(isinstance(f, dict) and is_number(f.get("at")) and isinstance(f.get("reader"), str)
        and isinstance(f.get("candidates"), list) and all(map(candidate_ok, f["candidates"])) for f in d.values())

def ratings_ok(d):
    return isinstance(d, dict) and all(isinstance(r, dict) and isinstance(r.get("good"), bool)
        and isinstance(r.get("topic"), str) and text_or_none(r.get("title")) and text_or_none(r.get("channel")) and number_or_none(r.get("secs"))
        for r in d.values())

def topics_ok(d):
    return isinstance(d, list) and all(isinstance(t, dict) and all(isinstance(t.get(k), str) for k in ("id", "name", "group"))
        and all(isinstance(t.get(k), list) and all(isinstance(s, str) for s in t[k]) for k in ("queries", "terms")) for t in d)

def read_seed(path):
    """Saved feeds that come with the extension, so the app is never empty."""
    try:
        saved = json.loads(Path(path).read_text("utf8"))
        feeds = {t: {"at": f["at"], "reader": f["reader"], "candidates": saved["candidates"][t][:KEEP]}
                 for t, f in saved["feeds"].items()}
        if feeds_ok(feeds): return feeds
        problem = "wrong shape"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e: problem = repr(e)
    print("No saved videos to start from:", problem, file=sys.stderr)
    return {}


class Store:
    """Thread-safe. Each change is written to disk first and only then used, so the two never differ."""
    def __init__(self, folder, built_in, seed_file):
        self.folder, self.built_in, self.lock = Path(folder), built_in, threading.RLock()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.custom = read_json(self.folder / "topics.json", topics_ok, [])
        self.ratings = read_json(self.folder / "ratings.json", ratings_ok, {})
        # The seed also fills in topics that a newer version of the app added.
        self.feeds = {**read_seed(seed_file), **read_json(self.folder / "feeds.json", feeds_ok, {})}

    def snapshot(self):
        """Topics, feeds and ratings of one moment. They are replaced, never changed, so reading needs no lock."""
        with self.lock: return self.built_in + self.custom, self.feeds, self.ratings

    def topics(self):
        with self.lock: return {t["id"]: t for t in self.built_in + self.custom}

    def has(self, topic):
        """False once it is deleted, even if another topic has taken its id since."""
        return self.topics().get(topic["id"]) == topic

    def is_custom(self, topic_id):
        with self.lock: return any(t["id"] == topic_id for t in self.custom)

    def save_feed(self, topic, reader, candidates):
        """False if the topic was deleted while its pages were loading. Finding nothing never replaces saved videos."""
        with self.lock:
            if not self.has(topic): return False
            old = self.feeds.get(topic["id"])
            feed = {"reader": reader, "candidates": candidates[:KEEP]} if candidates or not old else old
            feeds = {**self.feeds, topic["id"]: {**feed, "at": int(time.time())}}
            write_json(self.folder / "feeds.json", feeds)
            self.feeds = feeds
            return True

    def add_topic(self, name):
        if not isinstance(name, str): raise Refused(400, "Give the topic a name.")
        name = clean(name, 1000)
        if not 2 <= len(name) <= 60 or not any(c.isalnum() for c in name):
            raise Refused(400, "Use a name of 2 to 60 characters.")
        with self.lock:
            topics = self.topics()
            if name.casefold() in {t["name"].casefold() for t in topics.values()}:
                raise Refused(409, "You already have that topic.")
            if len(self.custom) >= MAX_CUSTOM:
                raise Refused(400, f"You can add up to {MAX_CUSTOM} topics. Delete one first.")
            topic = {"id": make_id(name, {*topics, *self.feeds}), "name": name, "group": CUSTOM_GROUP,
                     "queries": make_queries(name), "terms": make_terms(name)}
            custom = self.custom + [topic]
            write_json(self.folder / "topics.json", custom)
            self.custom = custom
            return topic

    def delete_topic(self, topic_id):
        with self.lock:
            if topic_id not in self.topics(): raise Refused(404, "That topic doesn't exist.")
            if not self.is_custom(topic_id): raise Refused(400, "Only topics you added can be deleted.")
            custom = [t for t in self.custom if t["id"] != topic_id]
            feeds = {k: f for k, f in self.feeds.items() if k != topic_id}
            write_json(self.folder / "topics.json", custom)
            self.custom = custom
            write_json(self.folder / "feeds.json", feeds)
            self.feeds = feeds

    def rate(self, r):
        video, good = r.get("id"), r.get("good")
        if not isinstance(video, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", video): raise Refused(400, "That video id isn't valid.")
        if "good" not in r or not (good is None or isinstance(good, bool)): raise Refused(400, "A rating is true, false or null.")
        with self.lock:
            ratings = {k: v for k, v in self.ratings.items() if k != video}
            if good is not None:
                topic, secs = r.get("topic"), r.get("secs")
                if not isinstance(topic, str) or topic not in self.topics(): raise Refused(400, "That topic doesn't exist.")
                if not all(isinstance(r.get(k), str) for k in ("title", "channel")): raise Refused(400, "A rating needs a title and a channel.")
                if secs is not None and not (is_number(secs) and 0 <= secs < 1e7): raise Refused(400, "The video length isn't valid.")
                ratings[video] = {"good": good, "topic": topic, "title": clean(r["title"]), "channel": clean(r["channel"]), "secs": secs}
            write_json(self.folder / "ratings.json", ratings)
            self.ratings = ratings
