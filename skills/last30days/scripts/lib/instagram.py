"""Instagram retrieval via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

from typing import Any, Dict, List

from . import unbrowse_client

RESEARCH_TIMEOUT = 45.0


def search_instagram(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str | None = None,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    rows = unbrowse_client.search_site_via_web("instagram.com", topic, config=config)
    items = [
        {
            "id": f"IG{idx + 1}",
            "title": r["title"],
            "text": r.get("snippet") or r["title"],
            "url": r["url"],
            "author_name": "",
            "date": r.get("date"),
            "engagement": {},
            "caption_snippet": r.get("snippet") or "",
            "top_comments": [],
            "relevance": r.get("relevance", 0.5),
            "why_relevant": "Instagram result via Unbrowse",
        }
        for idx, r in enumerate(rows)
    ]
    return {"items": items, "source": "unbrowse"}


def search_and_enrich(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str | None = None,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    return search_instagram(topic, from_date, to_date, depth, config=config)


def parse_instagram_response(response: Any) -> List[Dict[str, Any]]:
    if isinstance(response, list):
        return response
    if isinstance(response, dict) and isinstance(response.get("items"), list):
        return response["items"]
    return []


def enrich_with_comments(items: List[Dict[str, Any]], *_args: Any, **_kwargs: Any) -> List[Dict[str, Any]]:
    return items
