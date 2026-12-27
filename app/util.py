import datetime
import hashlib
import os
import secrets
import time
from zoneinfo import ZoneInfo

# No easily confused characters (0/O, 1/I, 2/Z, 5/S, 8/B ...)
CODE_ALPHABET = "ACDEFHJKLMNPRTUVWXY34679"


def static_version(root) -> str:
    """Short hash over the shipped frontend files (js/css/html). Changes with every
    release; the student page compares it with the one the server reports."""
    h = hashlib.sha1()
    for p in sorted(root.glob("*.html")) + sorted(root.glob("*.css")) + sorted((root / "js").glob("*.js")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def now_ms() -> int:
    return int(time.time() * 1000)


# Course codes: letters only (easier to type on an iPad), same unambiguous letters.
LETTER_ALPHABET = "".join(c for c in CODE_ALPHABET if c.isalpha())
COURSE_CODE_LENGTH = 5


def new_code(length: int, alphabet: str = CODE_ALPHABET) -> str:
    return "".join(secrets.choice(alphabet) for _ in range(length))


def new_course_code() -> str:
    return new_code(COURSE_CODE_LENGTH, LETTER_ALPHABET)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


SCHOOL_TZ = ZoneInfo(os.environ.get("WISSMA_TZ", "Europe/Berlin"))


def today_iso() -> str:
    """Today's date (YYYY-MM-DD) in the school's time zone, not the server's."""
    return datetime.datetime.now(SCHOOL_TZ).date().isoformat()


def school_time(ms: int) -> datetime.datetime:
    """A timestamp (ms) as local time of the school; the server (e.g. a
    container) usually runs on UTC."""
    return datetime.datetime.fromtimestamp(ms / 1000, SCHOOL_TZ)


class TokenBucket:
    """Allows `rate` events per second with bursts of up to `burst`."""

    def __init__(self, rate: float, burst: int):
        self.rate, self.burst = rate, burst
        self.tokens, self.last = float(burst), time.monotonic()

    def take(self) -> bool:
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False


class DistinctLimiter:
    """At most `limit` DIFFERENT values per `window` seconds, over everybody. The same value
    again counts once, so a class typing one wrong code over and over does not trip it,
    while someone trying out many codes does."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.seen: dict[str, float] = {}

    def reset(self) -> None:
        self.seen.clear()

    def _prune(self) -> None:
        cutoff = time.monotonic() - self.window
        for v in [v for v, t in self.seen.items() if t <= cutoff]:
            del self.seen[v]

    def blocked(self) -> bool:
        self._prune()
        return len(self.seen) >= self.limit

    def add(self, value: str) -> None:
        self._prune()
        if value not in self.seen and len(self.seen) < self.limit:  # bounded memory
            self.seen[value] = time.monotonic()


class SlidingLimiter:
    """At most `limit` events per `window` seconds per key (e.g. client IP), in memory."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.events: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        cutoff = time.monotonic() - self.window
        ev = [t for t in self.events.get(key, ()) if t > cutoff]
        if ev:
            self.events[key] = ev
        else:
            self.events.pop(key, None)
        return ev

    def blocked(self, key: str) -> bool:
        return len(self._recent(key)) >= self.limit

    def reset(self) -> None:
        self.events.clear()

    def count(self, key: str) -> int:
        return len(self._recent(key))

    def add(self, key: str) -> None:
        self.events.setdefault(key, self._recent(key)).append(time.monotonic())
        if len(self.events) > 20_000:  # keep memory bounded under a flood of distinct keys
            for k in list(self.events)[:5_000]:
                self._recent(k)
