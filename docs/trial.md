# A trial on one rented server

The cheapest way to let 10 to 20 invited people in. Everything in [hosted.md](hosted.md) runs, on one machine instead of a data center: the firewall, the limits, encryption between the parts, the walls around each person's data. What is missing next to [the cloud](deploy.md) is a second machine, so a broken server means some hours without Deepcut.

It was tried from nothing on a pretend Ubuntu 24.04 server with a pretend certificate authority and mail service, and never on a real one.

## What it costs

| | |
|---|---|
| Server with 2 cores and 4 GB, its address and daily copies of the disk, at [Hetzner](https://costgoat.com/pricing/hetzner) in Germany or Finland | about 7 euros a month before tax (December 2026) |
| Mail, at [Resend](https://resend.com/pricing) | nothing up to 100 a day. Deepcut sends at most 60 to browsers it doesn't know (`CODES_A_DAY`), so those that were here before still get theirs. With a bigger plan, put a higher number into `trial/settings` |
| A watcher that rings your phone, at [UptimeRobot](https://uptimerobot.com/pricing/) | nothing |
| A domain | about $10 to $15 a year |

Any other company works as well, as long as the server has Ubuntu 24.04. Port 2587 is used for mail because [some](https://docs.digitalocean.com/support/why-is-smtp-blocked/) block the usual ones.

## Before the first time

1. **Finish the legal pages.** Until then nothing starts at a public address, and `trial/send.sh` says what is missing.
2. **Domain.** Buy one.
3. **Server.** Ubuntu 24.04, 4 GB of memory, with backups switched on and the ssh key of the computer that will send Deepcut there. Give it nothing else to do.
4. **Name.** At the domain, add an A record with the server's address. No AAAA record: with IPv6 all visitors would look like one to the limits.
5. **Mail.** Add the domain at the mail service, copy the records that it shows to the domain, and make a key that may only send.
6. **Settings.** Copy `trial/settings.example` to `trial/settings` and fill it in. Nothing in it is secret.

## Start it, and bring out each new version

    trial/send.sh

It sends what is committed, sets the server up, builds Deepcut there and starts it. The first time takes some minutes. Later the new version starts beside the old one, after a backup, and the old one stops only when the new one works. Doing it again never harms.

The first time, type the mail service's key on the server. It is kept only there:

    ssh -t root@SERVER deepcut mail-password

**With `VIDEOS_FROM`** set to the folder where Deepcut runs on your computer, that Deepcut sends its new videos once an hour.

**The watcher:** let it look at `https://DOMAIN/up` every 5 minutes. It fails when Deepcut can't be reached, and also when the server finds something that needs you: a full disk, no backup for a day, a part that stopped, codes that aren't sent, far too many codes, or a certificate that ends soon. What it is, `deepcut status` says.

## On the server

`deepcut` is one short command, which also works from the server company's page on a phone.

| | |
|---|---|
| `deepcut status` | Is all well? |
| `deepcut invite ann@example.com` | This person may make an account. You write to them yourself |
| `deepcut back` | The version before |
| `deepcut stop`, `deepcut start` | Close the door, and open it |
| `deepcut backup` | Make one now. Every night it happens by itself |
| `deepcut remove ADDRESS`, `deepcut delete-account EMAIL` | See [operations.md](operations.md) |
| `deepcut logs` | The last 15 minutes |

Putting a backup back is as in [operations.md](operations.md), in the folder `/opt/deepcut`. If the whole server is gone, rent a new one from the last copy of the disk.

## What takes care of itself

- **Only three doors are open:** ssh with a key, and ports 80 and 443. Passwords don't work for ssh.
- **Security updates** of Ubuntu, with a restart at 3:00 at night in India when one needs it. Docker's images are pinned, so those change only with a new version of Deepcut.
- **The certificate** from Let's Encrypt, and its successors.
- **Backups** at 2:00 at night in India, kept for 7 days. They are on the same disk, so keep the company's own copies on, and let those go after 7 days too, because the privacy page promises it.
- **Logs** go after a year, as the privacy page says.

**After 11 months** the certificates between the parts need to be made again, and the watcher says so: `deepcut new-certificates`. Deepcut is closed for about a minute, and nothing is lost.

## End it

Tell people 30 days before, so that they can download their data. Then delete the server, its copies at the company, and the keys at the mail service.
