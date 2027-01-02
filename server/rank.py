"""Rank videos for each topic. The reference for the Blood engine: engine/rank.blood must give the same answer.

rank(request) -> response, in the format of docs/architecture.md. Pure functions, and every part of a score is a
plain number you can inspect:

    score = sum of weight * part, the same for everyone, + taste, a small nudge from your ratings, habits and follows,
            - seen, for the days your feed has shown it already, - repeat, for the better videos of its channel in this feed

Two habits keep both versions equal. Text is compared after fold(), which uses a fixed table instead of everything
Unicode can do. Numbers are added one by one (Python's sum() changed in 3.12) and rounded half up by thousandths().
"""
import math
import re
import unicodedata
from collections import defaultdict

MIN_VIEWS = 200                            # under 200 is mostly untested uploads
MAX_SECS = 5 * 3600                        # no all-day streams or loops
DEPTH_SECS, LONG_SECS = 8 * 60, 45 * 60    # depth grows from 0 to 1 between these lengths
FOLLOW = .10
SEEN, MOST_SEEN = .08, 10                   # taken off for each earlier day the feed showed a video, so the top does not stand still
REPEAT = .10                               # taken off for each better video of the same channel, so one channel can't fill the top
FOCUSED = .5                               # from this share of on-topic titles, a channel counts as being about the topic
SAME_TITLE = .7                            # share of title words in common that counts as the same talk
MOST_TASTE = 12

# Set by hand. Depth was added after 14 of the 15 rated videos over 45 minutes were liked.
WEIGHTS = dict(match=.35, found=.25, niche=.25, lasting=.15, depth=.2, hype=-.3)
# What `tuning` can change, and how far. Over 100,000 views is not small, and under 8 minutes is a clip.
DEFAULTS = dict(WEIGHTS, niche_views=8000, min_secs=8 * 60, max_views=100_000)
LIMITS = dict(match=(0, 1), found=(0, 1), niche=(0, 1), lasting=(0, 1), depth=(0, 1), hype=(-1, 0),
              niche_views=(200, 10_000_000), min_secs=(0, MAX_SECS), max_views=(MIN_VIEWS, 1e12))
# The most each kind of taste can move a score. The full swing (2 * .10) stays under what a title match
# is worth over a description match (.65 * .35 = .23), so taste alone never outranks being on topic.
TASTE = dict(channels=.05, words=.025, lengths=.025)
# Imaginary neutral ratings, each of full weight, added to each average, so one or two real ratings move little.
DOUBT = dict(channels=2, words=3, lengths=5)

# Phrases, looked for in folded text. | is the edge of a word, N a digit, D a whole number, . any character,
# ? any character or none, W a word that doesn't start with a digit.
NEWS = ["|news|", "|just dropped|", "|just released|", "|just launched|", "|just announced|", "|announce|", "|announces|",
        "|this week|", "|weekly|", "|rumor|", "|rumors|", "|rumour|", "|rumours|", "|leaked|", "|20NN update|", "|20NN roadmap|"]
HYPE = ["insane", "shocking", "game?chang", "|destroy|", "|destroys|", "|destroyed|", "|is dead|", "mind?blow",
        "you won?t believe", "make money", "$N", "|secret|", "|secrets|", "|fail|", "|fails|", "|nobody|", "highest.paying",
        "|up D%", "say this", "need to know", "how to pass", "how to get it", "|in D minutes|", "|in D mins|", "|in D min|",
        "#W", "🔥", "🤯", "🚀"]
COMMON = set("about after also before best between does complete course episode every explained explaining first from full "
             "guide have here into introduction just lecture lesson like made make more most much need only over part "
             "really series should some talk than that their them then there these they this those through tutorial under "
             "using very video want well were what when where which while will with without work works your".split())

