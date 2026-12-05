"""Opt-in Unbrowse provider for known-site search.

Unbrowse (https://github.com/unbrowse-ai/unbrowse) is a local node. It learns
a site's own JSON route once and replays it over HTTP. This module calls
``POST /v1/do`` as documented in ``unbrowse-node/agent-api.json``:

* body ``goal``, ``url`` (the site's own results URL, query included),
  ``fields: ["*"]``, ``browser: "if_present"``, ``budget_usdc: 0``
* ``how`` of ``called``, ``learned``, or ``network`` with ``result.ok`` is a
  hit; ``browse``, ``working`` that does not finish, or an empty body is a miss
* requests are signed with ``UNBROWSE_AGENT_TOKEN`` (HMAC-SHA256, the token
  never sent) after ``GET /v1/node/proof`` shows the listener holds that token

The provider is off unless ``LAST30DAYS_PROVIDER=unbrowse`` or
``LAST30DAYS_UNBROWSE_SOURCES`` names a source. A miss leaves the existing
source to run when ``LAST30DAYS_UNBROWSE_FALLBACK`` is on (the default).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from . import hackernews, http, log, providers, reddit, relevance, x_api

FIT_SOURCES = frozenset({"reddit", "hackernews", "youtube", "x"})
DEFAULT_BASE_URL = "http://127.0.0.1:7788"
_USABLE_HOW = frozenset({"called", "learned", "network"})
_DEPTH_COUNT = {"quick": 10, "default": 20, "deep": 40}
_WAIT_MS = 15000
_HTTP_TIMEOUT = 20.0
_PROOF_CACHE: set[str] = set()
_PROOF_LOCK = threading.Lock()

# Keccak-256 as Ethereum and the node use it (padding 0x01, not SHA3's 0x06).
# Copied from the Unbrowse Python SDK's ``_proof.py`` so this repo does not
# take a dependency on the SDK package. Empty-input vector is tested.
_RC = [
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000, 0x000000000000808B,
    0x0000000080000001, 0x8000000080008081, 0x8000000000008009, 0x000000000000008A, 0x0000000000000088,
    0x0000000080008009, 0x000000008000000A, 0x000000008000808B, 0x800000000000008B, 0x8000000000008089,
    0x8000000000008003, 0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
]
_ROT = [0, 1, 62, 28, 27, 36, 44, 6, 55, 20, 3, 10, 43, 25, 39, 41, 45, 15, 21, 8, 18, 2, 61, 56, 14]
_MASK = (1 << 64) - 1
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_RELATIVE_AGE_RE = re.compile(
    r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago",
    re.IGNORECASE,
)
_COUNT_RE = re.compile(r"([\d]+(?:[.,]\d+)?)\s*([KMB])?", re.IGNORECASE)
_X_CREATED_RE = re.compile(
    r"^[A-Z][a-z]{2} [A-Z][a-z]{2} \d{2} \d{2}:\d{2}:\d{2} [+-]\d{4} \d{4}$"
)


class UnbrowseError(Exception):
    """The local node could not serve this request. Callers fall back."""


@dataclass
class Attempt:
    """One source search through Unbrowse.

    ``items`` is empty both when the site had nothing and when the reply could
    not be read. ``error`` is set only for the second case, so a real zero
    stays a zero when fallback is off.
    """

    items: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""


def _log(msg: str) -> None:
    log.source_log("unbrowse", msg, tty_only=False)


def _truthy_off(value: Any) -> bool:
    return str(value or "").strip().lower() in {"0", "false", "no", "off"}


def enabled_sources(config: dict[str, Any] | None) -> frozenset[str]:
    """Sources this run should read through Unbrowse. Empty means off."""
    cfg = config or {}
    explicit = str(cfg.get("LAST30DAYS_UNBROWSE_SOURCES") or "").strip().lower()
    if explicit:
        names = {part.strip() for part in explicit.split(",") if part.strip()}
        return frozenset(name for name in names if name in FIT_SOURCES)
    provider = str(cfg.get("LAST30DAYS_PROVIDER") or "").strip().lower()
    if provider == "unbrowse":
        return frozenset(FIT_SOURCES)
    if provider.startswith("unbrowse:"):
        names = {part.strip() for part in provider.split(":", 1)[1].split(",") if part.strip()}
        return frozenset(name for name in names if name in FIT_SOURCES)
    return frozenset()


def enabled(config: dict[str, Any] | None, source: str) -> bool:
    return source in enabled_sources(config)


def fallback_enabled(config: dict[str, Any] | None) -> bool:
    """True unless ``LAST30DAYS_UNBROWSE_FALLBACK`` is explicitly off."""
    raw = (config or {}).get("LAST30DAYS_UNBROWSE_FALLBACK")
    if raw is None or str(raw).strip() == "":
        return True
    return not _truthy_off(raw)


def base_url(config: dict[str, Any] | None) -> str:
    """Loopback HTTP base URL. Non-loopback values are refused."""
    cfg = config or {}
    raw = str(cfg.get("UNBROWSE_URL") or cfg.get("UNBROWSE_NODE") or DEFAULT_BASE_URL).strip()
    raw = raw.rstrip("/")
    if not providers.is_loopback_http_endpoint(raw):
        raise UnbrowseError(
            "UNBROWSE_URL must be http:// on localhost "
            f"(got {raw.split('?', 1)[0] or raw!r})"
        )
    return raw


def agent_token(config: dict[str, Any] | None) -> str:
    return str((config or {}).get("UNBROWSE_AGENT_TOKEN") or "").strip()


def _rol(value: int, shift: int) -> int:
    return ((value << shift) | (value >> (64 - shift))) & _MASK if shift else value


def _permute(state: list[int]) -> None:
    for rc in _RC:
        column = [state[x] ^ state[x + 5] ^ state[x + 10] ^ state[x + 15] ^ state[x + 20] for x in range(5)]
        for x in range(5):
            mixed = column[(x + 4) % 5] ^ _rol(column[(x + 1) % 5], 1)
            for y in range(0, 25, 5):
                state[x + y] ^= mixed
        rotated = [0] * 25
        for x in range(5):
            for y in range(5):
                rotated[y + 5 * ((2 * x + 3 * y) % 5)] = _rol(state[x + 5 * y], _ROT[x + 5 * y])
        for y in range(0, 25, 5):
            for x in range(5):
                state[x + y] = rotated[x + y] ^ (~rotated[(x + 1) % 5 + y] & rotated[(x + 2) % 5 + y])
        state[0] ^= rc


def keccak256(data: bytes) -> bytes:
    """Keccak-256, padding 0x01. ``hashlib.sha3_256`` is not this function."""
    rate = 136
    padded = bytearray(data)
    padded.append(0x01)
    padded.extend(b"\x00" * (-len(padded) % rate))
    padded[-1] |= 0x80
    state = [0] * 25
    for off in range(0, len(padded), rate):
        for i in range(rate // 8):
            state[i] ^= int.from_bytes(padded[off + 8 * i: off + 8 * i + 8], "little")
        _permute(state)
    return b"".join(state[i].to_bytes(8, "little") for i in range(4))


def token_key(token: str) -> str:
    """Name the node finds a token by, without the token (``unbrowse_core::token_key``)."""
    return keccak256(b"unbrowse/node-key\n" + token.encode()).hex()


def node_proof(token: str, port: int, challenge: bytes) -> str:
    """What ``GET /v1/node/proof`` must answer for this token (``unbrowse_core::node_proof``)."""
    return keccak256(
        b"unbrowse/node-proof\n" + token.encode() + b"\n" + port.to_bytes(2, "big") + challenge
    ).hex()


def _mac(token: str, parts: tuple[str, ...]) -> str:
    return hmac.new(token.encode(), "\n".join(parts).encode(), hashlib.sha256).hexdigest()


def body_hash(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def request_mac(token: str, method: str, authority: str, target: str, body: bytes, at: int, nonce: str) -> str:
    """HMAC over the documented ``unbrowse/request/v2`` lines. The token is the key, not a header."""
    return _mac(
        token,
        ("unbrowse/request/v2", method.upper(), authority.lower(), target, body_hash(body), str(at), nonce),
    )


def reply_mac(token: str, status: int, hashed: str, nonce: str) -> str:
    return _mac(token, ("unbrowse/reply/v1", str(status), hashed, nonce))


def address_of(url: str) -> tuple[str, str]:
    """Authority (``host:port``, port always written) and path+query the signature covers."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port or (443 if parts.scheme == "https" else 80)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    return f"{host}:{port}", target


