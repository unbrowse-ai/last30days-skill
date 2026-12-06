"""Environment and config management for last30days-skill (Unbrowse-only)."""

from __future__ import annotations

import datetime
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

CONFIG_DIR: Path | None = (
    None
    if os.environ.get("LAST30DAYS_CONFIG_DIR") == ""
    else Path(os.environ.get("LAST30DAYS_CONFIG_DIR") or (Path.home() / ".config" / "last30days"))
)
CONFIG_FILE: Path | None = (CONFIG_DIR / ".env") if CONFIG_DIR else None

KEYCHAIN_KEYS = (
    "UNBROWSE_AGENT_TOKEN",
    "OPENAI_API_KEY",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_GENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "GITHUB_TOKEN",
    "BSKY_HANDLE",
    "BSKY_APP_PASSWORD",
    "TRUTHSOCIAL_TOKEN",
    "XIAOHONGSHU_API_BASE",
)

AuthSource = Literal["api_key", "none"]
AuthStatus = Literal["ok", "missing"]
AUTH_SOURCE_API_KEY: AuthSource = "api_key"
AUTH_SOURCE_NONE: AuthSource = "none"
AUTH_STATUS_OK: AuthStatus = "ok"
AUTH_STATUS_MISSING: AuthStatus = "missing"
BrowserCookieMode = Literal["off", "read", "plan_only"]

ALLOW_ENGINE_PLAN_VAR = "LAST30DAYS_ALLOW_ENGINE_PLAN"
X_API_OPT_IN_VAR = "LAST30DAYS_X_API_OPT_IN"
X_HOST_VAR = "LAST30DAYS_HOST"
GROK_BOT_HOST = "grok-bot"
REDDIT_BACKEND_PIN_VAR = "LAST30DAYS_REDDIT_BACKEND"
REDDIT_SC_MIN_ITEMS_DEFAULT = 5
XIAOHONGSHU_DEFAULT_API_BASES = ("http://localhost:18060",)
XIAOHONGSHU_RESOLVED_API_BASE_KEY = "_XIAOHONGSHU_API_BASE_RESOLVED"

_ENV_LINE_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
_DEFAULT_KEYS = (
    ("LAST30DAYS_DEBUG", None),
    ("UNBROWSE_NODE", "http://127.0.0.1:7788"),
    ("UNBROWSE_URL", None),
    ("UNBROWSE_AGENT_TOKEN", None),
    ("LAST30DAYS_MEMORY_DIR", None),
    ("LAST30DAYS_REASONING_PROVIDER", "auto"),
    ("LAST30DAYS_CORPUS_DIRS", None),
    ("LAST30DAYS_VERIFY_FRESHNESS", None),
    ("INCLUDE_SOURCES", None),
    ("EXCLUDE_SOURCES", None),
    ("TELEGRAM_SOURCES", None),
    ("OPENAI_API_KEY", None),
    ("OPENAI_BASE_URL", None),
    ("GOOGLE_API_KEY", None),
    ("GEMINI_API_KEY", None),
    ("GOOGLE_GENAI_API_KEY", None),
    ("OPENROUTER_API_KEY", None),
    ("OPENROUTER_BASE_URL", None),
    ("GITHUB_TOKEN", None),
    ("BSKY_HANDLE", None),
    ("BSKY_APP_PASSWORD", None),
    ("TRUTHSOCIAL_TOKEN", None),
    ("XIAOHONGSHU_API_BASE", None),
)


@dataclass(frozen=True)
class OpenAIAuth:
    token: str | None
    source: AuthSource
    status: AuthStatus


@dataclass(frozen=True)
class ConfigLoadPolicy:
    browser_cookies: BrowserCookieMode = "off"
    allow_project_config: bool = False
    inspect_ignored_project_config: bool = False
    require_recorded_browser_consent: bool = False
    load_secret_stores: bool = True


@dataclass(frozen=True)
class XPolicy:
    mode: str = "unbrowse"
    hint_namespace: str = "unbrowse"
    official_only: bool = False
    allowed_backends: tuple[str, ...] = ("unbrowse",)


