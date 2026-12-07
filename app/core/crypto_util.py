"""Shared crypto/validation helpers (security audit sprint).

Keep this module free of FastAPI app imports so unit tests can load it
without spinning the whole stack.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
from typing import Any

# bcrypt silently truncates at 72 bytes. We SHA-256-hex the password first
# (64 ASCII bytes) so long passphrases are not equivalent to their prefix.
# Stored hashes are tagged "sha256:" + bcrypt so we can verify legacy
# (raw-utf8) hashes on login and rehash.
_HASH_PREFIX = "sha256:"

# Precomputed bcrypt of SHA-256("!") — used as a dummy when the username
# does not exist, so login timing does not leak account existence.
# Cost 12, generated once; the plaintext is never a real user password.
_DUMMY_BCRYPT = (
    "sha256:$2b$12$lx2zM8iBpYqszWrB1bvUkedlaq9nWMEXj.mJh2WeHeF7IZphLW8ty"
)


def password_digest(password: str) -> bytes:
    """UTF-8 → SHA-256 hex (64 bytes) — always < bcrypt 72-byte limit."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest().encode("ascii")


def hash_password_tagged(password: str) -> str:
    import bcrypt

    hashed = bcrypt.hashpw(password_digest(password), bcrypt.gensalt())
    return _HASH_PREFIX + hashed.decode("utf-8")


def verify_password_tagged(plain: str, stored: str) -> bool:
    """Verify tagged (new) or legacy (raw bcrypt of utf-8 password) hashes."""
    import bcrypt

    try:
        if stored.startswith(_HASH_PREFIX):
            digest = password_digest(plain)
            return bcrypt.checkpw(digest, stored[len(_HASH_PREFIX) :].encode("utf-8"))
        return bcrypt.checkpw(plain.encode("utf-8"), stored.encode("utf-8"))
    except Exception:
        return False


def needs_rehash(stored: str) -> bool:
    return not stored.startswith(_HASH_PREFIX)


def dummy_password_hash() -> str:
    """Opaque bcrypt string for timing-safe unknown-user login."""
    return _DUMMY_BCRYPT


def hmac_equal(a: str, b: str) -> bool:
    """Length-independent compare via SHA-256 then hmac.compare_digest."""
    da = hashlib.sha256((a or "").encode("utf-8")).digest()
    db = hashlib.sha256((b or "").encode("utf-8")).digest()
    return hmac.compare_digest(da, db)


_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _b64url_len_ok(s: str, expected_bytes: int) -> bool:
    if not isinstance(s, str) or not _B64URL_RE.match(s):
        return False
    pad = "=" * ((4 - len(s) % 4) % 4)
    try:
        raw = base64.urlsafe_b64decode(s + pad)
    except Exception:
        return False
    return len(raw) == expected_bytes


def validate_p256_public_jwk(jwk: Any) -> dict:
    """Accept only a P-256 public JWK. Reject private `d` and extra fields."""
    if not isinstance(jwk, dict):
        raise ValueError("JWK must be an object")
    if jwk.get("kty") != "EC" or jwk.get("crv") != "P-256":
        raise ValueError("only P-256 EC public keys are allowed")
    if "d" in jwk:
        raise ValueError("private JWK is not allowed")
    x, y = jwk.get("x"), jwk.get("y")
    if not _b64url_len_ok(x, 32) or not _b64url_len_ok(y, 32):
        raise ValueError("invalid P-256 coordinates")
    return {"kty": "EC", "crv": "P-256", "x": x, "y": y}


def _b64url_decode(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


def verify_p256_es256_raw(
    public_jwk: dict,
    message: bytes,
    signature_b64url: str,
) -> bool:
    """Verify WebCrypto ECDSA P-256 SHA-256 signature (raw r||s, 64 bytes, base64url).

    QR /exchange PoP: Device A proves it holds the ephemeral private key that
    matches client_pubkey_jwk registered at /create.
    """
    try:
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    except ImportError:
        return False

    try:
        pub = validate_p256_public_jwk(public_jwk)
        x = int.from_bytes(_b64url_decode(pub["x"]), "big")
        y = int.from_bytes(_b64url_decode(pub["y"]), "big")
        numbers = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1())
        key = numbers.public_key()

        raw = _b64url_decode(signature_b64url.strip())
        if len(raw) != 64:
            return False
        r = int.from_bytes(raw[:32], "big")
        s = int.from_bytes(raw[32:], "big")
        der = encode_dss_signature(r, s)
        key.verify(der, message, ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:
        return False


def qr_exchange_proof_message(session_id: str, exchange_token: str) -> bytes:
    """Canonical message Device A must ECDSA-sign for /exchange PoP."""
    return f"aethra-qr-exchange-v1|{session_id}|{exchange_token}".encode("utf-8")


KDF_ITER_MIN = 100_000
KDF_ITER_MAX = 2_000_000
KDF_ALGO = "PBKDF2-SHA256"


def validate_kdf_params(params: Any) -> dict:
    if not isinstance(params, dict):
        raise ValueError("kdf_params must be an object")
    algo = params.get("algo")
    if algo != KDF_ALGO:
        raise ValueError(f"unsupported kdf algo (expected {KDF_ALGO})")
    try:
        iterations = int(params.get("iterations"))
    except (TypeError, ValueError):
        raise ValueError("kdf iterations must be an integer")
    if iterations < KDF_ITER_MIN or iterations > KDF_ITER_MAX:
        raise ValueError(
            f"kdf iterations must be between {KDF_ITER_MIN} and {KDF_ITER_MAX}"
        )
    version = params.get("version", 1)
    try:
        version = int(version)
    except (TypeError, ValueError):
        version = 1
    return {"algo": KDF_ALGO, "iterations": iterations, "version": version}


def validate_b64_blob(value: Any, *, min_len: int = 8, max_len: int = 16_384) -> str:
    if not isinstance(value, str) or not (min_len <= len(value) <= max_len):
        raise ValueError("invalid blob length")
    # allow standard and urlsafe b64
    pad = "=" * ((4 - len(value) % 4) % 4)
    try:
        base64.b64decode(value.replace("-", "+").replace("_", "/") + pad, validate=False)
    except Exception:
        raise ValueError("invalid base64")
    return value


def is_weak_secret_key(value: str) -> bool:
    if not value or len(value) < 32:
        return True
    lowered = value.strip().lower()
    return lowered in {
        "change-me-to-a-long-random-string",
        "change-me",
        "secret",
        "changeme",
        "changemechangemechangemechangeme",
    }
