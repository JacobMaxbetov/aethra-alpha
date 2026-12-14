"""Offload transfer edge cases: a single failed put must not lose moved rows."""

import asyncio
import os
import time
import uuid

import pytest
from fastapi import HTTPException

from app.routers import media as media_router
from app.services import media_transfer


class _Row:
    def __init__(self, media_id):
        self.id = media_id
        self.storage_location = "vps_pending"
        self.checksum_sha256 = None


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _FakeSession:
    def __init__(self, rows):
        self.rows = rows
        self.commits = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, _stmt):
        return _Result(self.rows)

    async def commit(self):
        self.commits += 1


@pytest.fixture
def transfer_env(tmp_path, monkeypatch):
    rows = [_Row("a"), _Row("b"), _Row("c")]
    session = _FakeSession(rows)
    for row in rows:
        (tmp_path / f"{row.id}.bin").write_bytes(b"ciphertext-" + row.id.encode())

    monkeypatch.setattr(media_transfer, "AsyncSessionLocal", lambda: session)
    monkeypatch.setattr(media_transfer, "_MEDIA_DIR", tmp_path)
    monkeypatch.setattr(media_transfer.storage_peer, "peer_configured", lambda: True)

    async def _health():
        return True

    async def _sha256(_path):
        return "checksum"

    monkeypatch.setattr(media_transfer.storage_peer, "health", _health)
    monkeypatch.setattr(media_transfer.storage_peer, "sha256_file_async", _sha256)
    return rows, session, tmp_path


async def test_failed_put_keeps_already_moved_rows_committed(transfer_env, monkeypatch):
    rows, session, media_dir = transfer_env

    async def put_file(media_id, _path, _checksum):
        if media_id == "b":
            raise OSError("peer died mid-batch")
        return True

    monkeypatch.setattr(media_transfer.storage_peer, "put_file", put_file)

    moved = await media_transfer.transfer_pending_once()

    # a и c перенесены и их staging удалён; b остался на VPS для повтора.
    assert moved == 2
    assert [r.storage_location for r in rows] == ["peer", "vps_pending", "peer"]
    assert session.commits == 1
    assert not (media_dir / "a.bin").exists()
    assert (media_dir / "b.bin").exists()
    assert not (media_dir / "c.bin").exists()


async def test_missing_staging_file_is_marked_not_transferred(transfer_env, monkeypatch):
    rows, _session, media_dir = transfer_env
    (media_dir / "b.bin").unlink()

    async def put_file(_media_id, _path, _checksum):
        return True

    monkeypatch.setattr(media_transfer.storage_peer, "put_file", put_file)

    moved = await media_transfer.transfer_pending_once()

    assert moved == 2
    assert rows[1].storage_location == "missing"
    assert [r.storage_location for r in rows] == ["peer", "missing", "peer"]


class _TupleResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _PurgeSession:
    def __init__(self, rows):
        self.rows = rows

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, _stmt):
        return _TupleResult(self.rows)


async def test_purge_keeps_active_download_temp_and_sweeps_stale(tmp_path, monkeypatch):
    mid = "11111111-1111-1111-1111-111111111111"
    fresh_tmp = tmp_path / f"{mid}.bin.download.abc123"
    fresh_tmp.write_bytes(b"in flight")
    stale_tmp = tmp_path / f"{mid}.bin.download.def456"
    stale_tmp.write_bytes(b"leftover")
    old = time.time() - 7200
    os.utime(stale_tmp, (old, old))
    peer_cache = tmp_path / f"{mid}.bin"
    peer_cache.write_bytes(b"cached from peer")

    monkeypatch.setattr(media_transfer, "AsyncSessionLocal", lambda: _PurgeSession([
        (mid, "peer", None),
    ]))
    monkeypatch.setattr(media_transfer, "_MEDIA_DIR", tmp_path)
    monkeypatch.setattr(media_transfer.storage_peer, "peer_configured", lambda: True)

    purged = await media_transfer.purge_orphan_and_stale_local()

    # An in-flight download is never deleted; stale temp and peer cache are.
    assert fresh_tmp.exists()
    assert not stale_tmp.exists()
    assert not peer_cache.exists()
    assert purged == 2


