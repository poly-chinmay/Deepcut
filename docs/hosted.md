# Deepcut for many people

Deepcut runs in two ways from the same code. **Local** is the app on one Mac, as in [architecture.md](architecture.md): standard library, SQLite, no accounts. Nothing here may change how it behaves. **Hosted** is for many people: accounts, Postgres, several copies of the server behind a protected edge. It is complete and tested on one machine with `docker compose up`, and ready to deploy, but it isn't online, and nothing in this repository starts anything that costs money.

This file is the contract between the parts of the hosted version. If code and this file disagree, one of them is a bug.

## The path of a request

    browser
      | TLS 1.2+
    edge          anycast CDN and WAF: static files from cache, bad requests stopped, limits per address
      |           here: nginx with the OWASP Core Rule Set. In the cloud: CloudFront and AWS WAF
    load balancer layer 7, keeps connections open, sends requests only to copies that answer /readyz
      |
    api x N       hosted/app.py. Keeps nothing between requests, so any copy can answer any request
      |     \
      |      redis        counters for limits. Losing it loses no data
    pgbouncer     many short uses of few database connections
      |
    postgres      everything that must last. Row level security keeps people apart
      |
    worker x 1    hosted/worker.py. Takes jobs from the database, and is the only part that talks to YouTube

Three networks. `public`: the edge only. `private`: edge, api. `data`: api, worker, pgbouncer, postgres, redis, without a way out. The worker also has `outside`, the only way to YouTube. The api can reach neither the internet nor YouTube (mail goes through the worker).

## Rules for every part

- Python 3.13, FastAPI, psycopg 3, redis-py, pinned in `hosted/requirements.txt`. The local server stays on the standard library and never imports from `hosted/`. `hosted/` may import from `server/`.
- **No trust by place.** Being inside a network proves nothing. Every request to the api names a person through a session, every service signs in to the database with its own role, and a role can do only what its part needs.
- SQL has parameters for every value. Only names that are constants in our code may be put into SQL as text.
- Input is checked once, at the border, by a type with limits. What doesn't fit is refused with 400, never repaired.
- Nothing personal in logs: no email, no address of a person's computer in full, no titles of what was watched. Log the request id, the route, the status and the time taken.
- Secrets come from the environment or a file named by `<NAME>_FILE`, never from the repository. The service doesn't start without them. `compose.yaml` makes throwaway ones for this machine only.
- Errors are `{"error": "A sentence."}`. 401: sign in. 403: not allowed. 413: too large. 429 and 503 always carry `Retry-After` in seconds, and the app keeps the change and sends it again.
- Times are unix seconds, and a day is a UTC day.
- The rules about YouTube stay, and matter more here: one worker, one daily budget for everybody, a rest after a block, no proxies. More people never mean more requests. `COLLECT` is `off` unless someone turns it on, because collecting from cloud servers for many people is a bigger breach of YouTube's terms and is blocked sooner.

## Parts and who owns them

| Part | Files |
|---|---|
| **Base** | `hosted/app.py`, `config.py`, `db.py`, `library.py`, `api.py`, `migrate.py`, `legal.py`, `pages/`, `migrations/0*.sql`, `hosted/Dockerfile`, `compose.yaml`, `tests/hosted/conftest.py`, `test_base*.py`, this file |
| **Accounts and personal data** | `hosted/identity.py`, `hosted/accounts.py`, `migrations/1*.sql`, `app/account.js`, `app/account.css`, `docs/privacy.md`, `tests/hosted/test_accounts*.py` |
| **Edge and limits** | `edge/`, `hosted/limits.py`, retrying in `app/api.js` and `app/state.js`, `tests/hosted/test_limits*.py`, `tests/hosted/test_edge*.py` |
| **Jobs** | `hosted/jobs.py`, `hosted/worker.py`, `hosted/mail.py`, `migrations/2*.sql`, `tests/hosted/test_jobs*.py` |
| **Welcome and totals** | `hosted/about/`, `hosted/totals.py`, `migrations/3*.sql`, `welcome()` in `app/feed.js`, `tests/hosted/test_totals.py`, `tests/hosted/test_about.py` |
| **Cloud and load** | `infra/`, `load/`, `.github/workflows/hosted.yml`, `docs/deploy.md` |

Work on your own branch from `claude/project-thread-bmmypa`, and open the pull request against that branch. Need a change in another part's file? Make it small and name it in the pull request.

