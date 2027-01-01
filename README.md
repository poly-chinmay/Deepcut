# Deepcut

A Chrome new tab page that fills with small, lasting YouTube videos on topics you pick, and tells you why each one is there.

Good lectures and conference talks often have only a few thousand views, so they are easy to miss. Deepcut searches YouTube for your topics, scores every result with a formula you can read, and favours a small audience, real length and no hype. It runs on your own computer, with no account, no API key and no third-party packages.

![The feed: one large video and a grid, each with a reason and Good, Not for me and Save buttons](docs/screenshot-feed.png)

Thumbnails were blocked on the machine that took this picture, so it shows the plain tiles the app falls back to. [Watch the 33 second video](docs/demo.mp4), or open `dist/deepcut-demo.html` in a browser to try it with saved videos.

## Quick start

You need Chrome and Python 3.9 or newer.

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Press **Load unpacked** and choose the `extension` folder.
3. In the project folder, run `python3 server/server.py` (or `./start.sh`, or `start.bat` on Windows).
4. Open a new tab and pick some topics.

It starts with saved videos, so the page is not empty before the first update. Without the server it still shows those, but it can't get new ones or add topics.

## How it works

```mermaid
flowchart LR
  tab["New tab page<br>plain JS and CSS"] <-->|"HTTP on 127.0.0.1"| server["Python server<br>standard library only"]
  server -->|"2 pages at a time"| yt["YouTube search pages"]
  yt --> reader["Page reader<br>Blood if built, else Python"]
  reader --> rank["rank.py<br>filter, score, explain"]
  rank --> files[("JSON files<br>feeds, ratings, topics")]
  files --> server
```

- Each topic has 4 or 5 searches. An update downloads them, reads the videos out of the page's JSON and keeps the best 60 per topic.
- If YouTube shows a captcha, a consent page or a "too many requests" error, the update stops, the old feed stays, and the app says why. It never tries to get around a block.
- The server accepts requests only from this computer and only from a Chrome extension, so websites you visit can't use it.
- The feed is ranked again on every read, so a rating counts from the next load.

## The ranking

Videos outside 200 to 100,000 views or 8 minutes to 5 hours are dropped, and so are those that match no topic word. The rest get this score, where each part is a number from 0 to 1:

```
score = 0.35 match     topic in the title (1) or only in the description (0.35)
      + 0.25 found     how high, and in how many of the topic's searches
      + 0.25 niche     best near 8,000 views, lower on both sides
      + 0.20 depth     grows from 8 to 45 minutes
      + 0.15 lasting   grows with age up to a year, 0 for news
      - 0.30 hype      clickbait words, hashtags, shouting
      + taste          at most 0.10 up or down, from your ratings
```

Taste looks at the channel, title words and length of videos you rated. It is small on purpose: all else equal, it can't lift a description match above a title match. A feed has at most 2 videos per channel and no near-identical titles. The weights were set by hand, not trained. Opening the reason under a video shows its parts.

## Does it work?

There is some evidence, not proof. One person rated 50 videos in 5 topics (34 liked, 16 not). That gives 100 pairs of a liked and a disliked video from the same topic. The measure is how often the liked one ranks higher; 0.50 is a coin flip.

| Order | Accuracy | 95% interval |
|---|---|---|
| YouTube's order | 0.53 | 0.33 to 0.73 |
| Fewest views first | 0.68 | 0.53 to 0.80 |
| Deepcut, no ratings used | 0.72 | 0.54 to 0.88 |
| Deepcut, with ratings from other topics | 0.73 | 0.55 to 0.89 |

What this does not show:

- **It does not show that Deepcut beats YouTube's order.** The difference is +0.19, with an interval of -0.08 to +0.44, so it could be chance.
- **The comparison is biased.** An early version of Deepcut picked all the rated videos, so good videos it dropped were never rated.
- **The formula has seen the test.** The depth part was added after looking at these ratings. Without it the accuracy is 0.71.
- **Ratings have not been shown to help.** The gain of 0.01 could be chance. Sorting by fewest views alone comes close too.

For a new user, the top 10 per topic has a median of 12,010 views and 49 minutes, against 55,342 views and 18 minutes in YouTube's order. That shows the formula does what it asks for, not that the videos are better. Run `python3 server/eval.py` to get all of these numbers.

## The Blood reader

The page reader exists twice: in Python, and in the Blood language for speed. Both gave identical output on 25 saved pages (41.6 MB).

| Reader | 1 core | 4 cores |
|---|---|---|
| Python | 327 ms | 173 ms |
| Blood | 37 ms | 16 ms |

On equal cores that is 9 to 11 times as fast, but **you will hardly notice it**. Downloading those pages took about 6 seconds in an earlier run, so faster reading saves about 0.3 seconds of an update. It is optional, and Python is used when it isn't built. Method and build command: [docs/benchmark.md](docs/benchmark.md).

## Tests

```
python3 -m unittest discover -s tests     # ranking and server, no network
node tests/app.e2e.js                     # the real extension in Chromium, needs Playwright
```

GitHub Actions runs the Python tests on 3.9 and 3.13, and the browser test. `tools/build_demo.py` rebuilds the web demo and `tools/record_demo.js` the video and screenshots.

## Limits

- Reading YouTube's search pages is against its terms of service, and it can block you or change the page at any time. This is a personal project, not something to publish as a service.
- The evaluation is one person's 50 ratings. Your taste may differ.
- It reads titles and descriptions, not the videos. A dull talk with a good title scores well.
- Topic matching is by words, so a topic you add with a broad word in its name can let unrelated videos in.
- The topics and hype words are mostly English.

## What's next

[docs/PLAN.md](docs/PLAN.md) proposes how to turn this prototype into a public product. For the prototype itself:

- Rate a mix of Deepcut's and YouTube's top results without showing which is which, with more than one person. That removes the main bias above.
- Fit the weights on those ratings, and test on topics that were held out.
- Compare word matching with a small local embedding model on the same ratings.
- Use the official YouTube Data API, if its daily limit allows enough searches.
