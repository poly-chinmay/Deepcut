"""How many people use Deepcut, and how many come back: docker compose exec worker python -m hosted.totals

Only whole weeks, rounded, and nothing for groups under 10. The database itself sees to that (migrations/300_totals.sql), so this program never has more."""
import datetime, sys
from . import config
from .db import Database

BACK = (1, 4, 12)                    # weeks after the one in which someone joined
SMALL = "under 10"


def read(database):
    """[(week, people, joined, back_1, back_4, back_12)], the newest first. None: a small group, or a week that isn't over."""
    with database.transaction() as db: return db.execute("SELECT * FROM totals()").fetchall()


def returned(week, after, joined, back, today):
    if week + datetime.timedelta(weeks=after + 1) > today: return "not yet"
    if not back: return SMALL
    share = round(100 * back / joined)
    return f"{back} ({'over 95' if share > 95 else f'about {share}'}%)"


def table(rows, today):
    """The rows as text. Shares come from the rounded numbers, so they are rough for small groups."""
    lines = [("Week from", "People", "New", *(f"Back in week {n}" for n in BACK))]
    lines += [(str(week), str(people or SMALL), str(joined or SMALL), *(returned(week, n, joined, b, today) for n, b in zip(BACK, back))) for week, people, joined, *back in rows]
    widths = [max(map(len, column)) for column in zip(*lines)]
    return "\n".join("  ".join(cell.ljust(w) for cell, w in zip(line, widths)).rstrip() for line in lines)


if __name__ == "__main__":
    database = Database(config.address("DATABASE_URL"), 1)
    database.open()
    try: rows = read(database)
    finally: database.close()
    if not rows: sys.exit("No week is over yet.")
    print(table(rows, datetime.datetime.now(datetime.timezone.utc).date()))
    print("\nWeeks start on Monday, UTC. Numbers are rounded to 5. \"Back in week 1\": of the new people, how many also came in the week after.")
