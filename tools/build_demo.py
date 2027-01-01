"""Build dist/deepcut-demo.html: the whole app in one file, with the Blood engine and a part of the library.

python3 tools/build_demo.py

Only thumbnails come from outside. Each topic keeps about PER_TOPIC videos: everything its searches found, because the
taste test compares with those, then the best of its feed, then others from the same channels (see pick_videos).
"""
import base64, json, re, sys, time
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
APP, OUT = ROOT / "app", ROOT / "dist/deepcut-demo.html"
sys.path.insert(0, str(ROOT / "server"))
import rank as ranker

PER_TOPIC = 120
SNIPPET = 120              # characters
MAX_SIZE = 4_000_000       # bytes
FIELDS = ("id", "title", "channel", "channel_id", "views", "secs", "published_at", "snippet")
ABOUT = ("Deepcut is a new tab page that fills with small, lasting YouTube videos on topics you pick, and says why each one is there. "
         "This demo runs from saved videos in your browser, with no server and no account.")

# A sandboxed frame has no origin of its own, and its host blocks outside pictures. Asking for an empty picture
# there makes the app drop it and show its plain tile, without an error for every video.
NO_PICTURES = """<script>
if (window.parent !== window && window.origin === 'null') {
  const make = h
  h = (tag, attrs, ...children) => make(tag, tag === 'img' ? { ...attrs, src: 'data:,' } : attrs, ...children)
}
</script>
"""


def stop(message):
    sys.exit(f"The demo was not built: {message}")


# ---- the library

def find_hits(library):
    """{topicId: {videoId: {ranks, channel}}}, as the app makes it."""
    hits = defaultdict(dict)
    def hit(topic, id): return hits[topic].setdefault(id, {"ranks": [], "channel": False})
    for s in library["searches"]:
        for place, id in enumerate(s["ids"]):
            hit(s["topic"], id)["ranks"].append(place)
    linked = {c["id"]: [t["id"] for t in c["topics"]] for c in library["channels"]}
    for v in library["videos"]:
        for topic in linked.get(v["channel_id"], []):
            hit(topic, v["id"])["channel"] = True
    return hits


def pick_videos(topic, hits, videos):
    """The ids to keep for one topic.

    How much a channel is about the topic counts in the ranking, as the share of its titles that match. Keeping only
    the best videos would push that share to 1, so the room that is left goes to whatever brings the shares of this
    smaller set closest to the real ones.
    """
    found = [{**videos[id], "hits": {topic["id"]: h}} for id, h in hits.items() if id in videos]
    about = {k: topic[k] for k in ("id", "terms", "by_channel", "avoid", "max_secs") if k in topic}
    best = ranker.rank({"now": int(time.time()), "n": 60, "per_channel": 3, "tuning": topic.get("tuning"), "topics": [about], "videos": found})["feeds"][topic["id"]]
    keep = {id for id, h in hits.items() if h["ranks"] and id in videos}
    for v in best:
        if len(keep) < PER_TOPIC: keep.add(v["id"])

    matches, channels = ranker.matcher(topic["terms"]), defaultdict(list)
    for v in found:
        if hits[v["id"]]["channel"]: channels[v["channel_id"]].append((v["id"], matches(ranker.fold(v["title"]))))
    def share(rows): return sum(on for _, on in rows) / len(rows) if len(rows) >= 3 else 0
    real = {c: share(rows) for c, rows in channels.items()}
    while len(keep) < PER_TOPIC:
        def gap(c):
            kept = [r for r in channels[c] if r[0] in keep]
            # Under 3 videos the app gives up on a channel, so one that is shown at all needs 3.
            return (bool(real[c]) and 0 < len(kept) < 3, abs(share(kept) - real[c]), -len(kept))
        open_channels = [c for c in channels if any(id not in keep for id, _ in channels[c])]
        if not open_channels: break
        c = max(sorted(open_channels), key=gap)
        kept, rest = [r for r in channels[c] if r[0] in keep], [r for r in channels[c] if r[0] not in keep]
        keep.add(min(rest, key=lambda r: abs((sum(on for _, on in kept) + r[1]) / (len(kept) + 1) - real[c]))[0])
    return keep


def cut(text, matchers):
    """A shorter description, unless that would take out the words that put the video on its topic."""
    text = text or ""
    if len(text) <= SNIPPET: return text
    short = text[:SNIPPET].rsplit(" ", 1)[0]
    return text if any(m(ranker.fold(text)) and not m(ranker.fold(short)) for m in matchers) else short