def _quoted_url(url: str) -> str:
    """Match ``http.request``'s quoting so the signature covers the bytes that are sent."""
    parts = urlsplit(url)
    safe = "/:@!$&'()*+,;=-._~%?#[]=+"
    return urlunsplit((
        parts.scheme,
        parts.netloc,
        quote(parts.path, safe=safe),
        quote(parts.query, safe=safe),
        quote(parts.fragment, safe=safe),
    ))


def _sign_headers(token: str, method: str, url: str, body: bytes) -> tuple[dict[str, str], str]:
    authority, target = address_of(url)
    nonce = os.urandom(16).hex()
    at = int(time.time())
    return (
        {
            "x-unbrowse-key": token_key(token),
            "x-unbrowse-time": str(at),
            "x-unbrowse-nonce": nonce,
            "x-unbrowse-signature": request_mac(token, method, authority, target, body, at, nonce),
        },
        nonce,
    )


def _proof_holds(answer: Any, want: str) -> bool:
    if not isinstance(answer, dict):
        return False
    agents = answer.get("agents")
    said = (list(agents) if isinstance(agents, list) else []) + [answer.get("owner"), answer.get("agent")]
    return any(isinstance(item, str) and item.lower().removeprefix("0x") == want for item in said)


def _request(
    method: str,
    url: str,
    *,
    json_data: dict[str, Any] | None = None,
    timeout: float = _HTTP_TIMEOUT,
) -> Any:
    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "retries": 0,
        "bypass_proxy": True,
        "local_bridge_only": True,
        "sensitive_url": True,
    }
    if json_data is not None:
        return http.request(method, url, json_data=json_data, **kwargs)
    return http.request(method, url, **kwargs)


