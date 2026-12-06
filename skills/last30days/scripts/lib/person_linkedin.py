"""Person LinkedIn resolution via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

from typing import Any, Iterable

from . import unbrowse_client


def linkedin_opted_in(config: dict, requested_sources: Iterable[str] | None = None) -> bool:
    inc = {t.strip().lower() for t in (config.get("INCLUDE_SOURCES") or "").split(",") if t.strip()}
    req = {t.strip().lower() for t in (requested_sources or []) if t.strip()}
    return "linkedin" in inc or "linkedin" in req


def anchor_supplied_url(ctx: Any) -> None:
    url = getattr(ctx, "linkedin_url", None) or getattr(ctx, "supplied_linkedin_url", None)
    if url and hasattr(ctx, "anchored_linkedin_url"):
        ctx.anchored_linkedin_url = url


def resolve_linkedin(
    ctx: Any,
    config: dict,
    *,
    deadline_monotonic: float | None = None,
    run_id: str = "",
    requested_sources: Iterable[str] | None = None,
    **_kwargs: Any,
) -> dict[str, Any] | None:
    url = getattr(ctx, "linkedin_url", None) or getattr(ctx, "anchored_linkedin_url", None)
    if url:
        try:
            page = unbrowse_client.fetch_page(url, config=config)
            return {"url": url, "title": page.get("title", ""), "text": page.get("text", ""), "source": "unbrowse"}
        except unbrowse_client.UnbrowseRetrievalError:
            return None
    name = getattr(ctx, "name", None) or getattr(ctx, "topic", "")
    if not name:
        return None
    rows = unbrowse_client.search_site_via_web("linkedin.com/in", str(name), config=config, limit=3)
    return rows[0] if rows else None