# Everything that is not part of a word: spaces, punctuation, symbols, emoji. All other characters are, so the vowel
# signs of Hindi don't cut a word in two.
NOT_WORDS = [(0x0, 0x2f), (0x3a, 0x40), (0x5b, 0x5e), (0x60, 0x60), (0x7b, 0xa9), (0xab, 0xb4), (0xb6, 0xb9), (0xbb, 0xbf),
             (0xd7, 0xd7), (0xf7, 0xf7), (0x2c2, 0x2df), (0x37e, 0x37e), (0x387, 0x387), (0x55a, 0x55f), (0x589, 0x589),
             (0x5be, 0x5be), (0x5c0, 0x5c0), (0x5c3, 0x5c3), (0x5f3, 0x5f4), (0x600, 0x60f), (0x61b, 0x61f), (0x66a, 0x66d),
             (0x6d4, 0x6d4), (0x964, 0x965), (0x2000, 0x2bff), (0x2e00, 0x2e7f), (0x3000, 0x3004), (0x3008, 0x3020),
             (0x3030, 0x3030), (0xd800, 0xf8ff), (0xfe00, 0xfe6f), (0xff00, 0xff0f), (0xff1a, 0xff20), (0xff3b, 0xff40),
             (0xff5b, 0xff65), (0xffe0, 0xffff), (0x1f000, 0x1fbff), (0xe0000, 0x10ffff)]
NOT_WORD = "".join(f"\\U{a:08x}-\\U{b:08x}" for a, b in NOT_WORDS)
# Chinese, Japanese and Thai put no spaces between words, so those are compared letter by letter.
ALONE = "\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff"
WORD = re.compile(f"[{ALONE}]|[^_{NOT_WORD}{ALONE}]+")
LETTER = re.compile(f"[^0-9_{NOT_WORD}]")
START, END = f"(?<![^{NOT_WORD}])", f"(?![^{NOT_WORD}])"
SPACE = " \t\n\r\v\f"

# The characters fold() changes: European scripts, width and letter variants such as 𝗯𝗼𝗹𝗱. Not ™, which would become "tm".
FOLDED = [(0x41, 0x5a), (0xa0, 0x58f), (0x1d00, 0x211f), (0x2123, 0x24ff), (0x3000, 0x3000), (0xfb00, 0xfb17),
          (0xff01, 0xff5e), (0x1d400, 0x1d7ff)]


def fold_char(c):
    marks = unicodedata.normalize("NFKD", c)
    return unicodedata.normalize("NFC", re.sub("[\u0300-\u036f]", "", marks)).casefold()


FOLD = {c: to for a, b in FOLDED for c in range(a, b + 1) for to in [fold_char(chr(c))] if to != chr(c)}


def fold(text):
    """Lower case without accents, so "Dvorak" finds "Dvořák"."""
    return text.lower() if text.isascii() else text.translate(FOLD)


def thousandths(x):
    return math.floor(x * 1000 + .5)


def rounded(x, places=3):
    return math.floor(x * 10 ** places + .5) / 10 ** places


def add(numbers):
    total = 0.0
    for x in numbers:
        total += x
    return total


def phrases(patterns):
    def one(p):
        sign = {"N": "[0-9]", "D": "[0-9]+", ".": r"[\s\S]", "?": r"[\s\S]?", "W": f"[^0-9{NOT_WORD}][^{NOT_WORD}]*"}
        edge = lambda i: START if i == 0 else END
        return "".join(edge(i) if c == "|" else sign.get(c) or re.escape(c) for i, c in enumerate(p))
    return re.compile("|".join(map(one, patterns)))


NEWS_RE, HYPE_RE = phrases(NEWS), phrases(HYPE)


# ---- reading the request

def get(obj, key, kind, default=None):
    """obj[key], or the default when it is missing or null. Raises ValueError if it is something else."""
    if not isinstance(obj, dict):
        raise ValueError("The request has something else where an object should be.")
    x = obj.get(key)
    if x is None:
        return default
    if kind is float and isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < 1e300:
        return max(-1e15, min(1e15, float(x)))
    if kind is float or not isinstance(x, kind):
        raise ValueError(f'The request has a wrong value for "{key}".')
    return x


def need(obj, key, kind):
    x = get(obj, key, kind)
    if x is None:
        raise ValueError(f'The request has no "{key}".')
    return x


def strings(obj, key):
    found = get(obj, key, list, [])
    if not all(isinstance(x, str) for x in found):
        raise ValueError(f'The request has something else than text in "{key}".')
    return found


