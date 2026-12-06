"""Amazon product discovery via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from . import unbrowse_client

DEFAULT_DOMAIN = "amazon.com"
REVIEWS_UNAVAILABLE_NOTE = "Detailed product review stats require direct product page route via Unbrowse."


def outcome_detail(status: str) -> str:
    return f"unbrowse:{status or 'ok'}"


def search_products(
    keyword: str,
    *,
    domain: str = DEFAULT_DOMAIN,
    config: Optional[Dict[str, Any]] = None,
    timeout: int = 45,
    **_kwargs: Any,
) -> Dict[str, Any]:
    rows = unbrowse_client.search_site_via_web(domain, keyword, config=config, timeout=float(timeout))
    return {"items": rows, "domain": domain, "source": "unbrowse"}


def parse_search_response(
    response: Dict[str, Any],
    keyword: str = "",
    *,
    domain: str = DEFAULT_DOMAIN,
    min_relevance: float = 0.0,
    **_kwargs: Any,
) -> List[Dict[str, Any]]:
    raw = response.get("items") if isinstance(response, dict) else []
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for idx, r in enumerate(raw):
        if not isinstance(r, dict):
            continue
        out.append({
            "id": f"AMZ{idx + 1}",
            "title": str(r.get("title") or ""),
            "url": str(r.get("url") or ""),
            "description": str(r.get("snippet") or ""),
            "domain": domain,
            "date": r.get("date"),
            "engagement": {},
            "relevance": r.get("relevance", 0.5),
            "why_relevant": f"Amazon result for {keyword} via Unbrowse",
        })
    return out


def enrich_with_reviews(products: Sequence[Dict[str, Any]], **_kwargs: Any) -> List[Dict[str, Any]]:
    return list(products)


def enrich_source_items(items: List[Any], **_kwargs: Any) -> List[Any]:
    return items


def stats_from_item(item: Any, *, today: Optional[datetime] = None) -> Dict[str, Any]:
    return {}


def footer_entry(stats: Dict[str, Any], *, quote: str = "") -> str:
    return quote
