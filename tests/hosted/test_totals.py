"""Counting who comes back: once a week each, only totals, and small groups hidden by the database itself."""
import datetime, time
import psycopg, pytest
from hosted import accounts, totals

WEEK = 7 * 86400
NOW = int(time.time())
MONDAY = NOW - (NOW - 4 * 86400) % WEEK          # 1970 began on a Thursday


def day(at): return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).date()
def join(owner, n, at, name="p"):
    return [owner.execute("INSERT INTO people (email, created_at, seen_at) VALUES (%s, %s, %s) RETURNING id", (f"{name}{i}@example.com", at, at)).fetchone()[0] for i in range(n)]
def come(owner, people, at): owner.execute("UPDATE people SET seen_at = %s WHERE id = ANY(%s)", (at, people))
def counted(owner): return owner.execute("SELECT week, people, joined, back_1, back_4, back_12 FROM weeks ORDER BY week").fetchall()


def test_each_week_counts_once(owner):
    start = MONDAY - 20 * WEEK
    [ann] = join(owner, 1, start)
    for at in (start + 60, start + WEEK - 1, start + WEEK, start + WEEK + 5, start + 2 * WEEK, start + 4 * WEEK, start + 12 * WEEK): come(owner, [ann], at)
    found = {day(start + n * WEEK): (1, int(n == 0), *([1, 1, 1] if n == 0 else [0, 0, 0])) for n in (0, 1, 2, 4, 12)}
    assert {week: tuple(rest) for week, *rest in counted(owner)} == found

def test_the_server_counts(databases, owner, monkeypatch):
    """Signing in makes the week's row, using it again the same week adds nothing, and a clock that is behind never counts twice."""
    sent = []
    monkeypatch.setattr(accounts.jobs, "add", lambda db, kind, payload, key=None: sent.append(payload["values"]["code"]))
    def enter():
        browser = accounts.send_code(databases["api"], "ann@example.com")
        return accounts.sign_in(databases["api"], browser, "ann@example.com", sent[-1], "Chrome on Mac", agreed=accounts.legal.TERMS)[0]
    secret = enter()
    enter()
    assert [r[1:3] for r in counted(owner)] == [(1, 1)]
    last = NOW - WEEK
    owner.execute("UPDATE people SET created_at = %s, seen_at = %s", (last, last)); owner.execute("TRUNCATE weeks"); owner.execute("INSERT INTO weeks (week, people, joined) VALUES (%s, 1, 1)", (day(MONDAY - WEEK),))
    owner.execute("UPDATE sessions SET seen_at = seen_at - 1000")
    for _ in range(2): accounts.find(databases["api"], secret)
    both = [(1, 1, 1), (1, 0, 0)]
    assert [r[1:4] for r in counted(owner)] == both
    owner.execute("UPDATE sessions SET seen_at = seen_at - 1000")
    monkeypatch.setattr(accounts.time, "time", lambda: last)         # a copy of the server with a slow clock
    enter()
    assert owner.execute("SELECT seen_at FROM people").fetchone()[0] >= NOW and [r[1:4] for r in counted(owner)] == both

def test_small_groups_and_open_weeks_are_hidden(databases, owner):
    first = MONDAY - 3 * WEEK
    many, few = join(owner, 42, first, "m"), join(owner, 9, first + WEEK, "f")
    come(owner, many[:23], first + WEEK)
    come(owner, few, first + 2 * WEEK)
    come(owner, many, NOW)                                           # this week isn't over
    assert totals.read(databases["worker"]) == [(day(first + 2 * WEEK), None, None, None, None, None), (day(first + WEEK), 30, None, None, None, None), (day(first), 40, 40, 25, None, None)]
    text = totals.table(totals.read(databases["worker"]), day(NOW)).splitlines()
    assert text[3].split("  ")[0] == str(day(first)) and "25 (about 62%)" in text[3] and text[3].endswith("not yet")
    assert "under 10" in text[2]

def test_an_empty_week_looks_like_a_small_one(databases, owner):
    join(owner, 1, MONDAY - 3 * WEEK)
    assert [r[1:] for r in totals.read(databases["worker"])] == [(None,) * 5] * 3

def test_nobody_reads_the_exact_counts(databases, owner):
    join(owner, 1, NOW)
    for role, sql in (("api", "SELECT * FROM weeks"), ("api", "SELECT * FROM totals()"), ("api", "UPDATE weeks SET people = 0"), ("worker", "SELECT * FROM weeks"), ("worker", "SELECT seen_at FROM people")):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), databases[role].transaction() as db: db.execute(sql)

def test_deleting_an_account_leaves_only_the_total(owner):
    join(owner, 1, NOW)
    owner.execute("DELETE FROM people")
    assert [r[1:3] for r in counted(owner)] == [(1, 1)]
    assert {r[0] for r in owner.execute("SELECT data_type FROM information_schema.columns WHERE table_name = 'weeks'")} == {"date", "bigint"}      # nowhere to put a person
