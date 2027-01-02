# A trial on one rented server

The cheapest way to let 10 to 20 invited people in. Everything in [hosted.md](hosted.md) runs, on one machine instead of a data center: the firewall, the limits, encryption between the parts, the walls around each person's data. What is missing next to [the cloud](deploy.md) is a second machine, so a broken server means some hours without Deepcut.

It was tried from nothing on a pretend Ubuntu 24.04 server with a pretend certificate authority and mail service, and never on a real one.

## What it costs

**With student credit, nothing.** [Azure for Students](https://azure.microsoft.com/en-us/free/students) gives $100 for 12 months without a credit card, and switches off instead of sending a bill.

| | A month |
|---|---|
| Server `B2ats_v2`, 2 cores and 1 GB | free for 12 months (750 hours a month) |
| Disk, Premium SSD of 64 GB (P6) | [free](https://blog.sayori.org/en/posts/azure-students-100-credit-guide/) for 12 months |
| Public address | about $3.65 |
| Azure Backup, for copies outside the server | roughly $5. Look at the price before switching it on |
| Mail at [Resend](https://resend.com/pricing), up to 100 a day | nothing |
| A watcher at [UptimeRobot](https://uptimerobot.com/pricing/) | nothing |

So $100 lasts about 11 months. If 1 GB turns out to be too little, `B2als_v2` with 4 GB costs [$18 to $27](https://cloudprice.net/vm/Standard_B2als_v2) more, and the credit then lasts about 3 months. Deepcut itself used about 400 MB in a test with a limit of 1 GB, also during an update.

- **What the credit is for:** education, and developing, testing and demonstrating software for it. A small demo of a student project seems to fit, and a service open to everyone doesn't. That is a reading of the page and not an answer from Microsoft.
- **When the credit ends**, the server stops. Tell people before, and take a last backup.

**Without credit**, a server with 4 GB costs [about 7 euros a month](https://costgoat.com/pricing/hetzner) at Hetzner with its address and daily copies. Any company works that has Ubuntu 24.04. Port 2587 is used for mail because [some](https://docs.digitalocean.com/support/why-is-smtp-blocked/) block the usual ones.

## Before the first time

**On Azure, `trial/azure.sh server DOMAIN` does steps 3 and 4**, after `az login`. It looks for a region that the account may use, makes the server with a fixed address, and keeps the domain's records at Azure (about $0.50 a month), so the only thing left at the domain's company is to enter four name servers. `trial/azure.sh record` adds the mail service's records, and `trial/azure.sh backup` switches on the copies. `server` ran for real on 2027-01-02 and made the server in Central India. `record` and `backup` were only checked against the real program without an account.

1. **Finish the legal pages.** Until then nothing starts at a public address, and `trial/send.sh` says what is missing.
2. **Domain.** Buy one.
3. **Server.** Ubuntu 24.04 (x64), with the ssh key of the computer that will send Deepcut there, open for SSH, HTTP and HTTPS, and with a static address. Switch on copies of the disk, kept for 7 days. On Azure a student account may only use a few regions: they stand in the portal under Policy, Assignments, "Allowed locations".
4. **Name.** At the domain, add an A record with the server's address. No AAAA record: with IPv6 all visitors would look like one to the limits.
5. **Mail.** Add the domain at the mail service, copy the records that it shows to the domain, and make a key that may only send.
6. **Settings.** Copy `trial/settings.example` to `trial/settings` and fill it in. Nothing in it is secret.

## Start it, and bring out each new version

    trial/send.sh

It sends what is committed, sets the server up, builds Deepcut there and starts it. The first time takes some minutes. Later the new version starts beside the old one, after a backup, and the old one stops only when the new one works. Doing it again never harms.

The first time, type the mail service's key on the server. It is kept only there:

    ssh -t USER@SERVER deepcut mail-password

**With `VIDEOS_FROM`** set to the folder where Deepcut runs on your computer, that Deepcut sends its new videos once an hour.

**The watcher:** let it look at `https://DOMAIN/up` every 5 minutes. It fails when Deepcut can't be reached, and also when the server finds something that needs you: a full disk, no backup for a day, a part that stopped, codes that aren't sent, far too many codes, or a certificate that ends soon. What it is, `deepcut status` says.

## On the server

`deepcut` is one short command, which also works from the server company's page on a phone.

| | |
|---|---|
| `deepcut status` | Is all well? |
| `deepcut invite ann@example.com` | This person may make an account. You write to them yourself |
| `deepcut early` | Who asked for early access at `/early` and still waits, and how many mails it took today |
| `deepcut let-in 5` | Lets in the first five at once and writes to them. They also get in by themselves when there is mail again. Or one: `deepcut let-in ann@example.com` |
| `deepcut forget EMAIL` | Takes someone off that list |
| `deepcut back` | The version before |
| `deepcut stop`, `deepcut start` | Close the door, and open it |
| `deepcut backup` | Make one now. Every night it happens by itself |
| `deepcut learn report`, `check`, `use`, `back` | What the group's ratings and taste tests say, see [learning.md](learning.md) |
| `deepcut remove ADDRESS`, `deepcut delete-account EMAIL` | See [operations.md](operations.md) |
| `deepcut logs` | The last 15 minutes |

Putting a backup back is as in [operations.md](operations.md), in the folder `/opt/deepcut`. If the whole server is gone, rent a new one from the last copy of the disk.

## What takes care of itself

- **Only three doors are open:** ssh with a key, and ports 80 and 443. Passwords don't work for ssh.
- **Security updates** of Ubuntu, with a restart at 3:00 at night in India when one needs it. Docker's images are pinned, so those change only with a new version of Deepcut.
- **The certificate** from Let's Encrypt, and its successors.
- **Backups** at 2:00 at night in India, kept for 7 days. They are on the same disk, so keep copies outside the server too, and let those go after 7 days, because the privacy page promises that deleted data is gone after 15: a copy of the disk also has the backups of the week before in it.
- **Logs** go after a year, as the privacy page says.

**After 11 months** the certificates between the parts need to be made again, and the watcher says so: `deepcut new-certificates`. Deepcut is closed for about a minute, and nothing is lost.

## End it

Tell people 30 days before, so that they can download their data. Then delete the server, its copies at the company, and the keys at the mail service. Azure holds deleted copies for 14 more days.
