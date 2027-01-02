"""The pages people agree to, in pages/. They are drafts until nothing in them is marked as a blank."""
import re
from pathlib import Path

PAGES = Path(__file__).resolve().parent / "pages"
TERMS = "2027-01-03"                 # the version people agree to. A new one asks everybody again, so change it only when it matters to them


def blanks():
    """{page: [what is still to be filled in]}, and "draft" for a page that still says that it is one."""
    found = {}
    for page in sorted(PAGES.glob("*.html")):
        text = page.read_text("utf8")
        open_points = re.findall(r"<mark>\[(.+?)\]</mark>", text) + (["draft"] if 'class="draft"' in text else [])
        if open_points: found[page.stem] = open_points
    return found


def check(origin):
    """Deepcut doesn't open to the public with unfinished terms. On this machine it may."""
    if re.fullmatch(r"https://(localhost|127\.0\.0\.1)(:\d+)?|https://[^/]+\.(test|localhost)(:\d+)?", origin): return
    if open_points := blanks():
        raise SystemExit("The legal pages in hosted/pages aren't finished: " + "; ".join(f"{page}: {', '.join(dict.fromkeys(points))}" for page, points in open_points.items()))
