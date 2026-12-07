"""
Вход по QR-коду (см. docs/aethra-qr-login-design.md).

Третий способ входа, рядом с username+password (`app/routers/auth.py`) и
recovery-фразой (`app/routers/recovery.py`). Архитектурный принцип тот же,
что и в recovery: сервер — слепой релей, который никогда не видит E2EE-секреты
в открытом виде. Он видит только AEAD-шифротекст, зашифрованный Device B
("уже авторизованное" устройство) под эфемерный ECDH-публичный ключ Device A
("новое"/вышедшее устройство).

Модель авторизации `/exchange`: как только сессия помечена `confirmed`,
`confirmed_user_id` уже сохранён на сервере (из Bearer Device B на /confirm).
Факторы на /exchange:
  1) `exchange_token` — секрет только из HTTP-ответа /create (не в QR);
  2) `client_proof` — ECDSA P-256 PoP ephemeral private key из /create
     (сообщение `aethra-qr-exchange-v1|{session_id}|{exchange_token}`).
Шифротекст payload нужен только чтобы доставить Device A recovery key,
не для выдачи access_token.
"""
import base64
import hashlib
import hmac
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, AsyncSessionLocal
from app.core.deps import get_current_user
from app.core.rate_limit import check_rate_limit
from app.core.sessions import issue_session_tokens
from app.core.auth_cookies import set_refresh_cookie
from app.core.crypto_util import (
    validate_p256_public_jwk,
    verify_p256_es256_raw,
    qr_exchange_proof_message,
)
from app.core.client_ip import client_ip as _client_ip_fn
from app.models.qr_login import QrLoginSession
from app.models.user import User
from app.schemas.qr_login import (
    QrCreateRequest,
    QrCreateResponse,
    QrStatusResponse,
    QrScanResponse,
    QrConfirmRequest,
    QrExchangeRequest,
    QrExchangeResponse,
)

router = APIRouter(prefix="/qr", tags=["qr-login"])

PENDING_TTL_SECONDS = 90   # pending/scanned -> confirmed должно произойти в этом окне
CONFIRMED_TTL_SECONDS = 30  # confirmed -> consumed (exchange) должно произойти в этом окне

CREATE_RATE_LIMIT = 20
CREATE_RATE_WINDOW_SECONDS = 60

SCAN_RATE_LIMIT = 20
SCAN_RATE_WINDOW_SECONDS = 60

CONFIRM_RATE_LIMIT = 20
CONFIRM_RATE_WINDOW_SECONDS = 60


# --- анонимный WS-фанаут по qr-сессиям -------------------------------------
#
# app/ws_manager.py заточен под уже авторизованных пользователей (ключ —
# user_id). Device A на этом этапе ещё не авторизовано, поэтому для
# qr-статусов нужен отдельный, гораздо более простой in-memory фанаут по
# session_id. Он необязателен: клиент может просто поллить /status (см. §7
# дизайн-документа, polling — fallback).
class _QrWsFanout:
    def __init__(self) -> None:
        self._connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, session_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.setdefault(session_id, []).append(ws)

    def disconnect(self, session_id: str, ws: WebSocket) -> None:
        conns = self._connections.get(session_id)
        if conns and ws in conns:
            conns.remove(ws)
        if conns is not None and not conns:
            self._connections.pop(session_id, None)

    async def broadcast(self, session_id: str, payload: dict) -> None:
        terminal = payload.get("status") in ("expired", "denied", "consumed")
        for ws in list(self._connections.get(session_id, [])):
            send_failed = False
            try:
                await ws.send_json(payload)
                if terminal:
                    await ws.close(code=1000)
            except Exception:
                send_failed = True
            if terminal or send_failed:
                self.disconnect(session_id, ws)


_qr_ws_fanout = _QrWsFanout()


def _client_ip(request: Request) -> str:
    return _client_ip_fn(request)


