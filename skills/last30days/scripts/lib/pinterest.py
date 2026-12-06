"""Pinterest retrieval via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

from typing import Any, Dict, List

from . import unbrowse_client


def search_pinterest(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str | None = None,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    rows = unbrowse_client.search_site_via_web("pinterest.com", topic, config=config)
    items = [
        {
            "id": f"PN{idx + 1}",
            "title": r["title"],
            "description": r.get("snippet") or "",
            "url": r["url"],
            "date": r.get("date"),
            "engagement": {},
            "relevance": r.get("relevance", 0.5),
            "why_relevant": "Pinterest pin via Unbrowse",
        }
        for idx, r in enumerate(rows)
    ]
    return {"items": items, "source": "unbrowse"}


def parse_pinterest_response(response: Any) -> List[Dict[str, Any]]:
    if isinstance(response, list):
        return response
    if isinstance(response, dict) and isinstance(response.get("items"), list):
        return response["items"]
    return []
