# Deepcut

A new tab page that fills with long, lesser-known YouTube videos on topics you pick, and tells you why each one is there.

Good lectures and talks often have only a few thousand views, so they are easy to miss. Deepcut builds its own library of videos in the background, ranks them with a formula you can read and change, and learns a little from what you like. It runs on your own computer, with no account and no API key.

![The feed: one large video and a grid, each with a reason and buttons to rate and save](docs/screenshot-feed.png)

Thumbnails were blocked on the machine that took this picture, so it shows the sleeves that the app draws when a picture is missing. [Watch the 49 second video](docs/demo.mp4), or open `dist/deepcut-demo.html` in a browser. That page is the real app with about 3,600 saved videos and the real ranking engine, and it needs no server.

## What it does

- **Feed.** Videos from your topics in turn, each with the reason and the numbers behind it. Rate, hide or save them, and follow or hide whole channels.
- **A new mix every day.** What your feed has already shown sinks a little each day, so other good videos get their turn.
- **Tonight's record.** One video a night, with the case for it and the catch. It never picks part 7 of a series, and it learns from the nights you skip. You can swap it once.
- **Comedy, While you eat and History.** Three sections with a screen of their own. They show only channels that fit, so Comedy has stand-up, sketches and panel shows, and no pranks or reactions. While you eat keeps to 10 to 45 minutes.
- **Continue watching.** A talk you opened waits at the top until you say you finished it.
- **Inside the videos.** Deepcut reads the chapters of its best candidates, moves up those with more substance, and links to the minute worth starting at. Find searches the chapters too.
- **Learn.** Pick a topic and get about 12 of its videos in order, from the basics to advanced, in steps like “Inside the index”. Deepcut remembers how far you are, and the record of a topic comes out of its sleeve as you go.
- **Find.** Search everything in the library, now more than 10,500 videos from over 300 channels.
- **Topics.** 28 to choose from, or add your own. Deepcut then looks for videos and channels about it.
- **Your taste.** It moves with you: recent ratings count more than old ones, and what you open, save, finish or keep passing by counts a little. See what it learned, take a rating back, and move sliders to change the ranking while a preview follows.
- **Taste test.** Ten videos, some picked by Deepcut and some by YouTube, without saying which. After eight tests it starts to tell you whose picks you prefer, and how sure it is.

![Your taste: sliders on the left, a live preview of the feed on the right](docs/screenshot-taste.png)

## Quick start

You need Chrome and Python 3.9 or newer.

1. In the project folder, run `./start.sh`, or `start.bat` on Windows.
2. Open http://127.0.0.1:8787 and pick some topics.
3. To have it in every new tab, open `chrome://extensions`, turn on **Developer mode**, press **Load unpacked** and choose the `app` folder.

`python3 tools/install_autostart.py` starts Deepcut when you log in, and `--remove` undoes that.

The ranking runs in Python until you build the Blood engine: install [Blood](https://github.com/anomalyco/blood) 0.0.30 and run `engine/build.sh`.

## How it works

```mermaid
flowchart LR
  yt["YouTube<br>channel and search pages"] --> collect["Collector<br>Python, slow on purpose"]
  collect --> library[("Library<br>SQLite")]
  library --> engine["Ranking engine<br>Blood"]
  engine --> server["Local server<br>Python"]
  server <--> app["New tab or web page<br>plain JS and CSS"]
  engine -.->|"same code as WebAssembly"| demo["Web demo<br>no server"]
```

- **Channels first.** YouTube stopped answering the prototype after about 40 searches in a row. One page lists up to 100 videos of a channel for a single request, so Deepcut mostly reads those, and searches only to discover new channels. New channels are what makes the library grow every day.
- **Slow on purpose.** At most 12 searches, 60 channel pages and 40 video pages a day, one at a time, 6 to 10 seconds apart. If YouTube objects, Deepcut rests for 6 hours, then longer. It never tries to get around a block.
- **One engine, two places.** The ranking is written in Blood. It runs as a program next to the server, and as WebAssembly inside the web demo. A Python version gives the same answers and takes over when Blood isn't built.
- **Private.** The server answers only this computer, and only the extension or its own page. Your ratings stay in `server/state`.

[docs/architecture.md](docs/architecture.md) describes every part and how they connect.

## The ranking

Each video gets a score, and each part of it is a number from 0 to 1:

```
score = 0.35 match     topic in the title, or less for the description or a channel about the topic
      + 0.25 found     high in several searches, or from a channel that keeps to the topic
      + 0.25 niche     best near 8,000 views, lower on both sides
      + 0.20 depth     grows from 8 to 45 minutes
      + 0.15 lasting   grows with age up to a year, 0 for news
      - 0.30 hype      clickbait words, hashtags, shouting
      - seen           0.08 for each earlier day your feed showed it, so the top moves on
      + taste          at most 0.10 up or down from your ratings, and 0.10 for channels you follow
```

The weights were set by hand, not trained. The sliders change them.

With Blood, ranking five topics takes about 14 ms against 79 ms in Python. Both feel instant, so the real gain is that the same code runs in a web page. [docs/benchmark.md](docs/benchmark.md) has the method and the full numbers.

## Does it work?

There is some evidence, not proof. One person rated 50 videos in 5 topics. The measure is how often a liked video ranks above a disliked one of the same topic, where 0.50 is a coin flip.

| Order | Accuracy | 95% interval |
|---|---|---|
| YouTube's order | 0.53 | 0.32 to 0.74 |
| Fewest views first | 0.68 | 0.53 to 0.80 |
| Deepcut, no ratings used | 0.74 | 0.56 to 0.90 |
| Deepcut, with ratings from other topics | 0.74 | 0.56 to 0.89 |

- **It does not show that Deepcut beats YouTube's order.** The difference is +0.21, with an interval of -0.07 to +0.47, so it could be chance.
- **The comparison is biased,** because an early version of Deepcut had picked every rated video.
- **Learning from ratings has not been shown to help.**

The taste test was built to answer this fairly. No results are in yet. It has its own limits: you may recognise a video from your feed, and looking at the result after every test makes a false winner more likely.

## Tests

```
python3 -m unittest discover -s tests     # 172 tests: collector, library, server, ranking, and Blood against Python
node tests/app.e2e.js                     # 34 checks of the real extension in Chromium, needs Playwright
```

GitHub Actions runs both, with and without Blood. `tools/build_demo.py` rebuilds the web demo, `tools/record_demo.js` the video and screenshots, and `tools/build_library.py` the saved library.

## Limits

- Reading YouTube's pages automatically is against its terms of service, and it can block you or change its pages at any time. This is a personal project, not a service.
- Blood is early pre-alpha, so its version is pinned. It does no networking here.
- About 1,400 older videos came without a channel id. Deepcut goes by the channel's name for those, so two channels with the same name count as one until it learns their ids.
- It reads titles, descriptions and chapters, not what is said. A dull talk with good titles scores well, and about one in eight long videos has no chapters.
- Developed on Linux. It also runs on a Mac, and the Python tests run on macOS and Windows. The app itself has not been tried on Windows.
- Topics and hype words are mostly English.
