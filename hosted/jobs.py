"""Work that is done later, by the worker. Stub: the jobs part fills this in (docs/hosted.md)."""
from .db import Busy


def add(db, kind, payload, key=None): raise Busy(60)


class Collector:
    def __init__(self, database): self.database = database
    def ask(self, topic_ids): return self.status()
    def status(self):
        return {"state": "idle", "message": "Getting new videos is turned off.", "resting_until": None, "searches_left": 0, "pages_left": 0, "queued": 0, "done": 0, "last_at": None}
