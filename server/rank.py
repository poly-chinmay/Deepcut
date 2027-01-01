"""Rank scraped videos for one topic. Pure functions, and every part of a score is a plain number you can inspect.

candidates(): score = sum of WEIGHTS * parts, the same for everyone.
feed():       adds a small nudge learned from your ratings, then removes repeats and says why each video is there.
"""
import math
import re
import unicodedata
from collections import defaultdict

MIN_VIEWS, MAX_VIEWS = 200, 100_000        # under 200 is mostly untested uploads, over 100k is not small
MIN_SECS, MAX_SECS = 8 * 60, 5 * 3600      # no clips, no all-day streams or loops
LONG_SECS = 45 * 60
PER_CHANNEL = 2
SAME_TITLE = 0.7                           # share of title words in common that counts as the same talk

# Set by hand. Depth was added after 14 of the 15 rated videos over 45 minutes were liked.
WEIGHTS = dict(match=.35, found=.25, niche=.25, lasting=.15, depth=.2, hype=-.3)
# The most each kind of taste can move a score. The full swing (2 * .10) stays under what a title match
# is worth over a description match (.65 * .35 = .23), so taste alone never outranks being on topic.
TASTE = dict(channel=.05, words=.025, length=.025)
# Imaginary neutral ratings added to each average, so one or two real ratings move little.
DOUBT = dict(channel=2, words=3, length=5)

NEWS = re.compile(r"\b(news|just (dropped|released|launched|announced)|announces?|this week|weekly|rumou?rs?|leaked"
                  r"|20\d\d (update|roadmap))\b", re.I)
HYPE = re.compile(r"insane|shocking|game.?chang|\bdestroy(s|ed)?\b|\bis dead\b|mind.?blow|you won.?t believe|make money|\$\d"
                  r"|\bsecrets?\b|\bfails?\b|\bnobody\b|highest.paying|\bup \d+%|say this|need to know|how to (pass|get it)"
                  r"|\bin \d+ (minutes|mins?)\b|#[^\W\d]\w*|🔥|🤯|🚀", re.I)
# Chinese, Japanese and Thai put no spaces between words, so those are compared letter by letter.
WORD = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff]|[^\W_\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff]+")
COMMON = set("about after also before best between does complete course episode every explained explaining first from full "
             "guide have here into introduction just lecture lesson like made make more most much need only over part "
             "really series should some talk than that their them then there these they this those through tutorial under "
             "using very video want well were what when where which while will with without work works your".split())


def fold(text):
    """Lower case without accents, so "Dvorak" finds "Dvořák"."""
    marks = unicodedata.normalize("NFKD", text or "")
    return unicodedata.normalize("NFC", re.sub("[\u0300-\u036f]", "", marks)).casefold()


def words(title):
    return set(WORD.findall(fold(title)))


def term_pattern(term):
    """Whole words with an optional plural, or anywhere in scripts without upper case."""
    spaced = any(c.upper() != c for c in term) or term.isascii()
    return r"(?<!\w)" + re.escape(term) + r"(?:e?s)?(?!\w)" if spaced else re.escape(term)


def matcher(terms):
    """One pattern for all terms. A term like "vector|vectors + search" needs every part, in any order."""
    found = []
    for term in sorted({fold(t).strip() for t in terms} - {""}):
        if " + " in term:
            needed = ["|".join(term_pattern(w) for w in part.split("|") if w) for part in term.split(" + ")]
            found.append(r"\A" + "".join(rf"(?=[\s\S]*(?:{n}))" for n in needed if n))
        else:
            found.append(term_pattern(term))
    return re.compile("|".join(found)) if found else None


def shouting(title):
    upper = sum(c.isupper() for c in title)
    return upper > 11 and upper > .5 * sum(c.isalpha() for c in title)     # 11 lets short acronym titles pass


def parts(video, pattern, ranks):
    title, age = video["title"], video.get("age_days") or 0
    match = 1 if pattern.search(fold(title)) else .35 if pattern.search(fold(video.get("snippet"))) else 0
    size = math.log10(video["views"])
    return dict(
        match=match,
        found=min(1, sum(1 / (1 + r / 5) for r in ranks) / 1.5),           # how high, in how many searches
        niche=math.exp(-((size - 3.9) ** 2) / (2 * .65 ** 2)),             # best near 8k views, low for 200 or 100k
        lasting=0 if NEWS.search(title) else min(1, max(0, age) / 365),
        depth=min(1, max(0, video["secs"] - MIN_SECS) / (LONG_SECS - MIN_SECS)),
        hype=min(1, .5 * len(HYPE.findall(title)) + .5 * shouting(title)),
    )


