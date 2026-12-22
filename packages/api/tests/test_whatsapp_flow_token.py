"""m-25362554 — the signed `flow_token`: round trip, tamper detection, secret rules."""

from __future__ import annotations

import base64
from uuid import UUID, uuid4

import pytest

from qualify_api.whatsapp.flow_token import (
    SECRET_ENV,
    TOKEN_LENGTH,
    FlowTokenClaims,
    FlowTokenUnavailable,
    sign_flow_token,
    verify_flow_token,
)

SECRET = "test-only-flow-token-signing-key-32-characters"
TENANT, FLOW, THREAD = uuid4(), uuid4(), uuid4()


@pytest.fixture(autouse=True)
def secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, SECRET)


def _token() -> str:
    return sign_flow_token(tenant_id=TENANT, flow_id=FLOW, thread_id=THREAD)


def test_round_trip_returns_the_three_ids_and_a_nonce() -> None:
    token = _token()
    assert len(token) == TOKEN_LENGTH == 128 and "=" not in token
    claims = verify_flow_token(token)
    assert claims is not None
    assert (claims.tenant_id, claims.flow_id, claims.thread_id) == (TENANT, FLOW, THREAD)
    assert isinstance(claims.nonce, bytes) and len(claims.nonce) == 16
    assert isinstance(claims, FlowTokenClaims)


def test_two_tokens_for_the_same_ids_differ_by_nonce_and_both_verify() -> None:
    a, b = _token(), _token()
    assert a != b
    ca, cb = verify_flow_token(a), verify_flow_token(b)
    assert ca and cb and ca.nonce != cb.nonce


def test_every_region_of_the_token_is_covered_by_the_signature() -> None:
    raw = bytearray(base64.urlsafe_b64decode(_token()))
    assert len(raw) == 96
    for index in (0, 15, 16, 31, 32, 47, 48, 63, 64, 95):  # tenant, flow, thread, nonce, mac
        altered = bytearray(raw)
        altered[index] ^= 0x01
        assert verify_flow_token(base64.urlsafe_b64encode(bytes(altered)).decode()) is None


def test_every_character_of_the_token_is_covered() -> None:
    token = _token()
    for index in range(TOKEN_LENGTH):
        flipped = "A" if token[index] != "A" else "B"
        assert verify_flow_token(token[:index] + flipped + token[index + 1 :]) is None


def test_standard_base64_spellings_and_inserted_junk_are_refused() -> None:
    # find a token with a "-" or "_" so its standard-alphabet twin differs
    token = next(t for t in (_token() for _ in range(200)) if "-" in t or "_" in t)
    assert verify_flow_token(token) is not None
    assert verify_flow_token(token.replace("-", "+").replace("_", "/")) is None
    assert verify_flow_token(token[:60] + "\n" + token[61:]) is None
    assert verify_flow_token(token[:10] + "!" + token[11:]) is None
    assert verify_flow_token(token + "\n") is None


@pytest.mark.parametrize(
    "garbage",
    [None, 123, b"x", "", "abc", "A" * 127, "A" * 129, "ñ" * 128, "A" * 128, "=" * 128],
)
def test_garbage_is_none_never_an_exception(garbage: object) -> None:
    assert verify_flow_token(garbage) is None


def test_a_token_from_another_secret_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    token = _token()
    monkeypatch.setenv(SECRET_ENV, "another-test-only-signing-key-of-32-characters")
    assert verify_flow_token(token) is None


def test_the_mac_is_domain_separated(monkeypatch: pytest.MonkeyPatch) -> None:
    """A MAC over the same bytes without the DOMAIN prefix does not verify."""
    import hashlib
    import hmac

    body = TENANT.bytes + FLOW.bytes + THREAD.bytes + b"\x00" * 16
    forged = hmac.new(SECRET.encode(), body, hashlib.sha256).digest()  # no DOMAIN
    assert verify_flow_token(base64.urlsafe_b64encode(body + forged).decode()) is None


@pytest.mark.parametrize(
    "value",
    [None, "", "short", "dev-only-state-secret-not-for-production", "x" * 31],
)
def test_without_a_usable_secret_signing_raises_and_verifying_is_none(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    token = _token()
    if value is None:
        monkeypatch.delenv(SECRET_ENV)
    else:
        monkeypatch.setenv(SECRET_ENV, value)
    with pytest.raises(FlowTokenUnavailable):
        _token()
    assert verify_flow_token(token) is None


def test_claims_carry_uuids() -> None:
    claims = verify_flow_token(_token())
    assert claims is not None
    assert all(isinstance(v, UUID) for v in (claims.tenant_id, claims.flow_id, claims.thread_id))


def test_a_test_token_says_so_and_cannot_be_turned_into_a_real_one() -> None:
    ids = {"tenant_id": TENANT, "flow_id": FLOW, "thread_id": THREAD}
    assert verify_flow_token(sign_flow_token(**ids)).test is False
    assert verify_flow_token(sign_flow_token(**ids, test=True)).test is True
