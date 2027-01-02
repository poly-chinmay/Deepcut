"""Accounts in the database: codes, sessions, and deleting everything. identity.py is the same from the browser's side."""
import hashlib, hmac, json, logging, secrets, time
from . import jobs, legal
from .library import Refused

log = logging.getLogger("deepcut")
CODE_LIFE, TRIES = 10 * 60, 5
SEEN = 5 * 60                        # how exactly "last used" is known. Writing it down at every request would be a lot of writing
FRESH = 10 * 60                      # deleting an account needs a sign-in younger than this
GONE = "That code no longer works. Ask for a new one."
MOST = 20                            # sessions of one person. The one unused for longest makes room


class MustAgree(Exception):
    """The code is right, but this person has not agreed to the terms of today. The code still works."""


def known_as(secret): return hashlib.sha256(secret.encode()).digest()        # enough for 32 random bytes, which nobody can guess

def slow_hash(code, email, salt):
    """A code has only 8 digits, so trying all of them against a stolen database must take far longer than a code lives."""
    return hashlib.scrypt(f"{code} {email.lower()}".encode(), salt=salt, n=2 ** 14, r=8, p=1)

def show(db, **values):
    """Tells the database, for this transaction, who or which browser it is for."""
    for name, value in values.items(): db.execute("SELECT set_config(%s, %s, true)", ("app." + name, value.hex() if isinstance(value, bytes) else str(value)))


def expected(db):
    """Whether the email that was shown has an account or an invitation. The database shows nobody else's."""
    return bool(db.execute("SELECT 1 FROM people UNION ALL SELECT 1 FROM invited").fetchone())

def may_have_code(database, email):
    with database.transaction() as db:
        show(db, email=email)
        return expected(db)


def send_code(database, email, mail=True):
    """Gives the secret that the browser needs besides the code. Looks the same from outside whether or not anyone has this email.
    mail=False: for someone who isn't invited. Otherwise strangers could have us write to anyone, until the mail service stops for the day."""
    browser, code, salt = secrets.token_urlsafe(32), f"{secrets.randbelow(10 ** 8):08}", secrets.token_bytes(16)
    hashed = slow_hash(code, email, salt)
    with database.transaction() as db:
        show(db, browser=known_as(browser))
        db.execute("INSERT INTO codes (browser, salt, hash, expires_at) VALUES (%s, %s, %s, %s)", (known_as(browser), salt, hashed, int(time.time()) + CODE_LIFE))
        if mail:
            show(db, email=email)
            known = db.execute("SELECT 1 FROM people").fetchone()    # only the mail says so, and only its owner reads that
            jobs.add(db, "mail", {"to": email, "template": "code" if known else "code_first", "values": {"code": code}})
    return browser


def sign_in(database, browser, email, code, device, old=None, agreed=None, invited_only=False, helps=False):
    """Gives (the new session's secret, email). old: the secret of the session that this browser had. agreed: a version of the terms.
    invited_only: no new accounts but for those invited. Others get no code, so this is for an invitation that ended meanwhile."""
    if not browser: raise Refused(400, GONE)
    browser = known_as(browser)
    with database.transaction() as db:                               # counted before it is looked at, so many guesses at once are not more guesses
        show(db, browser=browser)
        found = db.execute("UPDATE codes SET tries = tries + 1 WHERE browser = %s AND expires_at > %s AND tries < %s RETURNING salt, hash", (browser, int(time.time()), TRIES)).fetchone()
    if not found: raise Refused(400, GONE)
    if not hmac.compare_digest(slow_hash(code, email, found[0]), found[1]): raise Refused(400, "That is not the code. Look at the newest email, or ask for a new code.")
    secret = secrets.token_urlsafe(32)
    with database.transaction() as db:
        show(db, browser=browser, email=email)
        if invited_only and not expected(db): raise Refused(403, "Deepcut is only open to invited people for now.")
        must_agree = agreed != legal.TERMS and not may_enter(db, old)
        show(db, browser=browser)
        if must_agree: db.execute("UPDATE codes SET tries = tries - 1 WHERE browser = %s", (browser,))         # a right code is no guess
        else: email = enter(db, browser, email, known_as(secret), device, old, agreed, helps)
    if must_agree: raise MustAgree
    return secret, email


