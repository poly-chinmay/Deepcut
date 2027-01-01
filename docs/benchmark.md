# The Blood engine against Python

Deepcut's ranking exists twice: in Blood (`engine/`, which also becomes `app/engine.wasm`) and in Python (`server/rank.py`). Both give the same answer. This measures how long each takes.

**What it means for you:** with Blood, the server works out a feed of five topics in about 14 ms, and with Python in about 80 ms. Both feel instant. The real gain is that the same code runs inside a web page, so the demo needs no server.

**What it does not mean:** it does not fill your library sooner. The collector waits 6 to 10 seconds between pages on purpose, and that wait is far longer than anything measured here.

## Ranking

The saved library on the day of the test, with the saved ratings.

| | 28 topics, 4,955 videos | 5 topics, 1,263 videos |
|---|---|---|
| Python, inside the server | 307 ms (301 to 336) | 79 ms (79 to 88) |
| Blood, started for each request | 52 ms (51 to 58), 5.9x | 14 ms (14 to 17), 5.5x |
| Blood in a page (WebAssembly in Node) | 63 ms (57 to 71), 4.9x | 15 ms (15 to 17), 5.3x |

The first call in a page took longer: 81 ms and 31 ms.

## Reading YouTube's pages

40 saved channel pages, 54 MB, one after the other.

| | All 40 pages | Per page |
|---|---|---|
| Python | 320 ms (311 to 415) | 8.0 ms |
| Blood, started for each page | 237 ms (225 to 253), 1.4x | 5.9 ms |

The collector uses Python for this. It reads at most 72 pages a day, so Blood would save it about 0.15 seconds a day. No saved search page was part of this test.

## How it was measured

- Intel Xeon at 2.30 GHz, a Linux x86_64 virtual machine with 4 cores, of which one was used. Python 3.13.18, Blood 0.0.30, Node 22. Other light work was running on the machine.
- Each number is the median of 21 runs, with the fastest and slowest in brackets. Python and Blood took turns. One run before that was not counted.
- Blood's time is everything the server has to do: write the request as JSON, start the program, and read its answer. Python's is one function call inside a program that already runs.
- The page's time includes JSON in both directions. It was measured in Node, not in a browser.
- The server remembers recent answers, so most visits rank nothing at all. That is not part of these numbers.
- The benchmark stops if two answers differ. `tests/test_engine.py` compares many more cases.

## Known differences when reading pages

None of these were seen in real pages. A view count or an age too big for 64 bits, or a length with a part over a billion, is left empty by Blood and kept by Python. Digits of other scripts are read only by Python. Blood refuses JSON nested more than 128 levels deep.

## Run it

```
engine/build.sh
python3 tools/bench.py                 # ranking
python3 tools/bench.py PAGES_DIR       # also reading, with a folder of saved pages
```

The library grows, so your numbers will differ.
