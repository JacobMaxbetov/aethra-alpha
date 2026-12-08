# E2-3 Media E2EE → production hardening — 2026-12-08

## Кэш расшифрованных медиа между полными рендерами

- Каждый `renderMessages` пересоздаёт media-frame'ы и revoke'ит blob URL,
  поэтому одно и то же вложение скачивалось и расшифровывалось заново при
  каждом открытии чата.
- Добавлен bounded LRU-кэш расшифрованных `ArrayBuffer` (40 записей /
  64 MiB), ключ = `media_id + key + iv`. Blob URL по-прежнему создаётся на
  рендер и revoke'ится при следующем; кэшируются только байты.
- Кэш чистится при logout вместе с blob URL.
- E2E: повторное открытие того же чата не делает второй `GET /api/media/*`
  (`media GET 1→1`), а после F5 медиа снова скачивается и расшифровывается.

## Retry загрузки ciphertext

- `uploadEncryptedMedia` разделён на одну XHR-попытку и retry-обёртку:
  - ретрай только для transient-статусов: сеть (`status 0`), 408, 425, 429,
    5xx; 4xx (размер, валидация, ACL) не ретраится;
  - 401 → один refresh access-токена и повтор;
  - exponential backoff (500 ms → 1 s → 2 s, cap 4 s), максимум 3 попытки;
  - политика вынесена в `media-safety.js` (`isRetryableUploadStatus`,
    `uploadRetryDelayMs`) и покрыта Node-тестами.

## Offload transfer: частичный батч

- `transfer_pending_once` коммитил БД только после всего батча. Если
  `put_file` падал на втором файле, первый уже был перенесён и его staging
  удалён, но строка оставалась `vps_pending` → следующий проход помечал её
  `missing` (медиа терялось).
- Теперь ошибка одного файла ловится на строку, остальные переносятся, и
  батч коммитится. Регрессия: `tests/test_media_transfer.py` (2) на fake
  session/peer: сбойный put не отменяет уже перенесённые, отсутствующий
  staging помечается `missing`.

## Проверка

- Browser E2E (Chromium): 28/28 шагов.
- `pytest -q`: 60 passed; `node --test tests/js/*.test.mjs`: 10 passed.
- `ruff check app tests`, `compileall`, `node --check`: clean.
