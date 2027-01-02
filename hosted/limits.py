"""How much one person, one address and one copy of the server may do (docs/hosted.md, "Sizes to start with").

Counts are in Redis, so all copies count together. Losing them loses nothing but the counts."""
import collections, hashlib, hmac, ipaddress, json, logging, secrets, threading, time
import redis
from fastapi import Request
from redis.backoff import NoBackoff
from redis.retry import Retry
from starlette.concurrency import run_in_threadpool
from . import config
from .db import Busy

log = logging.getLogger("deepcut")
MINUTE, HOUR = 60, 3600
SIZES = {"read": (300, MINUTE), "change": (300, MINUTE), "heavy": (60, MINUTE), "collect": (6, HOUR), "topic": (10, 24 * HOUR), "early": (40, HOUR), "early_all": (500, 24 * HOUR), "sign_in": (20, HOUR), "sign_in_email": (5, HOUR), "sign_in_email_day": (15, 24 * HOUR), "sign_in_known": (5, HOUR),
         "sign_in_all": (300, HOUR), "sign_in_all_day": (7200, 24 * HOUR)}              # all codes together. CODES_AN_HOUR and CODES_A_DAY change them
SLOTS = {"heavy": (4, 2, 2, 3)}         # at once in this copy, how many more may wait, for how many seconds, and how many of all these one person may have
LATER = {"sign_in_all": "Too many people are asking for codes right now. Try again in a while.", "sign_in": "That was a lot of sign-in codes. Try again later.", "early_all": "A lot of people asked today. Try again tomorrow.", "early": "A lot of people asked from your network. Try again in an hour.", "collect": "Deepcut has just looked for new videos. Try again later.",
         "topic": "You added a lot of topics today. Try again tomorrow."}
KNOWN = "__Host-deepcut-known"          # the cookie of a browser that signed in before
OUT = 1                                 # seconds without asking Redis again after it failed, so that an outage slows no one down

# A sliding window made of two counts: this window's, and the part of the last one that is still within reach. So after a burst room comes back
# bit by bit, not all at once as with a plain window. It takes two numbers for a person instead of one for each request. A refused request isn't counted, so trying again never makes the wait longer.
# The time is Redis's own, so the copies' clocks don't matter. Gives 0, or the seconds until there is room. With 0 as the third number it only looks.
COUNT = """
local size, seconds, time = tonumber(ARGV[1]), tonumber(ARGV[2]), redis.call('TIME')
local now = (time[1] + time[2] / 1000000) / seconds
local window = math.floor(now)
local past, kept = now - window, redis.call('HMGET', KEYS[1], 'window', 'count', 'before')
local count, before = 0, 0
if tonumber(kept[1]) == window then count, before = tonumber(kept[2]), tonumber(kept[3])
elseif tonumber(kept[1]) == window - 1 then before = tonumber(kept[2]) end
local room = size - 1 - count
if before * (1 - past) <= room then
  if ARGV[3] == '0' then return 0 end
  redis.call('HSET', KEYS[1], 'window', window, 'count', count + 1, 'before', before)
  redis.call('EXPIRE', KEYS[1], seconds * 2)
  return 0
end
local wait = room >= 0 and 1 - room / before - past or 1 - past + math.max(0, 1 - (size - 1) / count)
return math.max(1, math.ceil(wait * seconds))
"""


class TooMany(Exception):
    """The answer is 429, with the seconds after which to try again."""
    def __init__(self, retry_after, message="That was a lot at once. Deepcut goes on in a moment."):
        super().__init__(message)
        self.retry_after = retry_after


def address(request):
    """The address a request came from, from X-Deepcut-Address: the edge writes it over whatever the browser sent. X-Forwarded-For is never read, because
    anyone can begin it. Of an IPv6 address the first half, because one home has all of the second."""
    peer = request.client.host if request.client else ""
    try: found = ipaddress.ip_address(request.headers.get("x-deepcut-address", peer))
    except ValueError: return peer
    found = getattr(found, "ipv4_mapped", None) or found
    return str(found if found.version == 4 else ipaddress.ip_network((found, 64), strict=False))