def read_secret_env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def load_env_file(path: Path | None, *, allow_symlink: bool = True, raise_read_errors: bool = False) -> dict[str, str]:
    if not path:
        return {}
    try:
        if not allow_symlink and path.is_symlink():
            return {}
        if not path.is_file():
            return {}
        out: dict[str, str] = {}
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            m = _ENV_LINE_RE.match(line)
            if not m:
                continue
            k, v = m.group(1), m.group(2).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            out[k] = v
        return out
    except OSError:
        if raise_read_errors:
            raise
        return {}


def _load_config_files(
    policy: ConfigLoadPolicy | None = None,
    *,
    raise_read_errors: bool = False,
) -> tuple[dict[str, str], dict[str, str], Path | None]:
    file_env = load_env_file(CONFIG_FILE, raise_read_errors=raise_read_errors) if CONFIG_FILE else {}
    return file_env, {}, None


def is_timestamp_fresh(timestamp_value: Any, ttl_seconds: int) -> bool:
    if ttl_seconds <= 0 or not isinstance(timestamp_value, str) or not timestamp_value:
        return False
    try:
        dt = datetime.datetime.fromisoformat(timestamp_value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        age = (datetime.datetime.now(datetime.timezone.utc) - dt).total_seconds()
        return age <= ttl_seconds
    except ValueError:
        return False


def has_recorded_browser_consent() -> bool:
    return False


def resolve_memory_dir(save_dir: str | None = None) -> str:
    if save_dir is not None:
        if not save_dir.strip():
            raise ValueError("--save-dir / LAST30DAYS_MEMORY_DIR cannot be whitespace-only.")
        return save_dir.strip()
    env_val = (os.environ.get("LAST30DAYS_MEMORY_DIR") or "").strip()
    if env_val:
        return env_val
    file_env, _, _ = _load_config_files()
    file_val = (file_env.get("LAST30DAYS_MEMORY_DIR") or "").strip()
    return file_val or str(Path.home() / "Documents" / "Last30Days")


def get_config(policy: ConfigLoadPolicy | None = None) -> dict[str, Any]:
    file_env, _, _ = _load_config_files(policy)
    cfg: dict[str, Any] = {}
    for key, default in _DEFAULT_KEYS:
        val = os.environ.get(key)
        if val is None or val == "":
            val = file_env.get(key, default)
        cfg[key] = val
    cfg["OPENAI_AUTH_STATUS"] = AUTH_STATUS_OK if cfg.get("OPENAI_API_KEY") else AUTH_STATUS_MISSING
    cfg["OPENAI_AUTH_SOURCE"] = AUTH_SOURCE_API_KEY if cfg.get("OPENAI_API_KEY") else AUTH_SOURCE_NONE
    cfg["_CONFIG_SOURCE"] = "file+env" if file_env else "env_only"
    cfg["_IGNORED_PROJECT_CONFIG"] = None
    cfg["_IGNORED_PROJECT_CONFIG_KEYS"] = []
    cfg["_BROWSER_COOKIE_MODE"] = "off"
    cfg["_BROWSER_COOKIE_BROWSERS"] = []
    cfg["PROVIDER"] = "unbrowse"
    return cfg


def proxy_mode_requested() -> bool:
    return False


def hosted_backend_configured() -> bool:
    return False


def reddit_scrapecreators_primary(config: dict[str, Any] | None = None) -> bool:
    return False


def reddit_consent_state(config: dict[str, Any] | None = None) -> str:
    return "off"


def agent_host_signal(environ: Any = None) -> str:
    src = environ if environ is not None else os.environ
    return str(src.get(X_HOST_VAR) or "").strip().lower()


def engine_plan_allowed(environ: Any = None) -> bool:
    src = environ if environ is not None else os.environ
    return str(src.get(ALLOW_ENGINE_PLAN_VAR) or "").strip().lower() in ("1", "true", "yes")


def jobs_digest_disabled(environ: Any = None) -> bool:
    src = environ if environ is not None else os.environ
    return str(src.get("LAST30DAYS_NO_JOBS_DIGEST") or "").strip().lower() in ("1", "true", "yes")


def patent_digest_disabled(environ: Any = None) -> bool:
    src = environ if environ is not None else os.environ
    return str(src.get("LAST30DAYS_NO_PATENT_DIGEST") or "").strip().lower() in ("1", "true", "yes")


def report_checklist_disabled(environ: Any = None) -> bool:
    src = environ if environ is not None else os.environ
    return str(src.get("LAST30DAYS_NO_REPORT_CHECKLIST") or "").strip().lower() in ("1", "true", "yes")


def x_api_opt_in(environ: Any = None) -> bool:
    return False


def reddit_sc_min_items(config: dict[str, Any] | None = None) -> int:
    return REDDIT_SC_MIN_ITEMS_DEFAULT


def youtube_sc_min_items(config: dict[str, Any] | None = None) -> int:
    return 3


def x_policy(config: dict[str, Any] | None = None) -> XPolicy:
    return XPolicy()


def x_host_lane_declared(config: dict[str, Any] | None = None) -> bool:
    return False


def x_backend_chain(config: dict[str, Any] | None = None, local_only: bool = False) -> list[str]:
    return ["unbrowse"]


def get_x_source(config: dict[str, Any] | None = None, local_only: bool = False) -> str:
    return "unbrowse"


def x_pending_browser_auth(config: dict[str, Any] | None = None, local_only: bool = False) -> bool:
    return False


def get_x_source_status(config: dict[str, Any] | None = None, probe: bool = False) -> dict[str, Any]:
    return {
        "source": "unbrowse",
        "backend": "unbrowse",
        "available": True,
    }


def is_youtube_comments_available(config: dict[str, Any] | None = None, **_kwargs: Any) -> bool:
    return False


def is_tiktok_public_comments_on(config: dict[str, Any] | None = None) -> bool:
    return False


def is_tiktok_comments_available(config: dict[str, Any] | None = None) -> bool:
    return False


def is_instagram_comments_available(config: dict[str, Any] | None = None) -> bool:
    return False


def is_youtube_sc_available(config: dict[str, Any] | None = None) -> bool:
    return False


def is_native_search(config: dict[str, Any] | None = None) -> bool:
    return True


def keyless_web_allowed(config: dict[str, Any] | None = None) -> bool:
    return True


def transcription_providers(config: dict[str, Any] | None = None) -> list[tuple[str, str]]:
    return []


def is_bluesky_available(config: dict[str, Any] | None = None) -> bool:
    cfg = config or {}
    return bool(cfg.get("BSKY_HANDLE") and cfg.get("BSKY_APP_PASSWORD"))


def is_truthsocial_available(config: dict[str, Any] | None = None) -> bool:
    return bool((config or {}).get("TRUTHSOCIAL_TOKEN"))


def is_tiktok_available(config: dict[str, Any] | None = None) -> bool:
    return True


def get_tiktok_token(config: dict[str, Any] | None = None) -> str:
    return ""


def is_threads_available(config: dict[str, Any] | None = None) -> bool:
    return True


def is_instagram_available(config: dict[str, Any] | None = None) -> bool:
    return True


def get_instagram_token(config: dict[str, Any] | None = None) -> str:
    return ""


def is_pinterest_available(config: dict[str, Any] | None = None) -> bool:
    return True


def get_pinterest_token(config: dict[str, Any] | None = None) -> str:
    return ""


def get_xquik_token(config: dict[str, Any] | None = None) -> str:
    return ""


def get_xiaohongshu_api_base(config: dict[str, Any] | None = None) -> str:
    return str((config or {}).get("XIAOHONGSHU_API_BASE") or "").strip()


def is_xiaohongshu_available(config: dict[str, Any] | None = None) -> bool:
    return bool(get_xiaohongshu_api_base(config))


def exclude_sources(config: dict[str, Any] | None = None) -> set[str]:
    raw = str((config or {}).get("EXCLUDE_SOURCES") or "")
    return {t.strip().lower() for t in raw.split(",") if t.strip()}
