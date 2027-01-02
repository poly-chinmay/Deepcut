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
| `app/`, `tests/app.e2e.js`, `tests/mood.test.js`, `tests/mock_server.js` | app |
| `README.md`, `.github/`, `tools/build_demo.py`, `tools/record_demo.js`, `dist/`, the rest of `docs/` | lead |

## Video

What the collector writes, and what the library stores. Missing values are `null`.

    {id, title, channel, channel_id, views, secs, published_at, snippet}

`published_at` is estimated: the time the page was read minus the age YouTube shows ("3 months ago"). Keep the first estimate unless a later one is more exact (a smaller unit). `snippet` is the search result's description, and is null for channel pages.

## Collector

YouTube stopped answering after about 40 searches in a row, so searching is the scarce part. One page lists up to 100 videos of a channel with their lengths for one request. So channels are the main source, and search is only for finding new channels and videos.

- **List page** `https://www.youtube.com/playlist?list=UULF<channel id without UC>`: YouTube's own list of a channel's newest full length videos, up to 100, with the channel's name, id and handle. `UULP…` lists the most watched. Used first. YouTube doesn't document these lists, so a channel without one is read through its channel page, and three failures in a row turn lists off for a week. Only Python reads them.
- **Channel page** (about 30 videos) `https://www.youtube.com/channel/<UC id>/videos?hl=en&gl=US`, or `/@handle/videos` the first time. Its data is in `ytInitialData` as `lockupViewModel` (older pages: `videoRenderer`).
- **Search page**, as in the prototype. The parser now also reads the channel id. A video without one is given out with `channel_id: "name:<channel>"`, and rules on it move to the real id when a page gives it.
- **Budget per rolling 24 hours:** 12 searches, 60 channel pages and 40 videos' own pages. One request at a time, 6 to 10 seconds apart. Kept in the library, so a restart doesn't reset it.
- **A block** (captcha, consent page, 403, 429) stops everything for 6 hours, then 12, 24, at most 48. A successful page resets the next rest to 6. Nothing is retried during a rest, not even by a click.
- **Order of work:** 1. picked topics with no videos; 2. topics the user asked to refresh; 3. channels; 4. searches older than 14 days; 5. searches that explore; 6. videos to look inside. Sections count as picked. Among channels, every 4th page goes to one that is due, one to the catalogue of a known channel (newest 100, then the 100 most watched), and two to new channels. A channel is due after 1 to 14 days, depending on how often it posts.
- **New channels:** a channel with an on-topic video in one topic's search results is added to that topic as `found`. When its page is read, it is dropped again if fewer than 10% of its titles are on topic, more than 10% have a word to avoid, or fewer than 3 of its videos are good. Exploring searches come from `explore_queries()`, one topic after the other, until 120 new channels wait. Curated ones come from `server/channels.json`: `{topicId: [{id, handle, name}]}`.
- **What is kept** (`server/choose.py`): each video on a page is scored like in the feed, with your ratings, follows and hidden channels. Below .55 (.65 when only the channel is about the topic, not the title), and trailers, announcements and the like, it is left out. The share of a channel's titles that is on topic is measured on the whole page and kept under `focus`, because the kept videos alone would make every channel look focused.
- **The reserve** (table `waiting`): the best 15 of a page and everything under 14 days old go into the library at once, the rest waits. When there is nothing to read (budget used, rest, offline), the best waiting videos bring the day to 1,000, topic by topic, at most 10 of a channel at a time. Days that fell short are made up for, up to 1,000 more a day. A topic with its share of 3,000 waiting only gets its due channels read, which saves new ones for later.
- **New custom topic:** 3 searches, then its found channels.

    class Collector:
        def __init__(self, library, download=parse.download, now=time.time, sleep=...)
        def start(self); def stop(self)      # one daemon thread; stop returns quickly
        def ask(self, topic_ids) -> dict     # queue a refresh, returns status()
        def status(self) -> dict             # the `collector` object below

**Sending to the online Deepcut** (`server/send.py`) is off until `python3 server/send.py https://its-address` sets one. Then the collector's goal follows what is still needed there, and it collects for all topics that come with Deepcut, not only the picked ones. One that wasn't picked here gets half the pages and videos of one that was (`OTHERS`), and its searches are repeated after 28 days instead of 14. The daily limits stay the same, so picked topics get fewer new videos than without sending: about half in a made-up run with 8 picked. It ends 3 days after the last news from there. See hosted.md, "Where the videos come from".

`collector` in the API: `{state: "idle"|"working"|"resting"|"offline", message, resting_until, searches_left, pages_left, added_today, goal, waiting, days, queued, done, last_at}`. `message` is one sentence for the user. `days`: `[{day: "2027-01-02", count}]`, the last 7, by this computer's calendar.

