"""Build data/library.json, the library Deepcut starts with. It needs the network only for pages it doesn't have yet.

python3 tools/build_library.py [--max N] [--pages FOLDER] [--searches]

It reads the searches in data/raw.json if that file exists, then one page for each channel in server/channels.json,
and with --searches one page for each search in server/topics.json that it doesn't have yet. It saves after each page, so it can be stopped
and run again. An entry in channels.json may be only {"handle": "@name"}: its id and name are filled in from the page.
--pages keeps every page, and counts all requests in requests.log there. --max (60) is for the whole folder, or for
this run without one. After a captcha or consent page, the folder is never used for requests again.

--add server/state/library.db takes over the channels that a collector found, with their videos. Stop the server first.
"""
import argparse, json, os, random, re, sqlite3, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "server"))
import parse

LIBRARY, RAW, CHANNELS = ROOT / "data/library.json", ROOT / "data/raw.json", ROOT / "server/channels.json"
TOPICS = json.loads((ROOT / "server/topics.json").read_text("utf8"))
VIDEO = ("id", "title", "channel", "channel_id", "views", "secs", "published_at", "snippet")
FINE = {"s", "m", "h", "d"}


class Stop(Exception):
    """No more requests. The text says why."""


def write(path, text):
    """Swap the file in whole, so stopping midway never leaves half a file."""
    temp = path.with_suffix(".tmp")
    temp.write_text(text, "utf8")
    os.replace(temp, path)


def lines(rows, sep=",\n"):
    return "[\n" + sep.join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n]"


class Pages:
    """Gets pages from the folder, or from YouTube one at a time."""
    def __init__(self, folder, most):
        self.folder, self.most, self.count = folder, most, 0
        if folder:
            folder.mkdir(parents=True, exist_ok=True)
            self.log = folder / "requests.log"
            self.count = len(self.log.read_text("utf8").splitlines()) if self.log.exists() else 0

    def get(self, url):
        """(html, time it was read)"""
        name = re.sub(r"[^\w@-]+", "_", url.split("youtube.com/")[1]) + ".html"
        file = self.folder and next((f for f in self.folder.iterdir() if f.name.lower() == name.lower()), self.folder / name)      # handles ignore case
        if file and file.exists(): return file.read_text("utf8"), int(file.stat().st_mtime)
        if self.folder and (self.folder / "blocked").exists(): raise Stop("YouTube blocked an earlier request.")
        if self.folder and self.count and f" {url}\n" in self.log.read_text("utf8"):
            raise parse.BadPage("An earlier request for this page failed.")
        if self.count >= self.most: raise Stop(f"{self.count} requests were made, which is the limit.")
        time.sleep(random.uniform(3, 5))
        self.count += 1
        if self.folder:
            with self.log.open("a", encoding="utf8") as f: f.write(f"{int(time.time())} {url}\n")
        try:
            html = parse.download(url)
        except parse.Blocked as e:
            if self.folder: (self.folder / "blocked").write_text(str(e), "utf8")
            raise Stop(str(e)) from e
        if file: file.write_text(html, "utf8")
        return html, int(time.time())


class Library:
    def __init__(self):
        old = json.loads(LIBRARY.read_text("utf8")) if LIBRARY.exists() else {"searches": [], "channels": [], "videos": []}
        self.searches = {(s["topic"], s["query"]): s for s in old["searches"]}
        self.channels = {c["id"]: c for c in old["channels"]}
        self.videos = {v["id"]: v for v in old["videos"]}

    def add(self, videos):
        """What is known stays. Only gaps and dates that are now more exact are filled in."""
        for v in videos:
            old = self.videos.setdefault(v["id"], {k: v[k] for k in VIDEO})
            if v["age_unit"] in FINE: old["published_at"] = v["published_at"]
            for k in VIDEO:
                if old[k] is None: old[k] = v[k]
            if old["snippet"]: old["snippet"] = old["snippet"][:200]

    def add_search(self, topic, query, videos, at):
        self.add(videos)
        self.searches[topic, query] = {"topic": topic, "query": query, "at": at, "ids": [v["id"] for v in videos]}

    def save(self, curated):
        names = {}
        for c in self.channels.values():
            mine = [t for t in curated if any(e.get("id") == c["id"] for e in curated[t])]
            c["topics"] = [{"id": t, "source": "curated"} for t in mine] + [t for t in c.get("topics", []) if t["source"] == "found" and t["id"] not in mine]
            names.setdefault(c["name"], c["id"])
        for v in self.videos.values():      # the saved searches have no channel ids, so those go by the exact name
            v["channel_id"] = v["channel_id"] or names.get(v["channel"])
        channels = [c for c in self.channels.values() if c["topics"]]
        order = [(t["id"], q) for t in TOPICS for q in t["queries"]]
        searches = [self.searches[k] for k in order if k in self.searches]
        keep = {i for s in searches for i in s["ids"]} | {v["id"] for v in self.videos.values() if v["channel_id"] in {c["id"] for c in channels}}
        videos = [v for v in self.videos.values() if v["id"] in keep]
        write(LIBRARY, f'{{"version":2,"at":{int(time.time())},"searches":{lines(searches)},\n"channels":{lines(channels)},\n"videos":{lines(videos)}}}\n')
        return f"{len(searches)} searches, {len(channels)} channels, {len(videos)} videos, {LIBRARY.stat().st_size // 1024} KB"


