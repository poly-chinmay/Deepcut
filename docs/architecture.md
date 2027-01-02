# How Deepcut works

This is the contract between the parts. If code and this file disagree, one of them is a bug.

Deepcut is a personal product that runs on one computer. It builds its own library of YouTube videos slowly in the background, ranks them with an engine written in Blood, and shows them in a new tab or at http://127.0.0.1:8787.

    YouTube pages -> server/collect.py -> server/library.py (SQLite) -> engine (Blood) -> server/server.py -> app/
                                                                        engine.wasm -> web demo (no server)

## Rules for every part

- Server: Python 3.9+, standard library only. App: plain JS and CSS, no build step, no packages. Engine: Blood 0.0.30, pinned.
- Never try to get around a block: no proxies, no fake identities beyond the plain `Mozilla/5.0` the prototype used, no captcha solving. A block means rest.
- Code is small, clear and commented only where the reason isn't obvious. User-facing text is plain, full sentences, with no jargon.
- Times are unix seconds (integers) everywhere except `age_days`. Ids of built-in topics never change.

## Folders and who owns them

| Folder | What |
|---|---|
| `server/parse.py`, `server/collect.py`, `server/channels.json`, `server/topics.json`, `tools/build_library.py`, `data/library.json`, `tests/test_parse.py`, `tests/test_collect.py` | collector |
| `server/library.py`, `server/server.py`, `server/tastetest.py`, `server/engine.py`, `server/eval.py`, `start.sh`, `start.bat`, `tools/install_*.{sh,bat,py}`, `tests/test_server.py`, `tests/test_library.py`, `tests/test_tastetest.py` | server |
| `engine/`, `server/rank.py`, `tools/bench.py`, `tests/test_rank.py`, `tests/test_engine.py`, `docs/benchmark.md` | engine |
| `app/`, `tests/app.e2e.js`, `tests/mock_server.js` | app |
| `README.md`, `.github/`, `tools/build_demo.py`, `tools/record_demo.js`, `dist/`, the rest of `docs/` | lead |

## Video

What the collector writes, and what the library stores. Missing values are `null`.

    {id, title, channel, channel_id, views, secs, published_at, snippet}

`published_at` is estimated: the time the page was read minus the age YouTube shows ("3 months ago"). Keep the first estimate unless a later one is more exact (a smaller unit). `snippet` is the search result's description, and is null for channel pages.

## Collector

YouTube stopped answering after about 40 searches in a row, so searching is the scarce part. One channel page lists about 30 videos with their lengths for one request. So channels are the main source, and search is only for finding new channels and videos.

- **Channel page** `https://www.youtube.com/channel/<UC id>/videos?hl=en&gl=US`, or `/@handle/videos` the first time. Its data is in `ytInitialData` as `lockupViewModel` (older pages: `videoRenderer`).
- **Search page**, as in the prototype. The parser now also reads the channel id. A video without one is given out with `channel_id: "name:<channel>"`, and rules on it move to the real id when a page gives it.
- **Budget per rolling 24 hours:** 12 searches, 90 channel pages and 40 videos' own pages. One request at a time, 6 to 10 seconds apart. Kept in the library, so a restart doesn't reset it.
- **A block** (captcha, consent page, 403, 429) stops everything for 6 hours, then 12, 24, at most 48. A successful page resets the next rest to 6. Nothing is retried during a rest, not even by a click.
- **Order of work:** 1. picked topics with no videos; 2. topics the user asked to refresh; 3. channels that are due; 4. searches older than 14 days; 5. searches that explore; 6. videos to look inside. Sections count as picked. While new channels wait, every 4th page goes to a channel that is due. A channel is due after 1 to 14 days, depending on how often it posts.
- **New channels:** a channel with an on-topic video in one topic's search results is added to that topic as `found`. When its page is read, it is dropped again if fewer than 10% of its titles are on topic or more than 10% have a word to avoid. Exploring searches come from `explore_queries()`, one topic after the other, until 120 new channels wait. Curated ones come from `server/channels.json`: `{topicId: [{id, handle, name}]}`.
- **New custom topic:** 3 searches, then its found channels.

    class Collector:
        def __init__(self, library, download=parse.download, now=time.time, sleep=...)
        def start(self); def stop(self)      # one daemon thread; stop returns quickly
        def ask(self, topic_ids) -> dict     # queue a refresh, returns status()
        def status(self) -> dict             # the `collector` object below

`collector` in the API: `{state: "idle"|"working"|"resting"|"offline", message, resting_until, searches_left, pages_left, added_today, queued, done, last_at}`. `message` is one sentence for the user.

## Library (`server/library.py`, SQLite in `server/state/library.db`, WAL)