def candidates(rows, terms):
    pattern = matcher(terms)
    if not pattern:
        return []
    videos, ranks = {}, defaultdict(list)
    for row in rows:
        seen = set()
        for rank, video in enumerate(row.get("videos") or []):
            id = video.get("id")
            if not id or id in seen:
                continue
            seen.add(id)
            ranks[id].append(rank)
            kept = videos.setdefault(id, {})
            kept.update({k: x for k, x in video.items() if kept.get(k) in (None, "")})   # a later search can fill a gap
    out = []
    for id, video in videos.items():
        if not video.get("title") or not MIN_VIEWS <= (video.get("views") or 0) <= MAX_VIEWS:
            continue
        if not MIN_SECS <= (video.get("secs") or 0) <= MAX_SECS:
            continue
        p = parts(video, pattern, ranks[id])
        if p["match"]:
            out.append({**video, "parts": {k: round(x, 2) for k, x in p.items()},
                        "score": round(sum(WEIGHTS[k] * x for k, x in p.items()), 3), "searches": len(ranks[id])})
    return sorted(out, key=lambda v: (-v["score"], v["id"]))


def traits(video):
    """What a rating can teach us about: its channel, the telling words of its title, and its rough length."""
    secs = video.get("secs") or 0
    size = "" if not secs else "short" if secs < 20 * 60 else "medium" if secs < LONG_SECS else "long"
    told = {w for w in words(video.get("title")) if len(w) > 3 and not w.isdigit()} - COMMON
    return dict(channel=[c for c in [fold(video.get("channel")).strip()] if c], words=sorted(told), length=[size] if size else [])


def learn(ratings):
    """{(kind, trait): {videoId: 1 or -1}}"""
    votes = defaultdict(dict)
    for id, rating in ratings.items():
        for kind, found in traits(rating).items():
            for trait in found:
                votes[kind, trait][id] = 1 if rating.get("good") else -1
    return votes


def taste(video, votes):
    """(nudge, [(size, reason)]). A video's own rating is left out, so a like never counts as evidence for itself."""
    total, reasons = 0, []
    for kind, found in traits(video).items():
        effects = []
        for trait in found:
            others = [x for id, x in votes.get((kind, trait), {}).items() if id != video["id"]]
            effects.append((sum(others) / (len(others) + DOUBT[kind]), trait))
        if not effects:
            continue
        nudge = TASTE[kind] * sum(e for e, _ in effects) / len(effects)
        total += nudge
        best, trait = max(effects)
        if kind == "channel" and best > 0:
            reasons.append((nudge, "from a channel you liked"))
        elif kind == "words" and best > .25 and nudge > 0:                   # one like is not enough
            reasons.append((nudge, 'shares "%s" with videos you liked' % trait))
        elif kind == "length" and best > .25 and trait != "long":             # long videos already say "45 minutes or longer"
            reasons.append((nudge, "a length you often like"))
    return total, reasons


def why(video, personal):
    """Up to four true reasons, strongest first. One place is kept for a personal reason when there is one."""
    p = video["parts"]
    size = lambda k: WEIGHTS[k] * p[k]
    reasons = [(size("match"), "topic is in the title" if p["match"] == 1 else "topic is in the description")]
    if video["secs"] >= LONG_SECS:
        reasons.append((size("depth"), "45 minutes or longer"))
    if video["views"] < 25_000:
        reasons.append((size("niche"), "under 25,000 views"))
    if (video.get("age_days") or 0) >= 365 and p["lasting"]:
        reasons.append((size("lasting"), "a year or more old"))
    if video.get("searches", 1) > 1:
        reasons.append((size("found"), "found in %d searches" % video["searches"]))
    order = lambda r: (-r[0], r[1])
    personal = sorted(personal, key=order)[:1]
    return [text for _, text in sorted(sorted(reasons, key=order)[:4 - len(personal)] + personal, key=order)]


def same_title(a, b):
    numbers = [{w for w in x if w.isdigit()} for x in (a, b)]
    if all(numbers) and numbers[0] != numbers[1]:
        return False                                                         # part 1 and part 2 are different videos
    return bool(a and b) and len(a & b) / len(a | b) > SAME_TITLE


def feed(candidates, ratings, n=24):
    votes = learn(ratings)
    scored = []
    for video in candidates:
        if video["id"] in ratings and not ratings[video["id"]].get("good"):
            continue
        nudge, reasons = taste(video, votes)
        scored.append((round(video["score"] + nudge, 3), video, reasons))
    scored.sort(key=lambda s: (-s[0], s[1]["id"]))
    out, titles, per_channel = [], [], defaultdict(int)
    for score, video, reasons in scored:
        if len(out) >= n:
            break
        title, channel = words(video["title"]), fold(video.get("channel")).strip()
        if channel and per_channel[channel] >= PER_CHANNEL or any(same_title(title, t) for t in titles):
            continue
        titles.append(title)
        per_channel[channel] += 1
        out.append({**{k: video.get(k) for k in ("id", "title", "channel", "views", "published", "secs")},
                    "score": score, "why": why(video, reasons), "parts": video["parts"]})
    return out
