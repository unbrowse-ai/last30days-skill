#!/usr/bin/env python3
"""Standing contract: last30days-skill must be 100% Unbrowse-only with no legacy scrapers."""

from __future__ import annotations

import py_compile
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "skills" / "last30days" / "scripts"
LIB = SCRIPTS / "lib"

REQUIRED_FILES = [
    LIB / "unbrowse" / "client.py",
    LIB / "unbrowse" / "__init__.py",
    LIB / "unbrowse_client.py",
]

FORBIDDEN_PATHS = [
    LIB / "vendor" / "bird-search",
    SCRIPTS / "box_chrome_login.py",
    SCRIPTS / "reddit_canary.py",
    SCRIPTS / "x_lane_parity.py",
    LIB / "brightdata.py",
    LIB / "bird_x.py",
    LIB / "grok_x.py",
    LIB / "grok_audit.py",
    LIB / "xai_x.py",
    LIB / "xquik.py",
    LIB / "xurl_x.py",
    LIB / "x_api.py",
    LIB / "perplexity.py",
    LIB / "parallel_mcp.py",
    LIB / "deepline.py",
    LIB / "chrome_cdp.py",
    LIB / "chrome_cookies.py",
    LIB / "cookie_extract.py",
    LIB / "cookie_paths.py",
    LIB / "safari_cookies.py",
    LIB / "agentcookie.py",
    LIB / "shortform_oss.py",
    LIB / "reddit_arctic.py",
    LIB / "reddit_discover.py",
    LIB / "reddit_enrich.py",
    LIB / "reddit_hydrate.py",
    LIB / "reddit_keyless.py",
    LIB / "reddit_listing.py",
    LIB / "reddit_public.py",
    LIB / "reddit_search.py",
    LIB / "reddit_session.py",
    LIB / "reddit_shreddit.py",
    LIB / "web_search_keyless.py",
    LIB / "web_fetch_keyless.py",
]

FORBIDDEN_PATTERNS = [
    r"api\.scrapecreators\.com",
    r"\bSCRAPECREATORS_API_KEY\b",
    r"\bSCRAPECREATORS_BASE_URL\b",
    r"serper\.dev",
    r"\bSERPER_API_KEY\b",
    r"search\.brave\.com",
    r"\bBRAVE_API_KEY\b",
    r"api\.exa\.ai",
    r"\bEXA_API_KEY\b",
    r"api\.parallel\.ai",
    r"\bPARALLEL_API_KEY\b",
    r"api\.perplexity\.ai",
    r"\bPERPLEXITY_API_KEY\b",
    r"api\.brightdata\.com",
    r"\bBRIGHTDATA_API_KEY\b",
    r"\bXQUIK_API_KEY\b",
    r"\bDEEPLINE_API_KEY\b",
    r"\bAPIFY_API_TOKEN\b",
    r"arctic-shift\.photon-reddit\.com",
    r"html\.duckduckgo\.com",
    r"\byt-dlp\b",
    r"\bcookie_extract\b",
    r"\bchrome_cookies\b",
    r"\bsafari_cookies\b",
    r"\bagentcookie\b",
    r"\bchrome_cdp\b",
    r"bird-search",
]
FORBIDDEN_RX = re.compile("|".join(FORBIDDEN_PATTERNS))


def main() -> int:
    errors: list[str] = []

    for req in REQUIRED_FILES:
        if not req.is_file():
            errors.append(f"MISSING required file: {req.relative_to(REPO)}")

    for path in FORBIDDEN_PATHS:
        if path.exists():
            errors.append(f"FORBIDDEN legacy path still exists: {path.relative_to(REPO)}")

    for py in sorted(SCRIPTS.rglob("*.py")):
        rel = py.relative_to(REPO)
        if "lib/unbrowse/" in rel.as_posix():
            continue
        text = py.read_text(encoding="utf-8", errors="ignore")
        for m in FORBIDDEN_RX.finditer(text):
            line_no = text.count("\n", 0, m.start()) + 1
            errors.append(f"FORBIDDEN token {m.group(0)!r} in {rel}:{line_no}")
            if len(errors) > 40:
                break
        if len(errors) <= 40:
            try:
                py_compile.compile(str(py), doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append(f"SYNTAX error in {rel}: {exc}")

    if not errors:
        proc = subprocess.run(
            [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import last30days"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0:
            errors.append(f"IMPORT failed for last30days: {proc.stderr.strip()[-400:]}")

    if errors:
        print(f"FAIL: last30days-skill unbrowse-only check found {len(errors)} issue(s):")
        for e in errors[:40]:
            print(f"  - {e}")
        return 1

    print(
        f"PASS: last30days-skill is Unbrowse-only "
        f"(checked {len(FORBIDDEN_PATHS)} removed legacy paths, "
        f"{len(list(SCRIPTS.rglob('*.py')))} Python files compile & last30days imports cleanly)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