## Library (`server/library.py`, SQLite in `server/state/library.db`, WAL)

Thread-safe. Every public method is one transaction. `:memory:` works for tests.

    Library(path, topics, channels, seed=None)            # seed: path of data/library.json. What is new in it is taken over at the start
    topics() -> [topic]                                   # {id, name, group, queries, terms, custom}
    add_topic(name) -> topic;  delete_topic(id)           # raise Refused(status, message), as in the prototype
    keep_night(night, picks) / nights()                   # Tonight's record, see below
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
     topics:  [{id, terms, by_channel, avoid, max_secs, focus}],       # focus: {channel id: share on topic}, if known; the three before it are for sections
     videos:  [{id, title, channel, channel_id, views, secs, published_at, snippet,
                hits: {topicId: {ranks: [0, 3], channel: true}}}],     # ranks: places in searches; channel: its channel is linked to the topic
     ratings: {videoId: {good, title, channel, secs, weight}},         # weight: 0 to 1, 1 when it is missing
     habits: {videoId: {weight, title, channel, secs}},                # weight: -1 to 1, for videos without a rating
     seen: {videoId: days},                                            # earlier days in the last 30 on which the feed showed it
     watched: [id], follow: [channelId], block: [channelId],
     tuning:  {match, found, niche, lasting, depth, hype, niche_views, min_secs, max_views}}     # all optional

Response:

    {feeds: {topicId: [{id, score, parts: {match, found, niche, lasting, depth, hype}, why: [...], taste, seen, repeat}]},
     taste: {channels: [{name, effect, good, bad}], words: [...], lengths: [...]}}

The score is the prototype's, with these changes:

- `found` is the larger of the old search part and the channel's **focus**: for a linked channel, the share of its videos in the request whose title matches the topic (0 if it has fewer than 3).
- `match` is 1 for a title match, 0.35 for a snippet match, and 0.35 for an unmatched title on a linked channel with focus 0.5 or more. Otherwise the video is dropped.
- `tuning` replaces single weights or limits. `niche_views` moves the peak from 8,000 views. Values are clamped to sane ranges.
- Blocked channels and watched videos are left out. A followed channel adds 0.10 and the reason "from a channel you follow".
- **Sections** (`section: true` in `server/topics.json`) have a screen of their own. They can also be picked like any topic, and then their videos are in the feed too. With `by_channel`, a video belongs when its channel is linked, whatever its title says, and `avoid` lists words that keep a title or channel out. A section's own `tuning` wins over the user's; topics with different tuning go to the engine in separate requests.
- **Taste follows you.** The server gives a rating half its weight after 45 days, and never less than 0.2. Without a rating, a "would watch" or "would not" in a taste test counts 0.5, finished or saved 0.4, opened 0.2, all fading the same way, and on screen on 3 earlier days but never touched counts -0.1. So two or three videos of a new interest outweigh an old one. These numbers are set by hand. Tests stay fair: they rank without any of it.
- `repeat` takes 0.10 off for each better video of the same channel in that feed, so one channel can't fill the top of a topic. `score` has it taken off already.
- `seen` takes 0.08 off for each earlier day the feed had the video on screen, at most 0.80. Today never counts, so the order holds for the day. The server also sends started videos as `watched`.
- `taste` in the response lists the strongest learned effects, at most 12 of each, for the Your taste screen.

## HTTP API (`server/server.py`, 127.0.0.1 only)

The prototype's checks stay: Host must be 127.0.0.1 or localhost with the right port; Origin must be absent, a `chrome-extension://` one or the server's own; every change needs the header `X-Feed: 1`. Errors are `{error: "A sentence."}` with a fitting status. The server also serves the files in `app/` at `/`, with no directory listing and no path escape.

