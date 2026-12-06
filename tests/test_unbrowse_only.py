"""Offline unit tests for last30days-skill Unbrowse-only internals."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "last30days" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from lib import backends, env, grounding, hackernews, pipeline, reddit, unbrowse_client, youtube_yt  # noqa: E402


class TestUnbrowseOnly(unittest.TestCase):
    def test_extract_google_goto_and_reddit_card(self) -> None:
        data = {
            "title": "rust - Google Search",
            "links": [
                {
                    "text": "Rust Programming Language Rust Programming Language https://www.rust-lang.org › en-US",
                    "url": "https://www.google.com/goto?url=CAES1234",
                },
                {
                    "text": "Best Rust crates in 2026 Reddit · r/rust",
                    "url": "https://www.google.com/goto?url=CAES5678",
                },
                {
                    "text": "Privacy Policy",
                    "url": "https://policies.google.com/privacy",
                },
            ],
        }
        rows = unbrowse_client.extract_organic_results(data)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["url"], "https://www.rust-lang.org/en-US")
        self.assertEqual(rows[0]["title"], "Rust Programming Language")
        self.assertEqual(rows[1]["url"], "https://www.reddit.com/r/rust")

    def test_parse_hackernews_response(self) -> None:
        raw = {
            "hits": [
                {
                    "objectID": "424242",
                    "title": "Rust 1.90 released",
                    "url": "https://blog.rust-lang.org/2026/rust-1.90",
                    "author": "ferris",
                    "points": 512,
                    "num_comments": 144,
                    "created_at_i": 1765000000,
                }
            ]
        }
        items = hackernews.parse_hackernews_response(raw, query="rust")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "424242")
        self.assertEqual(items[0]["engagement"]["points"], 512)
        self.assertEqual(items[0]["hn_url"], "https://news.ycombinator.com/item?id=424242")

    def test_parse_reddit_data(self) -> None:
        raw = {
            "data": {
                "children": [
                    {
                        "kind": "t3",
                        "data": {
                            "id": "abc123",
                            "title": "Why Rust wins for CLIs",
                            "permalink": "/r/rust/comments/abc123/why_rust/",
                            "subreddit": "rust",
                            "score": 321,
                            "num_comments": 45,
                            "created_utc": 1765000000,
                            "author": "rustacean",
                        },
                    }
                ]
            }
        }
        items = unbrowse_client.parse_reddit_data(raw)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["subreddit"], "rust")
        self.assertEqual(items[0]["engagement"]["score"], 321)
        self.assertTrue(items[0]["url"].startswith("https://www.reddit.com/r/rust/"))

    def test_parse_youtube_data(self) -> None:
        raw = {
            "contents": [
                {
                    "videoRenderer": {
                        "videoId": "dQw4w9WgXcQ",
                        "title": {"runs": [{"text": "Rust in 100 Seconds"}]},
                        "ownerText": {"simpleText": "Fireship"},
                        "viewCountText": {"simpleText": "1.2M views"},
                        "publishedTimeText": {"simpleText": "3 days ago"},
                    }
                }
            ]
        }
        items = youtube_yt.parse_youtube_response(raw)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["video_id"], "dQw4w9WgXcQ")
        self.assertEqual(items[0]["channel_name"], "Fireship")
        self.assertEqual(items[0]["engagement"]["views"], 1_200_000)

    def test_parse_x_data(self) -> None:
        raw = {
            "entries": [
                {
                    "rest_id": "1865000000000000000",
                    "core": {"user_results": {"result": {"legacy": {"screen_name": "rustlang"}}}},
                    "legacy": {
                        "id_str": "1865000000000000000",
                        "full_text": "Shipping faster incremental builds in cargo!",
                        "favorite_count": 900,
                        "retweet_count": 120,
                    },
                }
            ]
        }
        items = unbrowse_client.parse_x_data(raw)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["author_handle"], "rustlang")
        self.assertEqual(items[0]["engagement"]["likes"], 900)

    def test_grounding_and_diagnose_unbrowse_only(self) -> None:
        self.assertEqual(grounding.configured_backend({}), "unbrowse")
        self.assertEqual(env.x_backend_chain({}), ["unbrowse"])
        with mock.patch.object(unbrowse_client, "is_reachable", return_value=True):
            diag = pipeline.diagnose(env.get_config())
            self.assertEqual(diag["provider"], "unbrowse")
            self.assertTrue(diag["unbrowse_reachable"])
            self.assertEqual(diag["x_backend"], "unbrowse")
            res = backends.resolve("reddit", {})
            self.assertEqual(res.active_backend, "unbrowse")

    def test_reddit_parse_list_passthrough(self) -> None:
        items = reddit.parse_reddit_response([{"id": "R1", "title": "hello"}])
        self.assertEqual(items[0]["id"], "R1")


if __name__ == "__main__":
    unittest.main()
