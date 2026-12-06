"""YouTube retrieval via local Unbrowse node (Unbrowse-only)."""

from __future__ import annotations

import shutil
import threading
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Optional

from . import unbrowse_client

_LANE_RETURN_MARGIN_SECONDS = 5.0


def get_transcript_fetch_stats() -> Dict[str, int]:
    return {"attempted": 0, "succeeded": 0, "failed": 0, "captions_disabled": 0}


def reset_transcript_fetch_stats() -> None:
    return None


def reset_search_cache() -> None:
    return None


def extract_transcript_highlights(
    transcript: str,
    topic: str,
    limit: int = 5,
    *,
    max_words: int = 50,
) -> list[str]:
    if not transcript:
        return []
    sentences = [s.strip() for s in transcript.replace("\n", " ").split(".") if s.strip()]
    terms = {w.lower() for w in (topic or "").split() if len(w) > 2}
    scored = sorted(
        sentences,
        key=lambda s: sum(1 for t in terms if t in s.lower()),
        reverse=True,
    )
    out = []
    for s in scored[:limit]:
        words = s.split()[:max_words]
        out.append(" ".join(words))
    return out


def classify_run_failure(detail: str) -> str:
    low = (detail or "").lower()
    if "timeout" in low or "deadline" in low:
        return "timeout"
    if "challenge" in low or "blocked" in low:
        return "blocked"
    return "error"


@contextmanager
def ssh_host_scope(host: Optional[str] = None) -> Iterator[None]:
    yield


@contextmanager
def spend_until(
    stopped: Optional[Callable[[], bool]] = None,
    *,
    cancel: Optional[threading.Event] = None,
    deadline: Optional[float] = None,
) -> Iterator[None]:
    yield


def _lane_out_of_time(deadline: Optional[float] = None) -> bool:
    import time
    return deadline is not None and time.monotonic() >= (deadline - _LANE_RETURN_MARGIN_SECONDS)


def search_youtube(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    *,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    items = unbrowse_client.search_youtube(topic, from_date, to_date, depth, config=config)
    return {"items": items, "source": "unbrowse", "count": len(items)}


def search_and_transcribe(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    *,
    config: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    return search_youtube(topic, from_date, to_date, depth, config=config)


def parse_youtube_response(response: Any) -> List[Dict[str, Any]]:
    if isinstance(response, list):
        return [x for x in response if isinstance(x, dict)]
    if isinstance(response, dict):
        if isinstance(response.get("items"), list):
            return [x for x in response["items"] if isinstance(x, dict)]
        return unbrowse_client.parse_youtube_data(response)
    return []


def enrich_with_comments(
    items: List[Dict[str, Any]],
    *_args: Any,
    **_kwargs: Any,
) -> List[Dict[str, Any]]:
    return items


def backfill_transcripts(
    items: List[Dict[str, Any]],
    *_args: Any,
    **_kwargs: Any,
) -> List[Dict[str, Any]]:
    return items
