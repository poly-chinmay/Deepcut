"""Download YouTube search and channel pages, and read the videos on them. engine/parse.blood gives the same answers."""
import html as entities, http.client, json, re, ssl, time, urllib.error, urllib.parse, urllib.request

TIMEOUT = 20                    # seconds without an answer
TOTAL_TIME = 60                 # seconds for one whole page
MAX_PAGE = 12_000_000           # bytes; a normal page is about 1-2 MB

UNIT = {"s": 1/86400, "m": 1/1440, "h": 1/24, "d": 1, "w": 7, "mo": 30.4, "y": 365}       # in days
TIMES = {"": 1, "K": 1000, "M": 1_000_000, "B": 1_000_000_000}


class PageError(Exception):
    """No usable page. The text is a sentence for the user."""

class Blocked(PageError):
    """YouTube asked us to stop or to prove we are human. Never retry or work around this."""

class Offline(PageError):
    """YouTube could not be reached at all."""

class BadPage(PageError):
    """An answer came, but it is not a page we can read."""


BLOCKED = "YouTube is limiting this computer for now."
CONSENT = "YouTube showed a cookie consent page instead of videos."
OFFLINE = "YouTube can't be reached. Check your internet connection and try again."
SLOW = "YouTube took too long to answer. Try again in a few minutes."
UNREADABLE = "YouTube's page could not be read. Its layout may have changed."
CERTIFICATE = ("Python could not check YouTube's security certificate. On a Mac, run "
               "Install Certificates.command from the Python folder in Applications.")


def check_address(url):
    """Raise if this address is a captcha or consent page."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if host.startswith("consent."): raise Blocked(CONSENT)
    if (host == "google.com" or host.endswith(".google.com")) and parts.path.startswith("/sorry"):
        raise Blocked(BLOCKED)


class Redirects(urllib.request.HTTPRedirectHandler):
    """Stops before a captcha or consent page is even requested."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_address(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_url(req):
    return urllib.request.build_opener(Redirects).open(req, timeout=TIMEOUT)


def read_all(answer):
    """Read the page in pieces, so a very slow or endless answer can't hold us forever."""
    end, size, pieces = time.monotonic() + TOTAL_TIME, 0, []
    while True:
        piece = answer.read1(65536)
        if not piece: return b"".join(pieces).decode("utf8", "replace")
        pieces.append(piece)
        size += len(piece)
        if size > MAX_PAGE: raise BadPage(UNREADABLE)
        if time.monotonic() > end: raise Offline(SLOW)


def search_url(query):
    return "https://www.youtube.com/results?hl=en&gl=US&sp=EgIQAQ%3D%3D&search_query=" + urllib.parse.quote_plus(query)


def channel_url(name):
    """The list of a channel's videos, newest first. name is an id (UC...) or a handle (@...)."""
    return f"https://www.youtube.com/{urllib.parse.quote(name, safe='@') if name.startswith('@') else 'channel/' + name}/videos?hl=en&gl=US"


def list_url(channel_id, popular=False):
    """YouTube's own playlist of a channel's full length videos, up to 100 on one page: the newest, or the most watched."""
    return f"https://www.youtube.com/playlist?list={'UULP' if popular else 'UULF'}{channel_id[2:]}&hl=en&gl=US"

def watch_url(video):
    """The page a video plays on."""
    return f"https://www.youtube.com/watch?v={urllib.parse.quote(video, safe='')}&hl=en&gl=US"


