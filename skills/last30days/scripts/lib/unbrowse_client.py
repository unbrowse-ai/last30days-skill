"""Unbrowse-only retrieval client for last30days-skill.

All live web and social retrieval flows through a local Unbrowse node
(`UNBROWSE_NODE` / `UNBROWSE_URL`, default `http://127.0.0.1:7788`) using
the vendored official zero-dependency `unbrowse` Python SDK (mutual proof
via `/v1/node/proof`, `unbrowse/request/v2` HMAC-SHA256 signing, and
`unbrowse/reply/v1` verification).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .unbrowse import Unbrowse, UnbrowseError

DEFAULT_NODE_URL = "http://127.0.0.1:7788"
DEFAULT_TIMEOUT = 90.0
MAX_UNAVAILABLE_RETRIES = 3

GOOGLE_ORGANIC_GOAL = (
    "Google organic search results for a keyword "
    "(titles, urls, snippets, people also ask)"
)
HN_SEARCH_GOAL = "Search Hacker News stories via Algolia API and return matching hits"
REDDIT_SEARCH_GOAL = "Search Reddit posts and return titles, subreddits, urls, scores, comment counts, dates"
YOUTUBE_SEARCH_GOAL = "Search YouTube videos and return titles, channels, video ids, urls, view counts, dates"
X_SEARCH_GOAL = "Search X (Twitter) posts and return tweet text, author handles, urls, dates, engagement metrics"
PAGE_CONTENT_GOAL = "Read page title, main text content, headings, and links"

_CHALLENGE_TITLES = (
    "just a moment",
    "attention required",
    "verify you are human",
    "are you a robot",
    "access denied",
    "security check",
    "bot verification",
    "ddos-guard",
)

_PREFERRED_KEYS = (
    "organic_results",
    "organic",
    "organicResults",
    "search_results",
    "results",
    "items",
    "links",
)
_SKIP_KEYS = {
    "people_also_ask",
    "peopleAlsoAsk",
    "related_questions",
    "relatedQuestions",
    "paa",
    "ads",
    "ad_results",
    "paid_results",
    "knowledge_graph",
    "state",
}
_NOISE_TEXT = re.compile(
    r"^(read more|privacy policy|terms|about|settings|help|feedback|sign in|"
    r"more results from |next|previous|images|videos|news|shopping|maps|books|flights|finance)$",
    re.IGNORECASE,
)
_CRUMB_RE = re.compile(r"(https?://[^\s›]+(?:\s*›\s*[^\s›]+)*)", re.IGNORECASE)
_REDDIT_CARD_RE = re.compile(r"^(.*?)\s+Reddit\s*·\s*(r/[A-Za-z0-9_]+)", re.IGNORECASE)
_TWITTER_EPOCH_MS = 1288834974657


class UnbrowseRetrievalError(RuntimeError):
    """Raised when local Unbrowse retrieval fails."""


def node_url(config: dict[str, Any] | None = None) -> str:
    cfg = config or {}
    raw = str(
        cfg.get("UNBROWSE_NODE")
        or cfg.get("UNBROWSE_URL")
        or os.environ.get("UNBROWSE_NODE")
        or os.environ.get("UNBROWSE_URL")
        or DEFAULT_NODE_URL
    ).strip()
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return DEFAULT_NODE_URL
    return f"{parsed.scheme}://{parsed.netloc}"


def agent_token(config: dict[str, Any] | None = None) -> str:
    cfg = config or {}
    tok = str(
        cfg.get("UNBROWSE_AGENT_TOKEN")
        or os.environ.get("UNBROWSE_AGENT_TOKEN")
        or ""
    ).strip()
    if tok and tok != "your_agent_token_here":
        return tok
    candidates = [
        shutil.which("unbrowse-node"),
        shutil.which("unbrowse"),
        "/Applications/Unbrowse.app/Contents/MacOS/unbrowse-node",
    ]
    for exe in candidates:
        if not exe or not Path(exe).is_file():
            continue
        try:
            proc = subprocess.run(
                [exe, "agent", "token"],
                text=True,
                capture_output=True,
                timeout=5,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip().splitlines()[-1].strip()
        except Exception:
            continue
    return ""


def get_client(
    config: dict[str, Any] | None = None,
    *,
    timeout: float = DEFAULT_TIMEOUT,
) -> Unbrowse:
    return Unbrowse(
        token=agent_token(config) or None,
        base_url=node_url(config),
        timeout=float(timeout),
    )


def is_reachable(config: dict[str, Any] | None = None, *, timeout: float = 2.0) -> bool:
    try:
        client = get_client(config, timeout=timeout)
        info = client.whoami()
        return info is not None
    except Exception:
        return False


def _depth_limit(depth: str) -> int:
    return {"quick": 10, "default": 20, "deep": 40}.get((depth or "default").lower(), 20)


def _is_google_host(hostname: str) -> bool:
    h = (hostname or "").lower()
    return h == "google.com" or h.endswith(".google.com")


def normalize_domain(value: str) -> str:
    value = (value or "").strip()
    for prefix in ("https://", "http://"):
        if value.lower().startswith(prefix):
            value = value[len(prefix):]
    value = value.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if value.lower().startswith("www."):
        value = value[4:]
    return value.lower().rstrip(".")


def _clean_url(raw: str) -> str:
    try:
        u = urllib.parse.urlparse(raw)
        if _is_google_host(u.hostname or "") and u.path == "/url":
            qs = urllib.parse.parse_qs(u.query)
            target = (qs.get("q") or qs.get("url") or [""])[0]
            if target.startswith(("http://", "https://")):
                return target
    except Exception:
        pass
    return raw


def _is_google_redirect(raw: str) -> bool:
    try:
        u = urllib.parse.urlparse(raw)
        return _is_google_host(u.hostname or "") and u.path in ("/goto", "/url")
    except Exception:
        return False


def _is_internal_google(raw: str) -> bool:
    try:
        u = urllib.parse.urlparse(raw)
        return _is_google_host(u.hostname or "") and u.path not in ("/goto", "/url")
    except Exception:
        return False


def _collapse_doubled(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    words = cleaned.split(" ")
    if len(words) >= 2 and len(words) % 2 == 0:
        half = len(words) // 2
        if " ".join(words[:half]).lower() == " ".join(words[half:]).lower():
            return " ".join(words[:half])
    return cleaned


def _parse_dom_link(text: str) -> tuple[str, str] | None:
    trimmed = re.sub(r"\s+", " ", text).strip()
    if not trimmed or _NOISE_TEXT.match(trimmed):
        return None
    m = _CRUMB_RE.search(trimmed)
    if m:
        before = trimmed[:m.start()].strip()
        parts = [p.strip() for p in re.split(r"\s*›\s*", m.group(1)) if p.strip()]
        base_part = re.sub(r"(\.\.\.|…)$", "", parts[0])
        u = urllib.parse.urlparse(base_part)
        if u.scheme in ("http", "https") and u.netloc and not _is_google_host(u.hostname or ""):
            segs = [s for s in parts[1:] if s and "..." not in s and "…" not in s]
            prefix = u.path.rstrip("/")
            path = (
                prefix + "/" + "/".join(urllib.parse.quote(s, safe="-._~()") for s in segs)
                if segs
                else (u.path or "/")
            )
            url = f"{u.scheme}://{u.netloc}{path}"
            title = _collapse_doubled(before or u.netloc)
            return title, url
        return None
    rm = _REDDIT_CARD_RE.match(trimmed)
    if rm:
        title = _collapse_doubled(rm.group(1) or rm.group(2))
        return title, f"https://www.reddit.com/{rm.group(2)}"
    return None


def _rows_from_list(items: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_title = item.get("title", "").strip() if isinstance(item.get("title"), str) else ""
        raw_text = item.get("text", "").strip() if isinstance(item.get("text"), str) else ""
        raw_url = next(
            (item[k] for k in ("url", "link", "href", "uri") if isinstance(item.get(k), str)),
            "",
        )
        url = _clean_url(raw_url) if raw_url else ""
        title = raw_title
        snippet = next(
            (item[k] for k in ("description", "snippet", "summary") if isinstance(item.get(k), str)),
            "",
        )
        if url and _is_internal_google(url):
            continue
        if url and _is_google_redirect(url):
            parsed = _parse_dom_link(raw_text or raw_title)
            if not parsed:
                continue
            title = raw_title or parsed[0]
            url = parsed[1]
        elif not title and raw_text:
            if _NOISE_TEXT.match(raw_text):
                continue
            parsed = _parse_dom_link(raw_text)
            title = parsed[0] if parsed else _collapse_doubled(raw_text)
        if not title or not url.startswith(("http://", "https://")):
            continue
        pos = item.get("position") or item.get("rank") or (len(rows) + 1)
        rows.append({
            "title": title,
            "url": url,
            "source_domain": normalize_domain(url),
            "snippet": snippet,
            "rank": int(pos) if isinstance(pos, (int, float)) else len(rows) + 1,
        })
    return rows


def extract_organic_results(data: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def walk(node: Any, key: str, depth: int) -> None:
        if depth > 8 or node is None or key in _SKIP_KEYS:
            return
        if isinstance(node, list):
            rows = _rows_from_list(node)
            if rows:
                out.extend(rows)
            else:
                for ch in node:
                    walk(ch, key, depth + 1)
            return
        if not isinstance(node, dict):
            return
        for pref in _PREFERRED_KEYS:
            if pref in node:
                before = len(out)
                walk(node[pref], pref, depth + 1)
                if len(out) > before:
                    return
        for k, v in node.items():
            if k not in _PREFERRED_KEYS:
                before = len(out)
                walk(v, k, depth + 1)
                if len(out) > before:
                    return

    walk(data, "", 0)
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for row in sorted(out, key=lambda r: r["rank"]):
        norm = row["url"].rstrip("/").lower()
        if norm in seen:
            continue
        seen.add(norm)
        row["rank"] = len(unique) + 1
        unique.append(row)
    return unique


def _unwrap_eval(value: Any) -> Any:
    cur = value
    for _ in range(3):
        if isinstance(cur, dict):
            if "value" in cur and len(cur) <= 3:
                cur = cur["value"]
                continue
            if "result" in cur and isinstance(cur["result"], (str, dict, list)):
                cur = cur["result"]
                continue
            if "output" in cur and isinstance(cur["output"], (str, dict, list)):
                cur = cur["output"]
                continue
        if isinstance(cur, str):
            s = cur.strip()
            if (s.startswith("{") and s.endswith("}")) or (s.startswith("[") and s.endswith("]")) or (s.startswith('"') and s.endswith('"')):
                try:
                    cur = json.loads(s)
                    continue
                except Exception:
                    break
        break
    return cur


def _is_challenge_title(title: str) -> bool:
    low = (title or "").strip().lower()
    return any(tok in low for tok in _CHALLENGE_TITLES)


def do_goal(
    goal: str,
    url: str,
    *,
    config: dict[str, Any] | None = None,
    fields: list[str] | None = None,
    browser: str = "auto",
    timeout: float = DEFAULT_TIMEOUT,
) -> tuple[Any, str]:
    """Invoke `client.do()` with 3-attempt backoff on transient `unavailable`."""
    client = get_client(config, timeout=timeout)
    wanted = ["*"] if fields is None else fields
    last_exc: Exception | None = None
    for attempt in range(MAX_UNAVAILABLE_RETRIES):
        try:
            kwargs: dict[str, Any] = {
                "url": url,
                "fields": wanted,
                "wait_ms": int(min(timeout * 1000, 180000)),
            }
            if browser != "auto":
                kwargs["browser"] = browser
            res = client.do(goal, **kwargs)
            how = str(getattr(res, "how", "called") or "called")
            if how == "browse":
                raise UnbrowseRetrievalError(
                    f"Target site requires interaction ({getattr(res, 'why', '') or 'browse'}) for {url}"
                )
            inner = getattr(res, "result", None)
            if inner is not None:
                if not getattr(inner, "ok", True):
                    err = getattr(inner, "error", None) or "empty response"
                    raise UnbrowseRetrievalError(f"Unbrowse call failed for {url}: {err}")
                data = getattr(inner, "data", None)
            else:
                data = getattr(res, "data", res)
            if isinstance(data, dict) and _is_challenge_title(str(data.get("title") or "")):
                raise UnbrowseRetrievalError(
                    f"Target site returned a challenge/interstitial page for {url}: {data.get('title')!r}"
                )
            return data, how
        except UnbrowseError as exc:
            last_exc = exc
            code = (getattr(exc, "code", "") or "").lower()
            if code == "unavailable" and attempt + 1 < MAX_UNAVAILABLE_RETRIES:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise UnbrowseRetrievalError(f"Unbrowse error ({code or 'error'}) for {url}: {exc}") from exc
        except Exception as exc:
            last_exc = exc
            raise UnbrowseRetrievalError(f"Unbrowse call failed for {url}: {exc}") from exc
    raise UnbrowseRetrievalError(f"Unbrowse unavailable after retries for {url}: {last_exc}")


def fetch_page(
    url: str,
    *,
    config: dict[str, Any] | None = None,
    goal: str = PAGE_CONTENT_GOAL,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Fetch a rendered page: fast cached route (`browser='never'`), then `browse open` + `eval`."""
    try:
        data, how = do_goal(goal, url, config=config, browser="never", timeout=min(timeout, 25.0))
        if isinstance(data, dict) and (data.get("text") or data.get("title") or data.get("links")):
            return {
                "url": url,
                "title": str(data.get("title") or ""),
                "text": str(data.get("text") or ""),
                "links": data.get("links") if isinstance(data.get("links"), list) else [],
                "how": how,
            }
    except UnbrowseRetrievalError:
        pass

    host = urllib.parse.urlparse(url).hostname or ""
    client = get_client(config, timeout=timeout)
    open_reply = client.browse(["open", url], site=host, goal=goal, timeout=min(int(timeout), 60))
    if getattr(open_reply, "needs_owner", False):
        raise UnbrowseRetrievalError(
            f"Page requires owner interaction for {url}: {str(getattr(open_reply, 'output', ''))[:200]}"
        )
    js = (
        "JSON.stringify({"
        "title: document.title || '', "
        "url: location.href, "
        "text: (document.body ? document.body.innerText : '').slice(0, 60000), "
        "links: Array.from(document.querySelectorAll('a[href]')).slice(0, 100).map(a => ({text: (a.innerText || '').trim().slice(0, 200), url: a.href}))"
        "})"
    )
    raw = client.browse(["eval", js], site=host, timeout=min(int(timeout), 30))
    parsed = _unwrap_eval(getattr(raw, "output", getattr(raw, "data", raw)))
    if not isinstance(parsed, dict):
        parsed = {"title": "", "url": url, "text": str(parsed or ""), "links": []}
    if _is_challenge_title(str(parsed.get("title") or "")):
        raise UnbrowseRetrievalError(
            f"Target site returned a challenge/interstitial page for {url}: {parsed.get('title')!r}"
        )
    parsed["how"] = "browse"
    return parsed


