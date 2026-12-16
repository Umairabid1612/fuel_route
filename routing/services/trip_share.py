"""Short-lived cache of an already computed optimize response.

The id is an unguessable sharing token, not a location and not a database row.
``GET /api/v1/routes/plans/<id>/`` returns the stored JSON and does not route
or optimize again. Entries live in Django's database cache for
``ROUTING['TRIP_SHARE_TTL_S']`` (30 minutes) and then disappear.
"""

from __future__ import annotations

import re
import secrets
from typing import Any

from django.conf import settings
from django.core.cache import cache

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{22,64}$")
_KEY_PREFIX = "tripshare:v1:"


def trip_share_ttl_s() -> int:
    return int(settings.ROUTING["TRIP_SHARE_TTL_S"])


def new_share_token() -> str:
    return secrets.token_urlsafe(18)


def save_shared_trip(token: str, body: dict[str, Any]) -> None:
    if not _TOKEN_RE.fullmatch(token):
        raise ValueError("trip share token is not an opaque id")
    cache.set(_KEY_PREFIX + token, body, timeout=trip_share_ttl_s())


def load_shared_trip(token: str) -> dict[str, Any] | None:
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
        return None
    value = cache.get(_KEY_PREFIX + token)
    if not isinstance(value, dict):
        return None
    return value
