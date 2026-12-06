"""Web search retrieval via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from . import schema, unbrowse_client


@dataclass(frozen=True)
class GroundedClaimText:
    """Candidate text with its exact primary evidence item."""

    candidate_id: str
    title: str
    summary: str
    item: schema.SourceItem


def claim_source_map(report: schema.Report) -> dict[str, GroundedClaimText]:
    """Expose only candidate claims that have a clean primary-item trace."""
    grounded: dict[str, GroundedClaimText] = {}
    for candidate in report.ranked_candidates:
        item = schema.candidate_primary_item(candidate)
        if item is None:
            continue
        grounded[candidate.candidate_id] = GroundedClaimText(
            candidate_id=candidate.candidate_id,
            title=candidate.title,
            summary=candidate.snippet or item.snippet or item.body,
            item=item,
        )
    return grounded


def configured_backend(config: dict | None = None) -> str:
    """Always use the local Unbrowse node."""
    return "unbrowse"


def web_search(
    query: str,
    date_range: tuple[str, str],
    config: dict | None = None,
    backend: str = "auto",
    *,
    include_news: bool = False,
    count: int = 10,
    deadline_monotonic: float | None = None,
    cancel: threading.Event | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run web search exclusively through the local Unbrowse node."""
    if backend == "none":
        return [], {"backend": "none", "query": query, "count": 0}
    if cancel is not None and cancel.is_set():
        return [], {"backend": "unbrowse", "query": query, "cancelled": True, "count": 0}
    try:
        items = unbrowse_client.search_web(query, config=config, limit=count)
        return items, {
            "backend": "unbrowse",
            "query": query,
            "count": len(items),
            "date_range": list(date_range),
            "include_news": include_news,
        }
    except unbrowse_client.UnbrowseRetrievalError as exc:
        return [], {
            "backend": "unbrowse",
            "query": query,
            "count": 0,
            "error": str(exc),
        }


def company_search(
    query: str,
    config: dict | None = None,
    count: int = 8,
    **_kwargs: Any,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Company discovery routed solely through Unbrowse web search."""
    return web_search(query, ("", ""), config=config, count=count)