def _prove(root: str, token: str) -> None:
    cache_key = token_key(token) + "|" + root
    with _PROOF_LOCK:
        if cache_key in _PROOF_CACHE:
            return
    challenge = os.urandom(32)
    proof_url = _quoted_url(
        f"{root}/v1/node/proof?challenge={challenge.hex()}&key={token_key(token)}"
    )
    try:
        answer = _request("GET", proof_url, timeout=5)
    except http.HTTPError as exc:
        raise UnbrowseError(f"unbrowse node did not prove this agent token ({exc})") from exc
    port = urlsplit(root).port or 80
    if not _proof_holds(answer, node_proof(token, port, challenge)):
        raise UnbrowseError("unbrowse node did not prove it holds UNBROWSE_AGENT_TOKEN")
    with _PROOF_LOCK:
        _PROOF_CACHE.add(cache_key)


def _verify_reply(token: str, nonce: str, raw_body: str, headers: Any) -> None:
    """Check ``x-unbrowse-reply`` over the response bytes. Status 200: the HTTP
    client raises before this on any other outcome it treats as a failure.
    """
    theirs = ""
    if headers is not None:
        theirs = str(headers.get("x-unbrowse-reply") or "")
    if not theirs:
        raise UnbrowseError("unbrowse reply was not signed")
    hashed = body_hash(raw_body.encode("utf-8"))
    if not hmac.compare_digest(reply_mac(token, 200, hashed, nonce), theirs.strip().lower()):
        raise UnbrowseError("unbrowse reply signature did not match")


def node_reachable(config: dict[str, Any] | None = None, *, timeout: float = 0.4) -> bool:
    """True when ``GET /v1/health`` answers. No token. Used by the live test."""
    try:
        root = base_url(config)
    except UnbrowseError:
        return False
    try:
        body = _request("GET", f"{root}/v1/health", timeout=timeout)
    except Exception:
        return False
    return isinstance(body, dict) and body.get("alive") is True


def do(
    config: dict[str, Any] | None,
    *,
    goal: str,
    url: str,
    wait_ms: int = _WAIT_MS,
) -> dict[str, Any]:
    """``POST /v1/do``. Raises ``UnbrowseError`` when the node cannot serve it.

    ``budget_usdc`` is 0 so a paid network route is skipped. ``browser`` is
    ``if_present`` so a route already learned is replayed, and a missing
    browser is a miss instead of a download during research.
    """
    root = base_url(config)
    token = agent_token(config)
    if token:
        _prove(root, token)
    else:
        _log("UNBROWSE_AGENT_TOKEN is unset; the node rejects unsigned calls unless agent bearer is on")
    payload = {
        "goal": goal,
        "url": url,
        "fields": ["*"],
        "browser": "if_present",
        "budget_usdc": 0,
        "wait_ms": wait_ms,
    }
    reply = _post_do(root, token, payload)
    if isinstance(reply, dict) and reply.get("how") == "working" and reply.get("ask"):
        reply = _post_do(root, token, {"ask": str(reply["ask"]), "wait_ms": wait_ms})
    return _require_usable(reply)


