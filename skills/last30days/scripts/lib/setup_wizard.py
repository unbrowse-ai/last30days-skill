"""Setup helpers for last30days-skill (Unbrowse-only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from . import env, unbrowse_client


def mask_api_key(value: str | None) -> str:
    s = (value or "").strip()
    if len(s) <= 6:
        return "***" if s else ""
    return f"{s[:3]}...{s[-3:]}"


def get_setup_status_text(config: Dict[str, Any] | None = None) -> str:
    node = unbrowse_client.node_url(config)
    ok = unbrowse_client.is_reachable(config, timeout=1.5)
    state = "reachable" if ok else "unreachable"
    return (
        f"Provider: Unbrowse-only\n"
        f"Node URL: {node} ({state})\n"
        f"Configure UNBROWSE_NODE and UNBROWSE_AGENT_TOKEN in {env.CONFIG_FILE} if not default.\n"
    )


def render_welcome(config: Dict[str, Any] | None = None) -> str:
    return "last30days (Unbrowse-only)\n" + get_setup_status_text(config)


def write_api_key(key: str, value: str, path: Path | None = None) -> Path:
    target = path or env.CONFIG_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if target.is_file():
        lines = [ln for ln in target.read_text(encoding="utf-8").splitlines() if not ln.startswith(f"{key}=")]
    lines.append(f"{key}={value}")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def write_setup_config(values: Dict[str, str], path: Path | None = None) -> Path:
    target = path or env.CONFIG_FILE
    for k, v in values.items():
        if k in {"UNBROWSE_NODE", "UNBROWSE_URL", "UNBROWSE_AGENT_TOKEN", "INCLUDE_SOURCES", "EXCLUDE_SOURCES", "OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"}:
            write_api_key(k, v, path=target)
    return target


def run_auto_setup(config: Dict[str, Any] | None = None, **_kwargs: Any) -> int:
    print(get_setup_status_text(config))
    return 0


def run_openclaw_setup(config: Dict[str, Any] | None = None, **_kwargs: Any) -> int:
    return run_auto_setup(config)


def run_reddit_session_setup(*_args: Any, **_kwargs: Any) -> int:
    print("Reddit browser-cookie sessions are removed; last30days routes all Reddit access through local Unbrowse.")
    return 0


def run_github_start(*_args: Any, **_kwargs: Any) -> Dict[str, Any]:
    return {"error": "Legacy provider device auth removed; use local unbrowse-node."}


def run_github_poll(*_args: Any, **_kwargs: Any) -> Dict[str, Any]:
    return {"error": "Legacy provider device auth removed; use local unbrowse-node."}


def run_github_auth(*_args: Any, **_kwargs: Any) -> int:
    print("Legacy provider device auth removed; use local unbrowse-node.")
    return 0


def run_full_device_auth(*_args: Any, **_kwargs: Any) -> int:
    return run_github_auth()
