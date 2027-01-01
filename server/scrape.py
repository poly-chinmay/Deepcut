"""Download YouTube search pages, and read them in Python when the Blood reader is not built."""
import json, re, urllib.parse, urllib.request

UNIT = {"h": 1/24, "d": 1, "w": 7, "mo": 30.4, "y": 365}
LONG = {"hour": "h", "day": "d", "week": "w", "month": "mo", "year": "y"}

def text(x):
    if not x: return ""
    return x.get("simpleText") or "".join(r.get("text", "") for r in x.get("runs", []))

def age_days(s):
    m = re.search(r"(\d+)\s*(mo|y|w|d|h|year|month|week|day|hour)", s or "")
    return int(m[1]) * UNIT[LONG.get(m[2], m[2])] if m else None

def seconds(s):
    if not re.fullmatch(r"[\d:]+", s or ""): return None
    n = 0
    for p in s.split(":"): n = n * 60 + int(p)
    return n

def walk(o):
    if isinstance(o, dict):
        if "videoRenderer" in o: yield o["videoRenderer"]
        for v in o.values(): yield from walk(v)
    elif isinstance(o, list):
        for v in o: yield from walk(v)

def download(q):
    url = "https://www.youtube.com/results?hl=en&gl=US&search_query=" + urllib.parse.quote_plus(q)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    return urllib.request.urlopen(req, timeout=30).read().decode("utf8")

def parse(html):
    start = re.search(r"ytInitialData\s*=\s*", html).end()
    data, _ = json.JSONDecoder().raw_decode(html, start)
    out = []
    for v in walk(data):
        digits = re.sub(r"\D", "", text(v.get("viewCountText")))
        out.append({"id": v["videoId"], "title": text(v.get("title")), "channel": text(v.get("ownerText")),
            "views": int(digits) if digits else None, "secs": seconds(text(v.get("lengthText"))),
            "published": text(v.get("publishedTimeText")), "age_days": age_days(text(v.get("publishedTimeText"))),
            "snippet": " ".join(text(s.get("snippetText")) for s in v.get("detailedMetadataSnippets", []))})
    return out
