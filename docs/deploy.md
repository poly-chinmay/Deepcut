# Putting Deepcut online

Everything for this is ready and nothing of it has been done. `infra/` describes the hosted Deepcut of [hosted.md](hosted.md) on AWS, in Terraform. It has been validated, linted, scanned and tested against a pretend AWS, but never applied to a real account, so expect to fix a few things on the first day. Nothing in this repository starts anything that costs money by itself.

[operations.md](operations.md) has the order of steps when something goes wrong, tried out on one machine. This file has what is different in the cloud.

## What it looks like

    browser
      |  HTTPS, HTTP/3
    CloudFront + AWS WAF          the only thing the internet can reach
      |  VPC origin, TLS. The balancer has no public address
    ALB (layer 7)                 private subnets. Sends each request to the copy with the least to do
      |
    api x 2 to 10                 private subnets, no way out. Fargate, grows at 60% CPU
      |            \
    NLB (layer 4)   Valkey        data subnets, no way out. Counters for limits
      |
    pgbouncer x 2                 data subnets
      |
    RDS Postgres                  data subnets, second one on standby
    worker x 1                    outside subnets: a way out through a NAT gateway, none in

| Asked for | How | Where |
|---|---|---|
| Edge protection and WAF | AWS WAF in front of everything: bad addresses, the Common, Known Bad Inputs and SQL rules, sizes, methods. Same exceptions for what people write as `edge/waf.conf` | `infra/edge.tf` |
| Rate limits and bots | Per address at the edge, per person in the api. Amazon's bot rules with `bot_control = true` ($10 a month more) | `infra/edge.tf`, `hosted/limits.py` |
| Zero trust, sessions | Each part signs in with its own database role, checks whom it talks to (`verify-full`), and gets only its own secrets. People have sessions that can be ended | `infra/services.tf`, `hosted/accounts.py` |
| Encryption everywhere | TLS on every step, also inside the network. Stored data, logs, secrets and images with our own KMS key | `infra/secrets.tf` |
| Input and parameterized queries | Checked by type at the border, values never in SQL | `hosted/api.py`, `hosted/library.py` |
| Network segmentation | Four kinds of subnets and a table of who may talk to whom. All else is closed | `infra/network.tf` |
| Anycast and edge caching | Route 53 answers from anycast addresses. CloudFront sends each person to a near edge mainly through DNS; fixed anycast addresses are a product of its own, which Deepcut doesn't need. The app's files come from the edge's cache, answers for a person never do | `infra/edge.tf` |
| Layer 4 and layer 7 balancing | ALB for HTTP, NLB for the database protocol | `infra/balancers.tf` |
| Pooling and keep-alive | pgbouncer. Each side of a kept connection waits longer than the one that uses it: 60, 65, 75 seconds | `infra/balancers.tf`, `hosted/pgbouncer.ini` |
| Stateless auto-scaling | Copies keep nothing. 2 to 10 | `infra/services.tf` |
| Async work and backpressure | Jobs in the database, one worker. A copy that is full says "try again" at once instead of letting everyone wait | `hosted/jobs.py`, `hosted/limits.py` |

## What it costs

Worked out on 2 January 2027 from AWS's price lists for us-east-1, without tax, free tiers of new accounts, or traffic. 730 hours a month.

| A month | Survives the loss of a data center | Smaller |
|---|---|---|
| api, 1 vCPU and 2 GB each | 2 copies, $72 | 1 copy, $36 |
| worker, pgbouncer | $29 | $20 |
| Postgres with 20 GB | db.t4g.small twice, $52 | db.t4g.micro once, $14 |
| Valkey | $19 | $9 |
| Two load balancers | $33 | $33 |
| Ways to AWS's own services without the internet | $58 | $29 |
| NAT gateway and its address | $37 | $37 |
| WAF | $17 | $17 |
| Key, secrets, names, alarms, health check | $10 | $10 |
| **About** | **$325** | **$205** |

- Each further copy of the api is $36 for a whole month. All 10 would be $290 more.
- Traffic costs little: the first 1 TB and 10 million requests a month of CloudFront are free, and WAF is $0.60 for a million requests. A domain is about $15 a year.
- **For a trial with 10 to 20 people this is too much.** The same containers run on one rented server, for about $10 a month: [trial.md](trial.md). That loses the second data center, scaling and CloudFront. Move here when one machine isn't enough or an outage of some hours isn't acceptable.

