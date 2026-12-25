"""Addresses of LUMINA's own pages, for places outside of it: MCP answers and ticket comments."""

import uuid
from collections.abc import Mapping

from lumina.config import Settings


def base_url(settings: Settings, headers: Mapping[str, str]) -> str:
    """``LUMINA_PUBLIC_URL``, or else the address this request came to."""
    if settings.public_url:
        return settings.public_url.rstrip("/")
    host = headers.get("x-forwarded-host") or headers.get("host") or "localhost"
    proto = headers.get("x-forwarded-proto") or "http"
    return f"{proto.split(',')[0].strip()}://{host.split(',')[0].strip()}"


def report(base: str, investigation_id: uuid.UUID, version: int) -> str:
    return f"{base}/investigations/{investigation_id}/report/{version}"