## What the parts promise each other

Each of these exists from the first day as a stub, so every part can start at once.

**Identity**, `hosted/identity.py`

    @dataclass(frozen=True)
    class Person: id: uuid.UUID; email: str; session: str       # session: its id, not its secret
    def person(request: Request) -> Person                       # FastAPI dependency. Raises Refused(401, ...)
    router: APIRouter                                            # everything under /api/account

Tests that aren't about signing in use `app.dependency_overrides[person]`. There is no switch that turns signing in off.

**Limits**, `hosted/limits.py`

    def limit(name: str) -> dependency                           # limit("read"), "change", "heavy", "sign_in", "collect", "topic"
    Counts per person when there is one (identity.known), otherwise per address. Raises TooMany(retry_after). With Redis gone, "sign_in" refuses and the others let through.
    "sign_in" counts the address and the `email` of the body, whether or not it has an account.
    def address(request) -> str                                  # from X-Deepcut-Address, which the edge writes over whatever the browser sent. IPv6 by /64
    def slots(name: str) -> dependency                           # how many "heavy" requests one copy works on at once. Full: Busy(retry_after) at once, no endless queue

**Jobs**, `hosted/jobs.py`

    def add(db, kind: str, payload: dict, key: str | None = None) -> bool    # inside the caller's transaction. False: one with this key already waits
    Raises Busy(retry_after) when too many wait.
    class Collector: def ask(self, topic_ids) -> dict; def status(self) -> dict      # the `collector` object of architecture.md, read from the database
    kinds: "mail" {to, template, values}, "collect" {topics}, "library" {batch, ...} (videos from the owner's computer), "sweep" {} (expired sessions and codes, finished jobs)

**What the worker needs from others**: `sweep_accounts() RETURNS bigint` in the database, by the accounts part. It deletes expired sessions and codes, and the worker may only call it. Mail has the templates `code_first` {code}, a welcome for an email without an account, and `code` {code} for everyone who comes back.

**Letters.** A template can have `hosted/letters/<name>.html`, which goes along with its plain text. Its pictures travel inside the mail. It has no links and loads nothing from the web, and a test holds it to that, because the privacy page says there are no trackers. So opens and clicks must also stay untracked at the mail service (Resend: the domain's settings, both off). The code is text and not a picture, so it is there when pictures are blocked. `node tools/letters/make.js` draws the pictures again.

More in [Jobs](#jobs).

**Database**, `hosted/db.py`

    class Database: def transaction(self, person: uuid.UUID | None = None)   # context manager, gives a psycopg connection
    Sets app.person for this transaction only, which is what row level security looks at, and what makes it safe behind pgbouncer.

**Library**, `hosted/library.py`: `Library(database, person_id)` has every method of `server/library.py`, for one person. `Library(database, None)` is the shared half, for the worker.

**Health**: `GET /healthz` (the process runs) and `GET /readyz` (it reaches the database), both without signing in. The edge doesn't pass them on.

## Data

**Shared**, about YouTube and nobody in particular: `videos`, `searches`, `hits`, `channels`, `links`, `inside`, `waiting`, `kv`, `shared_topics`.

**Personal**, each row with a `person` that refers to `people` with `ON DELETE CASCADE`, and row level security forced: `ratings`, `saved`, `watched`, `started`, `shown`, `rules`, `tests`, `personal_kv` (settings, nights, learning paths), `my_topics`.

**Accounts**: `people` (id, email, created_at, seen_at), and what the accounts part adds.

**Totals**, about everybody together: `weeks`, one row a week. No role but the owner reads it, and the worker may call `totals()`.

| Role | May |
|---|---|
| `deepcut_owner` | own the tables. Used only by `migrate.py` |
| `deepcut_api` | read the shared tables, add shared topics, read and change personal rows of the person the transaction names, use accounts, add jobs |
| `deepcut_worker` | read and change the shared tables, jobs and leases, and call `sweep_accounts()`. Not one personal or account table |

- **The worker never learns who wants what.** It gets topic ids. So ratings no longer influence what is collected, only what each person is shown. For the same reason the worker chooses the videos to look inside from a ranking without anyone's ratings.
- **A topic someone adds** goes to `shared_topics` under an id made from its name, without a link to the person, because two people with the same topic should cost YouTube's budget once. The link is in `my_topics`. At most 5 each. A topic that no one has opened for 30 days is no longer collected for (`wanted_at`).
- **Row level security is the wall**, not a filter in each query, so a forgotten filter shows nothing instead of everything. The service refuses to start if its role could get around it.
- **Deleting an account** deletes the row in `people`, and everything personal with it, in one transaction. Backups go after 15 days at most.

## Jobs

A job is a row in `jobs`, saved in the same transaction as what caused it, and deleted when it is done.

- **At least once.** A worker takes a job with `FOR UPDATE SKIP LOCKED`, for a limited time. If it dies, another one takes the job over, so doing one twice must do no harm. After 5 tries for a mail and 3 for the others it is kept as failed for 7 days. A mail keeps its `Message-ID` then.
- **Trying again** waits about 5, 15, 45 and 135 seconds for a mail, each a little different so that they don't all come back at once. A final no of the mail server ends it. A code that is 10 minutes old is not sent.
- **Full** is said at once: 9,000 mails, 940 requests for topics, 50 batches of videos and 10 sweeps may wait, then 503 with `Retry-After: 30`. Each kind has its own room, so people who ask for videos can't keep others from signing in.
- **A payload has an address and a code**, so the api can add one but not read one, it is deleted with the job, also when the job failed, and logs name only the kind of an error.
- **Any number of workers** may run and share the jobs. Only one collects: it holds a lease in the database, and every change it makes, also the note it leaves before it reads a page, checks that lease. So two at once during a release still have one budget and one rest.
- **Asking for topics** leaves one job for each topic, however many people ask. Here a click never shortens a wait, as it does locally after a lost connection.
- **The api sees the collector** through what the worker writes at least once a minute. After 5 minutes of silence it says that getting videos is paused.
- **To watch**: each worker logs `{"jobs_waiting", "oldest_job_s", "by_kind"}` once a minute, also when nothing waits. `python -m hosted.worker check` is its health check.

Settings of the worker: `DATABASE_URL`, `PUBLIC_ORIGIN`, `COLLECT` (`off`, or `on`), `MAIL_FROM`, and `SMTP_URL` with `SMTP_URL_PASSWORD`: `smtps://user@host:465`, or `smtp://user@host:587`, which sends nothing without STARTTLS.

## Where the videos come from

Not from a cloud server. The owner's own computer collects as it always did, and **sends its library here**: `server/send.py` there, `hosted/receive.py` here. So the hosted collector stays off, and nothing ever has to reach into that computer.

    owner's computer  --  POST /api/library, with its key  -->  api checks every entry  -->  job  -->  worker saves it
                      <--  GET /api/library: which batches are saved, and how many videos each topic still needs  --

- **Turn it on**: `python3 server/send.py https://deepcut.example` on that computer. It makes a key and says what to set here: `LIBRARY_FINGERPRINT`. This side never has the key itself. `python3 server/send.py off` stops it. Without an address nothing is sent.
- **Once an hour** it sends what is new or different since the last time. It knows that from a hash of each entry, so days without internet catch up by themselves. Only what is *saved* here counts as sent. If the library here is made anew, all is sent again.
- **Nothing personal**: videos, channels, searches and chapters of the topics that come with Deepcut. Never ratings, history, settings, or anything of topics that the owner added. Which topics were picked there can be guessed at most, because those get twice as many new videos.
- **Batches** are at most 18 kB and 1,000 values, so the edge's limits hold for them too. The firewall doesn't judge the words in them (rule 1004), because titles such as "SQL injection explained" are real. The api does: an entry with anything unexpected is refused, and its batch with it. The sender then halves the batch until only the odd entry is left out.
- **The same batch twice** changes nothing.
- **Who brought a video first** is in `videos.source`: `deepcut` (came with the release), `mac`, or later `people`, for those who will share what they see. Never which person.
- **How many are still needed**: 1,000 a day, spread over all topics, minus what `people` brought there as an average of the last 7 days. That computer lowers its own goal to the same share. A topic that wasn't picked there and needs none isn't collected for. Today nobody else brings any, so it stays 1,000. After 3 days without news it goes back to 1,000.
- **Every topic that comes with Deepcut gets new videos**, whoever picked it. The answer above names them all, always, so that computer learns nothing about what people here picked, however few they are. It shares its usual day among them: the same pages, the same 1,000 videos, and half as much for a topic that wasn't picked there. In a made-up run with 8 topics picked there, those and the three sections got about 47 new videos a day each, and the 20 others about 23.
- **Topics that people added** get none this way, and aren't sent to that computer: a name that someone typed can be private, and it would search YouTube for it. They show what the library already has: every video with all the words of the name in its title, channel or description, as `Library.about` finds them, and new ones as they come in.

## The API

The calls of architecture.md, unchanged, each needing a session. Differences: `state` has `account: {email}`; `collect` answers 202 and only leaves a job. Every change needs `X-Feed: 1` and, when the browser sends one, our own `Origin`. Under `/api/account`:

| Call | Body | Answer |
|---|---|---|
| `POST /api/account/code` | `{email}` | 202, always the same, whether the email is known or not |
| `POST /api/account/session` | `{email, code, agreed?}` | 201 `{account}`, and the cookie. Makes the account at the first sign-in. 409 `{error, needs: "terms", version}` when the code is right, but this person has yet to agree to `TERMS` of `hosted/legal.py`: the same call again with `agreed: version` goes on |
| `GET /api/account` | | `{email, created_at, agreed: {terms, at}, sessions: [{id, started_at, seen_at, device, current}]}` |
| `DELETE /api/account/session` | | `{ok}`: sign out here |
| `DELETE /api/account/sessions/<id>` | | `{ok}`: sign out there |
| `DELETE /api/account` | `{email}` typed again, and a sign-in younger than 10 minutes | `{ok}` |

**Signing in** is an emailed code of 8 digits: 10 minutes, one use, 5 tries, and only in the browser that asked for it (cookie `__Host-deepcut-code`), so a stranger can't use up someone's tries. No passwords, so there are none to steal. Passkeys can come later. **The session** is 32 random bytes in the cookie `__Host-deepcut` (Secure, HttpOnly, SameSite=Lax, Path=/). The database has only its SHA-256. It ends after 30 days without use and 90 days in any case, and is replaced at each sign-in.

`/about.html` says what Deepcut does and is open to everyone, like the legal pages. Its looks are in `/about/`.

**`/early`** is the early access page, open to everyone: `hosted/early.py`, `hosted/early/`, `migrations/500_early.sql`. `POST /api/early {email, topics, minutes, find, adult_and_agreed: true, site: "", answer}` answers 202 `{next: "code" | "wait"}`, which is about the day and says nothing about the email. After `code` a code is on its way, the browser has the cookie for it, and the page signs in right there. `EARLY_A_DAY` (0 unless set) is how many mails a day the page may cause. After that people wait, and the worker lets them in and writes to them as soon as there is room, the first one first, with at most half of the day's mails. With 0 they wait for `support let-in`. This mail is counted apart from the codes of `/api/account/code`, so a flood of forms never keeps someone with an account out. Each form also needs the answer to a puzzle from `GET /api/early/puzzle`, which costs the sender about a second of work and works once, within an hour (`hosted/early/robot.js`). `/early#invited` is the same way in for who has an invitation. It ends on one flat ink, whose number it leaves in `sessionStorage['deepcut.arrive']` for the app to open from. `POST` and `DELETE /api/account/helping` say whether someone's ratings may help tune the picks for everyone, and the first sign-in can say so with `helps: true`.

The Chrome extension stays with the local version.

## How many people come back

`docker compose exec worker python -m hosted.totals` shows how many people used Deepcut in each week that is over, how many were new, and how many of those came back 1, 4 and 12 weeks later. The database counts by itself whenever `people.seen_at` moves into a new week, so **`seen_at` may never go back**, or someone counts twice. Numbers are rounded to 5, and groups under 10 are hidden by the database, not by the program. [privacy.md](privacy.md) says what this means for people.

## Legal pages

`hosted/pages/` has the terms, privacy, cookies and copyright pages, served under `/legal/` without signing in. They are drafts for a lawyer to check, and what only the owner can decide is a marked blank. The service refuses to start at a public address while any page is a draft or has a blank. `legal.TERMS` is the version that people agree to. What the privacy page says has to stay true: whoever changes what is stored, for how long or who gets it changes the page too.

## Sizes to start with

| What | Value | Why |
|---|---|---|
| Request body | 20 kB, at the edge and in the api | as in the local server |
| `read` / `change` / `heavy` | 300 / 300 / 60 a minute and person | the app sends several calls for one screen |
| `sign_in` | 5 codes an hour and 15 a day for an email, 20 an hour for an address, and 300 an hour for everyone together (`CODES_AN_HOUR`, and `CODES_A_DAY`, which is 24 times as many unless set) | The last ones stop a flood from very many addresses, and raise an alarm. Only mails that go out count there, and during a trial by invitation strangers get none. A browser that signed in with the email before has 5 of its own outside the counts for the email and for everyone, so strangers can't keep someone out of their account. On a new device they still can, for as long as they go on |
| `early` | 40 an hour for an address, 500 a day for everyone together, and 5,000 on the list. Each also counts as a code for its email, and `EARLY_A_DAY` mails go out | a whole college can share one address |
| `collect` | 6 an hour and person | the budget is shared |
| `topic` | 10 a day and person | each added topic is collected for, for 30 days, also after it was deleted |
| Heavy requests at once | 4 in each copy, 2 more may wait for 2 seconds, and one person has 3 of these 6 at most | ranking uses a whole core |
| Found videos that are ranked for one request on Ask | 2,000, those that fit the words best | 8,800 took 6 seconds |
| Jobs waiting | 10,000, then 503 | |
| Database connections | 5 from each copy to pgbouncer, 20 from pgbouncer to Postgres | |
| Copies | 2 to 10, aiming at 60% of CPU | |

What the edge allows one address. Many people can share one, so this only stops floods:

| What | Value |
|---|---|
| The app's files | 50 a second, 200 at once |
| Calls under `/api` | 20 a second, 100 at once |
| `/api/account/code` and `/api/account/session` together | 20 a minute, 10 at once |
| Requests on their way | 60 |

## The edge

`edge/nginx.conf` ends TLS, caches the app's files, balances and limits. `edge/waf.conf` is the OWASP Core Rule Set at level 1.

- **The firewall is a second wall.** The api checks input and uses parameters whether or not the edge is there.
- **Where people write words, the words aren't judged:** the search, the request on Ask, a topic's name, the reasons of a pick, the steps of a path. Deepcut has videos about databases and shells, and "union select explained" is a good search. Without this about 1 in 700 real video titles was refused. In every other place the same text is refused.
- **Files are cached without their `?`** and without cookies, so they are one request to the api for everyone, and the page opens even when every copy is down.
- **A copy that dies** is skipped within about a second, and a new one is found within three. Free nginx sees only failed requests. Asking `/readyz` all the time is what the cloud's load balancer does.
- **A change is never sent to a second copy** by the edge. The app sends it again itself, which does no harm because each change says what should be true, not what to add.
- **Bots** are slowed by these limits, known attack tools are refused, and `robots.txt` asks the others to stay away. A bot that behaves like a person, from many addresses, isn't stopped here; in the cloud AWS WAF can add that.
- **The app waits:** after 429 or 503 it asks again by itself up to twice if the wait is 5 seconds or less. Otherwise it pauses for the time given, keeps what is on the page, and keeps changes in its outbox.

## Running it for people

[operations.md](operations.md): what to do when something is wrong, releases and going back, backups and putting them back, the support address, and a trial by invitation. `hosted/support.py` and `migrations/4*.sql` belong to it. Without `SIGN_UP=open` only invited people can make an account.

[learning.md](learning.md): what the ratings and taste tests of people who agreed change for everyone. `hosted/group.py` and `migrations/510_group.sql` belong to it.

## Phones and browsers

[browsers.md](browsers.md) says which browsers work, what is checked on every push in Chromium, Firefox and WebKit, and what a person still has to try on a real phone.

## Run it

    docker compose up --build --wait            # then open https://localhost:8443
    docker compose down -v                      # stop, and forget the database, passwords and certificates

Tests need a Postgres that they may fill and empty: `tests/hosted/conftest.py` has the two commands. `tests/hosted/test_base_library.py` runs the local library's own tests against Postgres, so both versions keep answering alike. `test_limits.py` also needs a Redis, `TEST_REDIS_URL`. `test_edge.py` needs only Docker: it starts the real edge in front of a made-up api.

On a network that looks into HTTPS, build first with its certificate and proxy: `docker build --network host --secret id=ca,src=ca.crt --build-arg HTTPS_PROXY -t deepcut -f hosted/Dockerfile .`, then `docker compose up --no-build`.
