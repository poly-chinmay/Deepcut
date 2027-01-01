# From prototype to public product

**Status: proposal, not agreed yet.**

Written 2027-01-01. Policies and limits were read that day and can change.

## The short version

Deepcut can become a free Chrome extension that anyone installs in one click, with no server on their computer and no account. Two parts of the prototype have to change first:

1. **Scraping has to go.** YouTube's terms ban it, and YouTube stopped answering the prototype after about 40 searches in a row. The public version uses YouTube's official API instead.
2. **The score has to go, or get YouTube's permission.** The API rules also ban "a score that factors in likes, total views, or any other API Data". Deepcut's ranking is such a score. The public version uses filters that people can see and change, such as "under 100,000 views" and "over 20 minutes".

Blood stays, in a bigger role than now: it runs inside the extension and picks the videos.

## What changes

| Part | Prototype | Public version |
|---|---|---|
| Getting videos | Each user's computer scrapes YouTube | One scheduled job calls the official API for everyone |
| Choosing videos | A score from six parts, plus taste | Visible filters, a sort order the user picks, hidden and saved videos |
| Setup | Developer mode, Python and a terminal | One click in the Chrome Web Store |
| Blood | Optional page reader on the server | Filtering and sorting in the extension, as WebAssembly |
| Custom topics | Searched at once | Requested by users, added by us |
| User data | Files on the user's computer | The browser's own storage, never sent to us |

```mermaid
flowchart LR
  yt["YouTube Data API"] --> job["Scheduled job<br>holds the API key"]
  job --> list["Video list per topic<br>on a static host"]
  list --> ext["Chrome extension"]
  ext --> blood["Blood module<br>filters and sorts"]
  blood --> tab["New tab"]
  tab -->|"click"| watch["YouTube"]
  own["Topics, saves, hides<br>kept in the browser"] --> blood
```

## Why one shared list works

The API gives a new project 100 searches a day, plus 10,000 units for other calls. That is far too little if every user searches. With a shared list, the number of topics sets the cost, and the number of users does not matter.

- The 28 built-in topics have 117 searches, so a full refresh takes two days.
- Looking up length and views costs 1 unit per call, for up to 50 videos. Even 5,000 videos a day is about 100 units.
- Once good channels are known, listing their new uploads also costs 1 unit per call, so most updates can skip search.

More searches need a compliance audit by YouTube. Google gives no time for an answer, so the launch must not depend on one.

## Where Blood fits

Blood describes itself as "early pre-alpha", with no backward compatibility before 1.0. It says not to use its cryptography and TLS in production. So Blood should do the computing, and not the networking.

- **Use it for** filtering, sorting and removing repeats, inside the extension. The browser keeps this code in a sandbox, and it works with no connection of its own.
- **Don't use it for** calls to YouTube, a public web server, or anything with keys. Chrome and the scheduled job handle those.
- **Pin the version.** Build with one exact Blood release in CI, and update on purpose.
- **Keep a JavaScript version** of the same function for tests and as a fallback. The two must give the same answer.

I tested this. A small Blood function ran in a real new tab page in Chromium, picked the same 496 of 1,246 videos as JavaScript did, and took 3.5 ms. It is 26 KB compressed. That shows it works; it was one run on Linux, and plain JavaScript would also be fast enough. The reason to use Blood here is the project itself, not speed the user will feel.

## The steps

### 1. Publish the prototype

Put the current version in a private GitHub repository, labelled as a personal prototype. The public product then grows in the same repository, and the scraper never goes into a Chrome Web Store release.

Before making the repository public, remove the saved video lists, also from its history, because they are scraped data.

### 2. Build the official version

Claude can do nearly all of this, and most of it before an API key exists, using made-up API answers.

- Write the scheduled job that fetches, checks and publishes the lists.
- Move filtering and sorting to Blood in the extension, and remove the local server.
- Replace the score, its explanation and the saved scraped videos.
- Move topics, saved and hidden videos to browser storage.
- Add a first-run page with the privacy policy, which users must accept, and credit to YouTube.
- Test it in CI, with one test that fails if scraping code gets into the release.

**may's part:** create a Google Cloud project, turn on YouTube Data API v3, and save the key as a GitHub secret. Never paste it in a chat or a file.