def _walk_nodes(node: Any, *, limit: int = 5000):
    stack = [node]
    seen = 0
    while stack and seen < limit:
        cur = stack.pop()
        seen += 1
        yield cur
        if isinstance(cur, dict):
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(reversed(cur))


def _compact_int(val: Any) -> int:
    if isinstance(val, bool):
        return 0
    if isinstance(val, (int, float)):
        return int(val)
    if not isinstance(val, str):
        return 0
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*([KMB])?", val.replace(",", ""), re.I)
    if not m:
        return 0
    n = float(m.group(1))
    mult = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get((m.group(2) or "").lower(), 1)
    return int(n * mult)


def _iso_from_unix(ts: Any) -> str | None:
    try:
        val = float(ts)
        if val > 1e12:
            val /= 1000.0
        if val <= 0:
            return None
        return datetime.fromtimestamp(val, tz=timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return None


def _relative_date(text: str, today: date | None = None) -> str | None:
    if not text:
        return None
    ref = today or datetime.now(timezone.utc).date()
    m = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if m:
        return m.group(1)
    rm = re.search(r"(\d+)\s+(minute|hour|day|week|month|year)s?\s+ago", text, re.I)
    if not rm:
        return None
    n = int(rm.group(1))
    unit = rm.group(2).lower()
    days = {"minute": 0, "hour": 0, "day": n, "week": n * 7, "month": n * 30, "year": n * 365}[unit]
    return (ref - timedelta(days=days)).isoformat()


def _text_of(val: Any) -> str:
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, dict):
        if isinstance(val.get("simpleText"), str):
            return val["simpleText"].strip()
        runs = val.get("runs")
        if isinstance(runs, list):
            return "".join(str(r.get("text") or "") for r in runs if isinstance(r, dict)).strip()
    return ""