def download(url):
    """The HTML of one page. Raises Blocked, Offline or BadPage when there is no usable page."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    try:
        with open_url(req) as answer:
            check_address(answer.geturl())
            html = read_all(answer)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code in (403, 429): raise Blocked(BLOCKED) from e
        raise BadPage(f"YouTube answered with error {e.code}. Try again in a few minutes.") from e
    except (OSError, http.client.HTTPException) as e:      # URLError and timeouts are OSErrors
        reason = getattr(e, "reason", e)
        if isinstance(reason, ssl.SSLCertVerificationError): raise Offline(CERTIFICATE) from e
        if isinstance(reason, TimeoutError) or "timed out" in str(reason): raise Offline(SLOW) from e
        raise Offline(OFFLINE) from e
    check_page(html)
    return html


def check_page(html):
    """A real page always carries ytInitialData."""
    if re.search(r"ytInitialData\s*=", html): return
    if re.search(r"unusual traffic|g-recaptcha|/sorry/", html, re.I): raise Blocked(BLOCKED)
    if re.search(r"consent\.(youtube|google)\.", html): raise Blocked(CONSENT)
    raise BadPage(UNREADABLE)


def nothing_found(html):
    """True when a search page rightly has no videos, so its layout has not changed: YouTube says that there are no results,
    or shows only playlists and courses."""
    return bool(re.search(r'"estimatedResults"\s*:\s*"0"|No results found', html)) \
        or "LOCKUP_CONTENT_TYPE_PLAYLIST" in html and "LOCKUP_CONTENT_TYPE_VIDEO" not in html


def text(x):
    if not x: return ""
    s = x.get("simpleText") or "".join(r.get("text", "") for r in x.get("runs", []))
    return re.sub("[\ud800-\udfff]", "\ufffd", s)       # half an emoji can't be saved; Blood writes the same mark

def age(s):
    """(days, unit) of "3 months ago" or "3mo ago", (None, None) without an age."""
    m = re.search(r"(\d+)\s*(mo|[smhdwy])", s or "")
    return (int(m[1]) * UNIT[m[2]], m[2]) if m else (None, None)

def seconds(s):
    if not re.fullmatch(r"\d+(:\d+)*", s or ""): return None
    n = 0
    for p in s.split(":"): n = n * 60 + int(p)
    return n

def short_number(s):
    """9200 for "9.2K" or "9.2K views", None for anything else."""
    m = re.fullmatch(r"(\d[\d,]*(?:\.\d+)?)([KMB]?)(?: views?)?", s)
    return round(float(m[1].replace(",", "")) * TIMES[m[2]]) if m else None

def walk(o, key):
    """Every value under this key, in page order."""
    if isinstance(o, dict):
        if key in o: yield o[key]
        for v in o.values(): yield from walk(v, key)
    elif isinstance(o, list):
        for v in o: yield from walk(v, key)

def first(o, key):
    return next(walk(o, key), None)

def reader(read):
    """Gives read() the page's data. Anything unexpected in it means that the layout changed."""
    def wrapped(html):
        start = re.search(r"ytInitialData\s*=\s*", html)
        if not start: raise BadPage(UNREADABLE)
        try:
            return read(json.JSONDecoder().raw_decode(html, start.end())[0])
        except (ValueError, KeyError, IndexError, AttributeError, TypeError, RecursionError) as e:
            raise BadPage(UNREADABLE) from e
    return wrapped


@reader
def parse_search(data):
    """{"videos": [...]} of a search page, in YouTube's order."""
    return {"videos": [old_video(v) for v in walk(data, "videoRenderer") if v.get("videoId")]}