def enter(db, browser, email, hashed, device, old, agreed, helps=False):
    """Uses up the code, makes the account if there is none, and replaces this browser's session."""
    now = int(time.time())
    if not db.execute("DELETE FROM codes WHERE browser = %s RETURNING 1", (browser,)).fetchone(): raise Refused(400, GONE)       # two at once: one gets in
    person, email = db.execute("INSERT INTO people (email, created_at, seen_at) VALUES (%s, %s, %s) ON CONFLICT (lower(email)) DO UPDATE SET seen_at = greatest(people.seen_at, excluded.seen_at) RETURNING id, email", (email, now, now)).fetchone()
    show(db, email=email)
    db.execute("DELETE FROM invited")                                # the database shows only this email's
    if agreed == legal.TERMS: db.execute("UPDATE people SET terms = %s, agreed_at = %s WHERE id = %s AND terms IS DISTINCT FROM %s", (agreed, now, person, agreed))
    if helps: db.execute("UPDATE people SET helps_since = %s WHERE id = %s AND helps_since IS NULL", (now, person))
    said = db.execute("SELECT topics, minutes, find, at FROM arrive_early()").fetchone()       # on the early access page
    if old:
        show(db, browser=known_as(old))
        db.execute("DELETE FROM sessions WHERE hash = %s", (known_as(old),))
    show(db, person=person, browser=b"", email="")
    if said:                                                         # their topics are picked already when Deepcut first opens
        for key, value in (("settings", {"picks": said[0], "onboarded": True}), ("early", dict(zip(("topics", "minutes", "find", "at"), said)))):
            db.execute("INSERT INTO personal_kv (key, value) VALUES (%s, %s) ON CONFLICT DO NOTHING", (key, json.dumps(value)))
    db.execute("INSERT INTO sessions (hash, person, device, started_at, seen_at) VALUES (%s, %s, %s, %s, %s)", (hashed, person, device, now, now))
    db.execute("DELETE FROM sessions WHERE id IN (SELECT id FROM sessions WHERE person = %s ORDER BY seen_at DESC, started_at DESC OFFSET %s)", (person, MOST))
    return email


def may_enter(db, old):
    """Without agreeing now: who agreed to these terms before, or is still signed in here. The second only shows who they are once more,
    for example to delete the account, and nobody should have to agree to new terms for that."""
    found = db.execute("SELECT id, terms FROM people").fetchone()    # the database shows only the one with this email
    if not found or found[1] == legal.TERMS: return bool(found)
    if not old: return False
    show(db, browser=known_as(old))
    return bool(db.execute("SELECT 1 FROM sessions WHERE hash = %s AND person = %s", (known_as(old), found[0])).fetchone())


def find(database, secret):
    """(person, email, session) of a secret, or None. The database doesn't show sessions that are over."""
    with database.transaction() as db:
        show(db, browser=known_as(secret))
        found = db.execute("SELECT p.id, p.email, s.id, s.seen_at FROM sessions s JOIN people p ON p.id = s.person WHERE s.hash = %s", (known_as(secret),)).fetchone()
        if not found: return None
        person, email, session, seen = found
        now = int(time.time())
        if now - seen >= SEEN:
            show(db, person=person)
            db.execute("UPDATE sessions SET seen_at = %s WHERE id = %s", (now, session))
            db.execute("UPDATE people SET seen_at = %s WHERE id = %s AND seen_at < %s", (now, person, now))       # never back: migrations/300_totals.sql counts each new week once
    return person, email, str(session)


def about(database, who):
    with database.transaction(who.id) as db:
        email, created, terms, agreed_at, helps = db.execute("SELECT email, created_at, terms, agreed_at, helps_since FROM people WHERE id = %s", (who.id,)).fetchone()
        sessions = db.execute("SELECT id, started_at, seen_at, device FROM sessions WHERE person = %s ORDER BY id::text = %s DESC, seen_at DESC, started_at DESC", (who.id, who.session)).fetchall()
    return {"email": email, "created_at": created, "agreed": {"terms": terms, "at": agreed_at}, "helps_since": helps, "sessions": [{"id": str(id), "started_at": started, "seen_at": seen, "device": device, "current": str(id) == who.session} for id, started, seen, device in sessions]}


def help_out(database, who, helps):
    """Whether Deepcut may use this person's ratings to tune the picks for everyone."""
    with database.transaction(who.id) as db: db.execute("UPDATE people SET helps_since = CASE WHEN %s THEN coalesce(helps_since, %s) END WHERE id = %s", (helps, int(time.time()), who.id))


def sign_out(database, who, session):
    with database.transaction(who.id) as db:
        if not db.execute("DELETE FROM sessions WHERE id = %s AND person = %s RETURNING 1", (session, who.id)).fetchone(): raise Refused(404, "That device is signed out already.")


def delete(database, who, email):
    """Everything about this person, at once or not at all: every personal table follows its row in people."""
    if email.lower() != who.email.lower(): raise Refused(400, "That is not the email of this account.")
    with database.transaction(who.id) as db:
        if not db.execute("SELECT 1 FROM sessions WHERE id = %s AND started_at > %s", (who.session, int(time.time()) - FRESH)).fetchone():
            raise Refused(403, "To delete your account, sign in again first.")
        db.execute("DELETE FROM people WHERE id = %s", (who.id,))
    log.info(json.dumps({"erased": str(who.id)}))                    # for ops/restore.sh, should the database be lost. The id means nothing any more