def search_web(
    query: str,
    *,
    config: dict[str, Any] | None = None,
    limit: int = 10,
    gl: str = "us",
    hl: str = "en",
    timeout: float = 60.0,
) -> list[dict[str, Any]]:
    q = urllib.parse.quote_plus(query.strip())
    url = f"https://www.google.com/search?q={q}&hl={hl}&gl={gl}&num={min(max(limit, 10), 20)}"
    data, _ = do_goal(GOOGLE_ORGANIC_GOAL, url, config=config, timeout=timeout)
    rows = extract_organic_results(data)
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows[:limit]):
        out.append({
            "id": f"W{idx + 1}",
            "title": r["title"],
            "url": r["url"],
            "source_domain": r["source_domain"],
            "snippet": r.get("snippet") or "",
            "date": None,
            "metadata": {"date_window_basis": "keyless_current"},
            "relevance": max(0.3, 0.95 - idx * 0.05),
            "why_relevant": f"Google search result #{idx + 1} via Unbrowse",
            "source_backend": "unbrowse",
        })
    return out


def _date_to_unix(iso: str, *, end_of_day: bool = False) -> int | None:
    try:
        d = date.fromisoformat((iso or "")[:10])
        if end_of_day:
            d = d + timedelta(days=1)
        return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())
    except Exception:
        return None