def read_video(v):
    hits = {}
    for topic, hit in get(v, "hits", dict, {}).items():
        ranks = get(hit, "ranks", list, [])
        hits[topic] = ([max(0.0, need({"rank": r}, "rank", float)) for r in ranks], get(hit, "channel", bool, False))
    title, channel = get(v, "title", str, ""), get(v, "channel", str, "")
    secs, channel_id = get(v, "secs", float, 0.0), get(v, "channel_id", str, "")
    folded = fold(title)
    name = fold(channel).strip(SPACE)
    return dict(id=get(v, "id", str, ""), title=title, folded=folded, snippet=fold(get(v, "snippet", str, "")), secs=secs,
                views=get(v, "views", float, 0.0), published_at=get(v, "published_at", float), hits=hits, channel_id=channel_id,
                owner=channel_id or name, words=set(WORD.findall(folded)), name=name)


# ---- what a video is about

def term_pattern(term):
    """Whole words with an optional plural, or anywhere in scripts without upper case."""
    spaced = term.isascii() or any(c.upper() != c for c in term)
    return START + re.escape(term) + "(?:e?s)?" + END if spaced else re.escape(term)


def matcher(terms):
    """text -> bool. "a|b" finds either one, and "a|b + c" needs every part, in any order."""
    simple, joined = [], []
    for term in terms:
        needed = []
        for part in fold(term).split(" + "):
            options = [term_pattern(o) for o in (o.strip(SPACE) for o in part.split("|")) if o]
            if options:
                needed.append("|".join(options))
        if len(needed) == 1:
            simple += needed
        elif needed:
            joined.append([re.compile(n) for n in needed])
    first = re.compile("|".join(simple)) if simple else None
    return lambda text: bool(first and first.search(text)) or any(all(n.search(text) for n in t) for t in joined)


def shouting(title):
    upper = len([c for c in title if c.lower() != c])
    return upper > 11 and upper > .5 * len(LETTER.findall(title))              # 11 lets short acronym titles pass


def general(video, now, peak):
    """The parts that are the same in every topic."""
    age = max(0.0, now - video["published_at"]) / 86400 if video["published_at"] is not None else 0.0
    off = math.log10(video["views"]) - peak
    return dict(niche=math.exp(-(off * off) / (2 * (.65 * .65))),
                lasting=0.0 if NEWS_RE.search(video["folded"]) else min(1.0, age / 365),
                depth=min(1.0, max(0.0, video["secs"] - DEPTH_SECS) / (LONG_SECS - DEPTH_SECS)),
                hype=min(1.0, .5 * len(HYPE_RE.findall(video["folded"])) + (.5 if shouting(video["title"]) else 0)),
                age=age)


def focus_of(videos, topic, on):
    """{channelId: share of its videos whose title is on topic}, for linked channels with 3 or more videos here."""
    count, good = defaultdict(int), defaultdict(int)
    for v, yes in zip(videos, on):
        if v["hits"][topic][1] and v["channel_id"]:
            count[v["channel_id"]] += 1
            good[v["channel_id"]] += yes
    return {c: good[c] / n for c, n in count.items() if n >= 3}


# ---- your taste

def traits(name, words, secs):
    """What a rating can teach us about: its channel, the telling words of its title, and its rough length."""
    told = sorted(w for w in words if len(w) > 3 and not re.fullmatch("[0-9]+", w) and w not in COMMON)
    size = [] if secs <= 0 else ["short"] if secs < 20 * 60 else ["medium"] if secs < LONG_SECS else ["long"]
    return dict(channels=[name] if name else [], words=told, lengths=size)


def hundredths(weight, low):
    """Weights count in whole hundredths, so that both versions add them up without rounding."""
    return math.floor(min(1.0, max(low, weight)) * 100 + .5)


def learn(ratings, habits):
    """({kind: {trait: {videoId: (vote, rated)}}}, {folded channel name: the name to show}). A vote goes from -100 to 100.
    Habits are what you did with a video you didn't rate."""
    votes, names = {kind: defaultdict(dict) for kind in TASTE}, {}
    told = [(id, r, hundredths(get(r, "weight", float, 1.0), 0.0) * (1 if get(r, "good", bool, False) else -1), True) for id, r in ratings.items()]
    told += [(id, r, hundredths(get(r, "weight", float, 0.0), -1.0), False) for id, r in habits.items() if id not in ratings]
    for id, r, vote, rated in told:
        channel = get(r, "channel", str, "").strip(SPACE)
        name = fold(channel).strip(SPACE)
        for kind, found in traits(name, set(WORD.findall(fold(get(r, "title", str, "")))), get(r, "secs", float, 0.0)).items():
            for trait in found:
                votes[kind][trait][id] = vote, rated
        names[name] = min(names.get(name, channel), channel)
    return votes, names


