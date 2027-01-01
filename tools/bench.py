"""Compare the Blood page reader with the Python one on the same saved pages.

    python3 tools/bench.py PAGES_DIR TOPICS.json [--blood PROGRAM] [--runs N]

Every time is for a whole process: start, read the topics and pages, parse, write the JSON, exit.
Pages are named topicIndex-queryIndex.html. Topics after the first one without pages are left out.
"""
import json, os, platform, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLOOD = ROOT / "server" / "blood-scraper" / "blood-scrape"


# The Python side, started as its own process

def parse_page(path):
    return scrape.parse(Path(path).read_text("utf8"))

def python_reader(topics_file, out_file, pages_dir, processes):
    """What blood-scrape does, in Python."""
    topics = json.loads(Path(topics_file).read_text("utf8"))
    jobs = [(t["id"], q, f"{pages_dir}/{i}-{j}.html") for i, t in enumerate(topics) for j, q in enumerate(t["queries"])]
    paths = [path for _, _, path in jobs]
    if processes == 1: videos = [parse_page(p) for p in paths]
    else:
        import multiprocessing
        with multiprocessing.Pool(processes) as pool: videos = pool.map(parse_page, paths, chunksize=1)
    rows = [{"topic": t, "query": q, "videos": v} for (t, q, _), v in zip(jobs, videos)]
    Path(out_file).write_text(json.dumps(rows, ensure_ascii=False), "utf8")


# Measuring

def run_time(command):
    start = time.perf_counter()
    done = subprocess.run(command, capture_output=True, text=True)
    ms = (time.perf_counter() - start) * 1000
    if done.returncode: sys.exit(f"{command[0]} failed:\n{done.stderr}")
    return ms

def family(pid):
    """A process and everything it started."""
    found = [pid]
    for p in found:
        for f in Path(f"/proc/{p}/task").glob("*/children"): found += map(int, f.read_text().split())
    return found

def kilobytes(path, name):
    return next((int(line.split()[1]) for line in Path(path).read_text().splitlines() if line.startswith(name + ":")), 0)

def peak_memory(command):
    """Highest memory in MB, looked up again and again while the program runs, in a run that is not timed.

    One process: the system's own record of its peak. Several: the sum of their shares now, so
    memory they have in common counts once."""
    peak = 0
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as p:
        while p.poll() is None:
            try:
                pids = family(p.pid)
                if len(pids) == 1: now = kilobytes(f"/proc/{p.pid}/status", "VmHWM")
                else: now = sum(kilobytes(f"/proc/{i}/smaps_rollup", "Pss") for i in pids)
                peak = max(peak, now)
            except OSError: pass        # it ended while we looked
    return peak / 1024

def median(xs):
    xs = sorted(xs)
    return (xs[(len(xs) - 1) // 2] + xs[len(xs) // 2]) / 2


def machine():
    cpu = platform.processor() or platform.machine()
    try: cpu = next(l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name"))
    except (OSError, StopIteration): pass
    return f"{cpu}, {cores()} cores, {platform.system()} {platform.machine()}, Python {platform.python_version()}"

def cores():
    return len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()

def option(args, name, default):
    if name not in args: return default
    i = args.index(name)
    value = args[i + 1]
    del args[i:i + 2]
    return value


def main(args):
    blood = option(args, "--blood", str(BLOOD))
    runs = int(option(args, "--runs", 21))
    if len(args) != 2: sys.exit(__doc__)
    pages, topics = Path(args[0]), json.loads(Path(args[1]).read_text("utf8"))
    if not Path(blood).exists(): sys.exit(f"{blood} is not built. See docs/benchmark.md.")
    have = 0
    while have < len(topics) and all((pages / f"{have}-{j}.html").exists() for j in range(len(topics[have]["queries"]))): have += 1
    files = [pages / f"{i}-{j}.html" for i in range(have) for j in range(len(topics[i]["queries"]))]
    if not files: sys.exit(f"No pages for the first topic in {pages}.")

    with tempfile.TemporaryDirectory() as d:
        some, none = f"{d}/topics.json", f"{d}/none.json"
        Path(some).write_text(json.dumps(topics[:have]), "utf8")
        Path(none).write_text("[]", "utf8")
        def python(n, list_file=some): return [sys.executable, __file__, "--python-reader", list_file, f"{d}/python-{n}.json", str(pages), str(n)]
        def blood_on(n, list_file=some): return [blood, list_file, f"{d}/blood-{n}.json", str(pages), "--threads", str(n)]
        every = cores()
        programs = {"Python, 1 core": python(1), f"Python, {every} cores": python(every),
                    "Blood, 1 core": blood_on(1), f"Blood, {every} cores": blood_on(every)}

        for c in programs.values(): run_time(c)     # also loads the pages into the disk cache
        read = {out.stem: json.loads(out.read_text("utf8")) for out in sorted(Path(d).glob("*-*.json"))}
        right = read["python-1"]
        for name, rows in read.items():
            if rows != right: sys.exit(f"The output of {name} differs from Python's.")
        videos = sum(len(r["videos"]) for r in right)

        # Taking turns, so a slow moment on the machine hits every program alike.
        times = {name: [] for name in programs}
        for _ in range(runs):
            for name, c in programs.items(): times[name].append(run_time(c))
        start = {"Python": median([run_time(python(1, none)) for _ in range(runs)]),
                 "Blood": median([run_time(blood_on(1, none)) for _ in range(runs)])}
        memory = {name: max(peak_memory(c) for _ in range(5)) for name, c in programs.items()} if Path("/proc/self/smaps_rollup").exists() else {}

    print(machine())
    print(f"{len(files)} pages, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB, {videos} videos. Output identical in all four.")
    print(f"Median of {runs} runs each, whole process, pages already in the disk cache. Memory is the highest of 5 more runs.\n")
    slowest = median(times["Python, 1 core"])
    print("| Reader | Time | Range | Against Python, 1 core | Peak memory |\n|---|---|---|---|---|")
    for name, xs in times.items():
        mem = f"{memory[name]:.0f} MB" if memory else "not measured"
        print(f"| {name} | {median(xs):.0f} ms | {min(xs):.0f} to {max(xs):.0f} ms | {slowest / median(xs):.1f}x | {mem} |")
    print(f"\nOf that, starting and stopping with no pages to read: Python {start['Python']:.0f} ms, Blood {start['Blood']:.0f} ms.")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "server"))
    if sys.argv[1:2] == ["--python-reader"]:
        import scrape
        python_reader(*sys.argv[2:5], int(sys.argv[5]))
    else: main(sys.argv[1:])