def _post_do(root: str, token: str, payload: dict[str, Any]) -> Any:
    # Sign the exact bytes ``http.request`` will send: default json.dumps.
    body = json.dumps(payload).encode("utf-8")
    url = _quoted_url(f"{root}/v1/do")
    headers: dict[str, str] = {}
    nonce = ""
    if token:
        headers, nonce = _sign_headers(token, "POST", url, body)
    try:
        if token:
            raw_body, response_headers = http.request(
                "POST",
                url,
                headers=headers,
                json_data=payload,
                timeout=_HTTP_TIMEOUT,
                retries=0,
                bypass_proxy=True,
                local_bridge_only=True,
                sensitive_url=True,
                return_headers=True,
                raw=True,
            )
            text = raw_body if isinstance(raw_body, str) else ""
            _verify_reply(token, nonce, text, response_headers)
            try:
                return json.loads(text) if text else {}
            except json.JSONDecodeError as exc:
                raise UnbrowseError("unbrowse reply was not JSON") from exc
        return http.request(
            "POST",
            url,
            json_data=payload,
            timeout=_HTTP_TIMEOUT,
            retries=0,
            bypass_proxy=True,
            local_bridge_only=True,
            sensitive_url=True,
        )
    except UnbrowseError:
        raise
    except http.HTTPError as exc:
        raise UnbrowseError(f"unbrowse HTTP error: {exc}") from exc


def _require_usable(reply: Any) -> dict[str, Any]:
    if not isinstance(reply, dict):
        raise UnbrowseError("unbrowse reply was not a JSON object")
    how = reply.get("how")
    if how not in _USABLE_HOW:
        why = reply.get("why") or reply.get("note") or ""
        outcome = reply.get("outcome")
        detail = f"how={how}"
        if outcome:
            detail += f" outcome={outcome}"
        if why:
            detail += f" ({why})"
        raise UnbrowseError(f"unbrowse could not serve this page ({detail})")
    result = reply.get("result")
    if not isinstance(result, dict) or result.get("ok") is not True:
        err = ""
        if isinstance(result, dict):
            err = str(result.get("error") or "")
        raise UnbrowseError(err or f"unbrowse how={how} did not return ok data")
    return reply


def _count(depth: str) -> int:
    return _DEPTH_COUNT.get(depth, _DEPTH_COUNT["default"])


def _in_window(value: str | None, from_date: str, to_date: str) -> bool:
    if not value:
        return True
    return from_date <= value <= to_date


def _walk(node: Any, *, limit: int = 4000):
    stack = [node]
    seen = 0
    while stack and seen < limit:
        current = stack.pop()
        seen += 1
        if isinstance(current, dict):
            yield current
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)


