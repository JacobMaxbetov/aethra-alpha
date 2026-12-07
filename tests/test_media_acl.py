"""Media upload/download ACL + peer offload state machine."""

from app.services import storage_peer
from tests.helpers import create_chat, register


async def _upload(client, headers, chat_id: int, payload: bytes = b"ciphertext-bytes"):
    return await client.post(
        "/api/media/upload",
        data={"chat_id": str(chat_id)},
        files={"file": ("blob.bin", payload, "application/octet-stream")},
        headers=headers,
    )


async def test_upload_download_acl(client, _isolated_media_dir):
    a = await register(client)
    b = await register(client)
    outsider = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"]])

    payload = b"\x00\x01ciphertext\x02\x03"
    uploaded = await _upload(client, a["headers"], chat["id"], payload)
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    assert body["storage_location"] == "local"
    assert body["size"] == len(payload)
    assert (_isolated_media_dir / f"{body['id']}.bin").is_file()

    downloaded = await client.get(f"/api/media/{body['id']}", headers=b["headers"])
    assert downloaded.status_code == 200
    assert downloaded.content == payload
    assert downloaded.headers["cache-control"] == "private, no-store"

    denied = await client.get(
        f"/api/media/{body['id']}", headers=outsider["headers"]
    )
    assert denied.status_code == 403

    denied_upload = await _upload(client, outsider["headers"], chat["id"])
    assert denied_upload.status_code == 403


async def test_invalid_media_id_and_missing_blob(client):
    user = await register(client)
    resp = await client.get("/api/media/not-a-uuid", headers=user["headers"])
    assert resp.status_code == 400

    missing = await client.get(
        "/api/media/00000000-0000-0000-0000-000000000000",
        headers=user["headers"],
    )
    assert missing.status_code == 404


async def test_peer_offload_removes_local_blob(client, monkeypatch, _isolated_media_dir):
    a = await register(client)
    b = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"]])

    monkeypatch.setattr(storage_peer, "peer_configured", lambda: True)

    async def healthy():
        return True

    async def put_ok(_media_id, _path, _checksum):
        return True

    monkeypatch.setattr(storage_peer, "health", healthy)
    monkeypatch.setattr(storage_peer, "put_file", put_ok)

    uploaded = await _upload(client, a["headers"], chat["id"])
    assert uploaded.status_code == 200
    body = uploaded.json()
    assert body["storage_location"] == "peer"
    assert not (_isolated_media_dir / f"{body['id']}.bin").exists()


async def test_peer_offline_stages_as_vps_pending(client, monkeypatch, _isolated_media_dir):
    a = await register(client)
    b = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"]])

    monkeypatch.setattr(storage_peer, "peer_configured", lambda: True)

    async def unhealthy():
        return False

    monkeypatch.setattr(storage_peer, "health", unhealthy)

    uploaded = await _upload(client, a["headers"], chat["id"])
    assert uploaded.status_code == 200
    body = uploaded.json()
    assert body["storage_location"] == "vps_pending"
    assert (_isolated_media_dir / f"{body['id']}.bin").is_file()

    # Staged blob is still downloadable from the app node.
    downloaded = await client.get(f"/api/media/{body['id']}", headers=b["headers"])
    assert downloaded.status_code == 200


async def test_upload_rejects_empty_file(client):
    a = await register(client)
    b = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"]])

    empty = await _upload(client, a["headers"], chat["id"], b"")
    assert empty.status_code == 400
