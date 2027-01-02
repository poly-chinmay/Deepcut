"""See how many videos have chapters on their own page: python3 tools/check_chapters.py [--n 50]

Reads each video's page once, 6 to 10 seconds apart, so 50 take about 8 minutes. It stops at the first sign that YouTube
objects, and doesn't retry. Results go to server/state/chapters-check.json. A second run carries on where the first stopped.
"""
import argparse, json, random, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "server"))
import parse

OUT, REST = ROOT / "server/state/chapters-check.json", 6 * 3600


def sample(videos, n):
    """Always the same videos of 15 minutes or more, at most one from a channel."""
    long = [v for v in videos if (v["secs"] or 0) >= 900]
    random.Random(1).shuffle(long)
    return list({v["channel"]: v for v in long}.values())[:n]


def main():
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--n", type=int, default=50)
    n = args.parse_args().n
    kept = json.loads(OUT.read_text("utf8")) if OUT.exists() else {"blocked_at": 0, "pages": {}}
    if time.time() < kept["blocked_at"] + REST: sys.exit("YouTube objected less than 6 hours ago. Try again later.")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    videos = sample(json.loads((ROOT / "data/library.json").read_text("utf8"))["videos"], n)
    for i, v in enumerate(v for v in videos if v["id"] not in kept["pages"]):
        if i: time.sleep(random.uniform(6, 10))
        why = None
        try: got = parse.parse_watch(parse.download(parse.watch_url(v["id"])))
        except parse.BadPage as e: got = {"error": str(e)}
        except parse.PageError as e:
            why = e
            if isinstance(e, parse.Blocked): kept["blocked_at"] = int(time.time())
        if not why: kept["pages"][v["id"]] = {"title": v["title"], "secs": v["secs"], **got}
        OUT.write_text(json.dumps(kept, ensure_ascii=False, indent=1), "utf8")
        if why:
            print(f"Stopped: {why}")
            break
        print(f"{len(kept['pages'])} of {len(videos)}: {len(got.get('chapters', []))} chapters. {v['title']}", flush=True)
    pages = list(kept["pages"].values())
    by = lambda who: sum(p.get("chapters_by") == who for p in pages)
    print(f"\n{len(pages)} pages read. Chapters by the creator: {by('creator')}, by YouTube: {by('youtube')}, none: {sum('error' not in p and not p['chapters'] for p in pages)}, unreadable: {sum('error' in p for p in pages)}.")


if __name__ == "__main__": main()
