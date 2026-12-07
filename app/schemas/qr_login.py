from datetime import datetime
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class QrCreateRequest(BaseModel):
    client_pubkey_jwk: Dict[str, Any]


class QrCreateResponse(BaseModel):
    session_id: str
    exchange_token: str  # СЕКРЕТ: только в этом ответе, никогда не кодировать в QR/deep-link
    expires_at: datetime
    fp: str


class QrScanResponse(BaseModel):
    status: str
    client_pubkey_jwk: Dict[str, Any]


class QrStatusResponse(BaseModel):
    status: str
    server_pubkey_jwk: Optional[Dict[str, Any]] = None
    ciphertext: Optional[str] = None
    nonce: Optional[str] = None


class QrConfirmRequest(BaseModel):
    server_pubkey_jwk: Dict[str, Any]
    ciphertext: str = Field(..., min_length=8, max_length=65_536)
    nonce: str = Field(..., min_length=8, max_length=128)


class QrExchangeRequest(BaseModel):
    exchange_token: str = Field(..., min_length=16, max_length=128)
    # ECDSA P-256 SHA-256 over qr_exchange_proof_message (raw r||s, base64url).
    # Proves Device A still holds the ephemeral private key from /create.
    client_proof: str = Field(..., min_length=40, max_length=256)


class QrExchangeResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
