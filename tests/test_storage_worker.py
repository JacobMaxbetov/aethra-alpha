"""Storage-node API: auth, checksum, idempotent put, get/delete."""

import hashlib

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.routers.storage_worker import router

TOKEN = "storage-test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
MEDIA_ID = "11111111-2222-4333-8444-555555555555"


@pytest.fixture
async def storage_client(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PEER_TOKEN", TOKEN)
    monkeypatch.setenv("STORAGE_DATA_DIR", str(tmp_path / "objects"))
    app = FastAPI()
    app.include_router(router)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://storage") as c:
        yield c


async def test_auth_required(storage_client):
    assert (await storage_client.get("/storage/health")).status_code == 401
    assert (
        await storage_client.get(
            "/storage/health", headers={"Authorization": "Bearer wrong"}
        )
    ).status_code == 403
    assert (await storage_client.get("/storage/health", headers=AUTH)).status_code == 200


async def test_put_get_delete_roundtrip(storage_client, tmp_path):
    payload = b"opaque-ciphertext" * 100
    checksum = hashlib.sha256(payload).hexdigest()
    headers = {**AUTH, "X-Checksum-SHA256": checksum}

    put = await storage_client.put(
        f"/storage/objects/{MEDIA_ID}", content=payload, headers=headers
    )
    assert put.status_code == 200, put.text
    assert put.json()["size"] == len(payload)
    assert (tmp_path / "objects" / f"{MEDIA_ID}.bin").is_file()

    got = await storage_client.get(f"/storage/objects/{MEDIA_ID}", headers=AUTH)
    assert got.status_code == 200
    assert got.content == payload

    # Idempotent re-put deduplicates identical content.
    again = await storage_client.put(
        f"/storage/objects/{MEDIA_ID}", content=payload, headers=headers
    )
    assert again.status_code == 200
    assert again.json().get("dedup") is True

    deleted = await storage_client.delete(
        f"/storage/objects/{MEDIA_ID}", headers=AUTH
    )
    assert deleted.status_code == 204
    assert (
        await storage_client.get(f"/storage/objects/{MEDIA_ID}", headers=AUTH)
    ).status_code == 404


async def test_checksum_mismatch_and_invalid_id(storage_client):
    payload = b"payload"
    bad = await storage_client.put(
        f"/storage/objects/{MEDIA_ID}",
        content=payload,
        headers={**AUTH, "X-Checksum-SHA256": "0" * 64},
    )
    assert bad.status_code == 400

    traversal = await storage_client.put(
        "/storage/objects/..%2F..%2Fetc%2Fpasswd",
        content=payload,
        headers=AUTH,
    )
    assert traversal.status_code in (400, 404, 405)

    invalid = await storage_client.get("/storage/objects/not-a-uuid", headers=AUTH)
    assert invalid.status_code == 400
