"""Check the sign-in that Cloudflare Access does for the edit pages.

Cloudflare Access sits in front of /admin. A visitor signs in there. Access then
adds a signed token to each request it passes on. This module checks that token.

A request that goes around Access has no token, or a token that fails here.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable

import jwt
from jwt.algorithms import RSAAlgorithm

from app.config import Settings

log = logging.getLogger("ruck.access")

# Access puts the token in this request header.
TOKEN_HEADER = "cf-access-jwt-assertion"
# Access signs each token with RS256. Accept no other algorithm.
ALGORITHMS = ["RS256"]
# Allow this many seconds between this clock and the Cloudflare clock.
CLOCK_LEEWAY_S = 60
# Wait this long before asking Cloudflare for its keys again.
KEY_REFRESH_WAIT_S = 60
FETCH_TIMEOUT_S = 5

NO_TOKEN = "The desk opens only at the public address, after sign-in."
BAD_TOKEN = "That sign-in is not valid. Sign in again."
WRONG_ACCOUNT = "That account may not edit."


class AccessDenied(Exception):
    """The visitor may not edit. The message is safe to show the visitor."""


def fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=FETCH_TIMEOUT_S) as response:  # noqa: S310
        return json.load(response)


class AccessKeys:
    """The public keys that Cloudflare Access signs with.

    Access changes its key each 6 weeks. Ask Cloudflare for the keys again when a
    token names a key that is not here.
    """

    def __init__(
        self,
        certs_url: str,
        *,
        fetch: Callable[[str], dict] = fetch_json,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._certs_url = certs_url
        self._fetch = fetch
        self._clock = clock
        self._keys: dict[str, object] = {}
        self._last_fetch: float | None = None
        self._lock = threading.Lock()

    def key_for(self, key_id: str):
        """Return the key with this id. Return None when Cloudflare has no such key."""
        with self._lock:
            if key_id not in self._keys and self._may_fetch():
                self._load()
            return self._keys.get(key_id)

    def _may_fetch(self) -> bool:
        # A stranger can send tokens that name keys that do not exist.
        # Do not ask Cloudflare again for each one.
        return self._last_fetch is None or self._clock() - self._last_fetch >= KEY_REFRESH_WAIT_S

    def _load(self) -> None:
        self._last_fetch = self._clock()
        try:
            key_set = self._fetch(self._certs_url)
            keys = {
                entry["kid"]: RSAAlgorithm.from_jwk(entry)
                for entry in key_set["keys"]
                if entry.get("kty") == "RSA" and entry.get("kid")
            }
        except Exception as error:  # noqa: BLE001
            # Keep the keys from the last good answer. Old keys stay valid for 7 days.
            log.warning("Could not get the Cloudflare Access keys: %s", type(error).__name__)
            return
        self._keys = keys


class AccessCheck:
    """Decide if a token from Cloudflare Access lets the visitor edit."""

    def __init__(self, *, issuer: str, audience: str, emails: frozenset[str], keys: AccessKeys) -> None:
        self._issuer = issuer
        self._audience = audience
        self._emails = emails
        self._keys = keys

    def editor_for(self, token: str | None) -> str:
        """Return the email of the signed-in editor. Raise AccessDenied in each other case."""
        if not token:
            raise AccessDenied(NO_TOKEN)

        try:
            key_id = jwt.get_unverified_header(token).get("kid")
        except jwt.PyJWTError:
            log.warning("Refused a token: it is not a token.")
            raise AccessDenied(BAD_TOKEN) from None

        key = self._keys.key_for(key_id) if isinstance(key_id, str) else None
        if key is None:
            log.warning("Refused a token: no Cloudflare Access key matches it.")
            raise AccessDenied(BAD_TOKEN)

        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=ALGORITHMS,
                # The token must be for this application, from this Cloudflare team.
                audience=self._audience,
                issuer=self._issuer,
                leeway=CLOCK_LEEWAY_S,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.PyJWTError as error:
            log.warning("Refused a token: %s", type(error).__name__)
            raise AccessDenied(BAD_TOKEN) from None

        # The Access policy decides who can sign in. Check the email here too,
        # so that a mistake in the policy does not open the edit pages.
        email = claims.get("email")
        if not isinstance(email, str) or email.strip().lower() not in self._emails:
            log.warning("Refused a sign-in: the email is not in ACCESS_EMAILS.")
            raise AccessDenied(WRONG_ACCOUNT)

        return email


def build_access_check(settings: Settings) -> AccessCheck | None:
    """Build the check from the settings. Return None while a setting is missing."""
    if settings.access_missing:
        log.warning(
            "Sign-in is not set up. The edit pages stay locked. Missing: %s",
            ", ".join(settings.access_missing),
        )
        return None

    return AccessCheck(
        issuer=settings.access_issuer,
        audience=settings.access_aud,
        emails=settings.access_emails,
        keys=AccessKeys(settings.access_certs_url),
    )
