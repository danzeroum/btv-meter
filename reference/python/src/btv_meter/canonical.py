"""Float-free canonical JSON: sorted keys, Unicode NFC, compact separators, UTF-8."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import Any


def normalize(value: Any) -> Any:
    """Return a normalized copy of ``value``; reject ``float`` and unsupported types."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, float):
        raise ValueError("float rejected")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, (list, tuple)):
        return [normalize(item) for item in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("object keys must be strings")
            norm_key = unicodedata.normalize("NFC", key)
            if norm_key in out:
                raise ValueError("duplicate key after normalization")
            out[norm_key] = normalize(item)
        return out
    raise TypeError("unsupported type")


def canonical_json(value: Any) -> bytes:
    """Serialize ``value`` as canonical JSON bytes."""
    text = json.dumps(normalize(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8")


def sha256_hex(data: bytes) -> str:
    """Return the lowercase SHA-256 hex digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def _reject_float(_text: str) -> Any:
    raise ValueError("float literal rejected")


def _reject_constant(_text: str) -> Any:
    raise ValueError("non-finite constant rejected")


def loads_strict(text: str) -> Any:
    """Parse JSON and reject float literals, ``NaN`` and ``Infinity``."""
    return json.loads(text, parse_float=_reject_float, parse_constant=_reject_constant)