**What keeps the bill from running away.** A budget and a watch for sudden jumps send mail to `email`, but AWS doesn't stop spending when a budget is reached. What really caps it are limits on what can grow: `copies.most` (10 copies), the database's storage (100 GB), one worker, one NAT gateway, and WAF's limit per address. What has no cap is the number of requests in a large attack, at about $1.60 for a million with CloudFront and WAF together. To stop spending, see "Turning it off".

## Before the first day

1. An AWS account. Turn on a second factor for its root user and don't use that user again. Sign in with IAM Identity Center. Turn on CloudTrail and GuardDuty for the account; they belong to the account and not to Deepcut.
2. A domain with its zone in Route 53.
3. Finish the pages in `hosted/pages`. They are drafts for a lawyer to check, with blanks only the owner can fill in, and the service refuses to start at a public address until they are done. They need a support address that someone reads.
4. Ask SES to let the account send to everyone ("production access"). It takes about a day, and until then mail reaches only addresses that you have confirmed.
5. Decide about collecting. `collect` is `off`, and [hosted.md](hosted.md) says why it is riskier from the cloud. While it is off, new videos come from the owner's own computer: run `python3 server/send.py https://YOUR-DOMAIN` there and put what it says into `library_fingerprint`. Without that, people see the library that comes with the release. Keep `bot_control` off then, or let `/api/library` through it, because it stops programs that aren't browsers.
6. A place for Terraform's state:

       aws s3api create-bucket --bucket YOUR-BUCKET --region us-east-1
       aws s3api put-bucket-versioning --bucket YOUR-BUCKET --versioning-configuration Status=Enabled
       aws s3api put-public-access-block --bucket YOUR-BUCKET --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

## The first time

    cd infra
    cp backend.hcl.example backend.hcl && cp terraform.tfvars.example terraform.tfvars      # and fill them in
    terraform init -backend-config=backend.hcl
    terraform apply                      # perhaps half an hour. Makes everything, but runs nothing yet
    ./secrets.sh us-east-1               # certificates and the way to send mail
    ./release.sh us-east-1               # builds, migrates, starts

From the first `terraform apply` on, it costs money. Confirm the mails from AWS Notifications, one for each region with alarms, or no alarm reaches you. The SES key and the pooler's private key pass through your computer in `secrets.sh`, which deletes its copies.

Then try, in this order: `https://YOUR-DOMAIN/up` says ok, signing in with a code that comes by mail, a feed, and deleting the account. Then stop all copies once (`aws ecs update-service --cluster deepcut --service api --desired-count 0`, later back to 2), to see that the alarm arrives.

Never tried for real, so look here first if something doesn't start: whether the containers may write to their in-memory folders (`/tmp`, `/run/deepcut`) without being root, and whether AWS's rules refuse something harmless that OWASP's don't.

## Each release, and going back

    infra/release.sh us-east-1                   # the commit that is checked out
    infra/release.sh us-east-1 back COMMIT       # back to an earlier one
    cat infra/releases.log                       # what was online when, from this computer

- New copies start beside the old ones, and the old ones stop only when the new ones answer `/readyz`. If they don't, or if the alarm for errors rings meanwhile, ECS goes back by itself and `release.sh` says so.
- An image is named by its digest, so what was tested is what runs, and going back brings back exactly what ran before. The last 10 are kept.
- Going back doesn't touch the database. That works as long as migrations only add things. One that removes a column has to wait until no release that may come back still uses it.
- `release.auto.tfvars` says what runs. On another computer, copy it first: without it, `terraform apply` would take everything offline.

## Backups

Postgres keeps every change of the last 7 days, so any moment can be restored, up to about 5 minutes ago. After 7 days a deleted account is gone from the backups too. **A backup that nobody has restored may not work, so do this once before opening, and then twice a year:**

    infra/restore.sh us-east-1 deepcut-restored latest