class _Res:
    def __init__(self, row):
        self.row = row

    def scalar_one_or_none(self):
        return self.row

    def first(self):
        return (1,)


class _DB:
    def __init__(self, row):
        self.row = row

    async def execute(self, _stmt):
        return _Res(self.row)


def _media_row(media_id, location="peer"):
    return type("Row", (), {
        "id": media_id,
        "chat_id": 1,
        "uploader_id": 1,
        "storage_location": location,
    })()


async def test_peer_download_leaves_cache_for_loop_purge(tmp_path, monkeypatch):
    mid = str(uuid.uuid4())
    (tmp_path / f"{mid}.bin").write_bytes(b"cached")
    monkeypatch.setattr(media_router, "MEDIA_DIR", tmp_path)

    resp = await media_router.download_media(
        mid, db=_DB(_media_row(mid)), current_user=type("U", (), {"id": 1})()
    )

    # No response-owned background deletion: it raced with concurrent readers.
    assert resp.background is None
    assert (tmp_path / f"{mid}.bin").exists()


async def test_concurrent_peer_downloads_use_unique_temp_files(tmp_path, monkeypatch):
    mid = str(uuid.uuid4())
    monkeypatch.setattr(media_router, "MEDIA_DIR", tmp_path)
    monkeypatch.setattr(media_router.storage_peer, "peer_configured", lambda: True)

    seen = []

    async def fake_get(_media_id, dest):
        seen.append(dest)
        await asyncio.sleep(0)
        return False

    monkeypatch.setattr(media_router.storage_peer, "get_file_to_path", fake_get)

    results = await asyncio.gather(
        media_router.download_media(mid, db=_DB(_media_row(mid)),
                                    current_user=type("U", (), {"id": 1})()),
        media_router.download_media(mid, db=_DB(_media_row(mid)),
                                    current_user=type("U", (), {"id": 1})()),
        return_exceptions=True,
    )

    assert all(isinstance(r, HTTPException) for r in results)
    # Each request downloads into its own temp path (no shared writer).
    assert len(seen) == 2 and len({str(p) for p in seen}) == 2
    assert all(p.name.startswith(f"{mid}.bin.download.") for p in seen)


async def test_download_peer_located_media_fetches_from_peer(tmp_path, monkeypatch):
    """storage_location=peer with no local copy → fetched from storage peer and cached locally."""
    mid = str(uuid.uuid4())
    monkeypatch.setattr(media_router, "MEDIA_DIR", tmp_path)
    monkeypatch.setattr(media_router.storage_peer, "peer_configured", lambda: True)

    fetched = []

    async def fake_get(_media_id, dest):
        fetched.append((_media_id, dest))
        dest.write_bytes(b"peer-ciphertext-bytes")
        return True

    monkeypatch.setattr(media_router.storage_peer, "get_file_to_path", fake_get)

    resp = await media_router.download_media(
        mid, db=_DB(_media_row(mid, "peer")),
        current_user=type("U", (), {"id": 1})(),
    )
    assert resp.background is None
    assert len(fetched) == 1
    assert fetched[0][0] == mid
    # Local cache copy created from the peer fetch.
    assert (tmp_path / f"{mid}.bin").read_bytes() == b"peer-ciphertext-bytes"


async def test_download_vps_pending_serves_local_staging(tmp_path, monkeypatch):
    """storage_location=vps_pending still serves the VPS staging blob without consulting the peer."""
    mid = str(uuid.uuid4())
    (tmp_path / f"{mid}.bin").write_bytes(b"vps-staging-bytes")
    monkeypatch.setattr(media_router, "MEDIA_DIR", tmp_path)
    monkeypatch.setattr(media_router.storage_peer, "peer_configured", lambda: True)

    peer_get_called = False

    async def fake_get(_media_id, _dest):
        nonlocal peer_get_called
        peer_get_called = True
        return False

    monkeypatch.setattr(media_router.storage_peer, "get_file_to_path", fake_get)

    resp = await media_router.download_media(
        mid, db=_DB(_media_row(mid, "vps_pending")),
        current_user=type("U", (), {"id": 1})(),
    )
    assert resp.background is None
    assert not peer_get_called  # local staging served, peer not consulted
