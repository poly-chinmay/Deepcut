"""How much one person, one address and one copy of the server may do (docs/hosted.md, "Sizes to start with").

Counts are in Redis, so all copies count together. Losing them loses nothing but the counts."""
import collections, hashlib, ipaddress, json, logging, threading, time
import redis
from fastapi import Request
from redis.backoff import NoBackoff
from redis.retry import Retry
from starlette.concurrency import run_in_threadpool
from . import config
from .db import Busy

log = logging.getLogger("deepcut")
MINUTE, HOUR = 60, 3600
SIZES = {"read": (300, MINUTE), "change": (300, MINUTE), "heavy": (60, MINUTE), "collect": (6, HOUR), "topic": (10, 24 * HOUR), "sign_in": (20, HOUR), "sign_in_email": (5, HOUR)}
SLOTS = {"heavy": (4, 2, 2, 3)}         # at once in this copy, how many more may wait, for how many seconds, and how many of all these one person may have
LATER = {"sign_in": "That was a lot of sign-in codes. Try again later.", "collect": "Deepcut has just looked for new videos. Try again later.",
         "topic": "You added a lot of topics today. Try again tomorrow."}
OUT = 1                                 # seconds without asking Redis again after it failed, so that an outage slows no one down

# A sliding window made of two counts: this window's, and the part of the last one that is still within reach. So after a burst room comes back
# bit by bit, not all at once as with a plain window. It takes two numbers for a person instead of one for each request. A refused request isn't counted, so trying again never makes the wait longer.
# The time is Redis's own, so the copies' clocks don't matter. Gives 0, or the seconds until there is room.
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

    def count(self, name, who):
        """Counts one more for `who`, an account's id, an address or an email. Raises TooMany."""
        key = f"limit:{name}:" + hashlib.blake2b(str(who).encode("utf8", "replace"), key=self.secret, digest_size=16).hexdigest()
        try:
            if time.monotonic() < self.out_until: raise redis.ConnectionError
            wait = self.script(keys=[key], args=self.sizes[name])
        except redis.RedisError as e:
            if time.monotonic() >= self.out_until:
                self.out_until = time.monotonic() + OUT
                log.error(json.dumps({"error": type(e).__name__, "at": ["limits"]}))
            if name.startswith("sign_in"): raise Busy(5, "Signing in doesn't work right now. Try again in a moment.") from e
            return                                                   # the edge's own limits still hold
        if wait: raise TooMany(wait, *[LATER[n] for n in LATER if name.startswith(n)])


def start(): return Limits(config.address("REDIS_URL"))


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
        await run_in_threadpool(limits.count, name, address(request))
        if email: await run_in_threadpool(limits.count, name + "_email", email)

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