def _hash_exchange_token(token: str) -> str:
    """sha256 хеш exchange_token для хранения в БД (не plaintext)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _compute_fp(client_pubkey_jwk: dict) -> str:
    """base64(sha256(canonical JSON JWK))[:6] — см. §4.1 дизайн-документа."""
    canonical = json.dumps(client_pubkey_jwk, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(canonical).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")[:6]


def _status_payload(session: QrLoginSession) -> dict:
    payload = {"status": session.status}
    if session.status == "confirmed":
        payload["server_pubkey_jwk"] = json.loads(session.server_pubkey_jwk)
        payload["ciphertext"] = session.payload_ciphertext
        payload["nonce"] = session.payload_nonce
    return payload


async def _load_session_or_404(session_id: str, db: AsyncSession) -> QrLoginSession:
    session = await db.get(QrLoginSession, session_id)
    if not session:
        raise HTTPException(404, "QR-сессия не найдена")
    return session


async def _expire_if_needed(session: QrLoginSession, db: AsyncSession) -> bool:
    """
    Возвращает True, если сессия ещё жива (не истекла) для своего текущего
    состояния. Иначе помечает её expired и коммитит.

    `denied`/`consumed`/`expired` — терминальные состояния, TTL к ним больше
    не применяется.
    """
    if session.status in ("denied", "consumed", "expired"):
        return session.status not in ("expired",)

    now = datetime.now(timezone.utc)
    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if now >= expires_at:
        session.status = "expired"
        await db.commit()
        await _qr_ws_fanout.broadcast(session.id, {"status": "expired"})
        return False
    return True


@router.post("/create", response_model=QrCreateResponse, status_code=201)
async def create_qr_session(
    data: QrCreateRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Device A: сгенерировал эфемерную ECDH-keypair, публикует публичную часть."""
    allowed = await check_rate_limit(
        f"qr_create:{_client_ip(request)}", CREATE_RATE_LIMIT, CREATE_RATE_WINDOW_SECONDS
    )
    if not allowed:
        raise HTTPException(429, "Слишком много QR-сессий создано с этого адреса. Попробуйте позже.")

    try:
        pub = validate_p256_public_jwk(data.client_pubkey_jwk)
    except ValueError as e:
        raise HTTPException(400, f"Некорректный client_pubkey_jwk: {e}")

    session_id = str(uuid.uuid4())
    # Security fix (issue A): exchange_token — отдельный секрет от session_id.
    # session_id уходит в QR/deep-link и потому виден любому, кто сфотографирует
    # экран; exchange_token отдаётся ТОЛЬКО в этом HTTP-ответе и требуется на
    # /exchange, так что кражи одного QR-кода больше недостаточно для угона сессии.
    exchange_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    fp = _compute_fp(pub)

    session = QrLoginSession(
        id=session_id,
        status="pending",
        client_pubkey_jwk=json.dumps(pub),
        client_fp=fp,
        exchange_token_hash=_hash_exchange_token(exchange_token),
        expires_at=now + timedelta(seconds=PENDING_TTL_SECONDS),
    )
    db.add(session)
    await db.commit()

    return QrCreateResponse(
        session_id=session_id,
        exchange_token=exchange_token,
        expires_at=session.expires_at,
        fp=fp,
    )


