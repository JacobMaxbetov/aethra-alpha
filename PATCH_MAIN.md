# Патч app/main.py (app-нода)

1. Импорт:
```python
from app.core.storage_settings import worker_type
```

2. В конце `startup_event` (только app/auto):
```python
    if worker_type() in ("app", "auto"):
        try:
            from app.services.media_transfer import transfer_loop
            import asyncio
            asyncio.create_task(transfer_loop(60.0))
            print("✅ media transfer loop scheduled")
        except Exception as e:
            print(f"⚠️ media transfer loop: {e}")
```

3. Router storage можно не монтировать на app (достаточно peer). Опционально для отладки:
```python
from app.routers.storage_worker import router as storage_router
# app.include_router(storage_router)  # только если нужен local storage API на том же процессе
```

Заменить `app/routers/media.py` и `app/models/media.py` файлами из этого overlay.
Скопировать `app/core/storage_settings.py`, `app/services/storage_peer.py`, `app/services/media_transfer.py`,
`app/routers/storage_worker.py`, `app/storage_main.py`, миграцию `0010_...`.