def _text_field(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        simple = value.get("simpleText") or value.get("content")
        if isinstance(simple, str):
            return simple.strip()
        runs = value.get("runs")
        if isinstance(runs, list):
            return "".join(
                part.get("text", "") for part in runs if isinstance(part, dict)
            ).strip()
    return ""


def _compact_count(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = _text_field(value) if not isinstance(value, str) else value
    match = _COUNT_RE.search(text.replace(",", ""))
    if not match:
        return 0
    number = float(match.group(1))
    suffix = (match.group(2) or "").upper()
    scale = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[suffix]
    return int(number * scale)


def _relative_date(text: str, today: date | None = None) -> str | None:
    match = _RELATIVE_AGE_RE.search(text or "")
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2).lower()
    days = {
        "second": 0,
        "minute": 0,
        "hour": 0,
        "day": amount,
        "week": amount * 7,
        "month": amount * 30,
        "year": amount * 365,
    }[unit]
    anchor = today or datetime.now(timezone.utc).date()
    return (anchor - timedelta(days=days)).isoformat()


def _duration_seconds(text: str) -> int | None:
    parts = (text or "").split(":")
    if not parts or not all(part.isdigit() for part in parts):
        return None
    total = 0
    for part in parts:
        total = total * 60 + int(part)
    return total


def _reddit_timeframe(from_date: str, to_date: str) -> str:
    try:
        return reddit._window_to_time_filter(from_date, to_date)
    except Exception:
        return "month"


def reddit_url(query: str, from_date: str, to_date: str, depth: str) -> str:
    return "https://www.reddit.com/search.json?" + urlencode({
        "q": query,
        "sort": "new",
        "t": _reddit_timeframe(from_date, to_date),
        "type": "link",
        "limit": str(min(_count(depth), 100)),
    })


def hackernews_url(query: str, from_date: str, to_date: str, depth: str) -> str:
    from_ts = hackernews._date_to_unix(from_date)
    to_ts = hackernews._date_to_unix(to_date) + 86400
    return "https://hn.algolia.com/api/v1/search?" + urlencode({
        "query": query,
        "tags": "story",
        "numericFilters": f"created_at_i>{from_ts},created_at_i<{to_ts}",
        "hitsPerPage": str(_count(depth)),
    })


def youtube_url(query: str) -> str:
    return "https://www.youtube.com/results?" + urlencode({"search_query": query})


def x_url(query: str) -> str:
    return "https://x.com/search?" + urlencode({
        "q": query,
        "src": "typed_query",
        "f": "live",
    })


def _data_of(reply: dict[str, Any]) -> Any:
    result = reply.get("result")
    if isinstance(result, dict):
        return result.get("data")
    return None


def parse_reddit(data: Any, query: str, from_date: str, to_date: str) -> tuple[list[dict[str, Any]], bool]:
    posts: list[dict[str, Any]] = []
    recognized = False
    if isinstance(data, dict) and isinstance((data.get("data") or {}).get("children"), list):
        recognized = True
        for child in data["data"]["children"]:
            if isinstance(child, dict) and isinstance(child.get("data"), dict):
                posts.append(child["data"])
    elif isinstance(data, list):
        recognized = any(isinstance(item, dict) and item.get("title") and (item.get("permalink") or item.get("subreddit")) for item in data)
        posts = [item for item in data if isinstance(item, dict)]
    if not recognized:
        return [], False
    items = []
    for index, post in enumerate(posts, start=1):
        item = reddit._normalize_post(post, index, "unbrowse", query=query)
        if item.get("title") and item.get("url") and _in_window(item.get("date"), from_date, to_date):
            items.append(item)
    return items, True


def parse_hackernews(
    data: Any, query: str, from_date: str, to_date: str,
) -> tuple[list[dict[str, Any]], bool]:
    payload = data
    if isinstance(data, list):
        payload = {"hits": data}
    if not isinstance(payload, dict) or not isinstance(payload.get("hits"), list):
        return [], False
    try:
        items = hackernews.parse_hackernews_response(payload, query=query)
    except Exception:
        return [], False
    kept = [item for item in items if _in_window(item.get("date"), from_date, to_date)]
    return kept, True


def parse_youtube(data: Any, query: str, from_date: str, to_date: str) -> tuple[list[dict[str, Any]], bool]:
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    recognized = False
    for node in _walk(data):
        video_id = node.get("videoId") or node.get("video_id") or ""
        if not isinstance(video_id, str) or not _VIDEO_ID_RE.match(video_id):
            continue
        recognized = True
        if video_id in seen:
            continue
        seen.add(video_id)
        title = _text_field(node.get("title")) or _text_field(node.get("headline"))
        channel = (
            _text_field(node.get("ownerText"))
            or _text_field(node.get("longBylineText"))
            or _text_field(node.get("channel"))
            or _text_field(node.get("channel_name"))
            or ""
        )
        published = _text_field(node.get("publishedTimeText")) or str(node.get("published") or node.get("date") or "")
        date_str = None
        if len(published) == 10 and published[4] == "-" and published[7] == "-":
            date_str = published
        elif len(published) == 8 and published.isdigit():
            date_str = f"{published[:4]}-{published[4:6]}-{published[6:8]}"
        else:
            date_str = _relative_date(published)
        views = _compact_count(node.get("viewCount") or node.get("viewCountText") or node.get("views") or 0)
        description = _text_field(node.get("descriptionSnippet")) or _text_field(node.get("description"))
        length = _text_field(node.get("lengthText"))
        item = {
            "video_id": video_id,
            "title": title,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "channel_name": channel,
            "date": date_str,
            "engagement": {
                "views": views,
                "likes": _compact_count(node.get("likes") or 0),
                "comments": _compact_count(node.get("comments") or 0),
            },
            "duration": _duration_seconds(length),
            "relevance": relevance.token_overlap_relevance(query, f"{title} {description}"),
            "why_relevant": f"YouTube: {title[:60]}" if title else f"YouTube: {query}",
            "description": description[:500],
        }
        if _in_window(item["date"], from_date, to_date):
            found.append(item)
    found.sort(key=lambda item: item["engagement"]["views"], reverse=True)
    return found, recognized


def _x_screen_name(node: dict[str, Any]) -> str:
    """The post's own author. Nested quoted posts are not this author."""
    core = node.get("core")
    if isinstance(core, dict):
        user = (core.get("user_results") or {}).get("result") if isinstance(core.get("user_results"), dict) else None
        legacy = user.get("legacy") if isinstance(user, dict) else None
        if isinstance(legacy, dict) and isinstance(legacy.get("screen_name"), str):
            return legacy["screen_name"].lstrip("@")
    user = node.get("user")
    if isinstance(user, dict):
        name = user.get("screen_name") or user.get("username")
        if isinstance(name, str) and name:
            return name.lstrip("@")
    return ""


def _x_date(post_id: str, legacy: dict[str, Any]) -> str | None:
    decoded = x_api._decode_snowflake(post_id)
    if decoded is not None:
        return decoded.date().isoformat()
    created = legacy.get("created_at") or legacy.get("date")
    if isinstance(created, str) and _X_CREATED_RE.match(created):
        try:
            return datetime.strptime(created, "%a %b %d %H:%M:%S %z %Y").date().isoformat()
        except ValueError:
            return None
    if isinstance(created, str) and len(created) >= 10 and created[4] == "-":
        return created[:10]
    return None


def parse_x(data: Any, query: str, from_date: str, to_date: str) -> tuple[list[dict[str, Any]], bool]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    recognized = False
    for node in _walk(data):
        legacy = node.get("legacy") if isinstance(node.get("legacy"), dict) else node
        if not isinstance(legacy, dict):
            continue
        text = legacy.get("full_text") or legacy.get("text") or ""
        post_id = str(node.get("rest_id") or legacy.get("id_str") or node.get("id_str") or "")
        if not isinstance(text, str) or not text.strip() or not post_id.isdigit():
            continue
        recognized = True
        if post_id in seen:
            continue
        seen.add(post_id)
        handle = _x_screen_name(node)
        posted = _x_date(post_id, legacy)
        if not _in_window(posted, from_date, to_date):
            continue
        url = f"https://x.com/{handle}/status/{post_id}" if handle else f"https://x.com/i/status/{post_id}"
        items.append({
            "id": f"X{len(items) + 1}",
            "text": text.strip()[:500],
            "url": url,
            "author_handle": handle,
            "date": posted,
            "engagement": {
                "likes": _compact_count(legacy.get("favorite_count")),
                "reposts": _compact_count(legacy.get("retweet_count")),
                "replies": _compact_count(legacy.get("reply_count")),
                "quotes": _compact_count(legacy.get("quote_count")),
            },
            "relevance": relevance.token_overlap_relevance(query, text),
            "why_relevant": f"X post by @{handle}" if handle else "X post",
        })
    return items, recognized


def _search(config: dict[str, Any] | None, goal: str, url: str, parse) -> Attempt:
    try:
        reply = do(config, goal=goal, url=url)
        items, recognized = parse(_data_of(reply))
    except UnbrowseError as exc:
        _log(str(exc))
        return Attempt(error=str(exc))
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        _log(message)
        return Attempt(error=message)
    _log(f"{goal[:48]} -> {len(items)} items")
    if items or recognized:
        return Attempt(items=items)
    return Attempt(error="unbrowse reply had no readable records")


def search_reddit(
    query: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    config: dict[str, Any] | None = None,
) -> Attempt:
    url = reddit_url(query, from_date, to_date, depth)
    return _search(
        config,
        f"Find recent Reddit posts for {query}",
        url,
        lambda data: parse_reddit(data, query, from_date, to_date),
    )


def search_hackernews(
    query: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    config: dict[str, Any] | None = None,
) -> Attempt:
    url = hackernews_url(query, from_date, to_date, depth)
    return _search(
        config,
        f"Find recent Hacker News stories for {query}",
        url,
        lambda data: parse_hackernews(data, query, from_date, to_date),
    )


def search_youtube(
    query: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    config: dict[str, Any] | None = None,
) -> Attempt:
    url = youtube_url(query)
    attempt = _search(
        config,
        f"Find recent YouTube videos for {query}",
        url,
        lambda data: parse_youtube(data, query, from_date, to_date),
    )
    limit = _count(depth)
    if len(attempt.items) > limit:
        attempt.items = attempt.items[:limit]
    return attempt


def search_x(
    query: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    config: dict[str, Any] | None = None,
) -> Attempt:
    url = x_url(query)
    attempt = _search(
        config,
        f"Find recent posts on X for {query}",
        url,
        lambda data: parse_x(data, query, from_date, to_date),
    )
    limit = _count(depth)
    if len(attempt.items) > limit:
        attempt.items = attempt.items[:limit]
    return attempt
