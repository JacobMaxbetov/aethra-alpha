"""QR login: create → scan → confirm → exchange with ECDSA proof-of-possession."""

import base64
from datetime import datetime, timedelta, timezone

from app.models.qr_login import QrLoginSession
from tests.helpers import (
    generate_p256,
    qr_proof_message,
    register,
    sign_raw_b64url,
)


def _blob(n: int = 16) -> str:
    return base64.b64encode(b"x" * n).decode()


async def _create(client, *, private_key=None, jwk=None):
    if private_key is None:
        private_key, jwk = generate_p256()
    resp = await client.post(
        "/api/auth/qr/create", json={"client_pubkey_jwk": jwk}
    )
    assert resp.status_code == 201, resp.text
    return private_key, resp.json()


async def _confirm(client, session_id: str, headers):
    _server_key, server_jwk = generate_p256()
    resp = await client.post(
        f"/api/auth/qr/{session_id}/confirm",
        json={
            "server_pubkey_jwk": server_jwk,
            "ciphertext": _blob(),
            "nonce": _blob(12),
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


async def test_full_qr_flow_and_single_use(client):
    device_b = await register(client)
    private_key, created = await _create(client)
    session_id = created["session_id"]
    exchange_token = created["exchange_token"]

    scan = await client.post(
        f"/api/auth/qr/{session_id}/scan", headers=device_b["headers"]
    )
    assert scan.status_code == 200

    await _confirm(client, session_id, device_b["headers"])

    status = await client.get(f"/api/auth/qr/{session_id}/status")
    assert status.status_code == 200
    assert status.json()["status"] == "confirmed"

    proof = sign_raw_b64url(
        private_key, qr_proof_message(session_id, exchange_token)
    )
    exchanged = await client.post(
        f"/api/auth/qr/{session_id}/exchange",
        json={"exchange_token": exchange_token, "client_proof": proof},
    )
    assert exchanged.status_code == 200, exchanged.text
    assert exchanged.json()["access_token"]

    replay = await client.post(
        f"/api/auth/qr/{session_id}/exchange",
        json={"exchange_token": exchange_token, "client_proof": proof},
    )
    assert replay.status_code == 410


async def test_exchange_requires_valid_token_and_proof(client):
    device_b = await register(client)
    private_key, created = await _create(client)
    session_id = created["session_id"]
    exchange_token = created["exchange_token"]
    await _confirm(client, session_id, device_b["headers"])

    wrong_token = await client.post(
        f"/api/auth/qr/{session_id}/exchange",
        json={
            "exchange_token": "y" * 32,
            "client_proof": sign_raw_b64url(
                private_key, qr_proof_message(session_id, "y" * 32)
            ),
        },
    )
    assert wrong_token.status_code == 403

    # A valid session_id+token is not enough without the ephemeral private key.
    wrong_key, _jwk = generate_p256()
    bad_proof = await client.post(
        f"/api/auth/qr/{session_id}/exchange",
        json={
            "exchange_token": exchange_token,
            "client_proof": sign_raw_b64url(
                wrong_key, qr_proof_message(session_id, exchange_token)
            ),
        },
    )
    assert bad_proof.status_code == 403

    # Correct proof still works after the rejected attempts.
    good = await client.post(
        f"/api/auth/qr/{session_id}/exchange",
        json={
            "exchange_token": exchange_token,
            "client_proof": sign_raw_b64url(
                private_key, qr_proof_message(session_id, exchange_token)
            ),
        },
    )
    assert good.status_code == 200


async def test_exchange_before_confirm_is_rejected(client):
    private_key, created = await _create(client)
    session_id = created["session_id"]
    exchange_token = created["exchange_token"]

    resp = await client.post(
        f"/api/auth/qr/{session_id}/exchange",
        json={
            "exchange_token": exchange_token,
            "client_proof": sign_raw_b64url(
                private_key, qr_proof_message(session_id, exchange_token)
            ),
        },
    )
    assert resp.status_code == 409


async def test_expired_confirmed_session_cannot_exchange(client, db_session):
    device_b = await register(client)
    private_key, created = await _create(client)
    session_id = created["session_id"]
    exchange_token = created["exchange_token"]
    await _confirm(client, session_id, device_b["headers"])

    row = await db_session.get(QrLoginSession, session_id)
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db_session.commit()

    resp = await client.post(
        f"/api/auth/qr/{session_id}/exchange",
        json={
            "exchange_token": exchange_token,
            "client_proof": sign_raw_b64url(
                private_key, qr_proof_message(session_id, exchange_token)
            ),
        },
    )
    assert resp.status_code == 410
