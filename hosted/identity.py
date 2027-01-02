"""Who is asking. Stub: the accounts part fills this in (docs/hosted.md)."""
import dataclasses, uuid
from fastapi import APIRouter, Request
from .library import Refused

router = APIRouter(prefix="/api/account")


@dataclasses.dataclass(frozen=True)
class Person:
    id: uuid.UUID
    email: str
    session: str                     # the session's id, not its secret


def person(request: Request) -> Person: raise Refused(401, "Sign in first.")


def known(request: Request) -> Person | None: return None            # the same, without refusing anyone
