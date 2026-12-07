# Sprint D — crypto harden + outbox retry + product model

**Дата:** 2026-07-30  
**База:** `a0.2.1`

## Сделано

### 1. Outbox exponential backoff (P0)

Файл: `app/static/app.js`

Раньше flush очереди был только event-driven: `online`, WS reconnect, login, клик по бейджу.

Теперь:
- таймер auto-retry при непустом outbox;
- backoff **3s → 6s → 12s → … cap 2 min**;
- сброс backoff при: успешной очистке очереди, `online`, WS reconnect, login, ручном клике по бейджу;
- при offline таймер не крутится (ждём `online`);
- бейдж показывает `N в очереди · через Xs` / `· отправка…`;
- failed send (сеть «есть», сервер нет) сразу ставит schedule.

### 2. Product-модель crypto (P0)

Файл: `docs/CRYPTO_MODEL.md`

Зафиксировано:
- **history = store** (после F5 / новый девайс);
- **MLS = live FS only while session in memory**;
- WASM Identity/Group не персистятся — не баг релиза, а принятая модель до доработки WASM;
- MLS Remove отсутствует в текущем openmls_wasm — kick/leave через серверный ACL + `dropGroup`.

### 3. Чат по @username (P1 из roadmap — уже было)

В `a0.2.1` уже реализовано:
- `GET /api/users/by-username/{username}`
- модалка «Новый чат»: live-поиск, private create, group members chips

Доп. работы в Sprint D не потребовалось. Пункт roadmap закрыт как done.

## Не сделано в этом срезе (остаётся в D / D+)

| Пункт | Почему отложено |
|-------|-----------------|
| WASM persist Identity/Group | Нужна доработка/пересборка openmls_wasm provider storage |
| MLS Remove commit | Нет `propose_and_commit_remove` в текущем WASM export |
| Server-side pending queue visibility | Опционально; клиентский outbox достаточен |

## Как проверить outbox backoff

1. Логин, открыть чат.
2. DevTools → Network → Offline (или остановить backend).
3. Отправить 1–2 сообщения → статус ◷ / !, бейдж «N в очереди».
4. Вернуть сеть **без** reload: либо event online, либо дождаться таймера (бейдж «через Xs»).
5. Сообщения уходят, бейдж скрывается, backoff сбрасывается.
6. При частично живой сети (backend 500): бейдж копит backoff до 2 мин, клик по бейджу — немедленный retry.

## Файлы

- `app/static/app.js` — backoff + badge + schedule на fail/online/WS/login
- `docs/CRYPTO_MODEL.md` — product decision
- `CHANGES-sprint-d.md` — этот файл
