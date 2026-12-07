"""Менеджер локального Qdrant-сервера (subprocess) с graceful degradation.

Qdrant запускается как локальный процесс (бинарный файл или Docker) и хранит
векторы на диске в `qdrant_storage/`. Если Qdrant недоступен — поиск
деградирует на BM25 + поиск по именам, система остаётся рабочей.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import Optional

import httpx  # type: ignore


class QdrantManager:
    """Управление жизненным циклом локального Qdrant."""

    def __init__(self, host: str = "localhost", port: int = 6333,
                 storage_path: str = "qdrant_storage") -> None:
        self.host = host
        self.port = port
        self.storage_path = storage_path
        self._proc: Optional[subprocess.Popen] = None
        self._base_url = f"http://{host}:{port}"

    @property
    def available(self) -> bool:
        return self._is_running()

    def _is_running(self) -> bool:
        try:
            with httpx.Client(timeout=2.0) as client:
                r = client.get(f"{self._base_url}/collections")
                return r.status_code == 200
        except Exception:
            return False

    def start(self, wait_seconds: int = 30) -> bool:
        """Запустить Qdrant, если ещё не запущен.

        Порядок поиска бинарника:
        1. $QDRANT_BIN (путь к бинарному файлу qdrant)
        2. команда `qdrant` в PATH
        3. Docker-контейнер (если docker доступен)

        Если ничего не найдено — возвращает False (graceful degradation).
        """
        if self._is_running():
            return True

        os.makedirs(self.storage_path, exist_ok=True)

        qdrant_bin = os.environ.get("QDRANT_BIN") or shutil.which("qdrant")
        if qdrant_bin:
            self._proc = subprocess.Popen(
                [qdrant_bin, "--storage-path", self.storage_path,
                 "--bind-address", f"{self.host}:{self.port}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return self._wait_for_ready(wait_seconds)

        # Попробовать Docker
        if shutil.which("docker"):
            container_name = "aethra-pi-qdrant"
            # убрать старый контейнер если есть
            subprocess.run(["docker", "rm", "-f", container_name],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._proc = subprocess.Popen(
                ["docker", "run", "--rm", "--name", container_name,
                 "-p", f"{self.port}:6333",
                 "-v", f"{os.path.abspath(self.storage_path)}:/qdrant/storage",
                 "qdrant/qdrant:latest"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return self._wait_for_ready(wait_seconds)

        return False

    def _wait_for_ready(self, wait_seconds: int) -> bool:
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            if self._is_running():
                return True
            time.sleep(0.5)
            # процесс мог упасть
            if self._proc is not None and self._proc.poll() is not None:
                return False
        return False

    def stop(self) -> None:
        if self._proc is not None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None
        # docker контейнер тоже остановить
        if shutil.which("docker"):
            subprocess.run(["docker", "rm", "-f", "aethra-pi-qdrant"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ---------- operaciones с коллекцией ----------

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=self._base_url, timeout=30.0)

    def ensure_collection(self, name: str = "code_chunks",
                          vector_size: int = 384) -> bool:
        """Создать коллекцию, если ещё не существует."""
        if not self._is_running():
            return False
        try:
            with self._client() as client:
                r = client.get(f"/collections/{name}")
                if r.status_code == 200:
                    return True
                r = client.put(f"/collections/{name}", json={
                    "vectors": {"size": vector_size, "distance": "Cosine"},
                })
                return r.status_code in (200, 201)
        except Exception:
            return False

    def upsert_points(self, collection: str, points: list[dict]) -> bool:
        """points: [{id, vector, payload}]"""
        if not self._is_running() or not points:
            return False
        try:
            with self._client() as client:
                r = client.put(f"/collections/{collection}/points", json={
                    "points": points,
                })
                return r.status_code in (200, 201)
        except Exception:
            return False

    def delete_points_by_file(self, collection: str, file_id: int) -> bool:
        if not self._is_running():
            return False
        try:
            with self._client() as client:
                r = client.post(f"/collections/{collection}/points/delete", json={
                    "filter": {
                        "must": [{"key": "payload.file_id", "match": {"integer": file_id}}],
                    },
                })
                return r.status_code == 200
        except Exception:
            return False

    def search(self, collection: str, vector: list[float], top_k: int = 10,
               filter_: Optional[dict] = None) -> list[dict]:
        if not self._is_running():
            return []
        try:
            with self._client() as client:
                payload: dict = {"vector": vector, "top": top_k, "with_payload": True}
                if filter_:
                    payload["filter"] = filter_
                r = client.post(f"/collections/{collection}/points/search", json=payload)
                if r.status_code != 200:
                    return []
                result = []
                for item in r.json().get("result", []):
                    result.append({
                        "id": item.get("id"),
                        "score": item.get("score", 0.0),
                        "payload": item.get("payload", {}),
                    })
                return result
        except Exception:
            return []
