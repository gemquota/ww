"""Privacy boundary for UI observations sent to hosted decision models."""
from __future__ import annotations

from typing import Any

_ALLOWED_FIELDS = ("app", "screen", "page", "dialog", "mode")
_MAX_VALUE_LENGTH = 160


def coarse_ui_observation(observation: dict[str, Any] | None) -> dict[str, str]:
    """Return only bounded, coarse UI labels; discard text, images and unknown fields."""
    if not isinstance(observation, dict):
        return {}
    safe: dict[str, str] = {}
    for key in _ALLOWED_FIELDS:
        value = observation.get(key)
        if isinstance(value, str) and value.strip():
            safe[key] = value.strip()[:_MAX_VALUE_LENGTH]
    return safe
