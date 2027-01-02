# What the hosted Deepcut knows about people

This is for whoever runs or reads the hosted version. The local version has no accounts and keeps everything in one file on the person's own computer. The hosted version isn't online, so today this describes code and not a running service. A lawyer hasn't read it, and before real people use Deepcut, one should.

## What is kept, why, and for how long

| What | Why | How long |
|---|---|---|
| Email | To sign in. It is used for codes, and once for "you're in" after asking for early access | Until the account is deleted |
| When the account was made and last used | To show it, and to count how many people come back | Until the account is deleted |
| The version of the terms agreed to, and when | To show that someone agreed | Until the account is deleted |
| Topics, settings, ratings, saved, started and watched videos, followed and hidden channels, nights, learning paths, taste tests | To choose videos and continue where one was | Until the person removes it or deletes the account |
| Which videos were shown, by day | So the feed moves on | 30 days, removed while using Deepcut |
| Sessions: start, last use, and a device such as "Chrome on Mac" | So people see where they are signed in | 30 days without use, 90 days in any case, or until signed out |
| A code to sign in, as a slow hash, without the email it is for | To check the code | 10 minutes, then the hourly sweep removes it |
| The mail that carries the code: the email and the code. Its pictures are inside it, so nobody learns whether it was opened | To send it | Until it is sent, or 10 minutes |
| A topic that someone added, in lower case, **without who added it** | So two people with the same topic cost YouTube one request | Stays after the account is deleted |
| How many people used Deepcut in a week, how many joined, and how many of those came back 1, 4 and 12 weeks later. **Totals only** | To know whether Deepcut is worth coming back to | Stays, because it says nothing about anyone |
| Counters for an account, an address on the internet and an email, scrambled | To stop attacks and overload | Two days at most |
| During a trial: the email of someone who is invited and has no account yet | So that they can make one | Until they do, 60 days at most |
| From the early access page: email, topics, minutes, the video they named, and when | To let them in and have their topics ready. Shown by `support early` | Until they make an account, then with the account (`personal_kv`, `early`). 180 days at most otherwise, or until `support forget` |
| Since when someone's ratings may help tune the picks (`people.helps_since`) | To use nobody else's | Until they stop it or delete the account |
| The bare id of a deleted account, a random number that leads to nobody | So that a backup that is put back doesn't bring the account back | 30 days in the database, and as long as the logs there |
| Backups | To repair a broken database | 7 days each. 15 at most until deleted data is gone from all of them, see below |

The added topic is the only thing someone typed that stays. So a topic's name shouldn't say who someone is.

**Not kept:** passwords (there are none), names, IP addresses beside an account, the full description that a browser gives of itself, what someone searched for or asked, and anything for advertising. No outside service counts visitors, and which weeks someone came isn't kept either, only the last time.

## Who sees it

- **Other people: nobody.** The database itself shows each request only the rows of the person who is signed in (row level security), so a mistake in one query shows nothing instead of everything.
- **The worker** talks to YouTube and sends mail. It can't read accounts or anything personal. It gets topic ids, and the address and code of one mail at a time.
- **The mail service** sees the email and the code. None is chosen yet.
- **YouTube** never hears from Deepcut's server about a person. But pictures come straight from `i.ytimg.com`, and videos open on YouTube, so there Google sees the person's browser, as on any page with a YouTube picture.
- **Logs** have the request id, the route, the status, the time taken and, at the edge, the internet address without its last part. No email, no search words, no video.
- **Whoever runs the database as its owner** can read it. That is true for every service like this that isn't encrypted end to end.

## Ratings that help everyone

Off unless someone ticks it when they make their account, or turns it on under Your account. Turning it off is one press, and the next learning leaves that person out, as after deleting the account. What was learned stays: a few numbers from at least 10 people together. Only ratings and taste test answers are used, also earlier ones, and results are shown only for topics and channels that at least 5 people answered about. **Whatever tunes the ranking on people's ratings may read only those with `people.helps_since`**. That is `hosted/group.py`, run by hand with the owner's access, and the database itself leaves out everybody else ([learning.md](learning.md)). The api and the worker can't.

## The early access list

`/early` is open to strangers, so the answer says only whether there is still mail for today, never whether or not an email is on the list, invited or has an account. The first answer for an email stays. Anyone can type someone else's email there, so that person can get a code they didn't ask for, at most 5 an hour and 15 a day, as on the sign-in page. Their agreement to the terms and their yes to using ratings count only together with the right code, which shows that the email is theirs, and until then no yes is kept.

## Counting who comes back

`hosted/migrations/300_totals.sql` keeps one row for each week, with six columns: the week and five totals. The database adds to them itself when someone's last use moves into a new week, so each person counts at most once a week, and no list of visits exists. Counting needs no cookie and nothing new about a person.

- **Nobody reads the exact totals** except the database's owner, who can read everything anyway. The api can't read them at all. The worker can ask for `totals()`, which gives only weeks that are over, rounded to 5, and nothing for fewer than 10 people. A week without anyone looks the same as a week with nine.
- **To see them:** `docker compose exec worker python -m hosted.totals`. There is no page for it, so there is none to break into.
- **What it doesn't say:** a tab left open in sight counts as use. Someone who deletes their account stays in the totals of the weeks before.

## What people can do themselves

Everything is on the Account screen.

- **See and take along:** "Download everything Deepcut knows about you" gives one JSON file. The only thing left out is an unfinished taste test, because it would tell the answers. Finish it, and it is in there.
- **Sign out** here, on one other device, or everywhere else. It works at once. Signing out here also clears what this browser remembered.
- **Delete the account.** It needs a sign-in younger than 10 minutes and the email typed again, so an unlocked computer isn't enough. Everything goes in one transaction. Backups follow after 15 days at most: 7 for the one on the server, and 7 more for a copy of the disk that has it in it, and putting one back deletes the accounts again that were deleted since ([operations.md](operations.md)).

## How signing in is protected

- The code has 8 digits, works once, for 10 minutes, 5 tries, and **only in the browser that asked for it**. So a stranger can't guess at someone's code, or use up its tries.
- The session is 32 random bytes in the cookie `__Host-deepcut`, which scripts can't read and other sites can't make a browser use for a change. The database has only its SHA-256, so a stolen copy of the database opens no account.
- A new account is made only after a right code **and** an agreement to the terms. Before that, nothing is kept beyond the code. When the terms change, people agree again at their next sign-in, so at most 90 days later. Someone who is signed in and only proves who they are to delete the account isn't asked.
- The answer to "send me a code" is the same whether or not the email has an account.
- When someone else signs in to the same browser, everything the last person left there is removed first.

**What this doesn't stop:** whoever can read someone's email can sign in as them. And someone can be talked into reading a code to a stranger who asked for it. Passkeys would stop both, and can be added beside the codes.

## Cookies

Three, all for signing in: `__Host-deepcut` (up to 90 days), `__Host-deepcut-code` (10 minutes) and `__Host-deepcut-known` (a year). The last one stays after signing out. It is a random number with a seal over it and the email, so it shows that this browser signed in with this email before, and the email can't be read from it. Nothing about it is stored on the server. The browser's own storage has the email, a copy of the last feed and of changes that aren't sent yet, and for someone new whether the welcome is still open, and how many taste tests someone finished and whether they said no to more. While a code is on its way, the tab keeps the email and the answers from the early access page, for 10 minutes or until it is closed.
