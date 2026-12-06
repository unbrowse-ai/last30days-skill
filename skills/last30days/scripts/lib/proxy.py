"""Stub proxy helper (paid API-key proxy removed; Unbrowse-only)."""

from __future__ import annotations

import uuid
from typing import Any

DEADLINE_HEADER = "X-Request-Deadline"
IDEMPOTENCY_HEADER = "X-Idempotency-Key"
SENTINEL = ""
_PROVIDER_AUTH_HEADERS = frozenset({
    "authorization",
    "x-api-key",
    "x-goog-api-key",
    "x-unbrowse-signature",
})


class ProxyUnavailable(RuntimeError):
    pass


def configured(config: dict[str, Any] | None = None) -> bool:
    return False


def is_sentinel(value: Any) -> bool:
    return False


def via_api_key(config: dict[str, Any] | None = None, *_args: Any, **_kwargs: Any) -> bool:
    return False


def provider_unavailable(provider: str) -> bool:
    return False


def ensure_open(*_args: Any, **_kwargs: Any) -> None:
    return None


def route(url: str, headers: dict[str, str], *_args: Any, **_kwargs: Any) -> tuple[str, dict[str, str]]:
    return url, headers


def new_idempotency_key() -> str:
    return uuid.uuid4().hex


def deadline_value(deadline_monotonic: float | None = None) -> str | None:
    return None


def observe_error(*_args: Any, **_kwargs: Any) -> None:
    return None


def record_charge(*_args: Any, **_kwargs: Any) -> None:
    return None


def session_id() -> str:
    return ""


def session_summary() -> dict[str, Any]:
    return {"enabled": False, "provider": "unbrowse"}


def footer_line() -> str:
    return ""


def format_credits(amount: Any) -> str:
    return "0"
