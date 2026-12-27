"""Recovery codes: a student gets their nickname, points and courses back on a new iPad (or after
the web app's data was deleted) by typing a code that the old iPad showed.

The code is random (8 characters of an alphabet without confusable ones, ~37 bits), shown as
`ABCD-EFGH`, and only its hash is stored. Whoever knows it can take over the identity, so it
is as secret as the device secret, and guessing is limited like guessing course codes."""

import re
import sqlite3

from .db import DB
from .util import CODE_ALPHABET, hash_secret, new_code

CODE_LENGTH = 8


def normalize(code: str) -> str:
    """What the student typed -> the bare characters (case, spaces and dashes don't matter)."""
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def issue(db: DB, device_id: str) -> str:
    """Make a new code for the device; the previous one stops working. Returns it for display."""
    for _ in range(5):
        code = new_code(CODE_LENGTH, CODE_ALPHABET)
        try:
            db.run("UPDATE devices SET recovery_hash=? WHERE id=?", hash_secret(code), device_id)
        except sqlite3.IntegrityError:  # the same code belongs to another device: draw again
            continue
        return f"{code[:4]}-{code[4:]}"
    raise RuntimeError("could not issue a recovery code")


def find(db: DB, code: str) -> dict | None:
    """The device a code belongs to (id, nickname, emoji), or None."""
    bare = normalize(code)
    if len(bare) != CODE_LENGTH:
        return None
    return db.one("SELECT id, nickname, emoji FROM devices WHERE recovery_hash=?", hash_secret(bare))