Thread-safe. Every public method is one transaction. `:memory:` works for tests.

    Library(path, topics, channels, seed=None)            # seed: path of data/library.json. What is new in it is taken over at the start
    topics() -> [topic]                                   # {id, name, group, queries, terms, custom}
    add_topic(name) -> topic;  delete_topic(id)           # raise Refused(status, message), as in the prototype
    save_search(topic_id, query, videos, at)              # videos in YouTube's order; replaces that query's old ranks
    save_channel(channel_id, name, handle, videos, at)
    link_channel(topic_id, channel_id, name, handle, source)   # source: "curated" | "found"
    channels_for(topic_id) -> [{id, name, handle, source, fetched_at, next_at}]
    searches_for(topic_id) -> [{query, fetched_at}]
    rank_input(topic_ids) -> dict                         # the engine's `topics` and `videos`, see below
    get_kv(key, default) / set_kv(key, value)             # JSON values; the collector keeps its budget and rest here
    settings() / save_settings(dict)                      # picks, length, tuning, onboarded
    started(id, on)  shown(ids, at)   # opened but not finished; on screen in the feed
    rate(id, topic, good)  watched(id, on)  save(id, on)  set_channel(channel_id, rule)   # rule: "follow"|"block"|null
    actions() -> {ratings, saved, started, watched, channels}
    find(text, n=40) -> [video]                           # full text search over titles, channels and snippets, FTS5 with LIKE as fallback
    export() -> dict;  counts() -> dict

`data/library.json` (the seed, no personal data):

    {version: 2, at, searches: [{topic, query, at, ids: [...]}], channels: [{id, name, handle, at, topics: [{id, source}]}],
     videos: [video without snippet longer than 200 characters]}

## Inside a video (`server/inside.py`)

Titles don't tell how good a video is, so Deepcut looks at its chapters: parts with a start time and a title, made by the creator or by YouTube. They are on the video's own page (`parse.parse_watch`), for one request.

**Why not transcripts:** YouTube answers a transcript request with an empty page unless it carries a token that proves it comes from a real browser. Making one would be getting around a check, which the rules above forbid. A test on 50 videos of 15 minutes or more, on 2 January 2027, found chapters for 44 of them, about half made by YouTube. Times past the end are dropped, and so are YouTube's own chapters when they stop before 40% of the video, because such times were wrong. Chapters are titles of parts, not the spoken words, so never write that Deepcut knows what is said.

- **Which videos:** the first 20 of each picked topic's feed, best first, not the sections. Each page is read once. The library keeps the chapters in `inside`.
- **Substance** is 0 to 1: up to 0.5 for eight chapters with telling titles, 0.2 for their share of all chapters, and 0.3 for two that show something, like an example, a proof or results. It is null for fewer than 3 chapters. The weights were set by hand and have not been tested against ratings.
- **Effect:** the server adds `0.16 * (substance - 0.5)` to the engine's score and sorts again. A video without chapters, or not read yet, keeps its score.
- **Moment:** the chapter to jump to, if one is about the topic or shows something. Cards link to it with `&t=`.
- **For other parts:** `library.inside()` gives `{videoId: [{at, title}]}`, `inside.substance(chapters)` the score, and `inside.moment(chapters, matcher(terms))` the chapter.

## Engine

One JSON request in, one JSON response out. The native program is `engine/deepcut-engine`, and the same Blood code builds `app/engine.wasm`. `server/rank.py` is the Python reference: it must give the same output, and is used when the native program isn't built.

    deepcut-engine rank   < request.json > response.json
    deepcut-engine parse search|channel  < page.html > {"videos": [...]}      # same as parse.py; published_at is replaced by age_days and age_unit
    wasm export: rank(ptr, len) -> i64 (ptr << 32 | len), with blood_alloc and blood_free

Request:

    {now, n, per_channel,
     topics:  [{id, terms, by_channel, avoid, max_secs}],              # the last three are for sections
     videos:  [{id, title, channel, channel_id, views, secs, published_at, snippet,
                hits: {topicId: {ranks: [0, 3], channel: true}}}],     # ranks: places in searches; channel: its channel is linked to the topic
     ratings: {videoId: {good, title, channel, secs}},
     seen: {videoId: days},                                            # earlier days in the last 30 on which the feed showed it
     watched: [id], follow: [channelId], block: [channelId],
     tuning:  {match, found, niche, lasting, depth, hype, niche_views, min_secs, max_views}}     # all optional

Response:

    {feeds: {topicId: [{id, score, parts: {match, found, niche, lasting, depth, hype}, why: [...], taste, seen}]},
     taste: {channels: [{name, effect, good, bad}], words: [...], lengths: [...]}}

The score is the prototype's, with these changes:

- `found` is the larger of the old search part and the channel's **focus**: for a linked channel, the share of its videos in the request whose title matches the topic (0 if it has fewer than 3).
- `match` is 1 for a title match, 0.35 for a snippet match, and 0.35 for an unmatched title on a linked channel with focus 0.5 or more. Otherwise the video is dropped.
- `tuning` replaces single weights or limits. `niche_views` moves the peak from 8,000 views. Values are clamped to sane ranges.
- Blocked channels and watched videos are left out. A followed channel adds 0.10 and the reason "from a channel you follow".
- **Sections** (`section: true` in `server/topics.json`) have a screen of their own. With `by_channel`, a video belongs when its channel is linked, whatever its title says, and `avoid` lists words that keep a title or channel out. A section's own `tuning` wins over the user's; topics with different tuning go to the engine in separate requests.
- `seen` takes 0.08 off for each earlier day the feed had the video on screen, at most 0.80. Today never counts, so the order holds for the day. The server also sends started videos as `watched`.
- `taste` in the response lists the strongest learned effects, at most 12 of each, for the Your taste screen.

