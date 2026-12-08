"""Offload transfer edge cases: a single failed put must not lose moved rows."""

import pytest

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
