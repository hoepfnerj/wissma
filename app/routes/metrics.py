"""Prometheus endpoint: GET /metrics.

Protected by its own token (WISSMA_METRICS_TOKEN, at least 16 characters), accepted as
`Authorization: Bearer <token>` or as the password of HTTP Basic auth (any user name), so it
works with both `authorization` and `basic_auth` in a Prometheus scrape config. Without the
variable the endpoint does not exist (404)."""

import base64
import binascii
import os
import secrets

from fastapi import APIRouter, HTTPException, Request, Response

from .. import metrics
from ..context import AppContext


def supplied_token(header: str) -> str:
    scheme, _, value = header.partition(" ")
    value = value.strip()
    if scheme.lower() == "bearer":
        return value
    if scheme.lower() == "basic":
        try:
            return base64.b64decode(value, validate=True).decode("utf-8").partition(":")[2]
        except (binascii.Error, UnicodeDecodeError):
            return ""
    return ""


def build(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    @router.get("/metrics")
    async def prometheus(request: Request):
        token = os.environ.get("WISSMA_METRICS_TOKEN", "")
        if not token:
            raise HTTPException(404)
        ctx.limit_check("bad_metrics", request)
        supplied = supplied_token(request.headers.get("authorization", ""))
        # bytes: compare_digest raises TypeError for non-ASCII str
        if not secrets.compare_digest(supplied.encode(), token.encode()):
            ctx.limits["bad_metrics"].add(ctx.client_ip(request))
            raise HTTPException(401, "Unauthorized", headers={"WWW-Authenticate": 'Basic realm="wissma metrics"'})
        return Response(metrics.render(ctx), media_type=metrics.CONTENT_TYPE,
                        headers={"Cache-Control": "no-store"})

    return router
