"""What is inside a video, going by its chapters: how much substance it has, and the minute worth jumping to.

Transcripts would say more, but YouTube gives them only to a real browser (docs/architecture.md, "Inside a video").
"""
import re
from rank import fold, matcher, rounded

WEIGHT = .16                        # a full score of substance moves a video up by half of this, none moves it down by half
SKIP = 60                           # seconds; the first minute is never worth jumping to
FILLER = re.compile(r"\b(intro|introductions?|outro|welcome|opening|closing|conclusions?|summary|recap|overview|agenda|credits|sponsors?|sponsored|ad|advert|"
                    r"advertisement|subscribe|patreon|merch|giveaway|thanks?|thank you|goodbye|bye|q ?& ?a|questions|final thoughts|wrap ?up|next steps|start|end|"
                    r"about me|housekeeping|music|break|intermission|untitled|chapter \d+|part \d+)\b")
SHOWS = re.compile(r"\b(examples?|demos?|demonstrat\w*|walkthrough|case stud(y|ies)|hands on|worked|exercises?|proofs?|proving|deriv\w+|experiments?|results?|"
                   r"benchmarks?|measur\w+|compar\w+|implement\w*|build\w*|writing|coding|code|debug\w*|testing|tests?|step by step|mistakes?|failures?|trade ?offs?|why|how)\b")


def trusted(chapters, secs, source):
    """The chapters without those after the video's end. None at all when YouTube made them and they stop long before the end:
    for one video of almost 3 hours they all lay in the first 42 minutes, so their times were wrong."""
    kept = [c for c in chapters if not secs or c["at"] < secs]
    return [] if source == "youtube" and secs and kept and kept[-1]["at"] < .4 * secs else kept


def telling(chapters):
    """Chapters whose title says something, with how long each lasts (None for the last one)."""
    ends = [c["at"] for c in chapters[1:]] + [None]
    return [{**c, "secs": end and end - c["at"]} for c, end in zip(chapters, ends)
            if len(re.findall(r"[^\W\d_]", c["title"])) >= 3 and not (FILLER.search(fold(c["title"])) and len(c["title"].split()) <= 4)]


def substance(chapters):
    """0 to 1: many parts with telling titles, and parts that show something, such as an example. None if there are too few chapters to say."""
    if len(chapters) < 3: return None
    good = telling(chapters)
    shows = sum(bool(SHOWS.search(fold(c["title"]))) for c in good)
    return rounded(.5 * min(1, len(good) / 8) + .2 * len(good) / len(chapters) + .3 * min(1, shows / 2))


def moment(chapters, about):
    """The chapter to jump to: best one that shows something about the topic, then one that does either. None if none does."""
    def worth(c): return 2 * bool(SHOWS.search(fold(c["title"]))) + bool(about(fold(c["title"])))
    good = [c for c in telling(chapters) if c["at"] >= SKIP and worth(c)]
    best = max(good, key=lambda c: (worth(c), c["secs"] or 0, -c["at"]), default=None)
    return best and {"at": best["at"], "title": best["title"]}


def add(feeds, topics, chapters):
    """The engine's feeds with `inside` on each video whose chapters are known, in the new order. Sections are left alone:
    for comedy, chapters say nothing about how good it is."""
    topics, out = {t["id"]: t for t in topics}, {}
    for id, feed in feeds.items():
        if topics[id].get("by_channel"):
            out[id] = feed
            continue
        about = matcher(topics[id]["terms"])
        rows = [look(v, about, chapters) for v in feed]
        out[id] = sorted([{**v, "score": rounded(v["score"] + WEIGHT * (v["inside"]["substance"] - .5))} if "inside" in v else v for v in rows], key=lambda v: -v["score"])
    return out


def look(video, about, chapters):
    """The video with `inside`, or as it was when nothing is known."""
    known = chapters.get(video["id"])
    score = substance(known) if known else None
    return video if score is None else {**video, "inside": {"substance": score, "moment": moment(known, about)}}


def add_to_ask(answer, topics, chapters):
    """The same for the Ask screen. What its words found keeps its order, because that says how well it fits."""
    topics = {t["id"]: t for t in topics}
    none = {"terms": []}
    found = [look(v, matcher(topics.get(v["topic"], none)["terms"]), chapters) if v["id"] in chapters and not topics.get(v["topic"], none).get("by_channel") else v for v in answer["found"]]
    return {**answer, "feeds": add(answer["feeds"], topics.values(), chapters), "found": found}


def to_read(feeds, topics, each=20):
    """Video ids to look inside, the best of every topic first."""
    lists = [[v["id"] for v in feeds[t["id"]][:each]] for t in topics if not t.get("by_channel") and t["id"] in feeds]
    return list(dict.fromkeys(l[i] for i in range(each) for l in lists if i < len(l)))


def search(words, rows, n=12):
    """Chapters about these words: [{id, at, title}], best first. rows: [(id, video title, chapters)]. A word may be in the
    video's title instead, as long as the chapter has at least one."""
    tests = [re.compile(r"(?<![^\W_])" + re.escape(fold(w))) for w in words]
    found = []
    for id, name, chapters in rows if tests else ():
        name = fold(name)
        left = [not t.search(name) for t in tests]
        for c in chapters:
            title = fold(c["title"])
            hits = [bool(t.search(title)) for t in tests]
            if any(hits) and all(h or not l for h, l in zip(hits, left)): found.append((-sum(hits), len(title), id, c))
    found.sort(key=lambda f: f[:3])
    per, out = {}, []
    for _, _, id, c in found:
        per[id] = per.get(id, 0) + 1
        if per[id] <= 2: out.append({"id": id, "at": c["at"], "title": c["title"]})       # so one video doesn't fill the list
    return out[:n]
