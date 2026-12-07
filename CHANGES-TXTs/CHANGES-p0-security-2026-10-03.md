# P0 security hardening — 2026-10-03

Закрыты три пункта аудита (высокий/средний impact, быстрые патчи).

## 1. Refresh token — только httpOnly cookie

**Было:** `POST /api/auth/refresh` принимал `refresh_token` из JSON body (legacy) **или** cookie.  
**Стало:** только cookie `aethra_refresh`. Body-путь удалён.

- Убраны `Body` / `RefreshRequest` из handler.
- Фронт уже шлёт `credentials: 'include'` + пустое body — без изменений в `app.js`.
- Закрывает XSS / localStorage-эксфильтрацию refresh.

Файлы: `app/routers/auth.py`

## 2. Session IP через `client_ip()`

**Было:** `request.client.host` (TCP peer) → за reverse-proxy все сессии с IP прокси.  
**Стало:** `client_ip(request)` (учитывает `TRUST_PROXY` + X-Forwarded-For / X-Real-IP).

Согласовано с rate-limit и audit trail.

Файлы: `app/core/sessions.py` (`issue_session_tokens`, `record_session`)

## 3. HSTS только при HTTPS

**Было:** `Strict-Transport-Security` на каждом ответе.  
**Стало:** заголовок выставляется только если `COOKIE_SECURE=true` (тот же флаг, что для Secure cookie в prod).

Локальный HTTP / dev без липкого HSTS.

Файлы: `app/main.py`

## Deploy

Перезапуск app достаточно (без миграций):

```bash
docker compose up -d --build app
# prod: COOKIE_SECURE=true TRUST_PROXY=true (если за TLS-прокси)
```

## Не в этом срезе (P1)

- Redis WS rate-limit per user
- Local media cache purge после peer get
- QR exchange challenge-response