def old_rows():
    """The searches saved by the prototype. They have no time, so the file's own time is used."""
    at = int(RAW.stat().st_mtime) if RAW.exists() else 0
    for r in json.loads(RAW.read_text("utf8")) if at else []:
        videos = []
        for v in r["videos"]:
            days, unit = parse.age(v["published"])
            videos.append({**v, "channel_id": v.get("channel_id"), "snippet": v["snippet"] or None, "age_days": days, "age_unit": unit})
        yield r["topic"], r["query"], parse.dated(videos, at), at


def save_channels(curated):
    groups = (f' {json.dumps(t)}: [\n  ' + ",\n  ".join(json.dumps(e, ensure_ascii=False) for e in rows) + "\n ]" for t, rows in curated.items())
    write(CHANNELS, "{\n" + ",\n".join(groups) + "\n}\n")


def read_channels(library, pages, curated):
    failed = 0
    entries = [e for rows in curated.values() for e in rows]
    for e in entries:
        twin = next((x for x in entries if x.get("id") and x.get("handle") == e.get("handle")), e)
        if not e.get("id"): e.update(twin)
        if e.get("id") in library.channels: continue
        name = e.get("handle") or e["id"]
        try:
            html, at = pages.get(parse.channel_url(name))
            info, videos = parse.channel_info(html), parse.watchable(parse.parse_channel(html)["videos"])
            if not videos: raise parse.BadPage("This channel has no videos to watch.")
        except parse.BadPage as problem:
            print(f"{name}: {problem}", flush=True)
            failed += 1
            if failed == 6: raise Stop("Six channels in a row could not be read.")
            continue
        failed = 0
        e.clear()
        e.update(info)
        library.channels[info["id"]] = {**info, "at": at}
        library.add(parse.dated(videos, at))
        library.save(curated)
        save_channels(curated)
        print(f"{pages.count} {name}: {info['name']}, {len(videos)} videos", flush=True)


def add_found(library, path):
    """What a collector found itself. The file has nothing personal taken from it: only channels, links and videos."""
    db = sqlite3.connect(path)
    rows = db.execute("SELECT id, name, handle, at, topic FROM links JOIN channels ON id = channel WHERE source = 'found' AND at IS NOT NULL").fetchall()
    for id, name, handle, at, topic in rows:
        c = library.channels.setdefault(id, {"id": id, "name": name, "handle": handle, "at": at, "topics": []})
        if topic in {t["id"] for t in TOPICS} and topic not in {t["id"] for t in c["topics"]}: c["topics"].append({"id": topic, "source": "found"})
    for row in db.execute(f"SELECT {', '.join(VIDEO)} FROM videos WHERE channel_id IN (SELECT id FROM channels WHERE at IS NOT NULL)"):
        v = dict(zip(VIDEO, row))
        library.add([{**v, "age_unit": None}])
    db.close()


def read_searches(library, pages):
    for t in TOPICS:
        for query in t["queries"]:
            if (t["id"], query) in library.searches: continue
            html, at = pages.get(parse.search_url(query))
            videos = parse.parse_search(html)["videos"]
            if not videos and not parse.nothing_found(html): raise Stop(f'The page for "{query}" has no videos.')
            library.add_search(t["id"], query, parse.dated(videos, at), at)
            print(f"{pages.count} {t['id']}: {query}, {len(videos)} videos", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--max", type=int, default=60)
    p.add_argument("--pages", type=Path)
    p.add_argument("--add", type=Path)
    p.add_argument("--searches", action="store_true")
    args = p.parse_args()
    library, pages = Library(), Pages(args.pages, args.max)
    curated = json.loads(CHANNELS.read_text("utf8"))
    for topic, query, videos, at in old_rows():
        if (topic, query) not in library.searches: library.add_search(topic, query, videos, at)
    problem = None
    if args.add: add_found(library, args.add)
    try:
        read_channels(library, pages, curated)
        if args.searches: read_searches(library, pages)
    except (Stop, parse.PageError) as e:
        problem = e
    save_channels(curated)
    print("Saved", library.save(curated))
    if problem: sys.exit(f"Stopped: {problem}")


if __name__ == "__main__":
    main()
