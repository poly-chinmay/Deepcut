"""The page that says what Deepcut does: open to everyone, and every link on it works."""
import re


def test_open_to_everyone(client):
    c = client()
    page = c.get("/about.html")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html") and page.headers["cache-control"].startswith("public") and "set-cookie" not in page.headers
    assert c.head("/about.html").status_code == 200
    for link in set(re.findall(r'(?:href|src)="(/[^"]*)"', page.text)): assert c.get(link).status_code == 200, link
    assert not re.search(r'<script|style="|https?://', page.text)                # nothing that our own Content-Security-Policy stops, and nothing from outside
