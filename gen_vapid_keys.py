#!/usr/bin/env python3
"""Generate VAPID keys for Web Push → paste into .env"""
import base64
from cryptography.hazmat.primitives.asymmetric import ec

priv_key = ec.generate_private_key(ec.SECP256R1())
priv_bytes = priv_key.private_numbers().private_value.to_bytes(32, "big")
pub = priv_key.public_key().public_numbers()
uncompressed = b"\x04" + pub.x.to_bytes(32, "big") + pub.y.to_bytes(32, "big")

def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")

print("# Add these lines to .env:")
print(f"VAPID_PUBLIC_KEY={b64url(uncompressed)}")
print(f"VAPID_PRIVATE_KEY={b64url(priv_bytes)}")
print("VAPID_SUBJECT=mailto:admin@aethra.local")
