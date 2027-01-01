"""Download YouTube search pages, and read them in Python when the Blood reader is not built."""
import http.client, json, re, ssl, time, urllib.error, urllib.parse, urllib.request

TIMEOUT = 20                    # seconds without an answer
TOTAL_TIME = 60                 # seconds for one whole page
MAX_PAGE = 12_000_000           # bytes; a normal page is about 1-2 MB

UNIT = {"h": 1/24, "d": 1, "w": 7, "mo": 30.4, "y": 365}
LONG = {"hour": "h", "day": "d", "week": "w", "month": "mo", "year": "y"}


class PageError(Exception):
    """No usable page. The text is a sentence for the user."""

class Blocked(PageError):
    """YouTube asked us to stop or to prove we are human. Never retry or work around this."""

class Offline(PageError):
    """YouTube could not be reached at all."""

class BadPage(PageError):
    """An answer came, but it is not a search page we can read."""


BLOCKED = "YouTube is limiting searches from this computer, so the update stopped. Try again in a few hours."
CONSENT = "YouTube showed a cookie consent page instead of results, so the update stopped."
OFFLINE = "YouTube can't be reached. Check your internet connection and try again."
SLOW = "YouTube took too long to answer. Try again in a few minutes."
UNREADABLE = "YouTube's search page could not be read. Its layout may have changed."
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


def download(q):
    """The HTML of one search page. Raises Blocked, Offline or BadPage when there is no usable page."""
    url = "https://www.youtube.com/results?hl=en&gl=US&search_query=" + urllib.parse.quote_plus(q)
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
    """A real results page always carries ytInitialData."""
    if re.search(r"ytInitialData\s*=", html): return
    if re.search(r"unusual traffic|g-recaptcha|/sorry/", html, re.I): raise Blocked(BLOCKED)
    if re.search(r"consent\.(youtube|google)\.", html): raise Blocked(CONSENT)
    raise BadPage(UNREADABLE)


def nothing_found(html):
    """True when YouTube itself says the search has no results, so an empty page is not a changed layout."""
    return bool(re.search(r'"estimatedResults"\s*:\s*"0"|No results found', html))


def text(x):
    if not x: return ""
    s = x.get("simpleText") or "".join(r.get("text", "") for r in x.get("runs", []))
    return re.sub("[\ud800-\udfff]", "\ufffd", s)       # half an emoji can't be saved; Blood writes the same mark

def age_days(s):
    m = re.search(r"(\d+)\s*(mo|y|w|d|h|year|month|week|day|hour)", s or "")
    return int(m[1]) * UNIT[LONG.get(m[2], m[2])] if m else None

def seconds(s):
    if not re.fullmatch(r"\d+(:\d+)*", s or ""): return None
    n = 0
    for p in s.split(":"): n = n * 60 + int(p)
    return n

def walk(o):
    if isinstance(o, dict):
        if "videoRenderer" in o: yield o["videoRenderer"]
        for v in o.values(): yield from walk(v)
    elif isinstance(o, list):
        for v in o: yield from walk(v)

def parse(html):
    """The videos on a search page, in YouTube's order."""
    start = re.search(r"ytInitialData\s*=\s*", html)
    if not start: raise BadPage(UNREADABLE)
    try:
        data, _ = json.JSONDecoder().raw_decode(html, start.end())
        return [video(v) for v in walk(data) if v.get("videoId")]
    except (ValueError, AttributeError, TypeError, RecursionError) as e:
        raise BadPage(UNREADABLE) from e

def video(v):
    digits = re.sub(r"\D", "", text(v.get("viewCountText")))
    published = text(v.get("publishedTimeText"))
    return {"id": v["videoId"], "title": text(v.get("title")), "channel": text(v.get("ownerText")),
        "views": int(digits) if digits else None, "secs": seconds(text(v.get("lengthText"))),
        "published": published, "age_days": age_days(published),
        "snippet": " ".join(text(s.get("snippetText")) for s in v.get("detailedMetadataSnippets", []))}