def _extract_hn_hits(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict) and isinstance(data.get("hits"), list):
        return [h for h in data["hits"] if isinstance(h, dict)]
    if isinstance(data, list):
        return [h for h in data if isinstance(h, dict)]
    for node in _walk_nodes(data):
        if isinstance(node, dict) and isinstance(node.get("hits"), list):
            return [h for h in node["hits"] if isinstance(h, dict)]
    return []


def search_hackernews(
    query: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    *,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    limit = _depth_limit(depth)
    params: dict[str, Any] = {"query": query, "tags": "story", "hitsPerPage": limit}
    filters: list[str] = []
    from_ts = _date_to_unix(from_date)
    to_ts = _date_to_unix(to_date, end_of_day=True)
    if from_ts is not None:
        filters.append(f"created_at_i>{from_ts}")
    if to_ts is not None:
        filters.append(f"created_at_i<{to_ts}")
    if filters:
        params["numericFilters"] = ",".join(filters)
    qs = urllib.parse.urlencode(params)
    url = f"https://hn.algolia.com/api/v1/search?{qs}"
    data, how = do_goal(HN_SEARCH_GOAL, url, config=config, timeout=45.0)
    hits = _extract_hn_hits(data)
    # If cached /search route ignored numericFilters and returned older hits, try search_by_date
    in_win = [
        h for h in hits
        if not from_date or (str(h.get("created_at") or "")[:10] >= from_date[:10])
    ]
    if filters and not in_win:
        try:
            url_d = f"https://hn.algolia.com/api/v1/search_by_date?{qs}"
            data_d, how_d = do_goal(
                "Search recent Hacker News stories by date via Algolia API",
                url_d,
                config=config,
                timeout=45.0,
            )
            hits_d = _extract_hn_hits(data_d)
            if hits_d:
                hits, how = hits_d, how_d
        except UnbrowseRetrievalError:
            pass
    return {"hits": hits, "nbHits": len(hits), "source": "unbrowse", "how": how}


def search_reddit(
    query: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    *,
    subreddits: list[str] | None = None,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    limit = _depth_limit(depth)
    days = 30
    try:
        d0 = date.fromisoformat(from_date[:10])
        d1 = date.fromisoformat(to_date[:10])
        days = max(1, (d1 - d0).days)
    except Exception:
        pass
    t_param = "day" if days <= 1 else "week" if days <= 7 else "month" if days <= 31 else "year"
    q_eff = query.strip()
    if subreddits:
        sub_clause = " OR ".join(f"subreddit:{s.lstrip('r/')}" for s in subreddits[:6] if s)
        if sub_clause:
            q_eff = f"({q_eff}) ({sub_clause})"
    qs = urllib.parse.urlencode({"q": q_eff, "sort": "relevance", "t": t_param, "limit": limit, "raw_json": 1})
    url = f"https://www.reddit.com/search.json?{qs}"
    items: list[dict[str, Any]] = []
    try:
        data, _ = do_goal(REDDIT_SEARCH_GOAL, url, config=config, timeout=45.0)
        items = parse_reddit_data(data, limit=limit)
    except UnbrowseRetrievalError:
        items = []

    if not items:
        try:
            web_rows = search_web(f"site:reddit.com {query}", config=config, limit=limit, timeout=45.0)
            for idx, r in enumerate(web_rows):
                if "reddit.com" not in r["url"].lower():
                    continue
                sub_m = re.search(r"reddit\.com/r/([A-Za-z0-9_]+)", r["url"], re.I)
                items.append({
                    "id": f"R{idx + 1}",
                    "title": r["title"],
                    "url": r["url"],
                    "subreddit": sub_m.group(1) if sub_m else "",
                    "date": None,
                    "selftext": r.get("snippet") or "",
                    "author": "",
                    "engagement": {},
                    "top_comments": [],
                    "comment_insights": [],
                    "relevance": r.get("relevance", 0.6),
                    "why_relevant": "Reddit match discovered via Unbrowse search",
                    "engagement_source": "unbrowse",
                })
        except UnbrowseRetrievalError:
            pass
    return items[:limit]


def parse_reddit_data(data: Any, *, limit: int = 25) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node in _walk_nodes(data):
        if not isinstance(node, dict):
            continue
        post = node.get("data") if node.get("kind") == "t3" and isinstance(node.get("data"), dict) else node
        if not isinstance(post, dict):
            continue
        title = str(post.get("title") or "").strip()
        permalink = str(post.get("permalink") or "").strip()
        raw_url = str(post.get("url") or "").strip()
        if permalink.startswith("/"):
            full_url = f"https://www.reddit.com{permalink}"
        elif "reddit.com/r/" in raw_url:
            full_url = raw_url
        else:
            continue
        if not title or full_url in seen:
            continue
        seen.add(full_url)
        sub = str(post.get("subreddit") or "").strip()
        if not sub:
            m = re.search(r"/r/([A-Za-z0-9_]+)", full_url, re.I)
            sub = m.group(1) if m else ""
        created = post.get("created_utc") or post.get("created")
        iso = _iso_from_unix(created) if created is not None else _relative_date(str(post.get("date") or ""))
        eng: dict[str, Any] = {}
        if post.get("score") is not None:
            eng["score"] = _compact_int(post.get("score"))
        if post.get("num_comments") is not None:
            eng["num_comments"] = _compact_int(post.get("num_comments"))
        if post.get("upvote_ratio") is not None:
            try:
                eng["upvote_ratio"] = float(post["upvote_ratio"])
            except Exception:
                pass
        out.append({
            "id": str(post.get("id") or f"R{len(out) + 1}"),
            "title": title,
            "url": full_url,
            "subreddit": sub,
            "date": iso,
            "selftext": str(post.get("selftext") or post.get("body") or "")[:1500],
            "author": str(post.get("author") or ""),
            "engagement": eng,
            "top_comments": [],
            "comment_insights": [],
            "relevance": max(0.3, 0.92 - len(out) * 0.03),
            "why_relevant": f"Reddit thread in r/{sub}" if sub else "Reddit thread via Unbrowse",
            "engagement_source": "unbrowse",
        })
        if len(out) >= limit:
            break
    return out


def search_youtube(
    query: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    *,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    limit = _depth_limit(depth)
    qs = urllib.parse.urlencode({"search_query": query})
    url = f"https://www.youtube.com/results?{qs}"
    items: list[dict[str, Any]] = []
    try:
        data, _ = do_goal(YOUTUBE_SEARCH_GOAL, url, config=config, timeout=45.0)
        items = parse_youtube_data(data, limit=limit)
    except UnbrowseRetrievalError:
        items = []

    if not items:
        try:
            web_rows = search_web(f"site:youtube.com/watch {query}", config=config, limit=limit, timeout=45.0)
            for idx, r in enumerate(web_rows):
                if "youtube.com" not in r["url"].lower() and "youtu.be" not in r["url"].lower():
                    continue
                vid_m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", r["url"])
                vid = vid_m.group(1) if vid_m else f"YT{idx + 1}"
                items.append({
                    "video_id": vid,
                    "id": vid,
                    "title": r["title"],
                    "url": r["url"],
                    "channel_name": "",
                    "date": None,
                    "description": r.get("snippet") or "",
                    "transcript_snippet": "",
                    "transcript_highlights": [],
                    "engagement": {},
                    "top_comments": [],
                    "relevance": r.get("relevance", 0.6),
                    "why_relevant": "YouTube video via Unbrowse search",
                })
        except UnbrowseRetrievalError:
            pass
    return items[:limit]


def parse_youtube_data(data: Any, *, limit: int = 25) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node in _walk_nodes(data):
        if not isinstance(node, dict):
            continue
        vr = node.get("videoRenderer") if isinstance(node.get("videoRenderer"), dict) else node
        if not isinstance(vr, dict):
            continue
        vid = str(vr.get("videoId") or vr.get("video_id") or "").strip()
        raw_url = str(vr.get("url") or vr.get("href") or "").strip()
        if not vid and raw_url:
            m = re.search(r"(?:v=|/shorts/|youtu\.be/)([A-Za-z0-9_-]{11})", raw_url)
            if m:
                vid = m.group(1)
        if not vid or vid in seen:
            continue
        title = _text_of(vr.get("title")) or str(vr.get("text") or "").strip()
        if not title:
            continue
        seen.add(vid)
        channel = (
            _text_of(vr.get("ownerText"))
            or _text_of(vr.get("longBylineText"))
            or _text_of(vr.get("channel"))
            or str(vr.get("channel_name") or "").strip()
        )
        views = _compact_int(_text_of(vr.get("viewCountText")) or vr.get("views") or vr.get("view_count"))
        pub = _relative_date(_text_of(vr.get("publishedTimeText")) or str(vr.get("date") or vr.get("published") or ""))
        desc = _text_of(vr.get("descriptionSnippet")) or str(vr.get("description") or "").strip()
        out.append({
            "video_id": vid,
            "id": vid,
            "title": title,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "channel_name": channel,
            "date": pub,
            "description": desc[:1000],
            "transcript_snippet": "",
            "transcript_highlights": [],
            "engagement": {"views": views} if views else {},
            "top_comments": [],
            "relevance": max(0.3, 0.92 - len(out) * 0.03),
            "why_relevant": f"YouTube video by {channel}" if channel else "YouTube video via Unbrowse",
        })
        if len(out) >= limit:
            break
    return out


def _x_date_from_snowflake(post_id: str) -> str | None:
    if not post_id.isdigit():
        return None
    try:
        ms = (int(post_id) >> 22) + _TWITTER_EPOCH_MS
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return None


def search_x(
    query: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    *,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    limit = _depth_limit(depth)
    qs = urllib.parse.urlencode({"q": query, "src": "typed_query", "f": "live"})
    url = f"https://x.com/search?{qs}"
    items: list[dict[str, Any]] = []
    try:
        data, _ = do_goal(X_SEARCH_GOAL, url, config=config, timeout=45.0)
        items = parse_x_data(data, limit=limit)
    except UnbrowseRetrievalError:
        items = []
    return items[:limit]


def parse_x_data(data: Any, *, limit: int = 25) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node in _walk_nodes(data):
        if not isinstance(node, dict):
            continue
        legacy = node.get("legacy") if isinstance(node.get("legacy"), dict) else node
        text = str(legacy.get("full_text") or legacy.get("text") or "").strip()
        pid = str(legacy.get("id_str") or node.get("rest_id") or legacy.get("id") or "").strip()
        if not text or not pid or pid in seen:
            continue
        handle = ""
        core = node.get("core")
        if isinstance(core, dict):
            ur = (core.get("user_results") or {}).get("result") or {}
            handle = str(
                (ur.get("core") or {}).get("screen_name")
                or (ur.get("legacy") or {}).get("screen_name")
                or ""
            ).strip()
        if not handle:
            handle = str(node.get("author_handle") or legacy.get("screen_name") or "").lstrip("@").strip()
        if not (handle or "status/" in str(node.get("url") or "") or pid.isdigit()):
            continue
        seen.add(pid)
        url = str(node.get("url") or "")
        if not url:
            url = f"https://x.com/{handle or 'i'}/status/{pid}"
        iso = _x_date_from_snowflake(pid) or _relative_date(str(legacy.get("created_at") or ""))
        eng: dict[str, int] = {}
        for dst, src in (
            ("likes", "favorite_count"),
            ("reposts", "retweet_count"),
            ("replies", "reply_count"),
            ("quotes", "quote_count"),
        ):
            if legacy.get(src) is not None:
                eng[dst] = _compact_int(legacy.get(src))
        out.append({
            "id": pid,
            "text": text,
            "url": url,
            "author_handle": handle,
            "date": iso,
            "engagement": eng,
            "relevance": max(0.3, 0.92 - len(out) * 0.03),
            "why_relevant": f"X post by @{handle}" if handle else "X post via Unbrowse",
        })
        if len(out) >= limit:
            break
    return out


def search_site_via_web(
    domain: str,
    query: str,
    *,
    config: dict[str, Any] | None = None,
    limit: int = 10,
    timeout: float = 45.0,
) -> list[dict[str, Any]]:
    """Site-scoped public discovery routed solely through Unbrowse Google search."""
    q = f"site:{domain} {query}".strip()
    try:
        rows = search_web(q, config=config, limit=limit, timeout=timeout)
    except UnbrowseRetrievalError:
        return []
    dom_low = domain.lower().removeprefix("www.")
    return [r for r in rows if dom_low in r["url"].lower() or dom_low in r["source_domain"]]
