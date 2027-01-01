"""Time the Blood engine against Python on the same work. The results in docs/benchmark.md come from this.

    python3 tools/bench.py [PAGES_DIR] [--runs N]

Ranking uses the whole saved library (data/library.json). Reading pages needs a folder of saved YouTube pages.
It stops if any two answers differ.
"""
import json
import platform
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "tests")]
import parse
import rank
from test_engine import PROGRAM, WASM, library_request

NODE = """
import fs from "node:fs";
const { loadEngine } = await import("data:text/javascript;base64," + fs.readFileSync(process.argv[1]).toString("base64"));
const engine = await loadEngine(fs.readFileSync(process.argv[2]));
const request = JSON.parse(fs.readFileSync(0)), times = [];
let answer;
for (let i = 0; i < +process.argv[3]; i++) { const t = performance.now(); answer = engine.rank(request); times.push(performance.now() - t); }
process.stdout.write(JSON.stringify({ times, answer }));"""


def program(args, data):
    return subprocess.run([str(PROGRAM), *args], input=data, capture_output=True, check=True).stdout


def blood_rank(request):
    """What server/engine.py does: start the program, send the request as text, read the answer."""
    return json.loads(program(["rank"], json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")))


def python_parse(html, kind):
    return json.loads(json.dumps(getattr(parse, "parse_" + kind)(html.decode("utf-8", "replace"))))


def blood_parse(html, kind):
    return json.loads(program(["parse", kind], html))


def compare(jobs, runs):
    """{name: times in ms}. The jobs take turns, so a slow moment hits all of them."""
    times = {name: [] for name in jobs}
    for i in range(runs + 1):
        answers = []
        for name, job in jobs.items():
            start = time.perf_counter()
            answers.append(job())
            if i: times[name].append((time.perf_counter() - start) * 1000)     # the first round only warms up
        if any(a != answers[0] for a in answers): sys.exit("The answers differ.")
    return times


def table(title, times):
    first = statistics.median(next(iter(times.values())))
    print(f"\n{title}\n\n| | Median | Range | Against Python |\n|---|---|---|---|")
    for name, xs in times.items():
        print(f"| {name} | {statistics.median(xs):.1f} ms | {min(xs):.1f} to {max(xs):.1f} ms | {first / statistics.median(xs):.1f}x |")


def machine():
    try: cpu = next(l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name"))
    except (OSError, StopIteration): cpu = platform.processor() or platform.machine()
    return f"{cpu}, {platform.system()} {platform.machine()}, Python {platform.python_version()}"


def main(args):
    runs = 21
    if "--runs" in args:
        i = args.index("--runs")
        runs = int(args[i + 1])
        del args[i:i + 2]
    if not PROGRAM.exists(): sys.exit("The engine is not built. Run engine/build.sh first.")
    print(machine(), f"\n{runs} runs each, one core.")

    full = library_request()
    wanted = {t["id"] for t in full["topics"][:5]}
    five = {**full, "topics": full["topics"][:5], "videos": [v for v in full["videos"] if wanted & set(v["hits"])]}
    for name, request in ((f"Rank the whole library: {len(full['topics'])} topics, {len(full['videos'])} videos", full),
                          (f"Rank 5 topics, {len(five['videos'])} videos", five)):
        times = compare({"Python, inside the server": lambda: rank.rank(request), "Blood, started for each request": lambda: blood_rank(request)}, runs)
        if shutil.which("node") and WASM.exists():
            done = subprocess.run(["node", "--input-type=module", "-e", NODE, str(ROOT / "app/engine.js"), str(WASM), str(runs + 1)],
                                  input=json.dumps(request).encode(), capture_output=True, check=True)
            web = json.loads(done.stdout)
            if web["answer"] != rank.rank(request): sys.exit("The web version's answer differs.")
            times["Blood in a page (WebAssembly in Node)"] = web["times"][1:]
            print(f"\nFirst call in a page: {web['times'][0]:.1f} ms.")
        table(name, times)

    if args:
        pages = sorted(Path(args[0]).glob("*.html"))
        if not pages: sys.exit(f"No pages in {args[0]}.")
        pages = [(p.read_bytes(), "channel" if b"channelMetadataRenderer" in p.read_bytes() else "search") for p in pages]
        times = compare({"Python": lambda: [python_parse(*p) for p in pages], "Blood, started for each page": lambda: [blood_parse(*p) for p in pages]}, runs)
        kinds = [k for _, k in pages]
        table(f"Read {len(pages)} pages ({kinds.count('channel')} channel, {kinds.count('search')} search), {sum(len(h) for h, _ in pages) / 1e6:.0f} MB", times)


if __name__ == "__main__":
    main(sys.argv[1:])
