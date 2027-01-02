# Learning from a group

How the ratings and taste tests of a small group make the hosted Deepcut better, for each person and for everyone.

**For each person** nothing is new: ratings, taste test answers, follows and habits already move someone's own feed from the first one on ([architecture.md](architecture.md)). That happens for everybody, and it stays theirs.

**For everyone** there is `hosted/group.py`. It uses only ratings and taste test answers, only of people who agreed to it, and it does two things: it shows where the picks fail, and it can move the six weights of the score (match, found, niche, lasting, depth, hype), which were set by hand.

It trains no model. 20 to 30 people are far too few for that, and enough for this.

## Using it

    deepcut learn report        where the picks fail: topics, channels, and kinds of video
    deepcut learn check         would other weights be better? Changes nothing
    deepcut learn use           the same, and if they are clearly better, they count for everyone from now on
    deepcut learn back          takes the last change back

On one's own machine: `docker compose run --rm migrate python -m hosted.group report`.

Check about once a week at most, and not again and again until it says yes. Each look is another chance to be fooled by luck.

## What to ask of people

**Four taste tests of different topics and about 15 ratings each** are enough to find a large mistake most of the time. Twice as much finds it almost always. Taste tests are worth more than ratings, because they also show videos that Deepcut would not have picked, so they can show what it misses. The app asks for them above the feed after 3 ratings, until four are done or someone says no. 10 liked and disliked pairs within topics are the least with which someone counts.

## When the weights change

- At least 10 people have enough answers.
- The new weights also do better **for people they were not learned from**: each group of people is left out in turn, and the weights learned from the others are tried on them. The gain has to be at least 2 points, and more than chance explains (95% interval over people).
- Nobody counts for more than most people do, however much they rate.
- The weights stay near today's unless the answers speak against that, and within the same limits as the sliders in Your taste. What someone set there for themselves still counts for them.
- **A person says yes.** Nothing changes by itself. Once anybody can make an account, one person can make several and answer in all of them, and no number here would show it. So look at how many people there are, and whether that fits whom you know.
- Taste tests are made with the weights for everyone and nobody's own taste, and each remembers which weights. The report compares Deepcut with YouTube only on tests of the weights in use, so a change starts that comparison again at zero.

## Who sees what

- **Only people who agreed.** It is off until someone turns it on, and can be turned off again. The next run is then without them, as it is after someone deletes their account. Weights already in use stay: six numbers from at least 10 people together.
- **Who can run it:** whoever has the owner's access to the database. The api and the worker can't. Each run gives people another made-up name, and the program never sees an email. The database leaves out everybody who didn't agree, whatever the program asks (`hosted/migrations/510_group.sql`).
- **The report says nothing about fewer than 5 people.** It is meant for whoever runs Deepcut, not for publishing: with 25 people who know each other, a small number can still be telling.

## What is known about it

Tried on made-up groups of 25 people, with the real library, where the right answer is known. Each made-up person had weights of their own, favourite channels, and a good deal of chance in every answer.

| What the group really likes | Each person: 4 tests, 15 ratings | 8 tests, 30 ratings |
|---|---|---|
| Just what today's weights say | changed 0 of 12 times | 0 of 12 |
| Nothing that the score measures | 0 of 12 | 0 of 12 |
| Popular videos as much as small ones | 9 of 12 | 12 of 12 |
| Short videos more than long ones | 12 of 12 | 12 of 12 |

When it changed something, the new top 10 closed about two thirds to four fifths of the gap to the best possible weights. Smaller mistakes are found less often. In an earlier round of 20 runs each, with a looser limit on what one person counts for, a group that disliked hype and older videos changed the weights 15 of 40 times, and a group without any reason to change them 1 of 80 times. So a change without a reason is rare, not impossible.

**Made-up people show that the method works, not that real people will like the picks more.** That only shows in their answers.

## What it doesn't do yet

It doesn't push single videos or channels up or down because the group liked them. The report names them, and a person decides. That could come later: in taste tests of the same topic, people see mostly the same videos, so there can be enough answers.
