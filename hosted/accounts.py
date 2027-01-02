"""Accounts in the database: codes, sessions, and deleting everything. identity.py is the same from the browser's side."""
import hashlib, hmac, secrets, time
from . import jobs
from .library import Refused

CODE_LIFE, TRIES = 10 * 60, 5
SEEN = 5 * 60                        # how exactly "last used" is known. Writing it down at every request would be a lot of writing
FRESH = 10 * 60                      # deleting an account needs a sign-in younger than this
MOST = 20                            # sessions of one person. The one unused for longest makes room


def known_as(secret): return hashlib.sha256(secret.encode()).digest()        # enough for 32 random bytes, which nobody can guess

def slow_hash(code, email, salt):
    """A code has only 8 digits, so trying all of them against a stolen database must take far longer than a code lives."""
    return hashlib.scrypt(f"{code} {email.lower()}".encode(), salt=salt, n=2 ** 14, r=8, p=1)

def show(db, **values):
    """Tells the database, for this transaction, who or which browser it is for."""
    for name, value in values.items(): db.execute("SELECT set_config(%s, %s, true)", ("app." + name, value.hex() if isinstance(value, bytes) else str(value)))


def send_code(database, email):
    """Gives the secret that the browser needs besides the code. Does the same whether or not anyone has this email."""
    browser, code, salt = secrets.token_urlsafe(32), f"{secrets.randbelow(10 ** 8):08}", secrets.token_bytes(16)
    hashed = slow_hash(code, email, salt)
    with database.transaction() as db:
        show(db, browser=known_as(browser))
        db.execute("INSERT INTO codes (browser, salt, hash, expires_at) VALUES (%s, %s, %s, %s)", (known_as(browser), salt, hashed, int(time.time()) + CODE_LIFE))
        jobs.add(db, "mail", {"to": email, "template": "code", "values": {"code": code}})
    return browser


def sign_in(database, browser, email, code, device, old=None):
    """Gives (the new session's secret, email). old: the secret of the session that this browser had."""
    now, gone = int(time.time()), Refused(400, "That code no longer works. Ask for a new one.")
    if not browser: raise gone
    browser = known_as(browser)
    with database.transaction() as db:                               # counted before it is looked at, so many guesses at once are not more guesses
        show(db, browser=browser)
        found = db.execute("UPDATE codes SET tries = tries + 1 WHERE browser = %s AND expires_at > %s AND tries < %s RETURNING salt, hash", (browser, now, TRIES)).fetchone()
    if not found: raise gone
    if not hmac.compare_digest(slow_hash(code, email, found[0]), found[1]): raise Refused(400, "That is not the code. Look at the newest email, or ask for a new code.")
    secret = secrets.token_urlsafe(32)
    with database.transaction() as db:
        show(db, browser=browser, email=email)
        if not db.execute("DELETE FROM codes WHERE browser = %s RETURNING 1", (browser,)).fetchone(): raise gone       # two at once: one gets in
        person, email = db.execute("INSERT INTO people (email, created_at, seen_at) VALUES (%s, %s, %s) ON CONFLICT (lower(email)) DO UPDATE SET seen_at = excluded.seen_at RETURNING id, email", (email, now, now)).fetchone()
        if old:
            show(db, browser=known_as(old))
            db.execute("DELETE FROM sessions WHERE hash = %s", (known_as(old),))
        show(db, person=person, browser=b"", email="")
        db.execute("INSERT INTO sessions (hash, person, device, started_at, seen_at) VALUES (%s, %s, %s, %s, %s)", (known_as(secret), person, device, now, now))
        db.execute("DELETE FROM sessions WHERE id IN (SELECT id FROM sessions WHERE person = %s ORDER BY seen_at DESC, started_at DESC OFFSET %s)", (person, MOST))
    return secret, email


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
            db.execute("UPDATE people SET seen_at = %s WHERE id = %s", (now, person))
    return person, email, str(session)


def about(database, who):
    with database.transaction(who.id) as db:
        email, created = db.execute("SELECT email, created_at FROM people WHERE id = %s", (who.id,)).fetchone()
        sessions = db.execute("SELECT id, started_at, seen_at, device FROM sessions WHERE person = %s ORDER BY id::text = %s DESC, seen_at DESC, started_at DESC", (who.id, who.session)).fetchall()
    return {"email": email, "created_at": created, "sessions": [{"id": str(id), "started_at": started, "seen_at": seen, "device": device, "current": str(id) == who.session} for id, started, seen, device in sessions]}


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
