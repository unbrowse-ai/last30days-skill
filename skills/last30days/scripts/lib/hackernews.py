"""Hacker News retrieval via local Unbrowse node (hn.algolia.com route)."""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any, Dict, List

from . import unbrowse_client

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub(" ", text or ""))).strip()


def _unix_to_date(val: Any) -> str | None:
    try:
        return datetime.fromtimestamp(float(val), tz=timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return None


def search_hackernews(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    *,
    config: dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Search Hacker News stories through local Unbrowse node."""
    try:
        return unbrowse_client.search_hackernews(topic, from_date, to_date, depth, config=config)
    except unbrowse_client.UnbrowseRetrievalError as exc:
        return {"hits": [], "nbHits": 0, "source": "unbrowse", "error": str(exc)}


def fetch_discovery_listings(
    from_date: str,
    to_date: str,
    depth: str = "default",
    *,
    config: dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Fetch front-page/recent HN stories through Unbrowse."""
    return search_hackernews("", from_date, to_date, depth, config=config)


def parse_hackernews_response(response: Dict[str, Any], query: str = "") -> List[Dict[str, Any]]:
    """Convert Algolia/Unbrowse HN response dict into normalized raw item dicts."""
    hits = response.get("hits") if isinstance(response, dict) else []
    if not isinstance(hits, list):
        return []
    items: List[Dict[str, Any]] = []
    for idx, hit in enumerate(hits):
        if not isinstance(hit, dict):
            continue
        oid = str(hit.get("objectID") or hit.get("id") or f"HN{idx + 1}")
        title = str(hit.get("title") or hit.get("story_title") or "").strip()
        if not title:
            continue
        hn_url = f"https://news.ycombinator.com/item?id={oid}" if oid.isdigit() else str(hit.get("hn_url") or "")
        url = str(hit.get("url") or hn_url).strip()
        created = hit.get("created_at_i")
        iso = _unix_to_date(created) if created is not None else str(hit.get("created_at") or "")[:10] or None
        pts = int(hit.get("points") or 0) if str(hit.get("points") or "").isdigit() else 0
        nc = int(hit.get("num_comments") or 0) if str(hit.get("num_comments") or "").isdigit() else 0
        items.append({
            "id": oid,
            "title": title,
            "url": url,
            "hn_url": hn_url,
            "author": str(hit.get("author") or ""),
            "date": iso,
            "text": _strip_html(str(hit.get("story_text") or hit.get("comment_text") or ""))[:1000],
            "engagement": {"points": pts, "num_comments": nc},
            "top_comments": hit.get("top_comments") or [],
            "comment_insights": [],
            "relevance": max(0.3, 0.95 - idx * 0.03),
            "why_relevant": f"HN story via Unbrowse ({pts} pts, {nc} comments)",
        })
    return items


def enrich_top_stories(
    items: List[Dict[str, Any]],
    depth: str = "default",
    **_kwargs: Any,
) -> List[Dict[str, Any]]:
    """Return HN stories (comment fetching is optional and skipped in fast mode)."""
    return items
