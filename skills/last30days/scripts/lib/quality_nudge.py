"""Quality score helper for last30days-skill (Unbrowse-only)."""

from __future__ import annotations

from typing import Any


def compute_quality_score(config: dict[str, Any], research_results: dict[str, Any]) -> dict[str, Any]:
    errors = [
        k for k in ("reddit_error", "youtube_error", "x_error", "hackernews_error", "web_error")
        if research_results.get(k)
    ]
    score = max(0, 100 - 20 * len(errors))
    nudges = [
        f"{err.replace('_error', '')} returned error via Unbrowse: {research_results[err]}"
        for err in errors
    ]
    return {
        "score_pct": score,
        "tier": "high" if score >= 80 else "medium" if score >= 50 else "low",
        "nudges": nudges,
        "provider": "unbrowse",
    }
