"""Health diagnostics for last30days-skill (Unbrowse-only)."""

from __future__ import annotations

import json
import sys
from typing import Any, Dict

from . import backends, unbrowse_client


def run(
    config: Dict[str, Any],
    *,
    emit_json: bool = False,
    cached: bool = False,
    postmortem: bool = False,
    probe: bool = False,
) -> int:
    node = unbrowse_client.node_url(config)
    reachable = unbrowse_client.is_reachable(config, timeout=2.0)
    sources = {
        src: {
            "backend": "unbrowse",
            "status": "ok" if reachable else "missing",
            "detail": f"local Unbrowse node at {node}",
        }
        for src in sorted(backends.DESCRIPTORS)
    }
    report = {
        "provider": "unbrowse",
        "unbrowse_node": node,
        "unbrowse_reachable": reachable,
        "status": "ok" if reachable else "error",
        "sources": sources,
    }
    if emit_json:
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    else:
        state = "OK (reachable)" if reachable else "UNREACHABLE"
        sys.stdout.write(f"last30days doctor (Unbrowse-only)\nNode: {node} — {state}\n")
        if not reachable:
            sys.stdout.write("Fix: start unbrowse-node on http://127.0.0.1:7788 or set UNBROWSE_NODE.\n")
    sys.stdout.flush()
    return 0
