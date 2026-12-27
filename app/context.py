"""Shared application context: services plus auth and rate-limit helpers
that the routers depend on."""

import pathlib
import secrets

from fastapi import Header, HTTPException, Request

from . import ai
from .db import DB
from .i18n import LANGUAGES, I18n
from .live import Live
from .metrics import Metrics
from .schemas import DeviceAuth
from .util import DistinctLimiter, SlidingLimiter, hash_secret, new_code, now_ms, static_version

BASE = pathlib.Path(__file__).resolve().parent.parent
STATIC = BASE / "static"
SETUP_CODE_TTL_MS = 7 * 24 * 3600 * 1000


class AppContext:
    def __init__(self, db: DB, i18n: I18n, live: Live, admin_token: str):
        self.db = db
        self.i18n = i18n
        self.live = live
        self.version = static_version(STATIC)  # one per server start = per release
        live.version = self.version
        self.admin_token = admin_token
        self.metrics = Metrics()
        # Abuse limits per client IP, generous on purpose: a whole school may sit
        # behind ONE address (30 iPads register within a minute). They stop
        # scripts, not classes.
        self.max_course_students = 60  # devices per course; stops fake-student floods
        self.limits = {
            "new_device": SlidingLimiter(300, 600),  # registrations per 10 min
            # wrong course codes per 10 min (5 letters: ~2.5M codes). The per-IP limit is
            # generous because one student could otherwise lock out a class behind the
            # same school address; the strict limit is per device.
            "bad_join": SlidingLimiter(150, 600),
            "bad_join_device": SlidingLimiter(10, 600),  # per device id
            # Over ALL addresses: different wrong codes per hour. Stops guessing with many IPs or
            # many freshly made devices. While it is full, only addresses that sent a wrong code
            # themselves this hour (bad_join_hour) are refused; everybody else can still join, so
            # an attacker mostly locks out himself. Running lessons and registered iPads are
            # unaffected. Typing the same wrong code over and over counts once.
            "bad_join_all": DistinctLimiter(200, 3600),
            "bad_join_hour": SlidingLimiter(10**9, 3600),  # wrong codes per IP in the last hour (count only)
            # Setup page (exposed, grants a teacher login): strict. Every attempt counts per IP,
            # wrong ones even stricter, and wrong ones are also capped over ALL addresses.
            "claim_try": SlidingLimiter(15, 600),    # attempts per IP per 10 min
            "bad_claim": SlidingLimiter(5, 3600),    # wrong setup codes per IP per hour
            "bad_claim_all": SlidingLimiter(30, 3600),  # wrong setup codes overall per hour
            # Admin token: only failures count. After 5 wrong tokens an address is locked for the
            # hour. The overall cap only refuses addresses that sent wrong tokens themselves, so a
            # distributed attacker cannot lock the real admin (on a clean address) out.
            "bad_admin": SlidingLimiter(5, 3600),       # wrong tokens per IP per hour
            "bad_admin_all": SlidingLimiter(30, 3600),  # wrong tokens overall per hour
            "bad_metrics": SlidingLimiter(20, 3600),    # wrong /metrics tokens per IP per hour
            # Recovery codes (8 characters, like a password): same scheme as the course codes
            # above, but stricter per address, since a code gives a whole identity.
            "bad_restore": SlidingLimiter(10, 600),
            "bad_restore_all": DistinctLimiter(200, 3600),
            "bad_restore_hour": SlidingLimiter(10**9, 3600),
            # AI question generation (protects the Mistral credits and its rate limit): per teacher and overall
            "ai_teacher": SlidingLimiter(20, 3600),
            "ai_all": SlidingLimiter(200, 3600),
        }

    @staticmethod
    def ai_enabled() -> bool:
        return ai.enabled()

    def t(self, key: str, lang: str | None = None) -> str:
        """Text in `lang`; without: the installation's default language."""
        return self.i18n.t(key, lang)

    def tr(self, lang: str | None):
        return self.i18n.translator(lang)

    @staticmethod
    def request_lang(request: Request) -> str | None:
        """Language for errors of requests without a signed-in teacher: the
        page sends the language it currently shows in `X-Lang`."""
        lang = request.headers.get("x-lang")
        return lang if lang in LANGUAGES else None

    # ------------------------------------------------------------ rate limits
    @staticmethod
    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "?"

    def limit_check(self, name: str, request: Request) -> None:
        if self.limits[name].blocked(self.client_ip(request)):
            raise HTTPException(429, self.t("err.too_many", self.request_lang(request)),
                                headers={"Retry-After": "300"})

    # ------------------------------------------------------------ auth
    def teacher_from_token(self, token: str) -> dict | None:
        if not token:
            return None
        return self.db.one(
            "SELECT t.id, t.name, t.school_id, s.name AS school, s.language AS lang, s.year_end, "
            "k.id AS token_id "
            "FROM teacher_tokens k JOIN teachers t ON t.id=k.teacher_id "
            "JOIN schools s ON s.id=t.school_id "
            "WHERE k.token_hash=? AND t.active=1",
            hash_secret(token))

    async def teacher_auth(self, request: Request, authorization: str = Header(default="")) -> dict:
        row = self.teacher_from_token(authorization.removeprefix("Bearer ").strip())
        if not row:
            raise HTTPException(401, self.t("err.unauthorized", self.request_lang(request)))
        return row

    async def admin_auth(self, request: Request, authorization: str = Header(default="")) -> None:
        self.limit_check("bad_admin", request)
        if self.limits["bad_admin_all"].blocked("*") and self.limits["bad_admin"].count(self.client_ip(request)):
            raise HTTPException(429, self.t("err.too_many", self.request_lang(request)),
                                headers={"Retry-After": "600"})
        # bytes: compare_digest raises TypeError for non-ASCII str (-> 500)
        if not secrets.compare_digest(authorization.removeprefix("Bearer ").strip().encode(),
                                      self.admin_token.encode()):
            self.limits["bad_admin"].add(self.client_ip(request))
            self.limits["bad_admin_all"].add("*")
            raise HTTPException(401, self.t("err.unauthorized", self.request_lang(request)))

    def device_auth(self, a: DeviceAuth) -> dict:
        dev = self.db.one("SELECT * FROM devices WHERE id=?", a.id)
        if not dev or not secrets.compare_digest(dev["secret_hash"], hash_secret(a.secret)):
            raise HTTPException(401, self.t("err.device_unknown"))
        return dev

    # ------------------------------------------------------------ shared lookups
    def own_course(self, teacher: dict, course_id: int) -> dict:
        c = self.db.one("SELECT * FROM courses WHERE id=? AND teacher_id=? AND archived=0",
                        course_id, teacher["id"])
        if not c:
            raise HTTPException(404, self.t("err.course_not_found", teacher["lang"]))
        return c

    def create_setup_code(self, teacher_id: int) -> dict:
        code = new_code(8)
        expires = now_ms() + SETUP_CODE_TTL_MS
        self.db.run("INSERT INTO setup_codes(code, teacher_id, expires_at) VALUES(?,?,?)",
                    code, teacher_id, expires)
        return {"code": f"{code[:4]}-{code[4:]}", "link": f"/teacher?setup={code}", "expires_at": expires}
