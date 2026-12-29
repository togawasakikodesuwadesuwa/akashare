from __future__ import annotations

from copy import deepcopy
from typing import Any

_SENSITIVE_KEYS = frozenset(
    {
        "mysql_password",
        "password",
        "secret",
        "api_key",
        "token",
    }
)


def _redact_value(key: str, value: Any) -> Any:
    if key.lower() in _SENSITIVE_KEYS:
        return "***"
    if isinstance(value, dict):
        return sanitize_dict(value)
    if isinstance(value, list):
        return [sanitize_dict(x) if isinstance(x, dict) else x for x in value]
    return value


def sanitize_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Remove or mask sensitive fields from report payloads."""
    out: dict[str, Any] = {}
    for key, value in data.items():
        out[key] = _redact_value(key, value)
    return out


def sanitize_data_quality(payload: dict[str, Any]) -> dict[str, Any]:
    cleaned = deepcopy(payload)
    if "settings" in cleaned and isinstance(cleaned["settings"], dict):
        cleaned["settings"] = sanitize_dict(cleaned["settings"])
    return cleaned
