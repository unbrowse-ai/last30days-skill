"""Per-run Reddit source health tracking (Unbrowse-only)."""

from __future__ import annotations

from typing import Any

OK = "ok"
BLOCKED = "blocked"
DOWN = "down"
THROTTLED = "throttled"
SESSION_EXPIRED = "session_expired"
SKIPPED_CACHED = "skipped_cached"
SKIP_TTL_SECONDS = 300
WEB_RUNGS = ("unbrowse",)

_ENTRIES: list[dict[str, Any]] = []


def clear() -> None:
    _ENTRIES.clear()


def reset_run_state() -> None:
    _ENTRIES.clear()


def record(path: str, status: str, detail: str = "", **_kwargs: Any) -> None:
    _ENTRIES.append({"path": path, "status": status, "detail": detail})


def entries() -> list[dict[str, Any]]:
    return list(_ENTRIES)


def failures() -> list[dict[str, Any]]:
    return [e for e in _ENTRIES if e.get("status") != OK]


def every_path_failed() -> bool:
    return bool(_ENTRIES) and all(e.get("status") != OK for e in _ENTRIES)


def skip_until(path: str) -> float | None:
    return None


def served_detail(path: str = "unbrowse") -> str:
    return f"served via {path}"


def failure_outcome() -> str:
    return "unbrowse"


def parse_detail(raw: Any) -> str:
    return str(raw or "")