| Call | Body | Answer |
|---|---|---|
| `GET /api/state` | | `{version: 2, engine: "Blood"\|"Python", topics: [{id, name, group, custom, count, at}], settings, collector, actions, counts: {videos, channels}}` |
| `GET /api/feed?topics=a,b` | | `{feeds: {topicId: [card]}, at}` where card = video + `score, parts, why, taste, seen, repeat, usual`, and `inside: {substance, moment: {at, title} or null}` when it is known; n = 60 per topic |
| `GET /api/path?topic=` | | `{videos: [video + score, parts, topic]}`: what a learning path can be made of, at most 300 |
| `POST /api/path` | `{topic, path: {steps: [{name, videos: [id]}], out: [id]} \| null}` | `{ok}`. Keeps a learning path, or drops it |
| `GET /api/find?q=` | | `{videos: [video + topic], moments: [{video, at, title}]}`. Moments are chapters about the words |
| `GET /api/ask?topics=&words=&min=&max=` | | `{feeds: {topicId: [card]}, found: [card + topic], counts: {word: n}}`, see Ask |
| `GET /api/taste` | | `{taste, tuning, defaults, ratings: [{id, title, channel, good, topic}]}` |
| `POST /api/rate` | `{id, topic, good: true\|false\|null}` | `{ok}` |
| `POST /api/save`, `/api/started`, `/api/watched` | `{id, on}` | `{ok}`. Watched ends started |
| `POST /api/shown` | `{ids, at}` | `{ok}`. Cards that were on screen for a second |
| `POST /api/tonight` | `{night, picks: [{id, topic, reasons, catch}]}` | `{ok}`. One pick, or two when it was swapped |
| `POST /api/channel` | `{id, rule}` | `{ok}` |
| `POST /api/settings` | any of `{picks, length, tuning, onboarded}` | `{settings}` |
| `POST /api/topics` `{name}`, `DELETE /api/topics/<id>` | | `{topic}`, `{ok}` |
| `POST /api/collect` | `{topics}` | `{collector}` |
| `GET /api/export` | | everything personal, as a download |
| `POST /api/tastetest` | `{topic}` | `{id, topic, videos: [video without anything that tells the source]}` |
| `POST /api/tastetest/<id>` | `{answers: {videoId: true\|false}}` | `{result, overall}` |
| `GET /api/tastetest` | | `{overall, sessions: [...]}` |

`actions` is `{ratings: {id: good}, saved: [video + topic, newest first], started: [the same], watched: [id], channels: {channelId: {rule, name}}, paths: {topicId: {at, steps: [{name, videos: [video + topic]}], out: [id]}}, nights: [{night, picks: [video + topic, reasons, catch]}, newest first]}`.

## Tonight's record

One video a night, with the case for it. `app/tonight.js` chooses it and words the case from the feeds it already has, so it costs no request to YouTube and works the same in the demo. It happens when the Tonight screen is first opened that night.

- **A night** is a date like `2027-01-02` and lasts until 4 in the morning.
- **The pick** (`app/pick.js`) is never a later part of a series, and lasts 15 to 90 minutes, or the length the user chose. These two give way only when nothing else is left. Rated, saved, started and watched videos never count, nor do earlier picks.
- **Among the rest** the feed's score decides, with small numbers added by `judge()`: less for a demo or announcement, for a topic or channel that was just picked, and for a title like a recent one; more for a video that did better than its channel usually does (`usual` in the feed: the median views of a channel with 8 or more videos in the library).
- **Earlier nights teach it** which topics and lengths to prefer: liked, opened or saved counts for, swapped away, disliked or left alone counts against. The effect stays small, at most 0.10 for a topic and 0.05 for a length.
- **The case** is up to four true sentences made from `why`, `parts` and the video's numbers, personal ones first, and one catch. When a card has `inside.moment`, a chapter worth jumping to, the case names it. Add other evidence in `makeCase`.
- **The server keeps** the last 30 nights with the case as it was worded that night, because a video leaves the feeds once it is opened. The first pick of a night stands. It can be swapped once.

## Taste test

A blind comparison, to answer whether Deepcut beats YouTube's own order. The old evaluation could not, because Deepcut had picked every rated video.

- YouTube's side: the top 5 of the topic's search results in YouTube's order, taking one from each search in turn, with no Deepcut filter.
- Deepcut's side: the engine's top 5 from the same search results, without ratings, follows or tuning. On the hosted version, with the weights learned for everyone ([learning.md](learning.md)).
- The up to 10 videos are mixed and shown without source, score or reason. Videos already rated, watched or used in an earlier test are left out of both sides. A video on both sides counts for both.
- Result: how many of each five the person would watch. Overall: both rates, the difference, and a 95% bootstrap interval that resamples sessions, widened for the small number of sessions. Below 8 sessions it says that it is too early to tell. Never claim a winner when the interval includes 0.

## Ask

"45 minutes, funny, while I eat" gives three videos. There is no language model: `app/mood.js` reads the request with word lists, which also means that a pick can say exactly what it was picked for.

1. `understand()` turns the text into a wish: a length, moods, topics, other words, what to leave out, and new or older.
2. `questionFor()` picks the topics that can fit the moods. `GET /api/ask` (`server/ask.py`) ranks those topics, and the videos that have the words, with the same engine and the same ratings as the feed. Lengths are 0.6 to 1.25 times what was asked, so that there is a next best. Without a length, each topic's usual limits hold.
3. `choose()` scores each video by subject, mood, length and engine score, and takes the best three from different channels. A rare word counts for more than a common one, which is what `counts` is for, so "build a synth" is about synths. Several moods count half by their average and half by the weakest.

