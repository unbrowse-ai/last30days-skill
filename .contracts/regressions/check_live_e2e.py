#!/usr/bin/env python3
"""Standing contract: live E2E verification of last30days-skill against local unbrowse-node."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "skills" / "last30days" / "scripts" / "last30days.py"


def _resolve_token() -> str:
    tok = (os.environ.get("UNBROWSE_AGENT_TOKEN") or "").strip()
    if tok:
        return tok
    node_bin = "/Applications/Unbrowse.app/Contents/MacOS/unbrowse-node"
    if Path(node_bin).is_file():
        out = subprocess.run([node_bin, "agent", "token"], capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    return ""


def main() -> int:
    env = dict(os.environ)
    env.setdefault("UNBROWSE_NODE", "http://127.0.0.1:7788")
    tok = _resolve_token()
    if tok:
        env["UNBROWSE_AGENT_TOKEN"] = tok
    env["LAST30DAYS_SKIP_KEYCHAIN"] = "1"

    # 1. Verify --diagnose reports Unbrowse-only
    diag = subprocess.run(
        [sys.executable, str(SCRIPT), "--diagnose", "--no-browser-cookies"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    if diag.returncode != 0:
        print(f"FAIL: --diagnose exited {diag.returncode}: {diag.stderr[-400:]}")
        return 1
    try:
        diag_json = json.loads(diag.stdout)
    except json.JSONDecodeError as exc:
        print(f"FAIL: --diagnose invalid JSON ({exc}): {diag.stdout[:300]}")
        return 1
    if diag_json.get("provider") != "unbrowse" or not diag_json.get("unbrowse_reachable"):
        print(f"FAIL: --diagnose did not confirm reachable unbrowse provider: {diag_json.get('provider')=} {diag_json.get('unbrowse_reachable')=}")
        return 1

    # 2. Run real multi-source CLI retrieval via local unbrowse-node
    with tempfile.TemporaryDirectory(prefix="last30days_e2e_") as tmp:
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "rust programming language",
                "--search=hackernews,reddit,youtube,grounding",
                "--emit=json",
                "--quick",
                "--no-verify-freshness",
                "--no-browser-cookies",
                f"--save-dir={tmp}",
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=180,
        )
        if proc.returncode != 0:
            print(f"FAIL: last30days.py live run exited {proc.returncode}: {proc.stderr[-500:]}")
            return 1
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            print(f"FAIL: last30days.py stdout not JSON ({exc}): {proc.stdout[:400]}")
            return 1

    # Count returned items by source (agent or raw profile)
    counts: dict[str, int] = {}
    items = payload.get("results") or payload.get("items") or payload.get("source_items") or []
    if isinstance(items, dict):
        for src, arr in items.items():
            if isinstance(arr, list):
                counts[src] = len(arr)
    elif isinstance(items, list):
        for it in items:
            if isinstance(it, dict):
                srcs = it.get("sources")
                if isinstance(srcs, list) and srcs:
                    for s in srcs:
                        counts[str(s)] = counts.get(str(s), 0) + 1
                else:
                    s = str(it.get("source") or "unknown")
                    counts[s] = counts.get(s, 0) + 1
    first_titles = [
        str(it.get("title") or "")[:60]
        for it in (items if isinstance(items, list) else [])[:3]
        if isinstance(it, dict)
    ]
    for key in ("hackernews", "reddit", "youtube", "web", "grounding"):
        arr = payload.get(key)
        if isinstance(arr, list) and arr:
            counts[key] = max(counts.get(key, 0), len(arr))
    candidates = payload.get("candidates") or []
    if isinstance(candidates, list):
        for c in candidates:
            if isinstance(c, dict):
                for s in (c.get("sources") or []):
                    counts[str(s)] = counts.get(str(s), 0) + 1
    clusters = payload.get("clusters") or []
    total = sum(counts.values())
    active_sources = sorted(k for k, v in counts.items() if v > 0)
    if total < 3 or len(active_sources) < 2:
        print(f"FAIL: insufficient live Unbrowse items: counts={counts} clusters={len(clusters)} keys={sorted(payload.keys())}")
        return 1

    print(
        f"PASS: last30days-skill live E2E verified "
        f"(provider=unbrowse, sources={active_sources}, counts={counts}, total={total}, "
        f"clusters={len(clusters)}, source_status={payload.get('source_status')}, sample_titles={first_titles})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
