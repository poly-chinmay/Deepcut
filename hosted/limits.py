"""How much one person, one address and one copy of the server may do. Stub: the edge part fills this in (docs/hosted.md)."""
from .db import Busy


class TooMany(Exception):
    """The answer is 429, with the seconds after which to try again."""
    def __init__(self, retry_after, message="That was a lot at once. Deepcut goes on in a moment."):
        super().__init__(message)
        self.retry_after = retry_after


def limit(name):
    def check(): pass
    return check


def slots(name):
    def take(): yield
    return take
