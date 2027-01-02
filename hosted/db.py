"""Connections to Postgres. Made to work behind pgbouncer, which hands a connection to someone else after every transaction."""
import contextlib
import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout

WAIT = 3                        # seconds for a free connection. Longer means overload, and a quick no helps more than a late yes
PERSONAL = ("ratings", "saved", "watched", "started", "shown", "rules", "tests", "personal_kv", "my_topics")


class Busy(Exception):
    """Too much to do right now. The answer is 503, with the seconds after which to try again."""
    def __init__(self, retry_after=2, message="Deepcut is very busy. It tries again by itself."):
        super().__init__(message)
        self.retry_after = retry_after


class Database:
    def __init__(self, url, size=5):
        # A prepared statement belongs to one connection, and behind pgbouncer the next transaction may get another.
        self.pool = ConnectionPool(url, min_size=1, max_size=size, timeout=WAIT, max_waiting=size * 8, open=False, check=ConnectionPool.check_connection,
                                   kwargs={"autocommit": True, "prepare_threshold": None, "connect_timeout": 5})

    def open(self): self.pool.open()
    def close(self): self.pool.close()

    @contextlib.contextmanager
    def transaction(self, person=None):
        """A connection in a transaction that sees only this person's rows, or nobody's. All of it is saved, or nothing."""
        try: taken = self.pool.getconn()
        except (PoolTimeout, psycopg.errors.Error) as e:            # includes TooManyRequests, when the queue is full
            raise Busy() from e
        try:
            with taken.transaction():
                taken.execute("SELECT set_config('app.person', %s, true), set_config('statement_timeout', '10s', true)", (str(person) if person else "",))
                yield taken
        finally: self.pool.putconn(taken)

    def ready(self):
        try:
            with self.transaction() as db: return db.execute("SELECT 1").fetchone() == (1,)
        except (Busy, psycopg.Error): return False

    def check_walls(self):
        """Stop at the start, not at the first leak, if this role could see other people's rows."""
        with self.transaction() as db:
            strong = db.execute("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user").fetchone()[0]
            closed = {r[0] for r in db.execute("SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity AND relnamespace = 'public'::regnamespace")}
        if strong: raise SystemExit("This database role can read everyone's data. Use deepcut_api.")
        if set(PERSONAL) - closed: raise SystemExit(f"Row level security is off for {', '.join(sorted(set(PERSONAL) - closed))}.")
