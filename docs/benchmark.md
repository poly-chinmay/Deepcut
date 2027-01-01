# Blood reader against Python reader

Deepcut has two programs that read YouTube's search pages and give the same videos: one in Blood (`server/blood-scraper`) and one in Python (`server/scrape.py`). This measures how long each takes to turn 25 saved pages into one JSON file.

**This does not make the whole app that much faster.** Downloading the same 25 pages took about 6 seconds in an earlier run, and this benchmark does not measure it. Reading them takes Python about a third of a second. So Blood takes roughly 0.3 seconds off an update of more than 6 seconds.

## Result

25 pages, 41.6 MB, 439 videos. The output was identical in all four.

| Reader | Time | Range | Against Python, 1 core | Peak memory |
|---|---|---|---|---|
| Python, 1 core | 327 ms | 322 to 415 ms | 1.0x | 63 MB |
| Python, 4 cores | 173 ms | 162 to 210 ms | 1.9x | 126 MB |
| Blood, 1 core | 37 ms | 35 to 38 ms | 9.0x | 8 MB |
| Blood, 4 cores | 16 ms | 14 to 19 ms | 20.8x | 18 MB |

With the same number of cores, Blood was 9 times as fast on one and 11 times as fast on four. The 20.8x compares four cores with one, so it is not a fair language comparison.

Starting and stopping with no pages to read takes Python 47 ms of its time and Blood 2 ms. Python's part includes loading the modules `scrape.py` uses.

Machine: Intel Xeon at 2.30 GHz, 4 cores, a Linux x86_64 virtual machine. Python 3.13.18, Blood 0.0.30. Other programs were running on it lightly, and repeated runs moved by a few percent.

## What is measured

- Time is for a whole process: start, read the topics and pages, parse, write the JSON, exit. It is the median of 21 runs. The four programs take turns, so a slow moment hits all of them.
- The pages are already in the disk cache, for both.
- "1 core" means one working thread in Blood and one process in Python. They are not pinned to a core.
- Python on 4 cores uses `multiprocessing`, with each page read and parsed in a worker.
- Peak memory is the highest of 5 separate runs, sampled while the program runs. For Python on 4 cores it is the sum of all processes, with shared memory counted once.

## What made it faster

These are three versions of the Blood program, measured the same way.

| How it reads the JSON | 1 core | 4 cores |
|---|---|---|
| Build the whole tree, then search it (the first version's method) | 81 ms | 37 ms |
| `std.json.Cursor`, which scans every nested value again at each level | 214 ms | 68 ms |
| `std.json.Pull`, one pass that checks everything and copies only what is kept (used) | 37 ms | 16 ms |

Building with `--opt 3` made no difference (37 ms and 17 ms). Each page is read inside its own task, so memory holds one page per thread and not all 25.

## Same output

`tools/bench.py` stops if any output differs from Python's. Apart from the 25 real pages, 5,050 generated pages with escapes, emoji, other scripts and nested videos gave the same videos, and 950 damaged ones were refused by both. That test script is not in the repository.

Known differences, none seen in the real pages:

- A view count or age number too big for 64 bits, or a length with a part over a billion, is left empty. Python keeps the number.
- Half of a broken emoji escape (a lone surrogate) becomes the replacement character (U+FFFD). The Python reader writes the same mark.
- Digits from other scripts are not read as numbers. Python reads them.
- JSON nested more than 128 levels deep is refused. Python goes deeper.

## Run it

```
cd server/blood-scraper && blood build -o blood-scrape && cd ../..
python3 tools/bench.py PAGES_DIR server/topics.json
```

`PAGES_DIR` holds saved search pages named `topicIndex-queryIndex.html`. They are not in the repository. `--blood PROGRAM` tests another build and `--runs N` changes the number of runs. Memory is measured on Linux only.
