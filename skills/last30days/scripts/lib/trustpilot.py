"""Trustpilot public review lookup via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import unbrowse_client

NO_BROWSER_ENV = "LAST30DAYS_NO_BROWSER"


def _harvest_allowed(config: Optional[Dict[str, Any]] = None) -> bool:
    return True


def can_run_now(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ok = unbrowse_client.is_reachable(config)
    return {"ok": ok, "reason": "unbrowse" if ok else "unbrowse_node_unreachable"}


def search_trustpilot(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    config: Optional[Dict[str, Any]] = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    rows = unbrowse_client.search_site_via_web("trustpilot.com/review", topic, config=config)
    items = [
        {
            "id": f"TP{idx + 1}",
            "title": r["title"],
            "text": r.get("snippet") or r["title"],
            "url": r["url"],
            "date": r.get("date"),
            "engagement": {},
            "relevance": r.get("relevance", 0.5),
            "why_relevant": "Trustpilot review page via Unbrowse",
        }
        for idx, r in enumerate(rows)
    ]
    return {"items": items, "source": "unbrowse"}


def parse_trustpilot_response(response: Any, query: str = "") -> List[Dict[str, Any]]:
    if isinstance(response, list):
        return response
    if isinstance(response, dict) and isinstance(response.get("items"), list):
        return response["items"]
    return []
