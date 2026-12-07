"""Strip metadata from avatar images without Pillow (JPEG APP*, PNG text chunks).

WebP left as-is (no pure-Python EXIF strip without extra deps); magic-byte
gate already limits formats.
"""
from __future__ import annotations

import struct


def strip_image_metadata(data: bytes, kind: str) -> bytes:
    kind = (kind or "").lower()
    if kind in ("jpg", "jpeg"):
        return _strip_jpeg(data)
    if kind == "png":
        return _strip_png(data)
    return data


def _strip_jpeg(data: bytes) -> bytes:
    """Remove APP0–APP15 and COM segments; keep SOF/DHT/SOS/EOI."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return data
    out = bytearray(b"\xff\xd8")
    i = 2
    n = len(data)
    while i < n:
        if data[i] != 0xFF:
            # entropy-coded data after SOS — copy rest
            out.extend(data[i:])
            break
        # skip fill 0xFF
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker == 0xD9:  # EOI
            out.extend(b"\xff\xd9")
            break
        if marker == 0xDA:  # SOS — copy marker + length + payload + rest
            if i + 2 > n:
                break
            seglen = struct.unpack(">H", data[i : i + 2])[0]
            out.append(0xFF)
            out.append(marker)
            out.extend(data[i : i + seglen])
            i += seglen
            out.extend(data[i:])
            break
        if marker in (0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0x01):
            # standalone markers (RST, TEM)
            out.append(0xFF)
            out.append(marker)
            continue
        if i + 2 > n:
            break
        seglen = struct.unpack(">H", data[i : i + 2])[0]
        if seglen < 2 or i + seglen > n:
            break
        # Drop APP0–APP15 (E0–EF) and COM (FE)
        if 0xE0 <= marker <= 0xEF or marker == 0xFE:
            i += seglen
            continue
        out.append(0xFF)
        out.append(marker)
        out.extend(data[i : i + seglen])
        i += seglen
    return bytes(out) if len(out) > 2 else data


def _strip_png(data: bytes) -> bytes:
    """Drop tEXt / iTXt / zTXt / tIME / eXIf chunks."""
    sig = b"\x89PNG\r\n\x1a\n"
    if not data.startswith(sig):
        return data
    drop = {b"tEXt", b"iTXt", b"zTXt", b"tIME", b"eXIf"}
    out = bytearray(sig)
    i = 8
    n = len(data)
    while i + 8 <= n:
        length = struct.unpack(">I", data[i : i + 4])[0]
        ctype = data[i + 4 : i + 8]
        chunk_end = i + 12 + length
        if chunk_end > n:
            break
        if ctype not in drop:
            out.extend(data[i:chunk_end])
        i = chunk_end
        if ctype == b"IEND":
            break
    return bytes(out) if len(out) > 8 else data
