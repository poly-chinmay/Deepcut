# Running Deepcut for people

What whoever runs the hosted version does, in the order they need it. The commands are for the setup of `compose.yaml` and were all tried there by `tests/hosted/test_ops.py`. [trial.md](trial.md) is the same on a rented server, and [deploy.md](deploy.md) in the cloud. Nothing here has run with real people yet.

## Something is wrong

1. **Did it begin with a release?** Go back first and look later: `ops/deploy.sh --back`. It takes about half a minute and loses no data.
2. **Is data wrong or gone?** Stop the damage with `docker compose stop edge`, then see "Put a backup back".
3. **Otherwise** look at the logs: `docker compose logs --since 15m api worker edge`. One line a request, with an id that also goes back to the browser as `X-Request-Id`. The api names the kind of a fault and its place.
4. **Could someone have seen what isn't theirs?** Stop the edge, keep the logs, and write down what you know and when you learned it. Under [rule 7 of India's DPDP Rules](https://dpdprules.org/rules/7), which is expected to apply from May 2027, the people concerned and the Data Protection Board have to be told without delay, and the Board gets the details within 72 hours. Do it also before then. Ask a lawyer the same day. Other countries have their own rules.

## Bring out a release, and go back

    docker build -t deepcut:2027-01-15 -f hosted/Dockerfile .
    ops/deploy.sh 2027-01-15
    ops/deploy.sh --back

New copies start beside the old ones, and the old ones stop only when every new one answers. A release that doesn't start changes nothing. While old copies stop, a few requests (in the tests about 1 in 150) get a 503 and the app sends them again by itself after 3 seconds. The cloud's load balancer takes a copy out before it stops, so there it shouldn't happen. Before a release, run the tests and make a backup.

**Images from others are pinned** by their fingerprint in `compose.yaml` and `hosted/Dockerfile`, so a changed one can't slip in. They also don't get fixes by themselves. Before each release, and at least once a month, look for known holes with a scanner such as Trivy, and pin newer images: `docker pull <image>`, then `docker images --digests`.

**The rule that makes going back safe: a release only adds to the database.** Dropping or renaming takes two releases: first nothing uses it, then it goes. A test checks the migrations for it. The edge's settings aren't in the image. They come from the folder `edge/`, so for them go back with git and `docker compose up -d --force-recreate edge`.

## Backups

    ops/backup.sh                                    # once a day, for example from cron
    ops/restore.sh backups/<file>.dump               # look at it beside the running database
    ops/restore.sh backups/<file>.dump --switch      # use it

- **A backup has people's emails in it**, and isn't encrypted by this script. Keep it on an encrypted disk, and a copy on another machine. In the cloud both happen by themselves.
- **They go after 7 days**, and so do copies elsewhere. Together that is 15 days at most for deleted data, as the privacy page says, because a copy of the disk also has the backups of the week before in it.
- **What is lost** is everything since the backup, so up to a day here, and about 5 minutes in the cloud.
- **Deleted accounts stay deleted.** The database keeps the bare ids of accounts that were deleted in the last 30 days, and a restore deletes those again. If the database itself is lost, the ids are in the api's logs: `--erased <file with those lines>`. Those that `support delete-account` deleted aren't there, so it prints the id, and you write it down for 7 days and add it to that file.
- **Who signed out stays signed out, and what was removed stays removed**, as long as the running database can still be read. If it is lost, nobody knows any more, so add `--sign-out`, which makes everybody sign in again, and repeat `support remove` for what your list has since the backup.
- **Try it once a month**, without `--switch`, and compare the two columns of numbers it prints. A backup nobody has put back is a hope.

In the test the database was destroyed and came back in about 15 seconds with every row the same, without the person who had left in between, and everyone else was still signed in.

## The support address

One address is enough, such as `help@`, and it must be read every working day. It stands in the legal pages. Answer in the order of this table.

| Someone writes | Do | At the latest |
|---|---|---|
| "I can see someone else's data", or a security hole | "Something is wrong", point 4. Thank them, and don't ask them to test further | The same day |
| A copyright notice | Check that it has what the copyright page asks for. Then `support remove <address of the video or channel>`. Say that it is done | 2 working days |
| "Leave my channel out", from its owner | The same command, no formal notice needed | 2 working days |
| A removal was a mistake | Tell both sides what you decide, then `support allow <id>`. After a formal US notice there are waiting times, so ask a lawyer | 10 working days |
| "Delete my account" | They can do it themselves under Your account. If they can't get in: only if the mail comes from the address of the account, ask once "Shall I delete it? This can't be undone", and after a yes `support delete-account <email>` | 7 days |
| "What do you know about me?" | Your account, Download everything. If they can't get in, help them sign in. Never send data by mail | 30 days |
| "No code arrives" | Ask for the spam folder and the exact address. Look for failed mail: `docker compose logs worker \| grep '"kind": "mail"'` | 2 working days |
| A child has an account | `support delete-account <email>` | The same day |
| The police or a court | Give nothing yet. Ask a lawyer | The same day |

`support` is short for `docker compose run --rm migrate python -m hosted.support`. It also has `invite`, `uninvite` and `erase-again`. `sign-out everyone` ends every session, for when someone may have got hold of some. In the cloud it is `infra/support.sh <region>`. A video or channel that was removed stays out: the database itself refuses it, also when the collector finds it again.

**Keep a list** outside Deepcut of copyright notices, what was done and when. Delete the other mails after a year.

Three answers to start from:

> Thank you for writing. I have removed [video or channel] for everyone on Deepcut, and it won't come back. Deepcut only links to YouTube, so the video itself is still there. To have it taken down, please write to YouTube.

> You asked me to delete your account. That removes your topics, ratings, lists and sign-ins at once, and can't be undone. Shall I do it? Please answer from this address.

> Your account is deleted. The last backup with your data is gone in 15 days at most. Nothing else is left but the names of topics you added, without any link to you.

## A trial with 10 to 20 people

Only invited people can make an account unless `SIGN_UP=open` is set. (`compose.yaml` sets it on this machine.) Someone else gets no mail. The page tells everyone "Deepcut is only open to invited people for now. If you are one, a code is on its way", so nobody can find out who is invited.

    support invite ann@example.com bob@example.com

**People who asked at `/early`** get a code at once, `EARLY_A_DAY` mails a day. Later ones are written to by themselves when there is room. With 0 everyone waits. `support early` shows them, with what they like, `support let-in 5` lets in the first five and writes to them, and `support let-in ann@example.com` one of them. At most 30 a day. `support forget <email>` takes someone off the list. After putting a backup back, do that again for who left since.

Deepcut doesn't write to them. You do, and you ask them before you put their address in. An invitation goes when it is used, and after 60 days.

**Before the first invitation:** the legal pages are final, the support address is read, the alarms reach a phone, a backup was put back once, and the security check has no open serious finding.

**Who:** people who already watch long videos, on different devices: at least three iPhones, three Android phones, one Firefox, and one person who uses a screen reader. Not only friends, because friends are kind.

| When | What |
|---|---|
| Day 1 | 3 people. Watch each make an account and find one video, without helping. Fix what stopped them |
| Day 3 | The others |
| Days 3 to 14 | Change little. Read the logs each morning |
| Day 7 and 14 | Ask each: What did you watch because of Deepcut? What annoyed you? What would you miss? |
| Day 15 | Decide |

**Open to everyone if, after two weeks:**

- at least 8 of 20 used it in the second week without being reminded (4 of 10 for a small group),
- at least half can name a video they were glad to find,
- nobody saw another person's data, and nothing was lost,
- fewer than 1 in 100 requests failed,
- everybody got their code within a minute.

If people don't come back, more people won't change that. Then the ranking is the work to do. These numbers are a judgement made beforehand, so that nobody moves them afterwards. `python -m hosted.totals` hides groups under 10, so with so few people ask them instead.

**Tell them** that it is a trial, that it may be closed, and that they can take their data with them.
