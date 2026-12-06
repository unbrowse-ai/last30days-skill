"""Reddit retrieval via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from . import unbrowse_client


@contextmanager
def spend_until(
    *,
    deadline: Optional[float] = None,
    cancel: Optional[threading.Event] = None,
) -> Iterator[None]:
    yield


def classify_run_failure(detail: str) -> str:
    low = (detail or "").lower()
    if "timeout" in low or "deadline" in low:
        return "timeout"
    if "challenge" in low or "blocked" in low or "403" in low:
        return "blocked"
    if "unavailable" in low or "connection" in low:
        return "node_unavailable"
    return "error"


def expand_reddit_queries(topic: str, depth: str = "default") -> List[str]:
    cleaned = (topic or "").strip()
    return [cleaned] if cleaned else []


def discover_subreddits(
    results: List[Dict[str, Any]],
    topic: str = "",
    max_subs: int = 5,
) -> List[str]:
    counts: dict[str, int] = {}
    for item in results:
        sub = str(item.get("subreddit") or "").strip().lstrip("r/")
        if sub:
            counts[sub] = counts.get(sub, 0) + 1
    return [s for s, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:max_subs]]


def search_reddit(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str | None = None,
    subreddits: List[str] | None = None,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    items = unbrowse_client.search_reddit(
        topic, from_date, to_date, depth, subreddits=subreddits, config=config
    )
    return {"items": items, "source": "unbrowse", "count": len(items)}


def enrich_with_comments(
    items: List[Dict[str, Any]],
    token: str | None = None,
    depth: str = "default",
    budget_seconds: int = 60,
    **_kwargs: Any,
) -> List[Dict[str, Any]]:
    return items


def search_and_enrich(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str | None = None,
    subreddits: List[str] | None = None,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> List[Dict[str, Any]]:
    return unbrowse_client.search_reddit(
        topic, from_date, to_date, depth, subreddits=subreddits, config=config
    )


def search_and_enrich_memo(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str | None = None,
    subreddits: List[str] | None = None,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> List[Dict[str, Any]]:
    return search_and_enrich(
        topic, from_date, to_date, depth, subreddits=subreddits, config=config
    )


def reset_memo() -> None:
    return None


def parse_reddit_response(response: Any) -> List[Dict[str, Any]]:
    if isinstance(response, list):
        return [x for x in response if isinstance(x, dict)]
    if isinstance(response, dict):
        if isinstance(response.get("items"), list):
            return [x for x in response["items"] if isinstance(x, dict)]
        return unbrowse_client.parse_reddit_data(response)
    return []


def fetch_discovery_listings(
    from_date: str,
    to_date: str,
    depth: str = "default",
    *,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> List[Dict[str, Any]]:
    return unbrowse_client.search_reddit("trending", from_date, to_date, depth, config=config)
