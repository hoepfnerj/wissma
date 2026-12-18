import datetime
import hashlib
import os
import secrets
import time
from zoneinfo import ZoneInfo

# No easily confused characters (0/O, 1/I, 2/Z, 5/S, 8/B ...)
CODE_ALPHABET = "ACDEFHJKLMNPRTUVWXY34679"


def now_ms() -> int:
    return int(time.time() * 1000)


def new_code(length: int) -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


SCHOOL_TZ = ZoneInfo(os.environ.get("WISSMA_TZ", "Europe/Berlin"))


def today_iso() -> str:
    """Today's date (YYYY-MM-DD) in the school's time zone, not the server's."""
    return datetime.datetime.now(SCHOOL_TZ).date().isoformat()
