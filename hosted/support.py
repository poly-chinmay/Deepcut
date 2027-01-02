"""What the person behind the support address can do. docs/operations.md says when.

    docker compose run --rm migrate python -m hosted.support <what> <whom>
"""
import datetime, re, sys, uuid
import psycopg
from . import jobs
from .config import address
from .identity import Address

CHANNEL = re.compile(r"UC[A-Za-z0-9_-]{22}")
VIDEO = re.compile(r"(?:^|v=|youtu\.be/|/shorts/|/embed/)([A-Za-z0-9_-]{11})(?:$|[?&#])")


def email_of(text): return Address(email=text.strip()).email.lower()

def target(text):
    """The id of a channel or video, from the id or its address."""
    if found := VIDEO.search(text): return found[1]                  # first, because the address of a video can also name a playlist, in which UC... can stand
    if found := CHANNEL.search(text): return found[0]
    raise SystemExit("That is no video or channel. A channel needs its id, which begins with UC. YouTube shows it under About, Share channel, Copy channel ID.")


def remove(db, text):
    """Takes a video, or a channel with all its videos, out for everyone, and keeps it out."""
    id = target(text)
    db.execute("INSERT INTO removed (id) VALUES (%s) ON CONFLICT DO NOTHING", (id,))
    # Older videos know their channel only by name.
    videos = [r[0] for r in db.execute("""DELETE FROM videos WHERE id = %s OR channel_id = %s OR (channel_id IS NULL AND channel = (SELECT name FROM channels WHERE id = %s)) RETURNING id""", (id,) * 3)]
    if id.startswith("UC") and len(id) == 24: db.execute("INSERT INTO removed (id, channel) SELECT unnest(%s::text[]), %s ON CONFLICT DO NOTHING", (videos, id))
    for table in ("hits", "inside"): db.execute(f"DELETE FROM {table} WHERE video = ANY(%s)", (videos,))
    db.execute("DELETE FROM waiting WHERE %s IN (id, channel) OR video = %s", (id, id))
    db.execute("DELETE FROM links WHERE channel = %s", (id,))
    db.execute("DELETE FROM channels WHERE id = %s", (id,))
    return f"Removed {id}, {len(videos)} videos. It stays out until you allow it."

def allow(db, text):
    gone = db.execute("DELETE FROM removed WHERE id = %(id)s OR channel = %(id)s RETURNING 1", {"id": target(text)}).fetchone()
    return "It may come back the next time Deepcut finds it." if gone else "That wasn't removed."

def delete_account(db, text):
    db.execute("SELECT set_config('app.email', %s, true)", (email_of(text),))
    gone = db.execute("DELETE FROM people WHERE lower(email) = %s RETURNING id", (email_of(text),)).fetchone()
    return f"Deleted, with everything in it. Backups follow within 15 days. Write this down for 15 days, in case the database is lost: {gone[0]}" if gone else "There is no account with this email."

def erase_again(db, text):
    """For a restored database: someone who deleted their account after the backup."""
    id = str(uuid.UUID(text))
    # The computer that sends the videos sees a new library then, and sends again what came after the backup.
    db.execute("""UPDATE kv SET value = (value::jsonb || jsonb_build_object('id', md5(random()::text), 'batches', '[]'::jsonb))::text WHERE key = 'received'""")
    db.execute("SELECT set_config('app.person', %s, true)", (id,))
    gone = db.execute("DELETE FROM people WHERE id = %s RETURNING 1", (id,)).fetchone()
    return f"{id}: " + ("deleted again." if gone else "isn't in this database.")

def sign_out(db, text):
    """Ends every session. Nobody loses anything: they sign in again with a code."""
    if text != "everyone": raise SystemExit("Only: sign-out everyone. A single person can do it under Your account.")
    db.execute("SELECT set_config('app.sign_out', 'everyone', true)")
    return f"Ended {db.execute('DELETE FROM sessions').rowcount} sessions. Everybody signs in again."

def invite(db, text):
    db.execute("INSERT INTO invited (email) VALUES (%s) ON CONFLICT (lower(email)) DO UPDATE SET at = excluded.at", (email_of(text),))
    return "May make an account within 60 days. Deepcut doesn't write to them, so you do."