Honesty: a card only claims what is known, which is the topic, the channel's section and words in the title. What doesn't fit is said ("may not be funny", "doesn’t mention “india”"). When the library has nothing on a subject, the page says so before it offers the rest. A new mood is one entry in `MOODS`. Both `api` objects answer `ask()` alike, and all choosing is in `mood.js`, so the demo and the server pick the same. `ALIASES` holds other names for one thing, like World War Two. With children around, comedy and dark videos are left out, and the page says that it can't tell what is right for them.

## Learning paths

A path puts a topic's videos in an order to learn from. It uses what the library has and asks YouTube for nothing.

- **Steps are written by hand** for each built-in topic, in `app/path-steps.js`: a name, a line about it, and the words that put a title there. A new built-in topic needs steps too; `tests/path.test.js` checks that. A topic the user added gets three general steps.
- **`app/path.js` makes the path**, for the server and the demo alike. A video goes to the step with the longest matching words in its title. Each step takes two videos: the engine's score, without the preference for a small audience, then nearer to the level of the step, not too long, and from different channels. The level comes from words like "introduction" or "advanced" and from lecture numbers. A `level` from -1 to 1 on a video, for example from its transcript, wins over that guess.
- **A path stays as it is** once the user keeps it, opens a video or marks one as finished. New videos come in only through "Look for better videos", and watched or started ones always stay. Swapped videos are remembered in `out`.
- Progress is the list of watched videos, so a video finished in the feed counts here too.

## App

Screens: Feed, Tonight, Ask, Learn, Saved, Find, Topics, Your taste, Taste test. The app talks only to an `api` object with one method per call above. There are two: `app/api.js` (HTTP) and `app/api-demo.js` (the same answers from `engine.wasm`, a bundled `window.DEEPCUT_LIBRARY` and localStorage; no collecting). `app/index.html` is the one page for the extension, the local address and the demo. With the server off, the extension shows the last feed it saw, and says how to start the server.

### How it looks

A deep cut is a track that few people have heard, so each video is a record in its sleeve.

- **The record sticks out further the longer the video is**, up to 90 minutes. The taste test shows no record, because that would tell the length.
- **On Learn, each topic is a record**, and it sticks out further the more of its path is watched.
- **Every card is printed in the colour of its topic** (`inkOf` in `app/cards.js`), and so are a picked topic, a path's sleeve, and the top of the feed, of Tonight and of Ask, which take the colour of the first video. A section, like Comedy, has a colour of its own in the same way. Cards with white print are now and then the other way round, so that a feed on one topic isn't one block.
- **A whole screen is printed in one ink**, like a sleeve, and only records are black. The feed, Tonight, Ask and a path take the ink of their first video, Topics that of the last topic picked, and the other screens have one of their own (`INK_OF` in `app/alive.js`). In a dark theme it is a deep shade of the same ink (`--deep`). A card whose topic has the ink of the page is printed in the second colour of that ink (`--other`).
- **The record is the one big thing.** The first video is a record larger than its picture, which is pulled out of the sleeve before the arm comes down. Nothing else moves by itself when a screen opens.
- **Everything else moves because of what you do** (`app/alive.js`): records turn as the page scrolls, Good makes the record leap out and turn over its card, Save flies to Saved, Not for me drops off the page, picking a topic floods Topics with its ink, and another screen spreads from the button you pressed.
- **Nothing depends on movement.** With reduced motion nothing of it happens, and "Stop the records" at the bottom does the same for this browser.
- **Arriving:** a page that leads here can put an ink number in `sessionStorage` as `deepcut.arrive`. `app/arrive.js` covers the page in that colour before the first paint, and it opens like the hole of a record once the screen is drawn, after 4 seconds at most.
- **Round is for pressing, square is for looking at.** Buttons and handles are round like records, pictures are square like sleeves.
- **The first video has a Play button.** Good, Not for me and Save are icons on the other cards, with their names for screen readers (`app/icons.js`, drawn from Lucide).
- **Below 900 pixels, six places sit in a bar at the bottom** and the sections are a row above the videos (`#lanes`). From 900 to 1339 pixels the header has every other place and that row stays. Wider screens have all of them in the header.
- A video without a thumbnail gets a sleeve drawn from its id, so it always looks the same.
- **No emoji anywhere**, also not in titles from YouTube: `h()` and `say()` take them out (`noEmoji` in `app/store.js`).
- Besley is for names and titles, Archivo for everything else. Both are in `app/fonts/` (SIL Open Font License), because the extension and the demo load nothing from font sites.
