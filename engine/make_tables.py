"""Writes engine/tables.blood: the word lists and character tables of server/rank.py, so both versions share one source.

python3 engine/make_tables.py            # after a change in server/rank.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import rank


def numbers(name, kind, values):
    lines, line = [], ""
    for v in values:
        if len(line) > 110:
            lines.append(line)
            line = ""
        line += f"{v}, "
    return f"pub const {name}: [{kind}; {len(values)}] = [\n    " + "\n    ".join(l.rstrip() for l in lines + [line]) + "\n]\n"


def texts(name, values):
    return f"pub const {name}: str = {quoted(chr(10).join(values))}\n"


def quoted(s):
    return json.dumps(s, ensure_ascii=False).replace("$", "$$")


def tables():
    chars = sorted(c for c in rank.FOLD if c > 127)
    ends, at = [0], 0
    for c in chars:
        at += len(rank.FOLD[c].encode())
        ends.append(at)
    ranges = [x for r in rank.NOT_WORDS for x in r if r[1] > 127]
    return "\n".join([
        "/// Made by make_tables.py from server/rank.py. Change them there.\nnamespace engine.tables\n",
        "/// One phrase per line. The signs in them are explained in rank.py.",
        texts("NEWS", rank.NEWS), texts("HYPE", rank.HYPE), texts("COMMON", sorted(rank.COMMON)),
        "/// Characters that are not part of a word, as first and last of each range.",
        numbers("NOT_WORD", "u32", ranges),
        "/// The characters fold() changes. Number i becomes FOLD_TEXT from FOLD_AT[i] to FOLD_AT[i + 1].",
        numbers("FOLD", "u32", chars), numbers("FOLD_AT", "u32", ends),
        "pub const FOLD_TEXT: str = " + quoted("".join(rank.FOLD[c] for c in chars))])+"\n"


if __name__ == "__main__":
    (ROOT / "engine/tables.blood").write_text(tables(), encoding="utf-8")
