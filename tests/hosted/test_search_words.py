"""Words that a search can't be broken with. What breaks it would also land in the database's log, where no search may be."""
import pytest
from hosted.library import Library


@pytest.fixture
def ann(filled, someone): return Library(filled["api"], someone("ann@example.com").id)

@pytest.mark.parametrize("text", ["\u0149", "\u2474", "\u249c", "\u00bd", "a\u0149b x", "\uff07 \uff3c", "' | !a", "\\'", "e " * 99])
def test_odd_words(ann, text): assert isinstance(ann.find(text), list) and isinstance(ann.find_moments(text), list)

def test_every_letter_and_number(ann):
    """Everything that Python calls a letter or a number, a few at a time."""
    every = [chr(n) for n in range(0xa0, 0x30000) if chr(n).isalnum() and not 0x3400 <= n <= 0x9fff and not 0xac00 <= n <= 0xd7ff and n < 0x20000]
    with ann.together():
        for n in range(0, len(every), 30): ann.find(" ".join(every[n:n + 30]))

def test_starts_of_words_still_count(filled, ann, owner):
    owner.execute("INSERT INTO videos (id, title, channel) VALUES ('w1', 'Caf\u00e9 memory part \u00bd', 'X')")
    for text in ("cafe", "CAF\u00c9 mem", "memory \u00bd"): assert [v["id"] for v in ann.find(text)] == ["w1"], text
