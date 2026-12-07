import base64
import secrets

# 1. Generate 32 raw bytes (256 bits)
key_bytes = secrets.token_bytes(32)

# 2. Convert to Hexadecimal representation (64 characters)
key_hex = key_bytes.hex()

# 3. Convert to Base64 representation (44 characters)
key_b64 = base64.b64encode(key_bytes).decode("utf-8")

# Output the results
print(f"Raw Bytes : {key_bytes}")
print(f"Hex String: {key_hex}")
print(f"Base64    : {key_b64}")
