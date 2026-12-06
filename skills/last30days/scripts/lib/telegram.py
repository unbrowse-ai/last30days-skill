"""Public Telegram channel search via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

import re
from typing import Any

from . import unbrowse_client


class InvalidChannelHandle(ValueError):
    pass


def parse_channel_handle(raw: str) -> str:
    s = (raw or "").strip().lstrip("@")
    s = re.sub(r"^https?://t\.me/(?:s/)?", "", s, flags=re.I).strip("/")
    if not s or not re.fullmatch(r"[A-Za-z0-9_]{3,64}", s):
        raise InvalidChannelHandle(f"Invalid Telegram channel handle: {raw!r}")
    return s


def parse_channel_sources(raw: str) -> list[str]:
    out: list[str] = []
    for part in (raw or "").split(","):
        p = part.strip()
        if p:
            out.append(parse_channel_handle(p))
    return out


def _get_channel_sources(config: dict[str, Any] | None) -> list[str]:
    cfg = config or {}
    raw = str(cfg.get("TELEGRAM_SOURCES") or "").strip()
    if not raw:
        return []
    try:
        return parse_channel_sources(raw)
    except InvalidChannelHandle:
        return []


def is_telegram_configured(config: dict[str, Any] | None) -> bool:
    return bool(_get_channel_sources(config))


def search_telegram(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str | None = None,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    channels = _get_channel_sources(config)
    items: list[dict[str, Any]] = []
    for ch in channels[:5]:
        rows = unbrowse_client.search_site_via_web(f"t.me/{ch}", topic, config=config, limit=5)
        for r in rows:
            items.append({
                "id": f"TG{len(items) + 1}",
                "title": r["title"],
                "text": r.get("snippet") or r["title"],
                "url": r["url"],
                "channel": ch,
                "date": r.get("date"),
                "engagement": {},
                "relevance": r.get("relevance", 0.5),
                "why_relevant": f"Telegram @{ch} via Unbrowse",
            })
    return {"items": items, "source": "unbrowse"}


def parse_telegram_response(response: Any) -> list[dict[str, Any]]:
    if isinstance(response, list):
        return response
    if isinstance(response, dict) and isinstance(response.get("items"), list):
        return response["items"]
    return []
