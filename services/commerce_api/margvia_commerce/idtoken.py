"""Outbound auth for commerce_api's server-to-server calls (PRD sections 21, 26).

Local mode authenticates internal calls with the demo-only shared token
(``X-Margvia-Internal``) and nothing else. On GCP the callee (agent_runtime)
runs behind an IAM-gated Cloud Run ingress, which only lets a request through
when it carries ``Authorization: Bearer <Google-signed ID token>`` whose
``aud`` claim is the callee's base URL — build plan Phase 6.5 item (c).

:func:`internal_call_headers` is the single helper every commerce_api ->
internal-service call should build its headers with: it always emits the
shared token plus the W3C trace context, and adds the bearer only when
``settings.mode == "gcp"``. Outside gcp mode this module is inert and
``google.auth`` is never imported: the import lives inside
:func:`_fetch_with_google`, mirroring the lazy imports of the
``margvia_platform.gcp`` adapters.

Tokens are cached per audience and refreshed :data:`EXPIRY_SLACK_SECONDS`
before their ``exp`` claim, so a steady stream of compiles costs one metadata
-server round trip per hour rather than one per request.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from margvia_obs import inject_headers
from margvia_platform.settings import Settings

from .security import INTERNAL_HEADER

logger = logging.getLogger(__name__)

AUTHORIZATION_HEADER = "Authorization"

#: Refresh a cached token this many seconds before it actually expires, so a
#: token can never expire in flight between the cache read and the callee's
#: validation.
EXPIRY_SLACK_SECONDS = 300.0

#: Assumed lifetime when the ``exp`` claim cannot be read (Google ID tokens
#: live one hour); only ever used to decide when to refresh.
DEFAULT_LIFETIME_SECONDS = 3600.0


class IdTokenUnavailableError(RuntimeError):
    """A Google ID token could not be minted.

    Raised for missing/broken Application Default Credentials, an unreachable
    metadata server or an IAM denial. Callers translate it into a clean 5xx —
    it must never surface as an unhandled exception.
    """


@dataclass(frozen=True)
class _CachedToken:
    token: str
    expires_at: float  # seconds since epoch


class GoogleIdTokenProvider:
    """Per-audience cache of Google-signed ID tokens for IAM-gated callees.

    ``fetcher`` is the seam tests use to stand in for the blocking
    ``google.oauth2.id_token.fetch_id_token`` call (production leaves it
    ``None``); ``now`` is the epoch-seconds clock used for expiry decisions.
    The instance is safe to share across coroutines: the cache is guarded by a
    plain lock and the blocking fetch runs on a worker thread. Two concurrent
    misses may fetch twice — harmless, and cheaper than serializing every call
    behind an event-loop-bound lock.
    """

    def __init__(
        self,
        *,
        fetcher: Callable[[str], str] | None = None,
        now: Callable[[], float] | None = None,
        slack_seconds: float = EXPIRY_SLACK_SECONDS,
    ) -> None:
        self._fetcher = fetcher if fetcher is not None else _fetch_with_google
        self._now = now if now is not None else time.time
        self._slack = max(slack_seconds, 0.0)
        self._cache: dict[str, _CachedToken] = {}
        self._lock = threading.Lock()

    async def token_for(self, audience: str) -> str:
        """Return a valid ID token for ``audience`` (the callee's base URL).

        Raises :class:`IdTokenUnavailableError` if a fresh token is needed and
        cannot be obtained.
        """
        cached = self._cached(audience)
        if cached is not None:
            return cached
        token = await asyncio.to_thread(self._fetch, audience)
        expiry = _unverified_expiry(token)
        if expiry is None:
            expiry = self._now() + DEFAULT_LIFETIME_SECONDS
        with self._lock:
            self._cache[audience] = _CachedToken(token=token, expires_at=expiry)
        return token

    # -- internals -----------------------------------------------------------

    def _cached(self, audience: str) -> str | None:
        with self._lock:
            entry = self._cache.get(audience)
        if entry is None or entry.expires_at - self._slack <= self._now():
            return None
        return entry.token

    def _fetch(self, audience: str) -> str:
        """Blocking fetch (runs on a worker thread); never leaks a raw error."""
        try:
            token = self._fetcher(audience)
        except Exception as exc:  # noqa: BLE001 - any failure is the same outcome
            raise IdTokenUnavailableError(
                f"could not mint a Google ID token for audience {audience!r}: {exc}"
            ) from exc
        if not token:
            raise IdTokenUnavailableError(
                f"the ID token fetched for audience {audience!r} was empty"
            )
        return str(token)


def _fetch_with_google(audience: str) -> str:
    """Mint an ID token from Application Default Credentials (GCP mode only).

    On Cloud Run this reads the instance metadata server; locally it would
    need ADC, which is why nothing outside the gcp branch ever calls it.
    """
    from google.auth.transport.requests import Request  # lazy: gcp mode only
    from google.oauth2.id_token import fetch_id_token  # lazy: gcp mode only

    return str(fetch_id_token(Request(), audience))


def _unverified_expiry(token: str) -> float | None:
    """The ``exp`` claim of ``token`` in epoch seconds, or ``None`` if unreadable.

    The signature is deliberately not verified: this value only drives cache
    refresh on the caller side — the callee's IAM check is what actually
    validates the token.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return None
    payload = parts[1]
    try:
        decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        claims = json.loads(decoded)
        return float(claims["exp"])
    except (ValueError, TypeError, KeyError, binascii.Error, UnicodeDecodeError):
        return None


async def internal_call_headers(
    settings: Settings,
    *,
    audience: str,
    provider: GoogleIdTokenProvider,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    """Headers for one commerce_api -> internal service HTTP call.

    Always carries the ``X-Margvia-Internal`` shared token and the outgoing
    trace context; in gcp mode it additionally carries
    ``Authorization: Bearer <ID token>`` minted for ``audience`` (the callee's
    base URL, e.g. ``settings.agent_runtime_url``). In local mode the result is
    exactly what the call sites sent before this module existed.

    Raises :class:`IdTokenUnavailableError` when the bearer is required but
    cannot be minted; callers map that to a 503.
    """
    headers = inject_headers({INTERNAL_HEADER: settings.internal_token, **(extra or {})})
    if settings.mode == "gcp":
        headers[AUTHORIZATION_HEADER] = f"Bearer {await provider.token_for(audience)}"
    return headers
