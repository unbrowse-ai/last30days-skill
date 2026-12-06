"""TikTok retrieval via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

from typing import Any, Dict, List

from . import unbrowse_client

BUDGET_ERROR = "unbrowse_budget_exceeded"


def _to_video_items(rows: List[Dict[str, Any]], prefix: str = "TT") -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for idx, r in enumerate(rows):
        out.append({
            "id": f"{prefix}{idx + 1}",
            "title": r["title"],
            "text": r.get("snippet") or r["title"],
            "url": r["url"],
            "author_name": "",
            "date": r.get("date"),
            "engagement": {},
            "caption_snippet": r.get("snippet") or "",
            "top_comments": [],
            "relevance": r.get("relevance", 0.5),
            "why_relevant": "TikTok result via Unbrowse",
        })
    return out


def search_tiktok(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str | None = None,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    rows = unbrowse_client.search_site_via_web("tiktok.com", topic, config=config)
    return {"items": _to_video_items(rows), "source": "unbrowse"}


def search_and_enrich(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str | None = None,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    return search_tiktok(topic, from_date, to_date, depth, config=config)


def parse_tiktok_response(response: Any) -> List[Dict[str, Any]]:
    if isinstance(response, list):
        return response
    if isinstance(response, dict) and isinstance(response.get("items"), list):
        return response["items"]
    return []


def enrich_with_comments(items: List[Dict[str, Any]], *_args: Any, **_kwargs: Any) -> List[Dict[str, Any]]:
    return items
