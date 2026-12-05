"""Unbrowse provider: mocked node replies, and one live check when a node is up."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from lib import env, http, schema, unbrowse, x_api


TOKEN = "test-agent-token"
WINDOW = ("2020-01-01", "2099-01-01")


def _do_reply(data, *, how="called", ok=True):
    return {
        "how": how,
        "route": {"id": "route-1"},
        "result": {
            "ok": ok,
            "ms": 12,
            "data": data,
            "error": None if ok else "no",
            "paid_usdc": 0,
            "paid_unb": 0,
            "possible_commit": False,
            "retry": None,
            "truncated": None,
        },
    }


def _signed_raw(token: str, nonce: str, payload: dict) -> tuple[str, http.ResponseHeaders]:
    raw = json.dumps(payload)
    mac = unbrowse.reply_mac(token, 200, unbrowse.body_hash(raw.encode("utf-8")), nonce)
    return raw, http.ResponseHeaders({"x-unbrowse-reply": mac})


class _Node:
    """Stand-in for POST /v1/do and GET /v1/node/proof."""

    def __init__(self, reply: dict):
        self.reply = reply
        self.calls: list[dict] = []

    def __call__(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if "/v1/node/proof" in url:
            query = parse_qs(urlsplit(url).query)
            challenge = bytes.fromhex(query["challenge"][0])
            proof = unbrowse.node_proof(TOKEN, 7788, challenge)
            return {"agents": [proof]}
        if "/v1/health" in url:
            return {"alive": True, "ready": True, "checks": {}}
        assert method == "POST"
        assert url.rstrip("/").endswith("/v1/do")
        headers = kwargs.get("headers") or {}
        nonce = headers.get("x-unbrowse-nonce", "")
        raw, response_headers = _signed_raw(TOKEN, nonce, self.reply)
        if kwargs.get("return_headers"):
            return raw, response_headers
        return self.reply


@pytest.fixture(autouse=True)
def _clear_proof_cache():
    unbrowse._PROOF_CACHE.clear()
    yield
    unbrowse._PROOF_CACHE.clear()


def test_keccak256_empty_matches_the_ethereum_vector():
    assert unbrowse.keccak256(b"").hex() == (
        "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
    )


def test_request_mac_uses_the_documented_lines():
    body = b"{}"
    mac = unbrowse.request_mac("agent-token", "POST", "127.0.0.1:7788", "/v1/do", body, 1700000000, "abc")
    material = "\n".join((
        "unbrowse/request/v2",
        "POST",
        "127.0.0.1:7788",
        "/v1/do",
        unbrowse.body_hash(body),
        "1700000000",
        "abc",
    ))
    import hashlib
    import hmac
    expect = hmac.new(b"agent-token", material.encode(), hashlib.sha256).hexdigest()
    assert mac == expect


def test_provider_is_off_by_default_and_names_only_fit_sources():
    assert unbrowse.enabled_sources({}) == frozenset()
    assert unbrowse.enabled_sources({"LAST30DAYS_PROVIDER": "unbrowse"}) == unbrowse.FIT_SOURCES
    assert unbrowse.enabled_sources({"LAST30DAYS_UNBROWSE_SOURCES": "reddit, tiktok, x"}) == frozenset({"reddit", "x"})
    assert unbrowse.fallback_enabled({}) is True
    assert unbrowse.fallback_enabled({"LAST30DAYS_UNBROWSE_FALLBACK": "0"}) is False


def test_base_url_refuses_a_non_loopback_host():
    with pytest.raises(unbrowse.UnbrowseError):
        unbrowse.base_url({"UNBROWSE_URL": "http://example.com:7788"})
    assert unbrowse.base_url({}) == "http://127.0.0.1:7788"
    assert unbrowse.base_url({"UNBROWSE_NODE": "http://localhost:7788/"}) == "http://localhost:7788"


def test_do_posts_the_documented_body_and_checks_the_reply(monkeypatch):
    node = _Node(_do_reply({"hits": []}))
    monkeypatch.setattr(http, "request", node)
    config = {"UNBROWSE_URL": "http://127.0.0.1:7788", "UNBROWSE_AGENT_TOKEN": TOKEN}
    reply = unbrowse.do(
        config,
        goal="Find recent Hacker News stories for rust",
        url="https://hn.algolia.com/api/v1/search?query=rust&tags=story",
    )
    assert reply["how"] == "called"
    post = next(call for call in node.calls if call["method"] == "POST")
    body = post["json_data"]
    assert body["goal"].startswith("Find recent Hacker News")
    assert "query=rust" in body["url"]
    assert body["fields"] == ["*"]
    assert body["browser"] == "if_present"
    assert body["budget_usdc"] == 0
    signed = post["headers"]["x-unbrowse-signature"]
    sent = json.dumps(body).encode("utf-8")
    authority, target = unbrowse.address_of(post["url"])
    expect = unbrowse.request_mac(
        TOKEN, "POST", authority, target, sent,
        int(post["headers"]["x-unbrowse-time"]),
        post["headers"]["x-unbrowse-nonce"],
    )
    assert signed == expect
    assert post["headers"]["x-unbrowse-key"] == unbrowse.token_key(TOKEN)


def test_bad_reply_signature_is_a_miss(monkeypatch):
    def request(method, url, **kwargs):
        if "/v1/node/proof" in url:
            query = parse_qs(urlsplit(url).query)
            challenge = bytes.fromhex(query["challenge"][0])
            return {"agents": [unbrowse.node_proof(TOKEN, 7788, challenge)]}
        return "{}", http.ResponseHeaders({"x-unbrowse-reply": "00" * 32})

    monkeypatch.setattr(http, "request", request)
    with pytest.raises(unbrowse.UnbrowseError, match="signature"):
        unbrowse.do(
            {"UNBROWSE_AGENT_TOKEN": TOKEN},
            goal="Find recent Reddit posts for rust",
            url="https://www.reddit.com/search.json?q=rust",
        )


def test_browse_reply_is_a_miss_not_success(monkeypatch):
    node = _Node({
        "how": "browse",
        "site": "x.com",
        "page": "https://x.com/search",
        "why": "needs a person",
        "next": {},
    })
    monkeypatch.setattr(http, "request", node)
    attempt = unbrowse.search_x("rust", *WINDOW, config={"UNBROWSE_AGENT_TOKEN": TOKEN})
    assert attempt.items == []
    assert "browse" in attempt.error


def test_reddit_listing_normalizes_to_the_existing_item_shape(monkeypatch):
    created = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
    listing = {
        "data": {
            "children": [
                {"data": {
                    "id": "abc123",
                    "title": "Rust in production",
                    "permalink": "/r/rust/comments/abc123/rust_in_production/",
                    "subreddit": "rust",
                    "ups": 42,
                    "num_comments": 7,
                    "created_utc": created,
                    "selftext": "shipped it",
                }},
            ],
        },
    }
    monkeypatch.setattr(http, "request", _Node(_do_reply(listing)))
    attempt = unbrowse.search_reddit("Rust", *WINDOW, config={"UNBROWSE_AGENT_TOKEN": TOKEN})
    assert attempt.error == ""
    assert len(attempt.items) == 1
    item = attempt.items[0]
    assert item["title"] == "Rust in production"
    assert item["url"] == "https://www.reddit.com/r/rust/comments/abc123/rust_in_production/"
    assert item["subreddit"] == "rust"
    assert item["engagement"]["score"] == 42
    assert item["engagement"]["num_comments"] == 7
    assert item["date"] == "2026-12-01"


def test_hackernews_hits_use_the_algolia_parser(monkeypatch):
    created = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
    payload = {"hits": [{
        "objectID": "99",
        "title": "Rust 1.80",
        "url": "https://example.com/rust",
        "author": "ada",
        "points": 80,
        "num_comments": 12,
        "created_at_i": created,
    }]}
    monkeypatch.setattr(http, "request", _Node(_do_reply(payload)))
    attempt = unbrowse.search_hackernews("Rust", *WINDOW, config={"UNBROWSE_AGENT_TOKEN": TOKEN})
    assert len(attempt.items) == 1
    item = attempt.items[0]
    assert item["title"] == "Rust 1.80"
    assert item["hn_url"] == "https://news.ycombinator.com/item?id=99"
    assert item["engagement"]["points"] == 80
    assert item["url"] == "https://example.com/rust"


def test_youtube_video_renderer_becomes_a_watch_url(monkeypatch):
    payload = {
        "contents": [{
            "videoRenderer": {
                "videoId": "dQw4w9WgXcQ",
                "title": {"runs": [{"text": "Rust the hard parts"}]},
                "ownerText": {"runs": [{"text": "Ada Channel"}]},
                "viewCountText": {"simpleText": "1.2M views"},
                "publishedTimeText": {"simpleText": "2 days ago"},
                "lengthText": {"simpleText": "10:21"},
            },
        }],
    }
    monkeypatch.setattr(http, "request", _Node(_do_reply(payload)))
    attempt = unbrowse.search_youtube("Rust", *WINDOW, config={"UNBROWSE_AGENT_TOKEN": TOKEN})
    assert len(attempt.items) == 1
    item = attempt.items[0]
    assert item["video_id"] == "dQw4w9WgXcQ"
    assert item["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert item["title"] == "Rust the hard parts"
    assert item["channel_name"] == "Ada Channel"
    assert item["engagement"]["views"] == 1_200_000
    assert item["duration"] == 621


def test_x_timeline_post_uses_the_author_not_a_quoted_user(monkeypatch):
    epoch_ms = x_api._SNOWFLAKE_EPOCH_MS
    posted_ms = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp() * 1000)
    post_id = str((posted_ms - epoch_ms) << 22)
    payload = {
        "rest_id": post_id,
        "legacy": {
            "full_text": "rust release looks good",
            "favorite_count": 9,
            "retweet_count": 2,
            "reply_count": 1,
            "quote_count": 0,
        },
        "core": {"user_results": {"result": {"legacy": {"screen_name": "ada"}}}},
        "quoted_status_result": {
            "rest_id": str((posted_ms - epoch_ms) << 22 | 1),
            "legacy": {"full_text": "other", "id_str": "1"},
            "core": {"user_results": {"result": {"legacy": {"screen_name": "bob"}}}},
        },
    }
    monkeypatch.setattr(http, "request", _Node(_do_reply(payload)))
    attempt = unbrowse.search_x("rust", *WINDOW, config={"UNBROWSE_AGENT_TOKEN": TOKEN})
    authors = {item["author_handle"] for item in attempt.items}
    assert "ada" in authors
    ada = next(item for item in attempt.items if item["author_handle"] == "ada")
    assert ada["text"] == "rust release looks good"
    assert ada["url"] == f"https://x.com/ada/status/{post_id}"
    assert ada["engagement"]["likes"] == 9
    assert ada["date"] == "2026-12-01"


def test_empty_reddit_listing_is_a_real_zero(monkeypatch):
    monkeypatch.setattr(http, "request", _Node(_do_reply({"data": {"children": []}})))
    attempt = unbrowse.search_reddit("rust", *WINDOW, config={"UNBROWSE_AGENT_TOKEN": TOKEN})
    assert attempt.items == []
    assert attempt.error == ""


def test_x_chain_prepends_unbrowse_and_keeps_the_paid_backend():
    config = {"LAST30DAYS_PROVIDER": "unbrowse", "XAI_API_KEY": "xai-test"}
    assert env.x_backend_chain(config)[0] == "unbrowse"
    assert "xai" in env.x_backend_chain(config)
    pinned = {**config, "LAST30DAYS_X_BACKEND": "xai"}
    assert env.x_backend_chain(pinned) == ["xai"]
    closed = {**config, "LAST30DAYS_UNBROWSE_FALLBACK": "0"}
    assert env.x_backend_chain(closed) == ["unbrowse"]
    assert "unbrowse" not in env.x_backend_chain({"XAI_API_KEY": "xai-test"})


def test_reddit_pipeline_uses_unbrowse_items_and_skips_the_public_path(monkeypatch):
    from lib import pipeline

    sentinel = [{
        "id": "R1",
        "title": "from unbrowse",
        "url": "https://www.reddit.com/r/rust/comments/abc/from_unbrowse/",
        "subreddit": "rust",
        "date": "2026-12-01",
        "engagement": {"score": 3, "num_comments": 1, "upvote_ratio": None},
        "relevance": 0.9,
        "why_relevant": "Reddit search",
        "selftext": "",
    }]

    def fake_search(*args, **kwargs):
        return unbrowse.Attempt(items=sentinel)

    def boom(*args, **kwargs):
        raise AssertionError("public reddit ran")

    monkeypatch.setattr(unbrowse, "search_reddit", fake_search)
    monkeypatch.setattr(pipeline.reddit_public, "search_reddit_public", boom)
    items, artifact = pipeline._retrieve_stream_impl(
        topic="rust",
        subquery=schema.SubQuery("primary", "rust", "rust", ["reddit"]),
        source="reddit",
        config={"LAST30DAYS_PROVIDER": "unbrowse"},
        depth="quick",
        date_range=WINDOW,
        runtime=schema.ProviderRuntime("local", "none", "none"),
        mock=False,
    )
    assert items == sentinel
    assert artifact["_source_outcome_detail"] == "Reddit via Unbrowse"


def test_reddit_pipeline_falls_back_when_unbrowse_cannot_serve(monkeypatch):
    from lib import pipeline

    monkeypatch.setattr(
        unbrowse, "search_reddit",
        lambda *args, **kwargs: unbrowse.Attempt(error="unbrowse could not serve this page (how=browse)"),
    )
    monkeypatch.setattr(
        pipeline.reddit_public, "search_reddit_public",
        lambda *args, **kwargs: [{"title": "public fallback", "url": "https://www.reddit.com/r/x/comments/zz/t/"}],
    )
    items, _artifact = pipeline._retrieve_stream_impl(
        topic="rust",
        subquery=schema.SubQuery("primary", "rust", "rust", ["reddit"]),
        source="reddit",
        config={"LAST30DAYS_PROVIDER": "unbrowse", "LAST30DAYS_UNBROWSE_FALLBACK": "1"},
        depth="quick",
        date_range=WINDOW,
        runtime=schema.ProviderRuntime("local", "none", "none"),
        mock=False,
    )
    assert items and items[0]["title"] == "public fallback"


def test_hackernews_pipeline_keeps_algolia_when_unbrowse_misses(monkeypatch):
    from lib import pipeline

    monkeypatch.setattr(
        unbrowse, "search_hackernews",
        lambda *args, **kwargs: unbrowse.Attempt(error="connection refused"),
    )
    monkeypatch.setattr(
        pipeline.hackernews, "search_hackernews",
        lambda *args, **kwargs: {"hits": []},
    )
    monkeypatch.setattr(pipeline.hackernews, "parse_hackernews_response", lambda *args, **kwargs: [])
    monkeypatch.setattr(pipeline.hackernews, "enrich_top_stories", lambda items, **kwargs: items)
    items, _artifact = pipeline._retrieve_stream_impl(
        topic="rust",
        subquery=schema.SubQuery("primary", "rust", "rust", ["hackernews"]),
        source="hackernews",
        config={"LAST30DAYS_PROVIDER": "unbrowse"},
        depth="quick",
        date_range=WINDOW,
        runtime=schema.ProviderRuntime("local", "none", "none"),
        mock=False,
    )
    assert items == []


def test_youtube_stream_skips_ytdlp_when_unbrowse_returns_videos(monkeypatch):
    from lib import pipeline

    def fake_search(*args, **kwargs):
        return unbrowse.Attempt(items=[{
            "video_id": "dQw4w9WgXcQ",
            "title": "Rust",
            "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "channel_name": "Ada",
            "date": "2026-12-01",
            "engagement": {"views": 10, "likes": 1, "comments": 0},
            "relevance": 0.8,
            "why_relevant": "YouTube: Rust",
        }])

    def boom(*args, **kwargs):
        raise AssertionError("yt-dlp search ran")

    monkeypatch.setattr(unbrowse, "search_youtube", fake_search)
    monkeypatch.setattr(pipeline.youtube_yt, "search_and_transcribe", boom)
    monkeypatch.setattr(pipeline.youtube_yt, "enrich_with_comments", lambda items, **kwargs: items)
    monkeypatch.setattr(env, "is_youtube_comments_available", lambda *args, **kwargs: False)
    items, _artifact = pipeline._fetch_youtube_stream_live(
        "rust", WINDOW[0], WINDOW[1], "quick",
        {"LAST30DAYS_PROVIDER": "unbrowse"},
        has_ytdlp=True,
        freshness_mode=None,
    )
    assert items[0]["video_id"] == "dQw4w9WgXcQ"


def test_client_round_trip_against_a_local_server():
    """The real HTTP client, proof, and reply signature, against a loopback server.

    The suite forbids dialing a host it did not bind, so this stands in for a
    node on 7788. It speaks ``GET /v1/node/proof`` and ``POST /v1/do``.
    """
    created = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
    listing = {
        "data": {
            "children": [{
                "data": {
                    "id": "abc123",
                    "title": "Rust in production",
                    "permalink": "/r/rust/comments/abc123/rust_in_production/",
                    "subreddit": "rust",
                    "ups": 42,
                    "num_comments": 7,
                    "created_utc": created,
                    "selftext": "",
                },
            }],
        },
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send(self, body: bytes, *, nonce: str = "") -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if nonce:
                mac = unbrowse.reply_mac(TOKEN, 200, unbrowse.body_hash(body), nonce)
                self.send_header("x-unbrowse-reply", mac)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/v1/node/proof"):
                query = parse_qs(urlsplit(self.path).query)
                challenge = bytes.fromhex(query["challenge"][0])
                port = self.server.server_address[1]
                body = json.dumps({
                    "agents": [unbrowse.node_proof(TOKEN, port, challenge)],
                }).encode("utf-8")
                self._send(body)
                return
            if self.path.startswith("/v1/health"):
                self._send(json.dumps({"alive": True, "ready": True, "checks": {}}).encode())
                return
            self.send_error(404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length)
            payload = json.loads(raw.decode("utf-8"))
            assert payload["fields"] == ["*"]
            assert "q=Rust" in payload["url"] or "q=rust" in payload["url"].lower()
            nonce = self.headers["x-unbrowse-nonce"]
            authority, target = unbrowse.address_of(f"http://127.0.0.1:{self.server.server_address[1]}/v1/do")
            expect = unbrowse.request_mac(
                TOKEN, "POST", authority, target, raw,
                int(self.headers["x-unbrowse-time"]), nonce,
            )
            assert self.headers["x-unbrowse-signature"] == expect
            self._send(json.dumps(_do_reply(listing)).encode("utf-8"), nonce=nonce)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        attempt = unbrowse.search_reddit(
            "Rust", *WINDOW,
            config={"UNBROWSE_URL": f"http://127.0.0.1:{port}", "UNBROWSE_AGENT_TOKEN": TOKEN},
        )
    finally:
        server.shutdown()
        server.server_close()
    assert attempt.error == ""
    assert attempt.items[0]["title"] == "Rust in production"
    assert attempt.items[0]["engagement"]["score"] == 42


def test_live_node_is_opt_in_and_does_not_dial_during_the_suite():
    """A real node is contacted only when UNBROWSE_LIVE=1.

    The suite's offline network guard refuses every other socket, so this
    test does not probe port 7788 on its own. Set the variable to run the
    call; the in-process server test covers the HTTP contract without one.
    """
    if os.environ.get("UNBROWSE_LIVE") != "1":
        pytest.skip("set UNBROWSE_LIVE=1 to call a local Unbrowse node")
    config = {
        "UNBROWSE_URL": os.environ.get("UNBROWSE_URL") or os.environ.get("UNBROWSE_NODE") or unbrowse.DEFAULT_BASE_URL,
        "UNBROWSE_AGENT_TOKEN": os.environ.get("UNBROWSE_AGENT_TOKEN") or "",
    }
    if not unbrowse.node_reachable(config, timeout=2):
        pytest.skip("Unbrowse node is not reachable")
    attempt = unbrowse.search_hackernews("rust", *WINDOW, depth="quick", config=config)
    if not attempt.items:
        pytest.skip(f"node is up but did not serve Hacker News ({attempt.error})")
    assert attempt.items[0]["title"]
    assert "engagement" in attempt.items[0]
