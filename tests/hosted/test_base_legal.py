"""The legal pages: reachable without signing in, and never public while unfinished."""
import re
import pytest
from hosted import legal


def test_pages(client):
    c = client()
    for page in legal.PAGES.glob("*.html"):
        r = c.get(f"/legal/{page.name}")
        assert r.status_code == 200 and f"Version {legal.TERMS}" in r.text
        for link in set(re.findall(r'(?:href|src)="(?!mailto:)([^"#]+)"', r.text)): assert c.get(link if link.startswith("/") else f"/legal/{link}").status_code == 200, link

def test_unfinished_pages_do_not_go_public(monkeypatch, tmp_path):
    for here in ("https://localhost:8443", "https://deepcut.test"): legal.check(here)
    monkeypatch.setattr(legal, "PAGES", tmp_path)
    page = tmp_path / "terms.html"
    for text in ('<p class="draft">', "<mark>[DATE]</mark>"):
        page.write_text(text)
        for there in ("https://deepcut.example", "https://localhost.example", "https://localhost:8443.example.com"):
            with pytest.raises(SystemExit): legal.check(there)
    page.write_text("<p>Finished.</p>")
    legal.check("https://deepcut.example")
