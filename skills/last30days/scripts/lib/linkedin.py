"""LinkedIn discovery via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from . import unbrowse_client


def _normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _token_run(name: str) -> list[str]:
    return [t for t in _normalize_name(name).split() if t]


def search_linkedin(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str = "",
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    rows = unbrowse_client.search_site_via_web("linkedin.com", topic, config=config)
    items = [
        {
            "id": f"LI{idx + 1}",
            "title": r["title"],
            "text": r.get("snippet") or r["title"],
            "url": r["url"],
            "author": "",
            "date": r.get("date"),
            "engagement": {},
            "relevance": r.get("relevance", 0.5),
            "why_relevant": "LinkedIn page via Unbrowse",
        }
        for idx, r in enumerate(rows)
    ]
    return {"items": items, "source": "unbrowse"}


def parse_linkedin_response(
    result: Any,
    from_date: str | None = None,
    to_date: str | None = None,
) -> List[Dict[str, Any]]:
    if isinstance(result, list):
        return result
    if isinstance(result, dict) and isinstance(result.get("items"), list):
        return result["items"]
    return []


def enrich_articles(items: List[Dict[str, Any]], *_args: Any, **_kwargs: Any) -> List[Dict[str, Any]]:
    return items


def read_profile(profile_url: str, token: str = "", *, config: dict[str, Any] | None = None, **_kwargs: Any) -> Dict[str, Any]:
    try:
        return unbrowse_client.fetch_page(profile_url, config=config)
    except unbrowse_client.UnbrowseRetrievalError as exc:
        return {"url": profile_url, "error": str(exc)}


def parse_person_profile(profile: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": str(profile.get("title") or ""),
        "url": str(profile.get("url") or ""),
        "summary": str(profile.get("text") or "")[:1000],
    }
