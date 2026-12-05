"""Deterministic JSON output serializers."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel


def render_model_json(model: BaseModel) -> str:
    """Render any Pydantic model cleanly to indented UTF-8 JSON."""
    return model.model_dump_json(indent=2)


def render_payload_json(payload: Any) -> str:
    """Render arbitrary JSON-compatible Python structures deterministically."""
    if isinstance(payload, BaseModel):
        return payload.model_dump_json(indent=2)
    return json.dumps(payload, indent=2, default=str, ensure_ascii=False)
