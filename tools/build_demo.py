"""Build dist/deepcut-demo.html: the real extension page with its CSS, JS and saved videos in one file.

python3 tools/build_demo.py
"""
import base64, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP, OUT = ROOT / "extension", ROOT / "dist/deepcut-demo.html"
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


def read(name):
    return (APP / name).read_text("utf8")


def saved_data():
    """What the page draws from. The ranking candidates are only for the server, so they stay out."""
    saved = json.loads(read("saved-feed.json"))
    feeds = {id: {"at": f["at"], "videos": f["videos"]} for id, f in saved["feeds"].items() if f["videos"]}
    topics = [t for t in saved["topics"] if t["id"] in feeds]
    # With every < escaped, no title can close the script or open a comment.
    return json.dumps({"topics": topics, "feeds": feeds}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def script(match):
    """Inside a JavaScript string \\x3c is the same character as <, but the browser does not see a closing tag."""
    code = re.sub(r"<(?=/script|!--)", r"\\x3c", read(match[1]), flags=re.I)
    return f"<script>\n{code}</script>"


def style(match):
    css = read(match[1])
    if re.search(r"</style|url\(|@import", css, re.I):
        sys.exit(f"{match[1]} has something that can't be put inside one page.")
    return f"<style>\n{css}</style>"


def icon(match):
    return f'href="data:image/png;base64,{base64.b64encode((APP / match[1]).read_bytes()).decode()}"'


def build():
    html = read("newtab.html")
    html = html.replace('<script src="app.js">', NO_PICTURES + '<script src="app.js">', 1)
    for pattern, new, at_least in (
        (r'<link rel="stylesheet" href="([^"]+)">', style, 1),
        (r'href="(icons/[^"]+)"', icon, 0),
        (r'<script src="([^"]+)"></script>', script, 1),
    ):
        html, count = re.subn(pattern, new, html)
        if count < at_least:
            sys.exit(f"newtab.html has changed: nothing matches {pattern}")
    data = f"<script>window.DEEPCUT_DEMO = true; window.DEEPCUT_DATA = {saved_data()}</script>\n"
    html = html.replace("<title>Deepcut</title>", f'<title>Deepcut</title>\n<meta name="claude:search" content="{ABOUT}">', 1)
    html = html.replace("<script>", data + "<script>", 1)
    if 'name="claude:search"' not in html or "window.origin" not in html or re.search(r'<(script|link|img)[^>]+(src|href)="(?!data:)', html):
        sys.exit("newtab.html has changed: the page would not be self-contained.")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(html, "utf8")
    print(f"Built {OUT.relative_to(ROOT)}: {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    build()
