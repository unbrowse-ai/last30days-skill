"""Backend descriptors for last30days-skill (Unbrowse-only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import health, unbrowse_client

MODE_ALTERNATIVE = "alternative"
MODE_CONDITIONAL = "conditional"

TIER_OK = "ok"
TIER_WARN = "warn"
TIER_ERROR = "error"

WEB_BACKEND_ORDER: Tuple[str, ...] = ("unbrowse",)
YOUTUBE_BACKEND_ORDER: Tuple[str, ...] = ("unbrowse",)
X_BACKEND_ORDER: Tuple[str, ...] = ("unbrowse",)
REDDIT_BACKEND_ORDER: Tuple[str, ...] = ("unbrowse",)


@dataclass
class BackendFinding:
    name: str
    status: str
    detail: str = ""
    prescription: str = ""
    requires: str = ""

    @property
    def usable(self) -> bool:
        return self.status in (health.OK, health.DEGRADED)


@dataclass(frozen=True)
class BackendSpec:
    name: str
    requires: str
    probe: Callable[[Dict[str, Any]], BackendFinding]
    paid: bool = False
    opt_in: bool = False


@dataclass(frozen=True)
class ChainDescriptor:
    source: str
    mode: str
    backends: Tuple[BackendSpec, ...]
    pin_var: Optional[str] = None
    pin_flag: Optional[str] = None
    pin_values: Optional[Tuple[str, ...]] = None


@dataclass
class BackendResolution:
    source: str
    mode: str
    chain: List[str]
    findings: List[BackendFinding]
    active_backend: Optional[str] = None
    tier: str = TIER_OK
    pinned: bool = False
    pin: Optional[str] = None
    prescription: str = ""
    conditional: str = ""

    @property
    def summary(self) -> str:
        if self.active_backend:
            return f"will use: {self.active_backend}"
        return f"no usable backend ({self.prescription})" if self.prescription else "no usable backend"


def _probe_unbrowse(config: Dict[str, Any]) -> BackendFinding:
    url = unbrowse_client.node_url(config)
    if unbrowse_client.is_reachable(config, timeout=1.5):
        return BackendFinding(
            name="unbrowse",
            status=health.OK,
            detail=f"local Unbrowse node reachable at {url}",
            requires="local unbrowse-node (UNBROWSE_NODE)",
        )
    return BackendFinding(
        name="unbrowse",
        status=health.MISSING,
        detail=f"local Unbrowse node unreachable at {url}",
        prescription="Start local unbrowse-node on http://127.0.0.1:7788 (or set UNBROWSE_NODE)",
        requires="local unbrowse-node (UNBROWSE_NODE)",
    )


_UNBROWSE_SPEC = BackendSpec(
    name="unbrowse",
    requires="local unbrowse-node (UNBROWSE_NODE)",
    probe=_probe_unbrowse,
    paid=False,
)

DESCRIPTORS: Dict[str, ChainDescriptor] = {
    src: ChainDescriptor(source=src, mode=MODE_ALTERNATIVE, backends=(_UNBROWSE_SPEC,))
    for src in ("web", "grounding", "reddit", "x", "youtube", "hackernews", "tiktok", "instagram", "linkedin", "threads", "pinterest", "amazon", "meta_ads", "telegram", "trustpilot")
}


def get_descriptor(source: str) -> Optional[ChainDescriptor]:
    return DESCRIPTORS.get((source or "").strip().lower())


def resolve(source: str, config: Optional[Dict[str, Any]] = None, **_kwargs: Any) -> BackendResolution:
    cfg = config or {}
    finding = _probe_unbrowse(cfg)
    if finding.usable:
        return BackendResolution(
            source=source,
            mode=MODE_ALTERNATIVE,
            chain=["unbrowse"],
            findings=[finding],
            active_backend="unbrowse",
            tier=TIER_OK,
        )
    return BackendResolution(
        source=source,
        mode=MODE_ALTERNATIVE,
        chain=["unbrowse"],
        findings=[finding],
        active_backend=None,
        tier=TIER_ERROR,
        prescription=finding.prescription,
    )
