"""Small HTTP/crypto helpers shared by tests."""
from __future__ import annotations

import base64
import uuid

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

DEFAULT_PASSWORD = "correct horse battery staple"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


async def register(client, username: str | None = None, password: str = DEFAULT_PASSWORD):
    username = username or f"u{uuid.uuid4().hex[:12]}"
    resp = await client.post(
        "/api/auth/register",
        json={"username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {
        "username": username,
        "password": password,
        "id": await me_id(client, token),
        "headers": {"Authorization": f"Bearer {token}"},
        "token": token,
    }


async def me_id(client, token: str) -> int:
    resp = await client.get(
        "/api/users/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200, resp.text
    return int(resp.json()["id"])


async def create_chat(client, headers, participant_ids: list[int], name: str | None = None):
    body = {"participant_ids": participant_ids}
    if name is not None:
        body["name"] = name
    resp = await client.post("/api/chats/", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def send_message(client, headers, chat_id: int, payload: str = "ciphertext", **extra):
    body = {"chat_id": chat_id, "encrypted_payload": payload, **extra}
    return await client.post("/api/messages/", json=body, headers=headers)


def generate_p256() -> tuple[ec.EllipticCurvePrivateKey, dict]:
    """Return (private key, public JWK) for the QR PoP tests."""
    key = ec.generate_private_key(ec.SECP256R1())
    numbers = key.public_key().public_numbers()
    jwk = {
        "kty": "EC",
        "crv": "P-256",
        "x": _b64url(numbers.x.to_bytes(32, "big")),
        "y": _b64url(numbers.y.to_bytes(32, "big")),
    }
    return key, jwk


def sign_raw_b64url(key: ec.EllipticCurvePrivateKey, message: bytes) -> str:
    der = key.sign(message, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    return _b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def qr_proof_message(session_id: str, exchange_token: str) -> bytes:
    return f"aethra-qr-exchange-v1|{session_id}|{exchange_token}".encode("utf-8")