def small_library():
    library = json.loads((ROOT / "data/library.json").read_text("utf8"))
    topics = json.loads((ROOT / "server/topics.json").read_text("utf8"))
    videos, hits = {v["id"]: v for v in library["videos"]}, find_hits(library)
    keep = {t["id"]: pick_videos(t, hits[t["id"]], videos) for t in topics}
    empty = [t["name"] for t in topics if not keep[t["id"]]]
    if empty: stop("no videos for " + ", ".join(empty))

    matchers, on_topics = {t["id"]: ranker.matcher(t["terms"]) for t in topics}, defaultdict(list)
    for topic in matchers:
        for id in hits[topic]: on_topics[id].append(matchers[topic])
    kept = set().union(*keep.values())
    small = [{**{k: v.get(k) for k in FIELDS}, "snippet": cut(v.get("snippet"), on_topics[v["id"]])} for v in library["videos"] if v["id"] in kept]
    used = {v["channel_id"] for v in small}
    print(f"Kept {len(small)} of {len(videos)} videos (all {sum(any(h[id]['ranks'] for h in hits.values() if id in h) for id in kept)} found by a search), "
          f"and cut {sum(len(v['snippet']) < len(videos[v['id']].get('snippet') or '') for v in small)} descriptions to {SNIPPET} characters.")
    return {
        "version": library["version"], "at": library["at"], "videos": small,
        "topics": [{k: t[k] for k in ("id", "name", "group", "terms", "section", "about", "by_channel", "avoid", "max_secs", "tuning") if k in t} for t in topics],
        "searches": [{"topic": s["topic"], "ids": s["ids"]} for s in library["searches"] if s["topic"] in keep],
        "channels": [{"id": c["id"], "name": c["name"], "topics": [{"id": t["id"]} for t in c["topics"]]} for c in library["channels"] if c["id"] in used],
    }


# ---- the page

def script(code):
    """Inside a JavaScript string \\x3c is the same character as <, but the browser does not see a closing tag."""
    return "<script>\n" + re.sub(r"<(?=/script|script|!--)", r"\\x3c", code, flags=re.I) + "</script>"


def app_script(match):
    code = script((APP / match[1]).read_text("utf8"))
    return code + "\n" + NO_PICTURES.strip() if match[1] == "store.js" else code


def style(match):
    css = (APP / match[1]).read_text("utf8")
    css = re.sub(r"url\((fonts/[\w-]+\.woff2)\)", lambda m: f"url(data:font/woff2;base64,{base64.b64encode((APP / m[1]).read_bytes()).decode()})", css)
    if re.search(r"</style|url\((?!['\"]?data:)|@import", css, re.I): stop(f"{match[1]} has something that can't be put inside one page.")
    return f"<style>\n{css}</style>"


def icon(match):
    return f'href="data:image/png;base64,{base64.b64encode((APP / match[1]).read_bytes()).decode()}"'


def build():
    html = (APP / "index.html").read_text("utf8")
    wasm = base64.b64encode((APP / "engine.wasm").read_bytes()).decode()
    engine, exports = re.subn(r"^export (?=(async )?function loadEngine\b)", "", (APP / "engine.js").read_text("utf8"), flags=re.M)
    if exports != 1 or re.search(r"^(export|import)\b", engine, re.M): stop("engine.js has changed: it should export only loadEngine.")
    # With every < escaped, no title can close the script or open a comment.
    library = json.dumps(small_library(), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    data = f"<script>window.DEEPCUT_ENGINE = '{wasm}'; window.DEEPCUT_LIBRARY = {library}</script>\n{script(engine)}\n"

    html, heads = re.subn(r"<title>[^<]*</title>", lambda m: f'{m[0]}\n<meta name="claude:search" content="{ABOUT}">', html, count=1)
    before, tag, after = html.partition("<script src=")
    for pattern, new in ((r'<link rel="stylesheet" href="([^"]+)">', style), (r'href="(icons/[^"]+)"', icon)):
        before, count = re.subn(pattern, new, before)
        if not count: stop(f"index.html has changed: nothing matches {pattern}")
    after = re.sub(r'<script src="([^"]+)"></script>', app_script, tag + after)
    if not heads or after.count("window.origin") != 1 or re.search(r'<(script|link|img)\b[^>]*\b(src|href)="(?!data:)', before + after):
        stop("index.html has changed: the page would not be self-contained.")
    html = before + data + after
    size = len(html.encode("utf8"))
    if size > MAX_SIZE: stop(f"it would be {size:,} bytes, more than {MAX_SIZE:,}.")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes(html.encode("utf8"))
    print(f"Built {OUT.relative_to(ROOT)}: {size // 1024} KB, of which {len(library.encode('utf8')) // 1024} KB library and {len(wasm) // 1024} KB engine")


if __name__ == "__main__":
    build()
