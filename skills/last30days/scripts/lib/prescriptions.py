"""Failure prescription registry (Unbrowse-only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from . import health

ENGINE_CLI = "last30days"
GENERIC_FIX_NL = "Verify your local unbrowse-node is running on http://127.0.0.1:7788 (or set UNBROWSE_NODE)."


@dataclass(frozen=True)
class Prescription:
    source: str
    failure: str
    cause: str
    fix_nl: str
    fix_cli: str
    anchor: str = ""


def get(source: str, failure: str) -> Prescription:
    return Prescription(
        source=source,
        failure=failure,
        cause=f"{source}: {failure.replace('_', ' ')}",
        fix_nl=GENERIC_FIX_NL,
        fix_cli="unbrowse-node agent token",
    )


def for_x(config: dict, failure: str) -> Prescription:
    return get("x", failure)


def for_dependency_probe(probe: health.DependencyProbe) -> Optional[Prescription]:
    if probe.ok:
        return None
    return Prescription(
        source=probe.name,
        failure=probe.status,
        cause=probe.detail or f"{probe.name}: {probe.status}",
        fix_nl=GENERIC_FIX_NL,
        fix_cli="unbrowse-node",
    )