def effect(kind, votes):
    return sum(x for x, _ in votes) / (sum(abs(x) for x, _ in votes) + 100 * DOUBT[kind])


def taste(video, votes):
    """(nudge, [(size, reason)]). A video's own rating is left out, so a like never counts as evidence for itself."""
    total, reasons = 0.0, []
    for kind, found in traits(video["name"], video["words"], video["secs"]).items():
        others = {t: [x for id, x in votes[kind].get(t, {}).items() if id != video["id"]] for t in found}
        effects = [(effect(kind, others[t]), t) for t in found]
        if not effects:
            continue
        nudge = TASTE[kind] * add(e for e, _ in effects) / len(effects)
        total += nudge
        best, trait = max(effects)
        liked = any(x > 0 and rated for x, rated in others[trait])             # say "liked" only when you said so
        if kind == "channels" and best > 0:
            reasons.append((nudge, "from a channel you liked" if liked else "from a channel you chose before"))
        elif kind == "words" and best > .25 and nudge > 0:                     # one like is not enough
            reasons.append((nudge, 'shares "%s" with videos you %s' % (trait, "liked" if liked else "chose")))
        elif kind == "lengths" and best > .25 and trait != "long":             # long videos already say "45 minutes or longer"
            reasons.append((nudge, "a length you often like"))
    return total, reasons


def learned(votes, names):
    """The strongest effects of each kind, for the Your taste screen. An effect goes from -1 to 1."""
    out = {}
    for kind, found in votes.items():
        rows = [dict(name=names[t] if kind == "channels" else t, effect=rounded(effect(kind, v.values()), 2),
                     good=sum(x > 0 and rated for x, rated in v.values()), bad=sum(x < 0 and rated for x, rated in v.values()),
                     habits=sum(x != 0 and not rated for x, rated in v.values())) for t, v in found.items()]
        rows = sorted((r for r in rows if r["effect"]), key=lambda r: (-abs(r["effect"]), r["name"]))
        out[kind] = rows[:MOST_TASTE]
    return out


# ---- putting it together

def why(reasons, personal):
    """Up to four true reasons, strongest first. One place is kept for a personal reason when there is one."""
    order = lambda r: (-thousandths(r[0]), r[1])
    personal = sorted(personal, key=order)[:1]
    return [text for _, text in sorted(sorted(reasons, key=order)[:4 - len(personal)] + personal, key=order)]


def same_title(a, b):
    numbers = [{w for w in x if re.fullmatch("[0-9]+", w)} for x in (a, b)]
    if all(numbers) and numbers[0] != numbers[1]:
        return False                                                           # part 1 and part 2 are different videos
    return bool(a and b) and len(a & b) / len(a | b) > SAME_TITLE


def score(video, topic, in_title, matches, focus, by_channel, weights):
    """(score, parts, reasons) before taste, or None when the video is not about the topic. by_channel: its channel alone decides that."""
    ranks, linked = video["hits"][topic]
    about = 1.0 if by_channel else focus.get(video["channel_id"], 0.0) if linked else 0.0
    if by_channel:
        if not linked:
            return None
        match, reason = 1.0, "from a channel that fits this section"
    elif in_title:
        match, reason = 1.0, "topic is in the title"
    elif matches(video["snippet"]):
        match, reason = .35, "topic is in the description"
    elif about >= FOCUSED:
        match, reason = .35, "from a channel about this topic"
    else:
        return None
    searched = min(1.0, add(1 / (1 + r / 5) for r in ranks) / 1.5)             # how high, in how many searches
    general = video["general"]
    parts = dict(match=match, found=max(searched, about), **{k: general[k] for k in ("niche", "lasting", "depth", "hype")})
    size = {k: weights[k] * parts[k] for k in WEIGHTS}
    others = []
    if by_channel:
        pass                                                                   # said already
    elif about > searched and about >= FOCUSED:
        others.append((size["found"], "from a channel about this topic"))
    elif len(ranks) > 1:
        others.append((size["found"], "found in %d searches" % len(ranks)))
    if video["secs"] >= LONG_SECS:
        others.append((size["depth"], "45 minutes or longer"))
    if video["views"] < 25_000:
        others.append((size["niche"], "under 25,000 views"))
    if general["age"] >= 365:
        others.append((size["lasting"], "a year or more old"))
    return add(size.values()), parts, [(size["match"], reason)] + [r for r in others if thousandths(r[0]) > 0 and r[1] != reason]


