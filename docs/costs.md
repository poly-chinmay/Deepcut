# How Deepcut could pay its costs

A plan, not a decision. Today Deepcut costs nothing, because it runs on one Mac. The prices are from [deploy.md](deploy.md), of 2 January 2027. What people would pay and how many would is a guess, and marked as one.

## What stands in the way

[YouTube's terms](https://www.youtube.com/static?gl=NZ&template=terms) decide more here than prices do:

- They forbid to "access the Service using any automated means (such as robots, botnets or scrapers)" without written permission. That is how Deepcut finds new videos. It is already against the terms today, and a service that takes money for it is noticed sooner and has more to lose.
- They forbid to sell advertising or sponsorships on a page where YouTube's content "is the primary basis for such sales". That is Deepcut, so there can be no ads and no sponsors.

**So no money before this is solved.** There are two ways: written permission, or YouTube's official API, whose own rules also limit what may be shown and charged for. A lawyer should confirm either one. The owner decided against the API on 1 January 2027, so today the answer is that Deepcut stays free and small.

## Steps

| Step | A month | Who pays |
|---|---|---|
| **Demo** on one Mac, as now | $0 | Nobody |
| **Trial**, 10 to 20 people, one rented server and a mail service | $0 with student credit, otherwise about $10, see [trial.md](trial.md) | The credit, or you. Set an end: 3 months |
| **Small and free**, some hundred people, the same server or the next larger one | about $10 to $60 | You, or gifts. A gift gives nothing extra, so nobody buys access to videos |
| **Open to everyone**, in the cloud | $205 to $325 | Members, and only after the question above is answered |

## Would members cover it?

Guesses: a membership at $3 a month, of which about $2.30 is left after fees and tax, and 3 of 100 people who use it pay.

| | Members needed | People who use it |
|---|---|---|
| Smaller cloud setup, $205 | 90 | about 3,000 |
| With a second data center, $325 | 142 | about 4,700 |

That many people would have to come back every month. The trial shows whether they do, so nothing should be built for payment before it ends well.

Paying should buy what costs something, such as more topics of one's own or longer history. It should never buy a better place for a video, and the free version should stay good. Two promises on the privacy page close other doors: no ads, and no selling of data.

## When to stop

Decide it now, because later it is harder:

- after 3 months of trial, if fewer than 4 in 10 people still come back,
- when a month costs more than you set as the limit in `infra/terraform.tfvars`, twice in a row,
- at once, if YouTube asks for it.

Stopping means telling people 30 days before, so they can download their data, and then deleting everything.