@reader
def parse_channel(data):
    """{"videos": [...]} of a channel's /videos page. Empty if the channel has no Videos tab: YouTube then shows
    its home tab, where other channels' videos can appear."""
    who = about(data)
    tab = next((t for t in walk(data, "tabRenderer") if t.get("selected") and t.get("title") == "Videos"), None)
    videos = [lockup(v) for v in walk(tab, "lockupViewModel") if v.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO"]
    videos = videos or [old_video(v) for v in walk(tab, "videoRenderer") if v.get("videoId")]
    return {"videos": [{**v, "channel": who["name"], "channel_id": who["id"]} for v in videos]}


def parse_watch(html):
    """{"description", "chapters": [{"at": seconds, "title"}], "chapters_by": "creator"|"youtube"|None} of a video's own page.
    The page can arrive whole and still ask to sign in to prove you are human. That is a block like any other."""
    if re.search(r'"playabilityStatus"\s*:\s*\{\s*"status"\s*:\s*"LOGIN_REQUIRED"[^{}]*not a bot', html): raise Blocked(BLOCKED)
    return watch_data(html)


@reader
def watch_data(data):
    description = (first(data, "attributedDescription") or {}).get("content") or ""
    lists = {p.get("panelIdentifier"): chapters(p) for p in walk(data, "engagementPanelSectionListRenderer")}
    for name, by in (("engagement-panel-macro-markers-description-chapters", "creator"), ("engagement-panel-macro-markers-auto-chapters", "youtube")):
        if not lists.get(name): continue
        listed = {seconds(t) for t in re.findall(r"\d+(?::\d\d)+", description)}       # YouTube can call the creator's own list automatic
        if sum(c["at"] in listed for c in lists[name]) > len(lists[name]) / 2: by = "creator"
        return {"description": description, "chapters": lists[name], "chapters_by": by}
    return {"description": description, "chapters": [], "chapters_by": None}


def chapters(panel):
    """In order of time. The page repeats some of them."""
    found = {}
    for c in walk(panel, "macroMarkersListItemRenderer"):
        at, title = seconds(text(c.get("timeDescription"))), entities.unescape(text(c.get("title"))).strip()
        if at is not None and title: found.setdefault(at, title)
    return [{"at": at, "title": found[at]} for at in sorted(found)]


@reader
def parse_list(data):
    """{"id", "name", "handle", "videos"} of a list_url page. Empty if YouTube has no such list."""
    rows = [v for v in walk(data.get("contents"), "lockupViewModel") if v.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO"]
    if not rows: return {"id": None, "name": None, "handle": None, "videos": []}
    for v in rows:                                                      # a video made with others names only them, so look for one that isn't
        owner = first(v["metadata"], "browseEndpoint") or {}
        name = next((text({"simpleText": p.get("content")}) for p in walk(v["metadata"]["lockupMetadataViewModel"].get("metadata"), "text") if first(p, "browseEndpoint") == owner), None)
        if name and owner: break
    handle = (owner.get("canonicalBaseUrl") or "").lstrip("/")
    who = {"id": owner.get("browseId"), "name": name, "handle": urllib.parse.unquote(handle) if handle.startswith("@") else None}
    return {**who, "videos": [{**lockup(v), "channel": name, "channel_id": who["id"]} for v in rows]}


def asks_to_sign_in(html):
    """YouTube's wall against automated reading. Only for a page without videos, because a title may say the same."""
    return bool(re.search("Sign in to confirm you.{1,8}re not a bot", html))


@reader
def channel_info(data):
    """{id, name, handle} of a channel page."""
    return about(data)


def about(data):
    c = first(data, "channelMetadataRenderer")
    handle = re.search(r"/(@[^/?]+)", c.get("vanityChannelUrl") or "")
    return {"id": c["externalId"], "name": text({"simpleText": c["title"]}), "handle": urllib.parse.unquote(handle[1]) if handle else None}


def old_video(v):
    digits = re.sub(r"\D", "", text(v.get("viewCountText")))
    days, unit = age(text(v.get("publishedTimeText")))
    return {"id": v["videoId"], "title": text(v.get("title")), "channel": text(v.get("ownerText")),
        "channel_id": first(v.get("ownerText"), "browseId"),
        "views": int(digits) if digits else None, "secs": seconds(text(v.get("lengthText"))), "age_days": days, "age_unit": unit,
        "snippet": " ".join(text(s.get("snippetText")) for s in v.get("detailedMetadataSnippets", [])) or None}


def lockup(v):
    meta = v["metadata"]["lockupMetadataViewModel"]
    views, days, unit = None, None, None
    for part in walk(meta.get("metadata"), "text"):                     # such as "CppCon and 2 more", "9.2K", "1d ago"
        s = text({"simpleText": part.get("content")})
        if s.endswith(" ago"): days, unit = age(s)
        elif views is None: views = short_number(s)
    lengths = (seconds(b.get("text")) for b in walk(v.get("contentImage"), "thumbnailBadgeViewModel"))
    return {"id": v["contentId"], "title": text({"simpleText": meta["title"]["content"]}), "channel": None, "channel_id": None,
        "views": views, "secs": next((n for n in lengths if n is not None), None), "age_days": days, "age_unit": unit, "snippet": None}


def watchable(videos):
    """A channel's videos without those only its paying members can see, and those not out yet. Neither shows views."""
    return [v for v in videos if v["views"] is not None]


def dated(videos, at):
    """The same videos with published_at, estimated from the age on a page read at this time. age_unit stays:
    it tells how exact the estimate is."""
    rows = []
    for v in videos:
        row = {**v, "published_at": None if v["age_days"] is None else round(at - v["age_days"] * 86400)}
        del row["age_days"]
        rows.append(row)
    return rows
