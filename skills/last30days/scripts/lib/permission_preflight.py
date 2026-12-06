"""Secret-free permission preflight summary (Unbrowse-only)."""

from __future__ import annotations

from typing import Any

from . import corpus, unbrowse_client

ENDPOINT_OVERRIDE_KEYS = frozenset({"UNBROWSE_NODE", "UNBROWSE_URL", "OPENAI_BASE_URL", "OPENROUTER_BASE_URL"})


def _configured_corpus_dirs(config: dict[str, Any]) -> list[str]:
    return [str(p) for p in corpus.resolve_directories(config.get("_CORPUS_DIRS"), config.get("LAST30DAYS_CORPUS_DIRS"))]


def _valid_hosted_api_base(value: str | None) -> bool:
    return False


def build(
    config: dict[str, Any],
    diagnose: dict[str, Any],
    *,
    planned_save_dir: str | None = None,
    report_on_save_dir: str | None = None,
    requested_sources: list[str] | None = None,
    deep_research: bool = False,
    local_only_run: bool = False,
) -> dict[str, Any]:
    node = unbrowse_client.node_url(config)
    reachable = bool(diagnose.get("unbrowse_reachable"))
    has_token = bool(unbrowse_client.agent_token(config))
    return {
        "status": "ready" if reachable else "review",
        "provider": "unbrowse",
        "action_items": [] if reachable else [f"Start local unbrowse-node at {node}"],
        "local_reads": {
            "project_config": {"used": False},
            "browser_cookies": {"mode": "off", "browsers": [], "reads_values": False},
            "corpus_dirs": _configured_corpus_dirs(config),
        },
        "local_writes": [planned_save_dir] if planned_save_dir else [],
        "conditional_writes": [],
        "external_commands": {"unbrowse-node": reachable},
        "credentials": {
            "unbrowse": {"label": "Unbrowse local agent token", "present": has_token},
        },
        "network": {
            "mode": "local_unbrowse_node",
            "node_url": node,
            "requested_sources": list(requested_sources or []),
        },
    }


def render_text(preflight: dict[str, Any]) -> str:
    node = (preflight.get("network") or {}).get("node_url") or unbrowse_client.DEFAULT_NODE_URL
    status = preflight.get("status", "review")
    lines = [
        "last30days preflight (Unbrowse-only)",
        f"Status: {'Ready' if status == 'ready' else 'Needs local Unbrowse node'}",
        f"Node: {node}",
    ]
    for item in preflight.get("action_items") or []:
        lines.append(f"  - {item}")
    return "\n".join(lines) + "\n"