**Done when** a clean Chrome profile shows a fresh feed without Python installed.

### 3. Ask YouTube

Send YouTube a short description of the product and ask two things: whether visible filters over a shared list are fine, and whether any form of the original score could be allowed. YouTube does allow scores for approved analytics tools, but Deepcut is not one, so expect a no.

**Done when** the question is sent. Waiting for the answer should not stop step 4.

### 4. Test with 10 people

Give a private build to about 10 people who watch long talks and lectures. Use it for two weeks. Ask each of them at the start, after one week and at the end.

Show half of each feed from Deepcut's filters and half from YouTube's own order, without saying which is which, and compare what people save. The earlier test, with 50 ratings from one person, could not show that Deepcut beats YouTube's order.

**Go on when** at least 5 of 10 still use it in the second week, and they save more from Deepcut's half. These limits are my suggestion. If they are missed, fix the picks before launching.

Ask too whether people want it as their new tab. Replacing that page is a lot to ask, and a toolbar button may suit more people.

### 5. Launch on the Chrome Web Store

- Register a developer account, with a one-time fee and 2-step verification.
- Write the listing, screenshots and privacy answers. Say plainly that it changes the new tab page.
- Check the name. One quick search found no Chrome extension called exactly Deepcut, but it found a DeepCutsArchive Clipper. That is not a trademark check.
- Publish as unlisted, install it from the store on Windows and macOS, then make it public.

**Done when** a stranger can install it from a link and get a feed in under a minute.

### 6. Run it

- Get an alert when the job fails or a list is more than three days old. The extension keeps showing the last list, for at most 30 days.
- Add topics people ask for, while searches remain.
- Apply for the audit when topics, not users, use up the daily searches.
- Keep it free. YouTube's rules don't allow charging for what YouTube offers free, so any paid idea needs its own check first.

## Rules to build in from the start

| Rule | What we do |
|---|---|
| API data must be refreshed or deleted within 30 days | Refresh every list, drop videos that are gone, and never commit lists to Git, because Git keeps old copies |
| One API project per product | Keep one project and one key, and never add more to get more searches |
| An app must add real value over YouTube | Lead with topic choice and filters for small, long videos |
| Titles and thumbnails stay unchanged | Show them as they come, and open videos on YouTube |
| Users must accept a privacy policy | Ask on first run, and link Google's policy too |
| Store extensions can't run code from elsewhere | Ship the Blood module inside the extension, and download only data |

## What could stop this

| Risk | How likely | What we do |
|---|---|---|
| YouTube says filters are also not allowed | Possible; the rule on scores is strict and this is my reading, not legal advice | Fall back to hand-picked channels and YouTube's own order |
| Picks feel worse without the score | Likely at first | Test in step 4; sorting by fewest views came close to the score in the small earlier test |
| A Blood update breaks the build | Likely | Pinned version, and the JavaScript fallback |
| Few people want it | Unknown | Find out with 10 people before launching |
| The store rejects it | Possible | One clear purpose, no scraping and few permissions |

## Costs

The API has no charge within its limits. The job and the lists are small enough to try on free hosting. The store charges a one-time fee; Google's page does not state the amount, and it was $5 when it was introduced. A domain is optional.

## Sources

- [YouTube API developer policies](https://developers.google.com/youtube/terms/developer-policies): scraping, scores (III.E.4.h), storage, privacy
- [YouTube's guide to those policies](https://developers.google.com/youtube/terms/developer-policies-guide) and [the exception for analytics tools](https://developers.google.com/youtube/terms/derived-metrics-policy)
- [API limits](https://developers.google.com/youtube/v3/determine_quota_cost) and [asking for more](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits?hl=en)
- [YouTube's terms of service](https://www.youtube.com/static?gl=GB&template=terms)
- [Chrome Web Store policies](https://developer.chrome.com/docs/webstore/program-policies/policies), [registration](https://developer.chrome.com/docs/webstore/register) and [the $5 fee, reported in 2010](https://www.computerworld.com/article/2515275/google-makes-chrome-devs-dig-into-pockets.html)
- [Blood](https://github.com/anomalyco/blood) and its [build targets](https://github.com/anomalyco/blood/blob/HEAD/docs/targets.md)
