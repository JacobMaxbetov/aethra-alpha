from typing import Any, Dict
from pydantic import BaseModel, Field


class RecoverySetupRequest(BaseModel):
    public_key_jwk: Dict[str, Any]
    wrapped_private_key: str
    wrap_nonce: str
    kdf_salt: str
    kdf_params: Dict[str, Any]


class RecoveryRotateRequest(BaseModel):
    """Rotate requires account password — stolen access token alone is not enough."""
    public_key_jwk: Dict[str, Any]
    wrapped_private_key: str
    wrap_nonce: str
    kdf_salt: str
    kdf_params: Dict[str, Any]
    password: str = Field(..., min_length=1, max_length=128)


class RecoveryBackupResponse(BaseModel):
    public_key_jwk: Dict[str, Any]
    wrapped_private_key: str
    wrap_nonce: str
    kdf_salt: str
    kdf_params: Dict[str, Any]


class RecoveryPublicKeyResponse(BaseModel):
    public_key_jwk: Dict[str, Any]