It makes a second database from the backup, and checks from inside the network that it can be signed in to and has its videos. The old one goes on working. After a drill:

    aws rds modify-db-instance --db-instance-identifier deepcut-restored --no-deletion-protection --apply-immediately
    aws rds delete-db-instance --db-instance-identifier deepcut-restored --skip-final-snapshot

To change over after a real loss, give the moment before it happened instead of `latest`, and then:

    aws ecs update-service --cluster deepcut --service api --desired-count 0       # nobody writes into the old one any more
    aws ecs update-service --cluster deepcut --service worker --desired-count 0
    cd infra
    echo 'database_name = "deepcut-restored"' >> terraform.tfvars
    terraform state rm aws_db_instance.main                                        # Terraform forgets the old one. It stays as it is
    terraform import aws_db_instance.main deepcut-restored
    terraform plan                                                                 # must not say that the database is replaced or destroyed
    terraform apply                                                                # pooler, migrate and alarms follow the new one
    aws ecs update-service --cluster deepcut --service api --desired-count 2
    aws ecs wait services-stable --cluster deepcut --services api pooler worker

Accounts deleted between that moment and now are back. Delete them again **before** the api starts, so right after `terraform apply`. Their ids are in the api's log, and mean nothing otherwise:

    aws logs filter-log-events --log-group-name /deepcut/api --filter-pattern '"erased"' --start-time MOMENT-IN-MILLISECONDS --query 'events[].message' --output text
    infra/support.sh us-east-1 erase-again ID ID ...

Run it also when there are none, with `00000000-0000-0000-0000-000000000000`: it also makes the computer that sends the videos send again what came after that moment.

People who signed out since that moment, for example on a stolen phone, are signed in again, and videos that were removed since are back. So also, before the api starts:

    infra/support.sh us-east-1 sign-out everyone
    infra/support.sh us-east-1 remove ID ID ...        # what your list of removals has since that moment

Delete the old database when nothing is missing.

## Support

`infra/support.sh us-east-1 invite ann@example.com` and the other commands of [operations.md](operations.md). `sign_up` is `invited`, so at first only people you invite can make an account. `sign_up = "open"` in `terraform.tfvars` opens it to everyone. Amazon's activity log (CloudTrail) may keep the words of these commands, with emails, for 90 days. Look there once after the first command. If it does, the privacy page has to say so.

## Alarms

All go to `email`:

| Alarm | When |
|---|---|
| is-down | `https://YOUR-DOMAIN/up`, asked from several continents, fails for about 3 minutes. It goes through every part up to the database |
| no-copy-works | no copy of the api is healthy |
| errors | more than 50 errors in 5 minutes, twice in a row |
| slow | one answer in twenty takes over 2 seconds, for 15 minutes |
| jobs-are-stuck | a job is 10 minutes late, or the worker says nothing |
| database-busy, database-full | over 80% CPU for 15 minutes; under 3 GB left |
| cost | 80% and 100% of the budget, the month heading above it, or a jump of $10 |

Logs are in CloudWatch under `/deepcut/`, encrypted, for 365 days. CloudFront, WAF and the balancers keep no logs, because those can't leave out people's addresses and what they search for.

## Passwords and certificates

- The owner's database password: AWS changes it every week.
- The others: raise `password_version` in `secrets.tf`, then `terraform apply` and `infra/release.sh` (its migration gives the database the new ones), and replace every container as below.
- The pooler's certificate lasts 2 years. Run `infra/secrets.sh` again, and replace every container.

      for s in pooler api worker; do aws ecs update-service --cluster deepcut --service $s --force-new-deployment; done

For both, expect some minutes in which people can't use Deepcut.

## Turning it off

`terraform apply -var 'release=null'` stops all containers and keeps the data; the rest goes on costing about $225 a month, or $150 for the smaller one. To end everything, set `deletion_protection` to false on the database and both balancers, apply, and `terraform destroy`. That leaves one last copy of the database (`deepcut-last`), with people's data in it, which you have to delete yourself.

## How much it can take

Measured on one computer with one core for each copy, not in the cloud: one copy took 7 visits a second and two took 14, with 95% of feeds in under 0.35 seconds. Three times more than that made feeds slower, about a second, and the rest were told to wait, without a wrong answer. [load/README.md](../load/README.md) has the numbers and how to repeat them.