def uninvite(db, text):
    gone = db.execute("DELETE FROM invited WHERE lower(email) = %s RETURNING 1", (email_of(text),)).fetchone()
    return "No longer invited." if gone else "There is no open invitation for this email."

MAILS = 30                           # "you're in" mails a day. The mail service sends 100, and codes need the rest

def early(db, text="all"):
    """Who asked for early access and waits, the first one first, and what they like all together."""
    if text != "all": raise SystemExit("Only: early")
    rows = db.execute("SELECT email, topics, minutes, find, at FROM early WHERE let_in_at IS NULL ORDER BY at, email").fetchall()
    went = db.execute("SELECT count(*) FROM early WHERE let_in_at IS NOT NULL").fetchone()[0]
    mails = db.execute("SELECT early_mails_today(false)").fetchone()[0]
    liked = db.execute("SELECT t, count(*) FROM early, unnest(topics) t GROUP BY t ORDER BY 2 DESC, 1").fetchall()
    lines = [f"{len(rows)} waiting. {went} let in who haven't made an account yet. {mails} mails went out because of the page in the last 24 hours."]
    for n, (email, topics, minutes, find, at) in enumerate(rows, 1):
        lines += ["", f"{n}. {email}, since {datetime.datetime.fromtimestamp(at, datetime.timezone.utc):%Y-%m-%d}, up to {minutes} minutes", "   " + ", ".join(topics), *([f"   Best video: {find}"] if find else [])]
    return "\n".join(lines + (["", "Topics: " + ", ".join(f"{t} {n}" for t, n in liked)] if liked else []))

def let_in(db, text):
    """Invites the first so many who wait, or one of them by email, and writes to them."""
    db.execute("LOCK TABLE early IN SHARE ROW EXCLUSIVE MODE")       # so that two at once don't write to anyone twice
    room = MAILS - db.execute("SELECT early_mails_today(true)").fetchone()[0]
    if text.isascii() and text.isdigit(): who = [r[0] for r in db.execute("SELECT email FROM early WHERE let_in_at IS NULL ORDER BY at, email LIMIT %s", (int(text[:4]),))]
    else: who = [r[0] for r in db.execute("SELECT email FROM early WHERE let_in_at IS NULL AND lower(email) = %s", (email_of(text),))]
    if not who: return "Nobody by that name or number is waiting."
    if len(who) > room: raise SystemExit(f"Only {max(0, room)} more today, so that enough mail is left for codes. Nobody was let in.")
    for email in who:
        invite(db, email)
        db.execute("UPDATE early SET let_in_at = unix_now() WHERE email = %s", (email,))
        db.execute("INSERT INTO early_mails (is_letter) VALUES (true)")
        jobs.add(db, "mail", {"to": email, "template": "welcome", "values": {}}, useful=jobs.DAY)      # unlike a code it is still of use tomorrow
    return f"Let in, and a mail is on its way: {', '.join(who)}"

def forget(db, text):
    """Someone wants to be off the list."""
    gone = db.execute("DELETE FROM early WHERE lower(email) = %s RETURNING 1", (email_of(text),)).fetchone()
    db.execute("DELETE FROM invited WHERE lower(email) = %s", (email_of(text),))
    return "Off the list. Backups follow within 15 days." if gone else "That email isn't on the list."


DO = {"remove": remove, "allow": allow, "delete-account": delete_account, "erase-again": erase_again, "sign-out": sign_out, "invite": invite, "uninvite": uninvite, "early": early, "let-in": let_in, "forget": forget}


def main(url, args):
    if list(args) == ["early"]: args = ["early", "all"]
    if len(args) < 2 or args[0] not in DO: raise SystemExit(f"Use: python -m hosted.support {'|'.join(DO)} <whom> ...")
    with psycopg.connect(url) as db:                                 # everything asked for, or nothing
        for text in args[1:]:
            try: print(DO[args[0]](db, text))
            except ValueError: raise SystemExit("That is not an email address, or not an id.") from None


if __name__ == "__main__": main(address("OWNER_DATABASE_URL"), sys.argv[1:])
