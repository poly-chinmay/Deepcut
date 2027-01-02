# How much Deepcut can take

`run.py` starts the hosted api on this computer, behind nginx and pgbouncer like in the cloud, with the 10,549 videos that come with Deepcut, and sends visits with k6. Each copy gets one processor core of its own, like one container in the cloud.

A **visit** is what one person does: open the app, get a feed of 8 topics ranked for them out of everything, sometimes search or ask, open a video, rate it, save it. That is about 5 requests in 2 to 6 seconds, one of them a whole ranking. 200 people take turns, each with 60 ratings, 40 watched videos and a week of history. They are signed in with real sessions, and all limits of the release are on.

## Measured on 2 January 2027

Intel Xeon at 2.3 GHz, 4 cores, 16 GB, Linux, Python 3.13, Postgres 16, with `hosted/` as of commit 4096230. Postgres, pgbouncer, Redis, nginx and k6 shared the cores that the copies didn't use. 30 seconds for each line. All numbers are in `results/`.

| Copies | Visits a second | Requests a second | Feed, median | Feed, 95% under | CPU of each copy | Told to wait | Wrong answers |
|---|---|---|---|---|---|---|---|
| 1 | 4 | 21 | 135 ms | 172 ms | 51% | 0 | 0 |
| 1 | 6 | 32 | 139 ms | 232 ms | 78% | 0 | 0 |
| 1 | 7 | 36 | 156 ms | 338 ms | 86% | 0 | 0 |
| **1** | **24** | 66 | 838 ms | 1,112 ms | 99% | 553 | 0 |
| 2 | 8 | 42 | 124 ms | 162 ms | 47% | 0 | 0 |
| 2 | 12 | 61 | 125 ms | 173 ms | 66% | 0 | 0 |
| 2 | 14 | 69 | 163 ms | 232 ms | 81% | 0 | 0 |
| **2** | **48** | 128 | 827 ms | 1,056 ms | 98% | 1,050 | 0 |

- **Two copies take twice as much as one**: 14 visits a second instead of 7. So nothing they share, such as the database, was the limit yet.
- **More than three times too much doesn't break it** (the bold lines). Who gets a feed gets it in about a second, the others get a 503 with `Retry-After` at once, and no answer was wrong. Before the limit on rankings at once was built, the same feed took 4.8 seconds (median) at only 12 visits a second on one copy, and would have gone on growing.
- At the 60% CPU that scaling aims at, a copy takes about 5 visits a second.

What this doesn't say: nothing was measured in the cloud, over the internet or through the firewall, and no more than two copies were. The cloud's processors differ, so measure there before promising anything.

## Run it

Needs Linux, nginx, pgbouncer, redis-server, [k6](https://k6.io), `engine/build.sh native`, `pip install -r hosted/requirements.txt`, and a Postgres that may be filled and emptied:

    docker run -d --name deepcut-test -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 --cpuset-cpus 2,3 postgres:17-alpine
    export TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/postgres
    python load/run.py --copies 1 --rates 4,5,6,7,24 --seconds 30 --out load/results
    python load/run.py --copies 2 --rates 8,10,12,14,48 --seconds 30 --out load/results

Use the computer for nothing else meanwhile. It makes a database of its own and deletes it afterwards. Never aim it at someone else's server.
