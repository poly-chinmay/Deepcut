"""Settings of the hosted version, from the environment. A secret can also be in a file: NAME_FILE holds its path."""
import os
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit


class Missing(SystemExit): pass


def setting(name, default=None):
    """The value, or the default. Without a default the service doesn't start."""
    file = os.environ.get(name + "_FILE")
    value = Path(file).read_text("utf8").strip() if file else os.environ.get(name)
    if value: return value
    if default is None: raise Missing(f"{name} (or {name}_FILE) must be set.")
    return default


def number(name, default, low, high):
    value = setting(name, str(default))
    if not value.isascii() or not value.isdigit() or not low <= int(value) <= high: raise Missing(f"{name} must be a number from {low} to {high}.")
    return int(value)


def fingerprint(name):
    """A SHA-256 in hex, or nothing."""
    value = setting(name, "").lower()
    if value and (len(value) != 64 or set(value) - set("0123456789abcdef")): raise Missing(f"{name} must be 64 hexadecimal digits.")
    return value


def origin():
    """Where people open Deepcut, such as https://deepcut.example. Other websites may not change anything here."""
    value = setting("PUBLIC_ORIGIN").rstrip("/")
    if not value.startswith("https://"): raise Missing("PUBLIC_ORIGIN must start with https://.")
    return value


def invited_only():
    """Whether only invited people may make an account. Opening Deepcut to everyone is a decision, so it has to be written down."""
    value = setting("SIGN_UP", "invited")
    if value not in ("invited", "open"): raise Missing("SIGN_UP must be invited or open.")
    return value == "invited"


def address(name):
    """A database's address. Its password is a setting of its own, NAME_PASSWORD, so the address itself is no secret."""
    url, password = setting(name), setting(name + "_PASSWORD")
    parts = urlsplit(url)
    if not parts.hostname or parts.password: raise Missing(f"{name} must be an address without a password.")
    where = f"{parts.hostname}:{parts.port}" if parts.port else parts.hostname
    return urlunsplit(parts._replace(netloc=f"{parts.username or ''}:{quote(password, safe='')}@{where}"))
