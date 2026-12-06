"""Meta Ad Library public lookup via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

from typing import Any, Dict, List

from . import unbrowse_client

DEFAULT_COUNTRY = "US"
MATCH_CONTAINED = "contained"
NO_CANDIDATES = "no_candidates"
UNRESOLVED = "unresolved"


def search_meta_ads(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str = "",
    country: str = DEFAULT_COUNTRY,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    rows = unbrowse_client.search_site_via_web("facebook.com/ads/library", topic, config=config)
    items: List[Dict[str, Any]] = [
        {
            "id": f"MA{idx + 1}",
            "title": r["title"],
            "body": r.get("snippet") or r["title"],
            "url": r["url"],
            "date": r.get("date"),
            "country": country,
            "relevance": r.get("relevance", 0.5),
            "why_relevant": "Meta Ad Library entry via Unbrowse",
        }
        for idx, r in enumerate(rows)
    ]
    return {"items": items, "status": MATCH_CONTAINED if items else NO_CANDIDATES, "source": "unbrowse"}