@router.get("/{session_id}/status", response_model=QrStatusResponse)
async def get_qr_session_status(
    session_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Device A: polling-фоллбэк (или см. WS /qr/{session_id}/ws)."""
    session = await _load_session_or_404(session_id, db)
    await _expire_if_needed(session, db)
    return QrStatusResponse(**_status_payload(session))


@router.websocket("/{session_id}/ws")
async def qr_session_ws(websocket: WebSocket, session_id: str):
    """
    Пуш-альтернатива polling'у (§7: "WS предпочтительнее, polling — fallback").
    Канал публичный по дизайну (Device A ещё не авторизовано) — session_id
    уже является непредсказуемым capability-токеном (uuid4).
    """
    async with AsyncSessionLocal() as db:
        session = await db.get(QrLoginSession, session_id)
        if not session:
            await websocket.close(code=4004, reason="Unknown session")
            return

        await _qr_ws_fanout.connect(session_id, websocket)
        try:
            await _expire_if_needed(session, db)
            await websocket.send_json(_status_payload(session))

            while True:
                # Клиент ничего не обязан присылать — держим соединение открытым
                # до disconnect. Игнорируем любые входящие сообщения.
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            _qr_ws_fanout.disconnect(session_id, websocket)


@router.post("/{session_id}/scan", response_model=QrScanResponse)
async def scan_qr_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Device B: камера распознала QR. Помимо UX-сигнала для Device A ("телефон
    сканирует…"), отдаёт Device B client_pubkey_jwk сессии — он нужен на шаге
    /confirm для шифрования payload'а и не является секретом (см. возврат ниже).
    """
    allowed = await check_rate_limit(
        f"qr_scan:{current_user.id}", SCAN_RATE_LIMIT, SCAN_RATE_WINDOW_SECONDS
    )
    if not allowed:
        raise HTTPException(429, "Слишком много попыток. Попробуйте позже.")

    session = await _load_session_or_404(session_id, db)
    if not await _expire_if_needed(session, db):
        raise HTTPException(410, "QR-код истёк")

    if session.status not in ("pending", "scanned"):
        raise HTTPException(409, f"Сессия уже в состоянии '{session.status}'")

    session.status = "scanned"
    await db.commit()
    await _qr_ws_fanout.broadcast(session_id, {"status": "scanned"})
    # Device B нуждается в client_pubkey_jwk, чтобы зашифровать payload на шаге
    # /confirm (§4.4 дизайна). QR несёт только session_id+fp (компактности ради),
    # поэтому ключ отдаём здесь же — сразу после того, как камера его распознала,
    # без отдельного round-trip. Он не секретный: то же самое значение уже видно
    # любому, кто отсканировал публичный QR-код.
    return {"status": "scanned", "client_pubkey_jwk": json.loads(session.client_pubkey_jwk)}


@router.post("/{session_id}/confirm")
async def confirm_qr_session(
    session_id: str,
    data: QrConfirmRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Device B: пользователь сверил `fp` на экране подтверждения с тем, что
    показано на Device A, и нажал «Подтвердить». Сервер только сохраняет
    ciphertext как есть — расшифровать его он не может (§4.4).
    """
    allowed = await check_rate_limit(
        f"qr_confirm:{current_user.id}", CONFIRM_RATE_LIMIT, CONFIRM_RATE_WINDOW_SECONDS
    )
    if not allowed:
        raise HTTPException(429, "Слишком много попыток. Попробуйте позже.")

    session = await _load_session_or_404(session_id, db)
    if not await _expire_if_needed(session, db):
        raise HTTPException(410, "QR-код истёк")

    if session.status not in ("pending", "scanned"):
        raise HTTPException(409, f"Сессия уже в состоянии '{session.status}'")

    try:
        server_pub = validate_p256_public_jwk(data.server_pubkey_jwk)
    except ValueError as e:
        raise HTTPException(400, f"Некорректный server_pubkey_jwk: {e}")

    now = datetime.now(timezone.utc)
    session.status = "confirmed"
    session.confirmed_user_id = current_user.id
    session.server_pubkey_jwk = json.dumps(server_pub)
    session.payload_ciphertext = data.ciphertext
    session.payload_nonce = data.nonce
    # Переиспользуем expires_at под дедлайн следующего шага (confirmed -> consumed).
    session.expires_at = now + timedelta(seconds=CONFIRMED_TTL_SECONDS)
    await db.commit()

    await _qr_ws_fanout.broadcast(session_id, _status_payload(session))
    return {"status": "confirmed"}


@router.post("/{session_id}/deny")
async def deny_qr_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Device B: «Отклонить» на экране подтверждения (см. §8 edge cases)."""
    session = await _load_session_or_404(session_id, db)
    if session.status not in ("pending", "scanned"):
        raise HTTPException(409, f"Сессия уже в состоянии '{session.status}'")

    session.status = "denied"
    await db.commit()
    await _qr_ws_fanout.broadcast(session_id, {"status": "denied"})
    return {"status": "denied"}


@router.post("/{session_id}/exchange", response_model=QrExchangeResponse)
async def exchange_qr_session(
    session_id: str,
    data: QrExchangeRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """
    Device A: получил `status=confirmed` + ciphertext (через /status или WS),
    расшифровал payload локально своим ephemeral private key, и теперь
    обменивает сессию на настоящий access_token. Одноразово: повторный вызов
    после `consumed` -> 410 Gone (см. §4.5, §6, §8).

    Auth factors on /exchange:
    1. exchange_token — only in /create HTTP response (not in QR)
    2. client_proof — ECDSA P-256 signature over
       `aethra-qr-exchange-v1|{session_id}|{exchange_token}` by the ephemeral
       key registered at /create (proof of possession of private key)

    Stolen exchange_token alone (XSS/log) is not enough without the private key.
    """
    session = await _load_session_or_404(session_id, db)

    if session.status == "consumed":
        raise HTTPException(410, "QR-сессия уже использована")

    if not await _expire_if_needed(session, db):
        raise HTTPException(410, "QR-код истёк")

    if session.status != "confirmed":
        raise HTTPException(409, f"Сессия ещё не подтверждена (текущий статус: '{session.status}')")

    provided_hash = _hash_exchange_token(data.exchange_token)
    if not hmac.compare_digest(provided_hash, session.exchange_token_hash):
        # Не палим, что сессия существует/уже подтверждена — просто "неверный токен".
        raise HTTPException(status_code=403, detail="Неверный exchange_token")

    # PoP: must hold ephemeral private key matching client_pubkey_jwk from /create
    try:
        client_pub = json.loads(session.client_pubkey_jwk)
    except (TypeError, json.JSONDecodeError):
        raise HTTPException(500, "QR-сессия повреждена")
    msg = qr_exchange_proof_message(session_id, data.exchange_token)
    if not verify_p256_es256_raw(client_pub, msg, data.client_proof):
        raise HTTPException(status_code=403, detail="Неверное доказательство владения ключом")

    session.status = "consumed"
    session.consumed_at = datetime.now(timezone.utc)
    await db.commit()
    await _qr_ws_fanout.broadcast(session_id, {"status": "consumed"})

    access, refresh = await issue_session_tokens(db, session.confirmed_user_id, request)
    set_refresh_cookie(response, refresh)
    return QrExchangeResponse(access_token=access, refresh_token=None, token_type="bearer")