class Limits:
    def __init__(self, url, sizes=SIZES):
        self.redis = redis.Redis.from_url(url, socket_timeout=.3, socket_connect_timeout=.3, health_check_interval=30, retry=Retry(NoBackoff(), 1))
        self.script, self.sizes, self.out_until = self.redis.register_script(COUNT), sizes, 0
        self.secret = hashlib.sha256(url.encode()).digest()          # the url holds a password, so a copy of Redis's memory can't be searched for emails

    def count(self, name, who, more=True):
        """Counts one more for `who`, an account's id, an address or an email. Raises TooMany. more=False only looks whether there is room."""
        key = f"limit:{name}:" + hashlib.blake2b(str(who).encode("utf8", "replace"), key=self.secret, digest_size=16).hexdigest()
        try:
            if time.monotonic() < self.out_until: raise redis.ConnectionError
            wait = self.script(keys=[key], args=[*self.sizes[name], int(more)])
        except redis.RedisError as e:
            if time.monotonic() >= self.out_until:
                self.out_until = time.monotonic() + OUT
                log.error(json.dumps({"error": type(e).__name__, "at": ["limits"]}))
            if name.startswith("sign_in"): raise Busy(5, "Signing in doesn't work right now. Try again in a moment.") from e
            return                                                   # the edge's own limits still hold
        if wait: raise TooMany(wait, *[LATER[n] for n in LATER if name.startswith(n)][:1])

    # Strangers can use up the codes of someone's email. So a browser that signed in with it before has a count of its own, and strangers
    # can't touch that. It keeps a random number with a seal that only this side can make, and nothing about it is kept here.

    def seal(self, number, email): return hashlib.blake2b(json.dumps([number, email.lower()]).encode("utf8", "replace"), key=self.secret, digest_size=32, person=b"known").hexdigest()

    def remember(self, email):
        number = secrets.token_hex(16)
        return f"{number}.{self.seal(number, email)}"

    def remembers(self, value, email):
        """The browser's number if it signed in with this email before, or None."""
        number, _, seal = value.partition(".")
        return number if seal and hmac.compare_digest(self.seal(number, email).encode(), seal.encode("utf8", "replace")) else None

    def count_code(self, where, email, value):
        """One more code, asked for from this address, for this email, by a browser with this value."""
        self.count("sign_in", where)
        if number := email and self.remembers(value, email): return self.count("sign_in_known", number)
        if email: self.count_email(email)

    def count_email(self, email):
        for name in ("sign_in_email", "sign_in_email_day"): self.count(name, email.lower())

    def once(self, what, seconds):
        """Whether this is the first time. Also yes while Redis is away."""
        try: return bool(self.redis.set("once:" + what, 1, nx=True, ex=seconds))
        except redis.RedisError: return True

    def count_mail(self, email, value, sent):
        """One more mail with a code, for all together. sent: whether it really goes out. Only those count, or a few strangers with made-up
        emails could close the door for everyone. But when the door is closed it is closed for both, so nobody learns who is invited."""
        if self.remembers(value, email): return
        for name in ("sign_in_all", "sign_in_all_day"):
            try: self.count(name, "", sent)
            except TooMany:
                log.error(json.dumps({"too_many_codes": self.sizes[name][0]}))        # an alarm looks for this
                raise


def start():
    hour = config.number("CODES_AN_HOUR", SIZES["sign_in_all"][0], 1, 100_000)
    return Limits(config.address("REDIS_URL"), {**SIZES, "sign_in_all": (hour, HOUR), "sign_in_all_day": (config.number("CODES_A_DAY", 24 * hour, 1, 2_400_000), 24 * HOUR)})


def email_in(body):
    """What the body gives as email, for counting only. Whether it is one, the route decides."""
    try: email = json.loads(body)["email"]
    except (ValueError, TypeError, KeyError, RecursionError): return None
    return email.strip().lower() if isinstance(email, str) else None


def limit(name):
    def count(request: Request):
        from .identity import known                                  # here, because identity.py needs this file first
        limits = request.app.state.limits
        if not limits: return
        who = known(request)
        limits.count(name, who.id if who else address(request))

    async def count_sign_in(request: Request):
        limits, email = request.app.state.limits, email_in(await request.body())
        if not limits: return
        await run_in_threadpool(limits.count_code, address(request), email, request.cookies.get(KNOWN, ""))

    if name not in SIZES: raise KeyError(name)
    return count_sign_in if name == "sign_in" else count


def slots(name):
    """Work that uses a whole core: a few at a time, a short queue, and for the rest a quick no, which another copy or a later moment can turn into a yes."""
    at_once, waiting, seconds, each = SLOTS[name]
    places, working = threading.BoundedSemaphore(at_once + waiting), threading.BoundedSemaphore(at_once)
    having, lock = collections.Counter(), threading.Lock()

    def take(request: Request):
        from .identity import known
        person = known(request)
        who = person.id if person else address(request)
        with lock:                                                   # so that one person can't have every place
            if having[who] >= each: raise Busy(seconds)
            if not places.acquire(blocking=False): raise Busy(seconds)
            having[who] += 1
        try:
            if not working.acquire(timeout=seconds): raise Busy(seconds)
            try: yield
            finally: working.release()
        finally:
            with lock:
                having[who] -= 1
                if not having[who]: del having[who]
            places.release()
    return take
