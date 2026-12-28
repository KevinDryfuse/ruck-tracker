"""The sign-in check for the edit pages.

These tests make their own key pair and sign their own tokens. A fake stands in
for the Cloudflare address that publishes the keys, so no test uses the network.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import replace

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from app.access import KEY_REFRESH_WAIT_S, TOKEN_HEADER, AccessCheck, AccessKeys, build_access_check
from app.config import EDIT_AUTH_ACCESS

TEAM = "trailteam.cloudflareaccess.com"
ISSUER = f"https://{TEAM}"
AUD = "a" * 64
ME = "me@example.com"

GOOD_FORM = {"date": "2027-01-01", "miles": "4"}


class Signer:
    """One key pair, like the pair that Cloudflare Access signs with."""

    def __init__(self, key_id: str) -> None:
        self.key_id = key_id
        self.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    @property
    def public_entry(self) -> dict:
        """The public key, in the format of the Cloudflare key list."""
        entry = RSAAlgorithm.to_jwk(self.private_key.public_key(), as_dict=True)
        return {**entry, "kid": self.key_id, "alg": "RS256", "use": "sig"}

    @property
    def public_pem(self) -> bytes:
        return self.private_key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )

    def sign(self, claims: dict, *, key_id: str | None = None) -> str:
        return jwt.encode(claims, self.private_key, algorithm="RS256", headers={"kid": key_id or self.key_id})


class Certs:
    """A stand-in for the Cloudflare address that publishes the keys."""

    def __init__(self, *signers: Signer) -> None:
        self.signers = list(signers)
        self.calls = 0
        self.broken = False

    def __call__(self, url: str) -> dict:
        self.calls += 1
        if self.broken:
            raise OSError("no network")
        return {"keys": [signer.public_entry for signer in self.signers]}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(scope="module")
def cloudflare() -> Signer:
    return Signer("key-1")


@pytest.fixture(scope="module")
def next_key() -> Signer:
    return Signer("key-2")


@pytest.fixture(scope="module")
def stranger() -> Signer:
    return Signer("key-1")


@pytest.fixture
def certs(cloudflare) -> Certs:
    return Certs(cloudflare)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def app(make_app, certs, clock):
    """The app as it runs on the internet, with sign-in set up."""
    check = AccessCheck(
        issuer=ISSUER,
        audience=AUD,
        emails=frozenset({ME}),
        keys=AccessKeys(f"{ISSUER}/cdn-cgi/access/certs", fetch=certs, clock=clock),
    )
    return make_app(
        edit_auth=EDIT_AUTH_ACCESS,
        access=check,
        access_team_domain=TEAM,
        access_aud=AUD,
        access_emails=frozenset({ME}),
    )


def claims(**changes) -> dict:
    """The claims of a good token. Give a claim as None to leave it out."""
    now = int(time.time())
    values = {
        "aud": [AUD],
        "email": ME,
        "exp": now + 300,
        "iat": now,
        "nbf": now,
        "iss": ISSUER,
        "type": "app",
        "sub": "user-1",
        **changes,
    }
    return {name: value for name, value in values.items() if value is not None}


def with_token(token: str) -> dict:
    return {TOKEN_HEADER: token}


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def handmade_token(header: dict, payload: dict, *, secret: bytes | None = None) -> str:
    """Build a token by hand, for the kinds that the token library refuses to make."""
    signed_part = f"{encode(json.dumps(header).encode())}.{encode(json.dumps(payload).encode())}"
    signature = hmac.new(secret, signed_part.encode(), hashlib.sha256).digest() if secret else b""
    return f"{signed_part}.{encode(signature)}"


# ---------- The good path ----------


def test_signed_in_editor_opens_the_desk(app, client_for, cloudflare):
    response = client_for(app).get("/admin", headers=with_token(cloudflare.sign(claims())))

    assert response.status_code == 200
    assert "The desk" in response.text


def test_signed_in_editor_saves_a_ruck(app, client_for, cloudflare, all_rucks):
    response = client_for(app).post("/admin/rucks/new", data=GOOD_FORM, headers=with_token(cloudflare.sign(claims())))

    assert response.status_code == 303
    assert len(all_rucks(app)) == 1


def test_email_match_ignores_capital_letters(app, client_for, cloudflare):
    token = cloudflare.sign(claims(email="Me@Example.com"))

    assert client_for(app).get("/admin", headers=with_token(token)).status_code == 200


def test_public_pages_need_no_sign_in(app, client_for):
    client = client_for(app)

    assert client.get("/").status_code == 200
    assert client.get("/rucks").status_code == 200


# ---------- No token, or not a token ----------


def test_no_token_is_refused(app, client_for, all_rucks):
    client = client_for(app)

    page = client.get("/admin")
    save = client.post("/admin/rucks/new", data=GOOD_FORM)

    assert page.status_code == 403
    assert "This gate is locked" in page.text
    assert save.status_code == 403
    assert all_rucks(app) == []


def test_token_in_the_cookie_only_is_refused(app, client_for, cloudflare):
    # Access also sets a cookie. Cloudflare says to trust the header, so the cookie alone is not enough.
    cookie = {"cookie": f"CF_Authorization={cloudflare.sign(claims())}"}

    assert client_for(app).get("/admin", headers=cookie).status_code == 403


@pytest.mark.parametrize("junk", ["not-a-token", "a.b.c", "....", "Bearer abc"])
def test_junk_in_the_header_is_refused(app, client_for, junk):
    assert client_for(app).get("/admin", headers=with_token(junk)).status_code == 403


# ---------- A real token for the wrong thing ----------


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": ["b" * 64]},
        {"aud": None},
        {"iss": "https://someone-else.cloudflareaccess.com"},
        {"iss": None},
        {"exp": int(time.time()) - 3600},
        {"exp": None},
        {"nbf": int(time.time()) + 3600},
    ],
    ids=["other-app", "no-app", "other-team", "no-team", "expired", "no-expiry", "not-yet-valid"],
)
def test_token_with_a_bad_claim_is_refused(app, client_for, cloudflare, changes):
    token = cloudflare.sign(claims(**changes))

    assert client_for(app).get("/admin", headers=with_token(token)).status_code == 403


@pytest.mark.parametrize("email", ["someone@example.com", "me@example.com.evil.test", "", None, 42])
def test_other_account_is_refused(app, client_for, cloudflare, all_rucks, email):
    # The token is good, so the visitor did sign in. The account is not on the list.
    token = cloudflare.sign(claims(email=email))
    client = client_for(app)

    page = client.get("/admin", headers=with_token(token))
    save = client.post("/admin/rucks/new", data=GOOD_FORM, headers=with_token(token))

    assert page.status_code == 403
    assert "That account may not edit." in page.text
    assert save.status_code == 403
    assert all_rucks(app) == []


# ---------- A forged token ----------


def test_token_signed_with_another_key_is_refused(app, client_for, stranger):
    # The stranger names the real key and signs with their own.
    token = stranger.sign(claims())

    assert client_for(app).get("/admin", headers=with_token(token)).status_code == 403


def test_unsigned_token_is_refused(app, client_for, cloudflare):
    token = handmade_token({"alg": "none", "typ": "JWT", "kid": cloudflare.key_id}, claims())

    assert client_for(app).get("/admin", headers=with_token(token)).status_code == 403


def test_token_signed_with_the_public_key_as_a_password_is_refused(app, client_for, cloudflare):
    # The public key is not a secret. A token that uses it as a password must fail.
    header = {"alg": "HS256", "typ": "JWT", "kid": cloudflare.key_id}
    token = handmade_token(header, claims(), secret=cloudflare.public_pem)

    assert client_for(app).get("/admin", headers=with_token(token)).status_code == 403


def test_token_with_no_key_id_is_refused(app, client_for, cloudflare):
    token = jwt.encode(claims(), cloudflare.private_key, algorithm="RS256")

    assert client_for(app).get("/admin", headers=with_token(token)).status_code == 403


# ---------- The keys ----------


def test_keys_are_fetched_once_for_many_requests(app, client_for, cloudflare, certs):
    client = client_for(app)

    for _ in range(3):
        assert client.get("/admin", headers=with_token(cloudflare.sign(claims()))).status_code == 200

    assert certs.calls == 1


def test_new_key_works_after_cloudflare_changes_keys(app, client_for, cloudflare, next_key, certs, clock):
    client = client_for(app)
    assert client.get("/admin", headers=with_token(cloudflare.sign(claims()))).status_code == 200

    # Cloudflare starts to sign with a new key. The old key stays in the list for a time.
    certs.signers = [next_key, cloudflare]
    new_token = with_token(next_key.sign(claims()))
    too_soon = client.get("/admin", headers=new_token)
    clock.now += KEY_REFRESH_WAIT_S
    after_the_wait = client.get("/admin", headers=new_token)

    assert too_soon.status_code == 403
    assert after_the_wait.status_code == 200
    assert certs.calls == 2
    assert client.get("/admin", headers=with_token(cloudflare.sign(claims()))).status_code == 200


def test_unknown_keys_do_not_flood_cloudflare(app, client_for, next_key, certs):
    client = client_for(app)

    for _ in range(5):
        assert client.get("/admin", headers=with_token(next_key.sign(claims()))).status_code == 403

    assert certs.calls == 1


def test_no_answer_from_cloudflare_refuses_and_then_recovers(app, client_for, cloudflare, certs, clock):
    client = client_for(app)
    token = with_token(cloudflare.sign(claims()))

    certs.broken = True
    while_down = client.get("/admin", headers=token)
    certs.broken = False
    clock.now += KEY_REFRESH_WAIT_S
    when_back = client.get("/admin", headers=token)

    assert while_down.status_code == 403
    assert when_back.status_code == 200


def test_known_keys_stay_when_a_later_fetch_fails(app, client_for, cloudflare, next_key, certs, clock):
    client = client_for(app)
    assert client.get("/admin", headers=with_token(cloudflare.sign(claims()))).status_code == 200

    certs.broken = True
    clock.now += KEY_REFRESH_WAIT_S
    assert client.get("/admin", headers=with_token(next_key.sign(claims()))).status_code == 403

    assert client.get("/admin", headers=with_token(cloudflare.sign(claims()))).status_code == 200


# ---------- The settings ----------


def test_missing_settings_keep_the_desk_locked(make_app, client_for, cloudflare):
    # Access mode with no team, no AUD tag and no emails. A good token changes nothing.
    app = make_app(edit_auth=EDIT_AUTH_ACCESS)

    response = client_for(app).get("/admin", headers=with_token(cloudflare.sign(claims())))

    assert response.status_code == 403
    assert "Sign-in is not set up yet." in response.text


@pytest.mark.parametrize("gone", ["access_team_domain", "access_aud", "access_emails"])
def test_one_missing_setting_builds_no_check(settings, gone):
    complete = replace(settings, access_team_domain=TEAM, access_aud=AUD, access_emails=frozenset({ME}))
    empty = frozenset() if gone == "access_emails" else ""

    assert build_access_check(complete) is not None
    assert build_access_check(replace(complete, **{gone: empty})) is None
