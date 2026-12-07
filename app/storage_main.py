"""Точка входа для WORKER_TYPE=storage — только storage API, без messenger routes."""
from fastapi import FastAPI

from app.routers.storage_worker import router as storage_router

app = FastAPI(title="Aethra Storage", version="0.1.0", docs_url=None, redoc_url=None)
app.include_router(storage_router)


@app.get("/health")
async def health():
    return {"status": "ok", "role": "storage"}
