"""Float-free canonical JSON shared by the repository scripts."""

from __future__ import annotations

import hashlib
import json
import unicodedata


def _norm(value):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, float):
        raise ValueError("float rejected")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, (list, tuple)):
        return [_norm(item) for item in value]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("object keys must be strings")
            out[unicodedata.normalize("NFC", key)] = _norm(item)
        return out
    raise TypeError("unsupported type")


def canonical(value) -> bytes:
    text = json.dumps(_norm(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
