"""Client IP for rate limits.

By default we use the TCP peer (request.client.host). Behind a reverse
proxy that is the proxy itself — all users share one bucket.

Set TRUST_PROXY=true only when a trusted proxy overwrites X-Forwarded-For
/ X-Real-IP. We take the left-most (client) address and ignore the rest.
"""
from __future__ import annotations

import os
import ipaddress

from fastapi import Request

_TRUST_PROXY = os.getenv("TRUST_PROXY", "false").lower() in ("1", "true", "yes")


def _valid_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def client_ip(request: Request) -> str:
    if _TRUST_PROXY:
        xff = request.headers.get("x-forwarded-for") or ""
        first = xff.split(",")[0].strip()
        if first and _valid_ip(first):
            return first
        real = (request.headers.get("x-real-ip") or "").strip()
        if real and _valid_ip(real):
            return real
    if request.client and request.client.host:
        return request.client.host
    return "unknown"