def feed(videos, topic, weights, n, per_channel):
    """The best videos of one topic, without repeats."""
    topic, terms, by_channel, avoid, max_secs, told = topic
    matches, avoided = matcher(terms), matcher(avoid)
    videos = [v for v in videos if topic in v["hits"]]
    on = [matches(v["folded"]) for v in videos]
    focus = {**focus_of(videos, topic, on), **told}
    scored = []
    for v, in_title in zip(videos, on):
        shown = v["shown"] and v["secs"] <= max_secs and not avoided(v["folded"]) and not avoided(v["name"])
        found = score(v, topic, in_title, matches, focus, by_channel, weights) if shown else None
        if found:
            scored.append((thousandths(found[0] + v["taste"][0] - v["seen"]), v, found))
    scored.sort(key=lambda s: (-s[0], s[1]["id"]))
    out, titles, count = [], [], defaultdict(int)
    for total, v, (_, parts, reasons) in scored:
        if sum(s["score"] * 1000 >= total for s in out) >= n:                  # nothing that is left can get in
            break
        if v["owner"] and count[v["owner"]] >= per_channel or any(same_title(v["words"], t) for t in titles):
            continue
        titles.append(v["words"])
        repeat = count[v["owner"]] * thousandths(REPEAT) if v["owner"] else 0
        count[v["owner"]] += 1
        out.append(dict(id=v["id"], score=(total - repeat) / 1000, repeat=repeat / 1000, parts={k: rounded(x, 2) for k, x in parts.items()},
                        why=why(reasons, v["taste"][1]), taste=rounded(v["taste"][0]), seen=rounded(v["seen"])))
    out.sort(key=lambda s: (-s["score"], s["id"]))
    return out[:max(0, math.ceil(n))]


def rank(request):
    """The answer to one request. Raises ValueError with a sentence if the request is malformed."""
    now = need(request, "now", float)
    n, per_channel = get(request, "n", float, 60.0), get(request, "per_channel", float, 2.0)
    topics = [(need(t, "id", str), strings(t, "terms"), get(t, "by_channel", bool, False), strings(t, "avoid"), get(t, "max_secs", float, float(MAX_SECS)),
               {c: min(1.0, max(0.0, need(known, c, float))) for known in [get(t, "focus", dict, {})] for c in known}) for t in need(request, "topics", list)]
    tuning = get(request, "tuning", dict, {})
    weights = {k: min(float(LIMITS[k][1]), max(float(LIMITS[k][0]), get(tuning, k, float, float(x)))) for k, x in DEFAULTS.items()}
    ratings = get(request, "ratings", dict, {})
    watched, follow, block = (set(strings(request, k)) for k in ("watched", "follow", "block"))
    days = get(request, "seen", dict, {})
    days = {id: min(float(MOST_SEEN), max(0.0, need(days, id, float))) for id in days}
    votes, names = learn(ratings, get(request, "habits", dict, {}))
    peak = math.log10(weights["niche_views"])

    videos, seen = [], set()
    for v in map(read_video, need(request, "videos", list)):
        if not v["id"] or v["id"] in seen:
            continue
        seen.add(v["id"])
        videos.append(v)
        rated = ratings.get(v["id"])
        # A video that isn't shown still counts for its channel's focus.
        v["shown"] = bool(v["title"] and MIN_VIEWS <= v["views"] <= weights["max_views"]
                          and weights["min_secs"] <= v["secs"] <= MAX_SECS
                          and not (rated and not rated.get("good")) and v["id"] not in watched and v["channel_id"] not in block)
        if v["shown"]:
            v["general"], v["seen"] = general(v, now, peak), SEEN * days.get(v["id"], 0.0)
            nudge, reasons = taste(v, votes)
            if v["channel_id"] and v["channel_id"] in follow:
                nudge, reasons = nudge + FOLLOW, reasons + [(FOLLOW, "from a channel you follow")]
            v["taste"] = nudge, reasons
    return dict(feeds={t[0]: feed(videos, t, weights, n, per_channel) for t in topics}, taste=learned(votes, names))