## HTTP API (`server/server.py`, 127.0.0.1 only)

The prototype's checks stay: Host must be 127.0.0.1 or localhost with the right port; Origin must be absent, a `chrome-extension://` one or the server's own; every change needs the header `X-Feed: 1`. Errors are `{error: "A sentence."}` with a fitting status. The server also serves the files in `app/` at `/`, with no directory listing and no path escape.

| Call | Body | Answer |
|---|---|---|
| `GET /api/state` | | `{version: 2, engine: "Blood"\|"Python", topics: [{id, name, group, custom, count, at}], settings, collector, actions, counts: {videos, channels}}` |
| `GET /api/feed?topics=a,b` | | `{feeds: {topicId: [card]}, at}` where card = video + `score, parts, why, taste, seen`, and `inside: {substance, moment: {at, title} or null}` when it is known; n = 60 per topic |
| `GET /api/find?q=` | | `{videos: [video + topic], moments: [{video, at, title}]}`. Moments are chapters about the words |
| `GET /api/taste` | | `{taste, tuning, defaults, ratings: [{id, title, channel, good, topic}]}` |
| `POST /api/rate` | `{id, topic, good: true\|false\|null}` | `{ok}` |
| `POST /api/save`, `/api/started`, `/api/watched` | `{id, on}` | `{ok}`. Watched ends started |
| `POST /api/shown` | `{ids, at}` | `{ok}`. Cards that were on screen for a second |
| `POST /api/channel` | `{id, rule}` | `{ok}` |
| `POST /api/settings` | any of `{picks, length, tuning, onboarded}` | `{settings}` |
| `POST /api/topics` `{name}`, `DELETE /api/topics/<id>` | | `{topic}`, `{ok}` |
| `POST /api/collect` | `{topics}` | `{collector}` |
| `GET /api/export` | | everything personal, as a download |
| `POST /api/tastetest` | `{topic}` | `{id, topic, videos: [video without anything that tells the source]}` |
| `POST /api/tastetest/<id>` | `{answers: {videoId: true\|false}}` | `{result, overall}` |
| `GET /api/tastetest` | | `{overall, sessions: [...]}` |

`actions` is `{ratings: {id: good}, saved: [video + topic, newest first], started: [the same], watched: [id], channels: {channelId: {rule, name}}}`.

## Taste test

A blind comparison, to answer whether Deepcut beats YouTube's own order. The old evaluation could not, because Deepcut had picked every rated video.

- YouTube's side: the top 5 of the topic's search results in YouTube's order, taking one from each search in turn, with no Deepcut filter.
- Deepcut's side: the engine's top 5 from the same search results, without ratings, follows or tuning.
- The up to 10 videos are mixed and shown without source, score or reason. Videos already rated, watched or used in an earlier test are left out of both sides. A video on both sides counts for both.
- Result: how many of each five the person would watch. Overall: both rates, the difference, and a 95% bootstrap interval that resamples sessions, widened for the small number of sessions. Below 8 sessions it says that it is too early to tell. Never claim a winner when the interval includes 0.

## App

Screens: Feed, Saved, Find, Topics, Your taste, Taste test. The app talks only to an `api` object with one method per call above. There are two: `app/api.js` (HTTP) and `app/api-demo.js` (the same answers from `engine.wasm`, a bundled `window.DEEPCUT_LIBRARY` and localStorage; no collecting). `app/index.html` is the one page for the extension, the local address and the demo. With the server off, the extension shows the last feed it saw, and says how to start the server.

### How it looks

A deep cut is a track that few people have heard, so each video is a record in its sleeve.

- **The record sticks out further the longer the video is**, up to 90 minutes. The taste test shows no record, because that would tell the length.
- **A colour always stands for a topic** (`inkOf` in `app/cards.js`): on a picked topic, the dot by a card's topic, its sleeve or record, and the top of the feed, which takes the colour of the first video. A section, like Comedy, has a colour of its own in the same way. Nothing else is coloured.
- **The dark theme is black**, so thumbnails and topic colours stand out.
- **Round is for pressing, square is for looking at.** Buttons and handles are round like records, pictures are square like sleeves.
- **The first video has a Play button.** Good, Not for me and Save are icons on the other cards, with their names for screen readers (`app/icons.js`, drawn from Lucide).
- **Below 900 pixels, five places sit in a bar at the bottom** and the sections are a row above the videos (`#lanes`). On wider screens all of them are in the header.
- A video without a thumbnail gets a sleeve drawn from its id, so it always looks the same.
- Besley is for names and titles, Archivo for everything else. Both are in `app/fonts/` (SIL Open Font License), because the extension and the demo load nothing from font sites.
