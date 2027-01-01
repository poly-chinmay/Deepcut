"""Fill data/raw.json from YouTube, then build extension/saved-feed.json from it.

python3 tools/seed.py               fetch the searches data/raw.json does not have yet, then build
python3 tools/seed.py ID [ID ...]   fetch these topics again, then build
python3 tools/seed.py --build-only  build from data/raw.json without using the network
"""
import json, os, random, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "server"))
import rank, scrape

RAW, SAVED = ROOT / "data/raw.json", ROOT / "extension/saved-feed.json"
TOPICS = json.loads((ROOT / "server/topics.json").read_text("utf8"))


def write(path, text):
    """Swap the file in whole, so stopping midway never leaves half a file."""
    temp = path.with_suffix(".tmp")
    temp.write_text(text, "utf8")
    os.replace(temp, path)


def load_rows():
    return json.loads(RAW.read_text("utf8")) if RAW.exists() else []


def save_rows(rows):
    """One search per line, in the order of topics.json, without searches that were since reworded."""
    by_key = {(r["topic"], r["query"]): r for r in rows}
    keys = [(t["id"], q) for t in TOPICS for q in t["queries"]]
    lines = [json.dumps(by_key[k], ensure_ascii=False, separators=(",", ":")) for k in keys if k in by_key]
    write(RAW, "[" + ",\n".join(lines) + "]\n")


def search(query):
    """Videos for one search. Any failure, including a page with no videos, is a reason to stop."""
    videos = scrape.parse(scrape.download(query))
    if not videos:
        raise ValueError("the page has no videos")
    return videos


def fetch(ids):
    """Fetch one page at a time. Returns the ids that got new data and whether everything was fetched."""
    rows = {(r["topic"], r["query"]): r for r in load_rows()}
    todo = [(t["id"], q) for t in TOPICS for q in t["queries"] if (t["id"] in ids if ids else (t["id"], q) not in rows)]
    fetched = set()
    for n, (topic, query) in enumerate(todo, 1):
        if n > 1:
            time.sleep(random.uniform(2, 3))
        try:
            videos = search(query)
        except Exception as e:   # a captcha, a 429 or a changed page: do not try again
            print(f"Stopped at request {n} ({topic}: {query}): {type(e).__name__}: {e}")
            return fetched, False
        rows[topic, query] = {"topic": topic, "query": query, "videos": videos}
        save_rows(rows.values())   # saved after every page, so the next run carries on from here
        fetched.add(topic)
        print(f"{n}/{len(todo)} {topic}: {query}: {len(videos)} videos", flush=True)
    return fetched, True


def build(fetched=()):
    rows = load_rows()
    old = json.loads(SAVED.read_text("utf8"))["feeds"] if SAVED.exists() else {}
    now, raw_time = int(time.time()), int(RAW.stat().st_mtime)
    topics, feeds, kept = [], {}, {}
    for t in TOPICS:
        mine = [r for r in rows if r["topic"] == t["id"]]
        if not mine:
            continue
        found = rank.candidates(mine, t["terms"])
        videos = rank.feed(found, {})
        # Raw rows carry no time, so a topic that was not fetched now keeps the time it had.
        at = now if t["id"] in fetched else old.get(t["id"], {}).get("at", raw_time)
        topics.append({"id": t["id"], "name": t["name"], "group": t["group"], "custom": False, "at": at, "count": len(videos)})
        feeds[t["id"]] = {"at": at, "reader": "Python", "videos": videos}
        kept[t["id"]] = found[:60]
    saved = {"version": 1, "topics": topics, "feeds": feeds, "candidates": kept}
    write(SAVED, json.dumps(saved, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"Built {SAVED.name}: {len(topics)} topics, {sum(t['count'] for t in topics)} videos, {SAVED.stat().st_size // 1024} KB")


def main(args):
    if args == ["--build-only"]:
        return build()
    unknown = set(args) - {t["id"] for t in TOPICS}
    if unknown:
        sys.exit("Unknown topics: " + ", ".join(sorted(unknown)))
    fetched, complete = fetch(set(args))
    build(fetched)
    if not complete:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
