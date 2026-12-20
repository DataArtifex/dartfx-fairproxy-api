"""Backend server health monitoring, SQLite WAL status store, poll queue, strategies, and sorting."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import sqlite3
import tempfile
import threading
import time
import uuid
import zlib
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any, Literal

import anyio
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from dartfx.utils.health import (
    AvailabilityState,
    FleetHealthSummary,
    HealthErrorCategory,
    HealthStatus,
    ProbeLevel,
    ServerHealthHistoryPoint,
    ServerHealthReport,
)
from fairproxy_api.dependencies import (
    get_dataverse_server,
    get_nada_server,
    get_server_repository,
    get_socrata_server,
)
from fairproxy_api.models import Platform, ServerInfo
from fairproxy_api.repositories.server import ServerRepository

logger = logging.getLogger("fairproxy_api.health")

HealthMode = Literal["auto", "cached", "live"]
HistoryWindow = Literal["24h", "7d", "30d"]
PollStrategy = Literal["spread", "stalest_first", "adaptive_backoff"]
PollRunStatus = Literal["queued", "running", "completed", "cancelled", "failed"]
ServerSortField = Literal[
    "server_id",
    "name",
    "platform",
    "country_code",
    "status",
    "availability",
    "latency_ms",
    "dataset_count",
    "uptime_24h",
    "checked_at",
    "consecutive_failures",
]
SortOrder = Literal["asc", "desc"]

_DEFAULT_TIMEOUT = 10.0
_DEFAULT_CONCURRENCY = 10
_DEFAULT_CACHE_TTL = 60
_DEFAULT_MIN_REPOLL_SECONDS = 60
_DEFAULT_RETENTION_DAYS = 30
_DEFAULT_POLL_INTERVAL_MINUTES = 60
_DEFAULT_POLL_TICK_MINUTES = 5
_DEFAULT_POLL_BATCH_SIZE = 50
_DEFAULT_POLL_STRATEGY: PollStrategy = "spread"
_DEFAULT_MAX_LIVE_PAGE = 25
_MAX_BACKOFF_MINUTES = 1440  # 24 hours

_TRANSIENT_ERRORS: frozenset[str] = frozenset({"timeout", "connection_error", "server_error", "http_error"})
_WAF_AUTH_ERRORS: frozenset[str] = frozenset({"cloudflare_challenge", "waf_blocked", "geo_ip_blocked", "auth_required"})
_PERMANENT_ERRORS: frozenset[str] = frozenset({"dns_error", "parked_domain", "retired", "invalid_response"})

_WINDOW_SECONDS: dict[str, int] = {
    "24h": 86_400,
    "7d": 7 * 86_400,
    "30d": 30 * 86_400,
}

_POLL_LEASE_KEY = "fairproxy_health_poller"

_STATUS_RANK: dict[str, int] = {"pass": 0, "warn": 1, "unknown": 2, "fail": 3}
_AVAIL_RANK: dict[str, int] = {"accessible": 0, "restricted": 1, "unknown": 2, "offline": 3}


def _utc_now() -> datetime:
    return datetime.now(UTC)


def get_health_timeout_seconds() -> float:
    return float(os.getenv("FAIRPROXY_HEALTH_TIMEOUT", str(_DEFAULT_TIMEOUT)))


def get_health_concurrency() -> int:
    return max(1, int(os.getenv("FAIRPROXY_HEALTH_CONCURRENCY", str(_DEFAULT_CONCURRENCY))))


def get_health_cache_ttl_seconds() -> int:
    return max(0, int(os.getenv("FAIRPROXY_HEALTH_CACHE_TTL", str(_DEFAULT_CACHE_TTL))))


def get_health_min_repoll_seconds() -> int:
    return max(0, int(os.getenv("FAIRPROXY_HEALTH_MIN_REPOLL_SECONDS", str(_DEFAULT_MIN_REPOLL_SECONDS))))


def get_admin_api_key() -> str | None:
    """Return configured backend admin API key (falls back to ``FAIRPROXY_HEALTH_POLL_TOKEN``)."""
    key = os.getenv("FAIRPROXY_ADMIN_API_KEY", "").strip()
    if key:
        return key
    legacy = os.getenv("FAIRPROXY_HEALTH_POLL_TOKEN", "").strip()
    return legacy or None


def get_allow_localhost_admin() -> bool:
    """Return True if admin lock is waived for direct localhost dev requests (default: True)."""
    raw = os.getenv("FAIRPROXY_ALLOW_LOCALHOST_ADMIN", "true").strip().lower()
    return raw not in ("0", "false", "no", "off")


_LOCALHOST_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_PROXY_HEADERS = ("x-forwarded-for", "x-real-ip", "forwarded", "cf-connecting-ip")


def _extract_host_header_hostname(request: Request) -> str:
    raw = request.headers.get("host", "").strip().lower()
    if not raw:
        return ""
    if raw.startswith("["):
        end = raw.find("]")
        return raw[1:end] if end != -1 else raw
    return raw.rsplit(":", 1)[0] if ":" in raw else raw


def is_localhost_admin_allowed(request: Request) -> bool:
    """Return True only for direct, non-proxied loopback requests when the localhost waiver is enabled."""
    if not get_allow_localhost_admin():
        return False
    for header in _PROXY_HEADERS:
        if request.headers.get(header):
            return False
    client_host = (request.client.host if request.client else "").strip().lower()
    header_host = _extract_host_header_hostname(request)
    return client_host in _LOCALHOST_HOSTS and header_host in _LOCALHOST_HOSTS


def has_valid_admin_key(request: Request) -> bool:
    """Return True if the request carries a valid configured ``FAIRPROXY_ADMIN_API_KEY``."""
    expected = get_admin_api_key()
    if not expected:
        return False
    admin_hdr = request.headers.get("x-admin-key", "").strip()
    poll_hdr = request.headers.get("x-poll-token", "").strip()
    auth_hdr = request.headers.get("authorization", "")
    bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
    return expected in (admin_hdr, poll_hdr, bearer)


def is_admin_authorized(request: Request) -> bool:
    """Return True if the caller has a valid admin key or qualifies for the localhost dev waiver."""
    return has_valid_admin_key(request) or is_localhost_admin_allowed(request)


def is_registered_host(host: str, repository: ServerRepository | None = None) -> bool:
    """Return True if ``host`` matches a server ``id`` or ``host`` in the configured registry."""
    target = host.strip().lower()
    if not target:
        return False
    repo = repository or get_server_repository()
    for srv in repo.get_all():
        if (srv.id and srv.id.strip().lower() == target) or (srv.host and srv.host.strip().lower() == target):
            return True
    return False


def authorize_host_probe(request: Request, host: str, *, refresh: bool, force: bool) -> bool:
    """Guard platform ``/{host}/health*`` routes against SSRF and unauthenticated live probing.

    Returns ``allow_live`` (True if caller is admin/localhost, False for public read-only cached view).
    Raises 403 for unregistered hosts when unauthenticated, and 401/403 on ``refresh``/``force``.
    """
    if refresh or force:
        verify_admin_key(request)
    admin_ok = is_admin_authorized(request)
    if not admin_ok and not is_registered_host(host):
        raise HTTPException(
            status_code=403,
            detail="Probing unregistered hosts requires admin authorization.",
        )
    return admin_ok


def verify_admin_key(request: Request) -> None:
    """Allow admin actions with a valid key or on direct localhost; fail closed on public traffic."""
    if has_valid_admin_key(request) or is_localhost_admin_allowed(request):
        return
    if get_admin_api_key():
        raise HTTPException(status_code=401, detail="Invalid or missing admin API key.")
    raise HTTPException(
        status_code=403,
        detail=(
            "Polling and write actions are disabled in public read-only mode. "
            "Provide FAIRPROXY_ADMIN_API_KEY or run on localhost."
        ),
    )


def compute_next_check_delay_seconds(
    *,
    healthy: bool,
    error_category: HealthErrorCategory | None,
    consecutive_failures: int,
    base_interval_minutes: int = _DEFAULT_POLL_INTERVAL_MINUTES,
) -> float:
    """Return error-category-aware delay in seconds before the next scheduled/cooldown poll."""
    if healthy:
        return float(max(1, base_interval_minutes) * 60)

    cat = error_category or "unknown"
    failures = max(1, consecutive_failures)

    if cat in _TRANSIENT_ERRORS:
        if failures == 1:
            return 5 * 60.0
        if failures == 2:
            return 15 * 60.0
        if failures == 3:
            return 60 * 60.0
        return 240 * 60.0

    if cat in _WAF_AUTH_ERRORS:
        return 360 * 60.0 if failures == 1 else 1440 * 60.0

    if cat == "ssl_error":
        return 360 * 60.0 if failures == 1 else 720 * 60.0

    if cat in _PERMANENT_ERRORS:
        return 1440 * 60.0 if failures == 1 else 4320 * 60.0

    return float(max(1, base_interval_minutes) * 60)


def get_health_retention_days() -> int:
    return max(1, int(os.getenv("FAIRPROXY_HEALTH_HISTORY_RETENTION_DAYS", str(_DEFAULT_RETENTION_DAYS))))


def get_health_poll_enabled() -> bool:
    return os.getenv("FAIRPROXY_HEALTH_POLL_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")


def get_health_poll_interval_minutes() -> int:
    return max(1, int(os.getenv("FAIRPROXY_HEALTH_POLL_INTERVAL_MINUTES", str(_DEFAULT_POLL_INTERVAL_MINUTES))))


def get_health_poll_tick_minutes() -> int:
    return max(1, int(os.getenv("FAIRPROXY_HEALTH_POLL_TICK_MINUTES", str(_DEFAULT_POLL_TICK_MINUTES))))


def get_health_poll_batch_size() -> int:
    return max(1, int(os.getenv("FAIRPROXY_HEALTH_POLL_BATCH_SIZE", str(_DEFAULT_POLL_BATCH_SIZE))))


def get_health_poll_strategy() -> PollStrategy:
    raw = os.getenv("FAIRPROXY_HEALTH_POLL_STRATEGY", _DEFAULT_POLL_STRATEGY).strip().lower()
    if raw in ("spread", "stalest_first", "adaptive_backoff"):
        return raw  # type: ignore[return-value]
    return _DEFAULT_POLL_STRATEGY


def get_health_poll_platform_intervals() -> dict[str, int]:
    """Parse optional ``FAIRPROXY_HEALTH_POLL_PLATFORM_INTERVALS`` (JSON or ``ckan:180,nada:120``)."""
    raw = os.getenv("FAIRPROXY_HEALTH_POLL_PLATFORM_INTERVALS", "").strip()
    if not raw:
        return {}
    out: dict[str, int] = {}
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                for k, v in data.items():
                    out[str(k).strip().lower()] = max(1, int(v))
        except Exception:
            logger.warning("Invalid JSON in FAIRPROXY_HEALTH_POLL_PLATFORM_INTERVALS: %s", raw)
        return out
    for part in raw.split(","):
        if ":" in part:
            k, v = part.split(":", 1)
            try:
                out[k.strip().lower()] = max(1, int(v.strip()))
            except ValueError:
                continue
    return out


def get_health_poll_token() -> str | None:
    token = os.getenv("FAIRPROXY_HEALTH_POLL_TOKEN", "").strip()
    return token or None


def get_health_max_live_page() -> int:
    return max(1, int(os.getenv("FAIRPROXY_HEALTH_MAX_LIVE_PAGE", str(_DEFAULT_MAX_LIVE_PAGE))))


def resolve_server_poll_policy(
    server: ServerInfo,
    repo_config: dict[str, Any] | None = None,
    *,
    strategy_override: PollStrategy | None = None,
    level_override: ProbeLevel | None = None,
) -> dict[str, Any]:
    """Resolve effective polling policy using precedence: Global -> Platform -> Per-server."""
    cfg = repo_config or {}
    enabled = bool(cfg.get("enabled", True))
    interval_minutes = int(cfg.get("interval_minutes", get_health_poll_interval_minutes()))
    level: ProbeLevel = level_override or cfg.get("level", "status")
    strategy: PollStrategy = strategy_override or cfg.get("strategy", get_health_poll_strategy())

    plat_key = (server.platform or "").strip().lower()
    if plat_key == "ihsnnada":
        plat_key = "nada"

    # Platform overrides from YAML
    platforms_cfg = cfg.get("platforms")
    if isinstance(platforms_cfg, dict) and isinstance(platforms_cfg.get(plat_key), dict):
        p_cfg = platforms_cfg[plat_key]
        if p_cfg.get("enabled") is not None:
            enabled = bool(p_cfg["enabled"])
        if p_cfg.get("interval_minutes") is not None:
            interval_minutes = max(1, int(p_cfg["interval_minutes"]))
        if level_override is None and p_cfg.get("level") in ("liveness", "health", "status"):
            level = p_cfg["level"]
        if strategy_override is None and p_cfg.get("strategy") in ("spread", "stalest_first", "adaptive_backoff"):
            strategy = p_cfg["strategy"]

    # Platform interval overrides from env var
    env_plat_intervals = get_health_poll_platform_intervals()
    if plat_key in env_plat_intervals:
        interval_minutes = env_plat_intervals[plat_key]

    # Per-server overrides
    if server.health is not None:
        if server.health.enabled is not None:
            enabled = server.health.enabled
        if server.health.interval_minutes is not None:
            interval_minutes = server.health.interval_minutes
        if level_override is None and server.health.level is not None:
            level = server.health.level
        if strategy_override is None and server.health.strategy is not None:
            strategy = server.health.strategy

    return {
        "enabled": enabled,
        "interval_minutes": max(1, interval_minutes),
        "level": level,
        "strategy": strategy,
    }


def _effective_interval_seconds(
    base_interval_minutes: int,
    strategy: PollStrategy,
    consecutive_failures: int,
) -> float:
    minutes = base_interval_minutes
    if strategy == "adaptive_backoff":
        if consecutive_failures >= 6:
            minutes = min(_MAX_BACKOFF_MINUTES, base_interval_minutes * 4)
        elif consecutive_failures >= 3:
            minutes = min(_MAX_BACKOFF_MINUTES, base_interval_minutes * 2)
    return float(minutes * 60)


def _is_in_spread_bucket(
    server_id: str,
    *,
    interval_minutes: int,
    tick_minutes: int,
    now_ts: float,
    last_checked: float | None,
) -> bool:
    """Deterministically assign ``server_id`` to a bucket across ``interval_minutes``."""
    num_buckets = max(1, interval_minutes // max(1, tick_minutes))
    if num_buckets <= 1:
        return True
    bucket = zlib.crc32(server_id.encode("utf-8")) % num_buckets
    current_bucket = int(now_ts // max(60, tick_minutes * 60)) % num_buckets
    if bucket == current_bucket:
        return True
    # Also allow overdue servers that missed their bucket
    if last_checked is not None and (now_ts - last_checked) >= float((interval_minutes + tick_minutes) * 60):
        return True
    return False


def _resolve_health_db_path() -> Path:
    override = os.getenv("FAIRPROXY_HEALTH_DB")
    if override:
        p = Path(override)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    container_dir = Path("/app/cache")
    if container_dir.exists() and os.access(container_dir, os.W_OK):
        return container_dir / "health_status.db"
    fallback_dir = Path(tempfile.gettempdir()) / "fairproxy_health"
    fallback_dir.mkdir(parents=True, exist_ok=True)
    return fallback_dir / "health_status.db"


class HealthStatusStore:
    """SQLite WAL-mode persistence for server health snapshots, history, poll runs, and poller lease."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or _resolve_health_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS server_health_latest (
                    server_id TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    host TEXT NOT NULL,
                    status TEXT NOT NULL,
                    healthy INTEGER NOT NULL,
                    level TEXT NOT NULL,
                    checked_at REAL NOT NULL,
                    report_json TEXT NOT NULL,
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    last_ok_at REAL,
                    last_fail_at REAL,
                    next_check_at REAL
                )
                """
            )
            # Safe migration for existing SQLite databases created before next_check_at
            cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(server_health_latest)").fetchall()}
            if "next_check_at" not in cols:
                conn.execute("ALTER TABLE server_health_latest ADD COLUMN next_check_at REAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS server_health_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    server_id TEXT NOT NULL,
                    checked_at REAL NOT NULL,
                    status TEXT NOT NULL,
                    healthy INTEGER NOT NULL,
                    http_status INTEGER,
                    latency_ms REAL,
                    error_category TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_health_history_server_time
                ON server_health_history (server_id, checked_at DESC)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS health_poller_lease (
                    lease_key TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    expires_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS health_poll_runs (
                    run_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    source TEXT NOT NULL,
                    level TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    filters_json TEXT NOT NULL,
                    total INTEGER NOT NULL,
                    completed INTEGER NOT NULL DEFAULT 0,
                    skipped_fresh INTEGER NOT NULL DEFAULT 0,
                    counts_json TEXT NOT NULL,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    started_at REAL NOT NULL,
                    updated_at REAL,
                    finished_at REAL,
                    error TEXT
                )
                """
            )
            try:
                conn.execute("ALTER TABLE health_poll_runs ADD COLUMN updated_at REAL")
            except sqlite3.OperationalError:
                pass
            conn.commit()

    def record_report(
        self,
        report: ServerHealthReport,
        *,
        base_interval_minutes: int | None = None,
    ) -> ServerHealthReport:
        """Persist a health report, update rolling counters & ``next_check_at``, and append history."""
        checked_ts = report.checked_at.timestamp() if report.checked_at.tzinfo else time.time()
        interval_min = base_interval_minutes or get_health_poll_interval_minutes()
        with self._lock, self._connect() as conn:
            prev = conn.execute(
                "SELECT consecutive_failures, last_ok_at, last_fail_at FROM server_health_latest WHERE server_id = ?",
                (report.server_id,),
            ).fetchone()

            if report.healthy:
                consecutive_failures = 0
                last_ok_ts: float | None = checked_ts
                last_fail_ts: float | None = prev["last_fail_at"] if prev else None
            else:
                consecutive_failures = (int(prev["consecutive_failures"]) if prev else 0) + 1
                last_ok_ts = prev["last_ok_at"] if prev else None
                last_fail_ts = checked_ts

            next_check_ts = checked_ts + compute_next_check_delay_seconds(
                healthy=report.healthy,
                error_category=report.error_category,
                consecutive_failures=consecutive_failures,
                base_interval_minutes=interval_min,
            )

            enriched = report.model_copy(
                update={
                    "consecutive_failures": consecutive_failures,
                    "last_ok_at": datetime.fromtimestamp(last_ok_ts, tz=UTC) if last_ok_ts else None,
                    "last_fail_at": datetime.fromtimestamp(last_fail_ts, tz=UTC) if last_fail_ts else None,
                    "next_check_at": datetime.fromtimestamp(next_check_ts, tz=UTC),
                    "freshness_seconds": 0.0,
                }
            )
            conn.execute(
                """
                INSERT INTO server_health_latest (
                    server_id, platform, host, status, healthy, level, checked_at,
                    report_json, consecutive_failures, last_ok_at, last_fail_at, next_check_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(server_id) DO UPDATE SET
                    platform = excluded.platform,
                    host = excluded.host,
                    status = excluded.status,
                    healthy = excluded.healthy,
                    level = excluded.level,
                    checked_at = excluded.checked_at,
                    report_json = excluded.report_json,
                    consecutive_failures = excluded.consecutive_failures,
                    last_ok_at = excluded.last_ok_at,
                    last_fail_at = excluded.last_fail_at,
                    next_check_at = excluded.next_check_at
                """,
                (
                    enriched.server_id,
                    enriched.platform,
                    enriched.host,
                    enriched.status,
                    1 if enriched.healthy else 0,
                    enriched.level,
                    checked_ts,
                    enriched.model_dump_json(),
                    consecutive_failures,
                    last_ok_ts,
                    last_fail_ts,
                    next_check_ts,
                ),
            )
            conn.execute(
                """
                INSERT INTO server_health_history (
                    server_id, checked_at, status, healthy, http_status, latency_ms, error_category
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    enriched.server_id,
                    checked_ts,
                    enriched.status,
                    1 if enriched.healthy else 0,
                    enriched.http_status,
                    enriched.latency_ms,
                    enriched.error_category,
                ),
            )
            conn.commit()
        return self._attach_uptime(enriched)

    def _row_to_report(
        self,
        row: sqlite3.Row,
        *,
        source_override: Literal["cached", "scheduled"] | None = None,
    ) -> ServerHealthReport:
        report = ServerHealthReport.model_validate_json(row["report_json"])
        now_ts = time.time()
        checked_ts = float(row["checked_at"])
        freshness = round(max(0.0, now_ts - checked_ts), 2)
        updates: dict[str, Any] = {
            "freshness_seconds": freshness,
            "consecutive_failures": int(row["consecutive_failures"]),
            "last_ok_at": datetime.fromtimestamp(float(row["last_ok_at"]), tz=UTC) if row["last_ok_at"] else None,
            "last_fail_at": (
                datetime.fromtimestamp(float(row["last_fail_at"]), tz=UTC) if row["last_fail_at"] else None
            ),
            "next_check_at": (
                datetime.fromtimestamp(float(row["next_check_at"]), tz=UTC) if row["next_check_at"] else None
            ),
        }
        if source_override is not None:
            updates["source"] = source_override
        return self._attach_uptime(report.model_copy(update=updates))

    def _attach_uptime(self, report: ServerHealthReport) -> ServerHealthReport:
        u24 = self.compute_uptime(report.server_id, 86_400)
        u7d = self.compute_uptime(report.server_id, 7 * 86_400)
        return report.model_copy(update={"uptime_24h": u24, "uptime_7d": u7d})

    def get_latest(self, server_id: str) -> tuple[ServerHealthReport, float] | None:
        """Return ``(report, age_seconds)`` for ``server_id``, or ``None`` if never recorded."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM server_health_latest WHERE server_id = ?",
                (server_id,),
            ).fetchone()
        if not row:
            return None
        age = max(0.0, time.time() - float(row["checked_at"]))
        return self._row_to_report(row, source_override="cached"), age

    def get_all_latest(self) -> dict[str, ServerHealthReport]:
        """Return latest stored reports keyed by ``server_id``."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM server_health_latest").fetchall()
        return {str(row["server_id"]): self._row_to_report(row, source_override="cached") for row in rows}

    def get_checked_timestamps(self) -> dict[str, float]:
        """Return ``{server_id: checked_at_epoch_seconds}`` for all stored servers."""
        with self._connect() as conn:
            rows = conn.execute("SELECT server_id, checked_at FROM server_health_latest").fetchall()
        return {str(row["server_id"]): float(row["checked_at"]) for row in rows}

    def get_latest_meta(self) -> dict[str, tuple[float, int]]:
        """Return ``{server_id: (checked_at_epoch_seconds, consecutive_failures)}``."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT server_id, checked_at, consecutive_failures FROM server_health_latest"
            ).fetchall()
        return {str(row["server_id"]): (float(row["checked_at"]), int(row["consecutive_failures"])) for row in rows}

    def get_schedule_meta(self) -> dict[str, tuple[float, int, float | None, bool]]:
        """Return ``{server_id: (checked_at, consecutive_failures, next_check_at, healthy)}``."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT server_id, checked_at, consecutive_failures, next_check_at, healthy FROM server_health_latest"
            ).fetchall()
        return {
            str(row["server_id"]): (
                float(row["checked_at"]),
                int(row["consecutive_failures"]),
                float(row["next_check_at"]) if row["next_check_at"] is not None else None,
                bool(row["healthy"]),
            )
            for row in rows
        }

    def get_history(
        self, server_id: str, window_seconds: int = 86_400, limit: int = 200
    ) -> list[ServerHealthHistoryPoint]:
        """Return historical observations for ``server_id`` within the requested window."""
        cutoff = time.time() - window_seconds
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT checked_at, status, healthy, http_status, latency_ms, error_category
                FROM server_health_history
                WHERE server_id = ? AND checked_at >= ?
                ORDER BY checked_at DESC
                LIMIT ?
                """,
                (server_id, cutoff, max(1, min(limit, 2000))),
            ).fetchall()
        return [
            ServerHealthHistoryPoint(
                checked_at=datetime.fromtimestamp(float(r["checked_at"]), tz=UTC),
                status=r["status"],
                healthy=bool(r["healthy"]),
                http_status=r["http_status"],
                latency_ms=r["latency_ms"],
                error_category=r["error_category"],
            )
            for r in rows
        ]

    def compute_uptime(self, server_id: str, window_seconds: int) -> float | None:
        """Return healthy percentage (0.0–100.0) over ``window_seconds``, or ``None`` if no samples."""
        cutoff = time.time() - window_seconds
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS total, SUM(healthy) AS ok_count
                FROM server_health_history
                WHERE server_id = ? AND checked_at >= ?
                """,
                (server_id, cutoff),
            ).fetchone()
        if not row or not row["total"]:
            return None
        total = int(row["total"])
        ok_count = int(row["ok_count"] or 0)
        return round((ok_count / total) * 100.0, 2)

    def prune_history(self, retention_days: int | None = None) -> int:
        """Delete history rows older than ``retention_days`` and return rows deleted."""
        days = retention_days if retention_days is not None else get_health_retention_days()
        cutoff = time.time() - (days * 86_400)
        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM server_health_history WHERE checked_at < ?", (cutoff,))
            conn.commit()
            return int(cursor.rowcount or 0)

    def try_acquire_lease(self, owner_id: str, ttl_seconds: float, lease_key: str = _POLL_LEASE_KEY) -> bool:
        """Atomically acquire or renew the background poller leader lease."""
        now = time.time()
        expires_at = now + ttl_seconds
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT owner_id, expires_at FROM health_poller_lease WHERE lease_key = ?",
                (lease_key,),
            ).fetchone()
            if row is None or str(row["owner_id"]) == owner_id or float(row["expires_at"]) <= now:
                conn.execute(
                    """
                    INSERT INTO health_poller_lease (lease_key, owner_id, expires_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(lease_key) DO UPDATE SET
                        owner_id = excluded.owner_id,
                        expires_at = excluded.expires_at
                    """,
                    (lease_key, owner_id, expires_at),
                )
                conn.commit()
                return True
            return False

    # --- Poll run queue persistence ---

    @staticmethod
    def _row_to_poll_run(row: sqlite3.Row) -> dict[str, Any]:
        started = float(row["started_at"])
        finished = float(row["finished_at"]) if row["finished_at"] is not None else None
        duration_ms = round((finished - started) * 1000.0, 2) if finished is not None else None
        return {
            "run_id": str(row["run_id"]),
            "status": str(row["status"]),
            "source": str(row["source"]),
            "level": str(row["level"]),
            "strategy": str(row["strategy"]),
            "filters": json.loads(row["filters_json"]),
            "total": int(row["total"]),
            "polled": int(row["completed"]),
            "completed": int(row["completed"]),
            "skipped_fresh": int(row["skipped_fresh"]),
            "counts": json.loads(row["counts_json"]),
            "cancel_requested": bool(row["cancel_requested"]),
            "started_at": datetime.fromtimestamp(started, tz=UTC).isoformat(),
            "finished_at": datetime.fromtimestamp(finished, tz=UTC).isoformat() if finished is not None else None,
            "completed_at": datetime.fromtimestamp(finished, tz=UTC).isoformat() if finished is not None else None,
            "duration_ms": duration_ms,
            "error": row["error"],
        }

    def create_poll_run(
        self,
        *,
        run_id: str,
        source: str,
        level: str,
        strategy: str,
        filters: dict[str, Any],
        total: int,
        skipped_fresh: int = 0,
        status: PollRunStatus = "running",
    ) -> dict[str, Any]:
        now = time.time()
        empty_counts = {"pass": 0, "warn": 0, "fail": 0, "unknown": 0}
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO health_poll_runs (
                    run_id, status, source, level, strategy, filters_json,
                    total, completed, skipped_fresh, counts_json, cancel_requested, started_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, 0, ?)
                """,
                (
                    run_id,
                    status,
                    source,
                    level,
                    strategy,
                    json.dumps(filters),
                    total,
                    skipped_fresh,
                    json.dumps(empty_counts),
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM health_poll_runs WHERE run_id = ?", (run_id,)).fetchone()
        return self._row_to_poll_run(row)

    def get_poll_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM health_poll_runs WHERE run_id = ?", (run_id,)).fetchone()
        return self._row_to_poll_run(row) if row else None

    def get_active_poll_run(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM health_poll_runs WHERE status IN ('queued', 'running') ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        return self._row_to_poll_run(row) if row else None

    def list_poll_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM health_poll_runs ORDER BY started_at DESC LIMIT ?",
                (max(1, min(limit, 50)),),
            ).fetchall()
        return [self._row_to_poll_run(r) for r in rows]

    def create_poll_run_if_idle(
        self,
        *,
        run_id: str,
        source: str,
        level: str,
        strategy: str,
        filters: dict[str, Any],
        total: int,
        skipped_fresh: int = 0,
        status: PollRunStatus = "running",
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Atomically insert a poll run only if no ``queued`` or ``running`` run exists.

        Returns ``(created_run, None)`` on success or ``(None, active_run)`` if busy.
        """
        now = time.time()
        empty_counts = {"pass": 0, "warn": 0, "fail": 0, "unknown": 0}
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            active_row = conn.execute(
                "SELECT * FROM health_poll_runs WHERE status IN ('queued', 'running') ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            if active_row is not None:
                conn.rollback()
                return None, self._row_to_poll_run(active_row)
            conn.execute(
                """
                INSERT INTO health_poll_runs (
                    run_id, status, source, level, strategy, filters_json,
                    total, completed, skipped_fresh, counts_json, cancel_requested, started_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, 0, ?, ?)
                """,
                (
                    run_id,
                    status,
                    source,
                    level,
                    strategy,
                    json.dumps(filters),
                    total,
                    skipped_fresh,
                    json.dumps(empty_counts),
                    now,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM health_poll_runs WHERE run_id = ?", (run_id,)).fetchone()
        return (self._row_to_poll_run(row) if row else None), None

    def update_poll_run_progress(self, run_id: str, completed: int, counts: dict[str, int]) -> None:
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE health_poll_runs SET completed = ?, counts_json = ?, updated_at = ? WHERE run_id = ?",
                (completed, json.dumps(counts), now, run_id),
            )
            conn.commit()

    def request_cancel_poll_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE health_poll_runs SET cancel_requested = 1 WHERE run_id = ? AND status IN ('queued', 'running')",
                (run_id,),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM health_poll_runs WHERE run_id = ?", (run_id,)).fetchone()
        return self._row_to_poll_run(row) if row else None

    def is_cancel_requested(self, run_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cancel_requested FROM health_poll_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        return bool(row and row["cancel_requested"])

    def finish_poll_run(
        self,
        run_id: str,
        *,
        status: PollRunStatus,
        completed: int,
        counts: dict[str, int],
        error: str | None = None,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE health_poll_runs
                SET status = ?, completed = ?, counts_json = ?, finished_at = ?, error = ?
                WHERE run_id = ?
                """,
                (status, completed, json.dumps(counts), now, error, run_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM health_poll_runs WHERE run_id = ?", (run_id,)).fetchone()
        return self._row_to_poll_run(row) if row else None

    def recover_orphaned_runs(
        self,
        *,
        status: PollRunStatus = "failed",
        reason: str = "Interrupted by server restart",
        stale_after_seconds: float = 0.0,
    ) -> int:
        """Finalize poll runs left in ``queued`` or ``running`` state.

        When ``stale_after_seconds > 0``, only runs whose last heartbeat
        (``COALESCE(updated_at, started_at)``) is older than the threshold are
        recovered, protecting active sibling workers under multi-worker Gunicorn.
        """
        now = time.time()
        with self._lock, self._connect() as conn:
            if stale_after_seconds > 0:
                cutoff = now - stale_after_seconds
                cursor = conn.execute(
                    """
                    UPDATE health_poll_runs
                    SET status = ?, finished_at = ?, updated_at = ?, error = ?
                    WHERE status IN ('queued', 'running')
                      AND COALESCE(updated_at, started_at) <= ?
                    """,
                    (status, now, now, reason, cutoff),
                )
            else:
                cursor = conn.execute(
                    """
                    UPDATE health_poll_runs
                    SET status = ?, finished_at = ?, updated_at = ?, error = ?
                    WHERE status IN ('queued', 'running')
                    """,
                    (status, now, now, reason),
                )
            conn.commit()
            return cursor.rowcount or 0


def _filter_servers(
    servers: list[ServerInfo],
    *,
    platform: str | None = None,
    country: str | None = None,
    q: str | None = None,
) -> list[ServerInfo]:
    """Filter ``ServerInfo`` entries by platform, country/spatial, and free-text query."""
    result = servers
    if platform and platform.strip():
        target = platform.strip().lower()
        if target == "ihsnnada":
            target = "nada"
        result = [s for s in result if (s.platform or "").lower() == target]

    if country and country.strip():
        c_low = country.strip().lower()
        if len(c_low) == 2:
            # 2-letter filter strictly matches ISO country_code (e.g. 'CA' -> Canada, not 'California')
            result = [s for s in result if s.country_code and s.country_code.lower() == c_low]
        else:
            filtered_country: list[ServerInfo] = []
            for s in result:
                if s.country_code and s.country_code.lower() == c_low:
                    filtered_country.append(s)
                    continue
                if any(c_low in sp.lower() for sp in (s.spatial or [])):
                    filtered_country.append(s)
            result = filtered_country

    if q and q.strip():
        needle = q.strip().lower()
        result = [
            s
            for s in result
            if needle in (s.id or "").lower()
            or needle in (s.name or "").lower()
            or needle in (s.host or "").lower()
            or needle in (s.description or "").lower()
        ]

    return sorted(result, key=lambda server: (server.name or server.id or "").lower())


def sort_server_infos(
    servers: list[ServerInfo],
    *,
    sort_by: str = "name",
    sort_order: SortOrder = "asc",
) -> list[ServerInfo]:
    """Sort ``ServerInfo`` entries by name, id, host, or platform."""
    reverse = sort_order == "desc"
    if sort_by == "server_id":
        return sorted(servers, key=lambda s: (s.id or "").lower(), reverse=reverse)
    if sort_by == "platform":
        return sorted(servers, key=lambda s: ((s.platform or "").lower(), (s.id or "").lower()), reverse=reverse)
    return sorted(servers, key=lambda s: (s.name or s.id or "").lower(), reverse=reverse)


def _sort_health_reports(
    reports: list[ServerHealthReport],
    *,
    sort_by: ServerSortField = "server_id",
    sort_order: SortOrder = "asc",
    names_by_id: dict[str, str] | None = None,
) -> list[ServerHealthReport]:
    """Sort health reports placing ``None`` values last regardless of sort order."""
    reverse = sort_order == "desc"
    name_map = names_by_id or {}

    def _key(rep: ServerHealthReport) -> tuple[bool, Any]:
        val: Any
        if sort_by == "server_id":
            val = rep.server_id.lower()
        elif sort_by == "name":
            val = name_map.get(rep.server_id, rep.server_id).lower()
        elif sort_by == "platform":
            val = rep.platform.lower()
        elif sort_by == "country_code":
            val = rep.country_code.upper() if rep.country_code else None
        elif sort_by == "status":
            val = _STATUS_RANK.get(rep.status, 99)
        elif sort_by == "availability":
            val = _AVAIL_RANK.get(rep.availability, 99)
        elif sort_by == "latency_ms":
            val = rep.latency_ms
        elif sort_by == "dataset_count":
            val = rep.dataset_count
        elif sort_by == "uptime_24h":
            val = rep.uptime_24h
        elif sort_by == "checked_at":
            val = rep.checked_at.timestamp() if rep.source != "cached" or rep.freshness_seconds is not None else None
        elif sort_by == "consecutive_failures":
            val = rep.consecutive_failures
        else:
            val = rep.server_id.lower()
        return (val is None, val if val is not None else "")

    non_null = [r for r in reports if _key(r)[0] is False]
    nulls = [r for r in reports if _key(r)[0] is True]
    non_null.sort(key=lambda r: _key(r)[1], reverse=reverse)
    return non_null + nulls


def _build_ckan_server(host: str) -> Any:
    try:
        mod = import_module("dartfx.ckan.server")
        cls = mod.CKANServer
    except Exception as err:
        raise HTTPException(status_code=501, detail=f"CKAN toolkit is not available: {err}") from err
    return cls(host)


def _probe_platform_sync(
    platform: str,
    host: str,
    *,
    level: ProbeLevel,
    timeout: float,
    api_key: str | None = None,
    source: Literal["live", "scheduled"] = "live",
    target_url: str | None = None,
) -> ServerHealthReport:
    norm = platform.strip().lower()
    if norm == "ihsnnada":
        norm = "nada"

    if norm == "socrata":
        server = get_socrata_server(host)
    elif norm == "nada":
        server = get_nada_server(target_url or host)
    elif norm == "dataverse":
        server = get_dataverse_server(host, api_key=api_key)
    elif norm == "ckan":
        server = _build_ckan_server(target_url or host)
    else:
        raise HTTPException(status_code=501, detail=f"Health checks are not implemented for platform '{platform}'.")

    report: ServerHealthReport = server.check_health(level=level, timeout=timeout)
    return report.model_copy(update={"source": source})


def _unknown_report(server: ServerInfo, level: ProbeLevel) -> ServerHealthReport:
    host = server.host or server.id
    return ServerHealthReport(
        server_id=server.id,
        host=host,
        url=server.home or f"https://{host}",
        platform=(server.platform or "unknown").lower(),
        country_code=server.country_code,
        status="unknown",
        healthy=False,
        level=level,
        source="cached",
        reachable=False,
        error="Not yet probed",
    )


def _aggregate_fleet_status(counts: dict[str, int]) -> HealthStatus:
    total = sum(counts.values())
    if total == 0:
        return "unknown"
    if counts.get("fail", 0) == total:
        return "fail"
    if counts.get("fail", 0) > 0 or counts.get("warn", 0) > 0:
        return "warn"
    if counts.get("pass", 0) == total:
        return "pass"
    return "unknown"


def _build_fleet_summary(
    *,
    total: int,
    matched_reports: list[ServerHealthReport],
    limit: int,
    offset: int,
) -> FleetHealthSummary:
    counts: dict[str, int] = {"pass": 0, "warn": 0, "fail": 0, "unknown": 0}
    by_availability: dict[str, int] = {"accessible": 0, "restricted": 0, "offline": 0, "unknown": 0}
    by_error_category: dict[str, int] = {}
    by_platform: dict[str, dict[str, int]] = {}
    for rep in matched_reports:
        counts[rep.status] = counts.get(rep.status, 0) + 1
        by_availability[rep.availability] = by_availability.get(rep.availability, 0) + 1
        if rep.error_category:
            by_error_category[rep.error_category] = by_error_category.get(rep.error_category, 0) + 1
        plat_bucket = by_platform.setdefault(rep.platform, {"pass": 0, "warn": 0, "fail": 0, "unknown": 0})
        plat_bucket[rep.status] = plat_bucket.get(rep.status, 0) + 1

    page = matched_reports[offset : offset + limit]
    return FleetHealthSummary(
        status=_aggregate_fleet_status(counts),
        total=total,
        matched=len(matched_reports),
        limit=limit,
        offset=offset,
        counts=counts,
        by_availability=by_availability,
        by_error_category=by_error_category,
        by_platform=by_platform,
        servers=page,
    )


class HealthMonitorService:
    """Orchestrates live/cached/scheduled health checks, poll queue, cancellation, and policies."""

    def __init__(self, store: HealthStatusStore | None = None) -> None:
        self.store = store or HealthStatusStore()
        self._inflight: dict[tuple[str, str, str], asyncio.Task[ServerHealthReport]] = {}
        self._poll_task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None
        self._active_run_tasks: dict[str, asyncio.Task[dict[str, Any]]] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._run_server_states: dict[str, dict[str, set[str]]] = {}
        self._last_poll_summary: dict[str, Any] | None = None
        self._owner_id = f"worker-{os.getpid()}-{uuid.uuid4().hex[:8]}"

    def _enrich_run_with_states(self, run: dict[str, Any] | None) -> dict[str, Any] | None:
        if run is None:
            return None
        states = self._run_server_states.get(run["run_id"])
        return {
            **run,
            "in_progress_servers": sorted(states["in_progress"]) if states else [],
            "queued_servers": sorted(states["queued"]) if states else [],
        }

    async def check_server(
        self,
        *,
        platform: str,
        host: str,
        server_id: str | None = None,
        target_url: str | None = None,
        level: ProbeLevel = "health",
        refresh: bool = False,
        force: bool = False,
        allow_live: bool = True,
        bypass_min_repoll: bool = False,
        timeout: float | None = None,
        api_key: str | None = None,
        source: Literal["live", "scheduled"] = "live",
    ) -> ServerHealthReport:
        """Check a single backend server with short-TTL caching, repoll cooldown, and in-flight coalescing."""
        resolved_id = server_id or host
        norm_platform = "nada" if platform.strip().lower() == "ihsnnada" else platform.strip().lower()
        cache_ttl = get_health_cache_ttl_seconds()
        min_repoll = get_health_min_repoll_seconds()

        if not allow_live:
            cached = self.store.get_latest(resolved_id)
            if cached is not None:
                return cached[0]
            return ServerHealthReport(
                server_id=resolved_id,
                host=host,
                url=target_url or f"https://{host}",
                platform=norm_platform,
                status="unknown",
                healthy=False,
                level=level,
                source="cached",
                reachable=False,
                error="Not yet probed (read-only mode)",
            )

        if not force and not api_key and source == "live":
            cached = self.store.get_latest(resolved_id)
            if cached is not None:
                rep, age = cached
                if refresh:
                    # Guard against accidental immediate double-clicks even on ?refresh=true
                    if not bypass_min_repoll and min_repoll > 0 and age < min_repoll:
                        return rep
                elif (
                    cache_ttl > 0
                    and age <= cache_ttl
                    and (rep.level == level or (level == "liveness" and rep.level in ("health", "status")))
                ):
                    return rep

        key = (norm_platform, resolved_id, level)
        if not force and not refresh and not api_key and key in self._inflight:
            return await self._inflight[key]

        eff_timeout = timeout if timeout is not None else get_health_timeout_seconds()

        async def _run() -> ServerHealthReport:
            try:
                raw = await anyio.to_thread.run_sync(
                    lambda: _probe_platform_sync(
                        norm_platform,
                        host,
                        level=level,
                        timeout=eff_timeout,
                        api_key=api_key,
                        source=source,
                        target_url=target_url,
                    )
                )
                normalized = raw.model_copy(update={"server_id": resolved_id})
                if api_key:
                    return normalized
                return self.store.record_report(normalized)
            finally:
                if not api_key:
                    self._inflight.pop(key, None)

        if api_key:
            return await _run()

        task = asyncio.create_task(_run())
        self._inflight[key] = task
        try:
            return await task
        except asyncio.CancelledError:
            task.cancel()
            raise

    async def get_fleet_health(
        self,
        repository: ServerRepository,
        *,
        level: ProbeLevel = "health",
        mode: HealthMode = "auto",
        platform: str | None = None,
        country: str | None = None,
        q: str | None = None,
        status_filter: HealthStatus | None = None,
        availability_filter: AvailabilityState | None = None,
        error_category_filter: HealthErrorCategory | None = None,
        sort_by: ServerSortField = "server_id",
        sort_order: SortOrder = "asc",
        limit: int = 50,
        offset: int = 0,
        refresh: bool = False,
        allow_live: bool = True,
    ) -> FleetHealthSummary:
        """Retrieve filtered, sorted, and paginated health/status reports across registered servers."""
        if platform:
            try:
                Platform[platform.strip().upper()]
            except KeyError as err:
                raise HTTPException(status_code=400, detail=f"Unknown platform '{platform}'.") from err

        all_servers = repository.get_all()
        names_by_id = {s.id: (s.name or s.id) for s in all_servers}
        filtered = _filter_servers(all_servers, platform=platform, country=country, q=q)
        max_live = get_health_max_live_page()

        if mode == "live" and limit > max_live:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Requested live page size ({limit}) exceeds FAIRPROXY_HEALTH_MAX_LIVE_PAGE ({max_live}). "
                    "Reduce 'limit', use mode='cached', or trigger POST /servers/health/poll."
                ),
            )

        stored_map = await anyio.to_thread.run_sync(self.store.get_all_latest)
        cache_ttl = get_health_cache_ttl_seconds()
        page_servers = filtered[offset : offset + limit]

        to_probe: list[ServerInfo] = []
        if allow_live:
            if mode == "live" or refresh:
                to_probe = page_servers[:max_live]
            elif mode == "auto":
                for s in page_servers:
                    rep = stored_map.get(s.id)
                    if rep is None or (rep.freshness_seconds is not None and rep.freshness_seconds > cache_ttl):
                        to_probe.append(s)
                to_probe = to_probe[:max_live]

        if to_probe:
            sem = asyncio.Semaphore(get_health_concurrency())

            async def _probe_one(srv: ServerInfo) -> None:
                async with sem:
                    try:
                        updated = await self.check_server(
                            platform=srv.platform or "unknown",
                            host=srv.host or srv.id,
                            server_id=srv.id,
                            target_url=srv.home,
                            level=level,
                            refresh=True,
                        )
                        stored_map[srv.id] = updated
                    except HTTPException as exc:
                        logger.debug("Skipping unsupported server %s: %s", srv.id, exc.detail)

            await asyncio.gather(*(_probe_one(srv) for srv in to_probe))

        reports: list[ServerHealthReport] = []
        for s in filtered:
            rep = stored_map.get(s.id)
            if rep is None:
                reports.append(_unknown_report(s, level))
            elif rep.country_code is None and s.country_code:
                reports.append(rep.model_copy(update={"country_code": s.country_code}))
            else:
                reports.append(rep)
        if status_filter is not None:
            reports = [r for r in reports if r.status == status_filter]
        if availability_filter is not None:
            reports = [r for r in reports if r.availability == availability_filter]
        if error_category_filter is not None:
            reports = [r for r in reports if r.error_category == error_category_filter]

        reports = _sort_health_reports(reports, sort_by=sort_by, sort_order=sort_order, names_by_id=names_by_id)
        return _build_fleet_summary(
            total=len(all_servers),
            matched_reports=reports,
            limit=limit,
            offset=offset,
        )

    def _select_poll_targets(
        self,
        repository: ServerRepository,
        *,
        platform: str | None = None,
        country: str | None = None,
        q: str | None = None,
        server_ids: list[str] | None = None,
        limit: int | None = None,
        stale_only: bool = False,
        respect_cooldown: bool = True,
        force: bool = False,
        max_age_seconds: float | None = None,
        strategy: PollStrategy | None = None,
        level: ProbeLevel | None = None,
        apply_spread: bool = False,
    ) -> tuple[list[tuple[ServerInfo, ProbeLevel]], int, PollStrategy]:
        repo_cfg = repository.get_health_polling_config()
        eff_strategy: PollStrategy = strategy or repo_cfg.get("strategy") or get_health_poll_strategy()
        tick_min = get_health_poll_tick_minutes()
        min_repoll = get_health_min_repoll_seconds()
        meta = self.store.get_schedule_meta()
        now_ts = time.time()

        filtered = _filter_servers(repository.get_all(), platform=platform, country=country, q=q)
        id_order: dict[str, int] | None = None
        if server_ids:
            wanted = [sid for sid in server_ids if sid]
            if wanted:
                id_order = {sid: idx for idx, sid in enumerate(wanted)}
                filtered = [srv for srv in filtered if srv.id in id_order]
        eligible: list[tuple[float, int, str, ServerInfo, ProbeLevel]] = []
        skipped_fresh = 0

        for srv in filtered:
            policy = resolve_server_poll_policy(
                srv,
                repo_cfg,
                strategy_override=strategy,
                level_override=level,
            )
            if not policy["enabled"]:
                continue
            last_entry = meta.get(srv.id)
            last_checked = last_entry[0] if last_entry else None
            consec_fail = last_entry[1] if last_entry else 0
            next_check_at = last_entry[2] if last_entry else None
            was_healthy = last_entry[3] if last_entry else True

            if not force and last_checked is not None:
                if stale_only:
                    if max_age_seconds is not None:
                        if (now_ts - last_checked) < max_age_seconds:
                            skipped_fresh += 1
                            continue
                    elif next_check_at is not None and now_ts < next_check_at:
                        skipped_fresh += 1
                        continue
                    else:
                        threshold = _effective_interval_seconds(
                            policy["interval_minutes"], policy["strategy"], consec_fail
                        )
                        if (now_ts - last_checked) < threshold:
                            skipped_fresh += 1
                            continue
                elif respect_cooldown:
                    # Respect error-category next_check_at for unhealthy servers, and min_repoll for healthy ones
                    if not was_healthy and next_check_at is not None and now_ts < next_check_at:
                        skipped_fresh += 1
                        continue
                    if was_healthy and min_repoll > 0 and (now_ts - last_checked) < min_repoll:
                        skipped_fresh += 1
                        continue

            if (
                not force
                and apply_spread
                and policy["strategy"] == "spread"
                and not _is_in_spread_bucket(
                    srv.id,
                    interval_minutes=policy["interval_minutes"],
                    tick_minutes=tick_min,
                    now_ts=now_ts,
                    last_checked=last_checked,
                )
            ):
                skipped_fresh += 1
                continue

            tie_idx = id_order[srv.id] if id_order is not None else 0
            eligible.append((last_checked or 0.0, tie_idx, (srv.id or "").lower(), srv, policy["level"]))

        # Prioritize never-polled (0.0) and oldest checked timestamps first
        eligible.sort(key=lambda item: (item[0], item[1], item[2]))
        chosen = eligible[: max(1, limit)] if limit is not None else eligible
        targets = [(item[3], item[4]) for item in chosen]
        return targets, skipped_fresh, eff_strategy

    async def start_poll_run(
        self,
        repository: ServerRepository,
        *,
        level: ProbeLevel | None = "status",
        platform: str | None = None,
        country: str | None = None,
        q: str | None = None,
        server_ids: list[str] | None = None,
        limit: int | None = None,
        stale_only: bool = False,
        respect_cooldown: bool = True,
        force: bool = False,
        max_age_seconds: float | None = None,
        strategy: PollStrategy | None = None,
        source: Literal["live", "scheduled"] = "live",
        apply_spread: bool = False,
        wait: bool = False,
    ) -> dict[str, Any]:
        """Start a managed poll run, returning 409 Conflict if another poll is already active."""
        active = self.store.get_active_poll_run()
        if active is not None:
            raise HTTPException(
                status_code=409,
                detail={"message": "A poll is already in progress.", "active_run": active},
            )

        targets, skipped_fresh, eff_strategy = self._select_poll_targets(
            repository,
            platform=platform,
            country=country,
            q=q,
            server_ids=server_ids,
            limit=limit,
            stale_only=stale_only,
            respect_cooldown=respect_cooldown,
            force=force,
            max_age_seconds=max_age_seconds,
            strategy=strategy,
            level=level,
            apply_spread=apply_spread,
        )

        run_id = uuid.uuid4().hex[:12]
        filters: dict[str, Any] = {
            "platform": platform,
            "country": country,
            "q": q,
            "limit": limit,
            "stale_only": stale_only,
        }
        if server_ids:
            filters["server_ids"] = server_ids
        run_record, active = self.store.create_poll_run_if_idle(
            run_id=run_id,
            source=source,
            level=level or "status",
            strategy=eff_strategy,
            filters=filters,
            total=len(targets),
            skipped_fresh=skipped_fresh,
            status="running",
        )
        if active is not None or run_record is None:
            raise HTTPException(
                status_code=409,
                detail={"message": "A poll is already in progress.", "active_run": active},
            )

        if not targets:
            finished = self.store.finish_poll_run(
                run_id,
                status="completed",
                completed=0,
                counts={"pass": 0, "warn": 0, "fail": 0, "unknown": 0},
            )
            final_rec = finished or run_record
            self._last_poll_summary = final_rec
            return final_rec

        cancel_event = asyncio.Event()
        self._cancel_events[run_id] = cancel_event
        run_state: dict[str, set[str]] = {
            "queued": {srv.id for srv, _ in targets},
            "in_progress": set(),
        }
        self._run_server_states[run_id] = run_state

        async def _execute() -> dict[str, Any]:
            sem = asyncio.Semaphore(get_health_concurrency())
            counts: dict[str, int] = {"pass": 0, "warn": 0, "fail": 0, "unknown": 0}
            completed = 0
            progress_lock = asyncio.Lock()

            async def _sweep_one(srv: ServerInfo, eff_level: ProbeLevel) -> None:
                nonlocal completed
                if cancel_event.is_set() or self.store.is_cancel_requested(run_id):
                    run_state["queued"].discard(srv.id)
                    return
                async with sem:
                    if cancel_event.is_set() or self.store.is_cancel_requested(run_id):
                        run_state["queued"].discard(srv.id)
                        return
                    run_state["queued"].discard(srv.id)
                    run_state["in_progress"].add(srv.id)
                    if source == "scheduled":
                        await asyncio.sleep(random.uniform(0.0, 0.25))
                    hard_timeout = max(30.0, get_health_timeout_seconds() * 3.0)
                    try:
                        rep = await asyncio.wait_for(
                            self.check_server(
                                platform=srv.platform or "unknown",
                                host=srv.host or srv.id,
                                server_id=srv.id,
                                target_url=srv.home,
                                level=eff_level,
                                refresh=True,
                                bypass_min_repoll=True,
                                force=force,
                                source=source,
                            ),
                            timeout=hard_timeout,
                        )
                        if rep.status == "unknown":
                            rep = rep.model_copy(
                                update={
                                    "status": "warn" if rep.reachable else "fail",
                                    "error": rep.error or "Probe returned indeterminate status",
                                }
                            )
                            rep = self.store.record_report(rep)
                        async with progress_lock:
                            counts[rep.status] = counts.get(rep.status, 0) + 1
                            completed += 1
                            self.store.update_poll_run_progress(run_id, completed, counts)
                    except TimeoutError:
                        msg = f"Probe exceeded {int(hard_timeout)}s wall-clock timeout"
                        logger.warning("Health poll timed out for %s: %s", srv.id, msg)
                        err_report = ServerHealthReport(
                            server_id=srv.id,
                            platform=srv.platform or "unknown",
                            host=srv.host or srv.id,
                            url=srv.home or f"https://{srv.host or srv.id}",
                            country_code=srv.country_code,
                            level=eff_level,
                            source=source,
                            status="fail",
                            healthy=False,
                            reachable=False,
                            availability="offline",
                            error_category="timeout",
                            error=msg,
                        )
                        self.store.record_report(err_report)
                        async with progress_lock:
                            counts["fail"] = counts.get("fail", 0) + 1
                            completed += 1
                            self.store.update_poll_run_progress(run_id, completed, counts)
                    except HTTPException as exc:
                        err_msg = f"HTTP {exc.status_code}: {exc.detail}"
                        logger.warning("Health poll HTTP error for %s: %s", srv.id, err_msg)
                        err_report = ServerHealthReport(
                            server_id=srv.id,
                            platform=srv.platform or "unknown",
                            host=srv.host or srv.id,
                            url=srv.home or f"https://{srv.host or srv.id}",
                            country_code=srv.country_code,
                            level=eff_level,
                            source=source,
                            status="fail",
                            healthy=False,
                            reachable=False,
                            availability="offline",
                            error_category="unknown",
                            error=err_msg,
                        )
                        self.store.record_report(err_report)
                        async with progress_lock:
                            counts["fail"] = counts.get("fail", 0) + 1
                            completed += 1
                            self.store.update_poll_run_progress(run_id, completed, counts)
                    except Exception as exc:
                        logger.warning("Health poll failed for %s: %s", srv.id, exc)
                        err_report = ServerHealthReport(
                            server_id=srv.id,
                            platform=srv.platform or "unknown",
                            host=srv.host or srv.id,
                            url=srv.home or f"https://{srv.host or srv.id}",
                            country_code=srv.country_code,
                            level=eff_level,
                            source=source,
                            status="fail",
                            healthy=False,
                            reachable=False,
                            availability="offline",
                            error_category="unknown",
                            error=str(exc),
                        )
                        self.store.record_report(err_report)
                        async with progress_lock:
                            counts["fail"] = counts.get("fail", 0) + 1
                            completed += 1
                            self.store.update_poll_run_progress(run_id, completed, counts)
                    finally:
                        run_state["in_progress"].discard(srv.id)

            try:
                await asyncio.gather(*(_sweep_one(srv, eff_level) for srv, eff_level in targets))
                self.store.prune_history()
                final_status: PollRunStatus = (
                    "cancelled" if (cancel_event.is_set() or self.store.is_cancel_requested(run_id)) else "completed"
                )
                finished = self.store.finish_poll_run(
                    run_id,
                    status=final_status,
                    completed=completed,
                    counts=counts,
                )
                final_rec = finished or run_record
                self._last_poll_summary = final_rec
                return final_rec
            except Exception as exc:
                logger.exception("Poll run %s failed: %s", run_id, exc)
                finished = self.store.finish_poll_run(
                    run_id,
                    status="failed",
                    completed=completed,
                    counts=counts,
                    error=str(exc),
                )
                return finished or run_record
            finally:
                self._cancel_events.pop(run_id, None)
                self._active_run_tasks.pop(run_id, None)
                self._run_server_states.pop(run_id, None)

        task = asyncio.create_task(_execute())
        self._active_run_tasks[run_id] = task
        if wait:
            return self._enrich_run_with_states(await task) or run_record
        return self._enrich_run_with_states(run_record) or run_record

    async def poll_servers(
        self,
        repository: ServerRepository,
        *,
        level: ProbeLevel = "status",
        platform: str | None = None,
        country: str | None = None,
        q: str | None = None,
        server_ids: list[str] | None = None,
        limit: int | None = None,
        stale_only: bool = False,
        max_age_seconds: float | None = None,
        strategy: PollStrategy | None = None,
        source: Literal["live", "scheduled"] = "scheduled",
    ) -> dict[str, Any]:
        """Synchronous convenience wrapper over :meth:`start_poll_run` (``wait=True``)."""
        return await self.start_poll_run(
            repository,
            level=level,
            platform=platform,
            country=country,
            q=q,
            server_ids=server_ids,
            limit=limit,
            stale_only=stale_only,
            max_age_seconds=max_age_seconds,
            strategy=strategy,
            source=source,
            wait=True,
        )

    def cancel_poll_run(self, run_id: str | None = None) -> dict[str, Any]:
        """Request cancellation of a specific or currently active poll run."""
        target_id = run_id
        if target_id is None:
            active = self.store.get_active_poll_run()
            if active is None:
                raise HTTPException(status_code=404, detail="No active poll run to cancel.")
            target_id = active["run_id"]

        existing = self.store.get_poll_run(target_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Poll run '{target_id}' not found.")

        if existing.get("cancel_requested") and target_id not in self._active_run_tasks:
            finished = self.store.finish_poll_run(
                target_id,
                status="cancelled",
                completed=existing.get("completed", 0),
                counts=existing.get("counts") or {"pass": 0, "warn": 0, "fail": 0, "unknown": 0},
                error="Cancelled orphaned poll run",
            )
            return finished or existing

        updated = self.store.request_cancel_poll_run(target_id)
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Poll run '{target_id}' not found.")
        ev = self._cancel_events.get(target_id)
        if ev is not None:
            ev.set()
        return updated

    def get_poll_run(self, run_id: str) -> dict[str, Any]:
        rec = self.store.get_poll_run(run_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Poll run '{run_id}' not found.")
        return self._enrich_run_with_states(rec) or rec

    def get_poller_status(self, repository: ServerRepository) -> dict[str, Any]:
        """Return background poller configuration, active run, recent runs, and coverage metrics."""
        all_servers = repository.get_all()
        total = len(all_servers)
        repo_cfg = repository.get_health_polling_config()
        checked_ts = self.store.get_checked_timestamps()
        interval_min = get_health_poll_interval_minutes()
        now_ts = time.time()

        polled = 0
        fresh = 0
        for srv in all_servers:
            policy = resolve_server_poll_policy(srv, repo_cfg)
            ts = checked_ts.get(srv.id)
            if ts is not None:
                polled += 1
                if (now_ts - ts) < float(policy["interval_minutes"] * 60):
                    fresh += 1

        return {
            "enabled": get_health_poll_enabled(),
            "strategy": get_health_poll_strategy(),
            "interval_minutes": interval_min,
            "tick_minutes": get_health_poll_tick_minutes(),
            "batch_size": get_health_poll_batch_size(),
            "platform_intervals": get_health_poll_platform_intervals(),
            "total_servers": total,
            "polled_servers": polled,
            "fresh_servers": fresh,
            "stale_servers": max(0, total - fresh),
            "coverage_pct": round((polled / total) * 100.0, 1) if total > 0 else 0.0,
            "active_run": self._enrich_run_with_states(self.store.get_active_poll_run()),
            "recent_runs": self.store.list_poll_runs(limit=5),
            "last_run": self._last_poll_summary,
        }

    def get_history(
        self, server_id: str, window: HistoryWindow = "24h", limit: int = 200
    ) -> list[ServerHealthHistoryPoint]:
        return self.store.get_history(server_id, window_seconds=_WINDOW_SECONDS[window], limit=limit)

    def start_background_poller(self) -> None:
        if not get_health_poll_enabled() or self._poll_task is not None:
            return
        self._stop_event = asyncio.Event()
        self._poll_task = asyncio.create_task(self._poll_loop())
        logger.info(
            "Background server health poller enabled (strategy=%s, interval=%sm, tick=%sm, batch=%s)",
            get_health_poll_strategy(),
            get_health_poll_interval_minutes(),
            get_health_poll_tick_minutes(),
            get_health_poll_batch_size(),
        )

    async def stop_background_poller(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        for ev in list(self._cancel_events.values()):
            ev.set()
        self.store.recover_orphaned_runs(status="cancelled", reason="Cancelled on server shutdown")
        if self._poll_task is not None:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None

    async def _poll_loop(self) -> None:
        while self._stop_event is not None and not self._stop_event.is_set():
            tick_seconds = get_health_poll_tick_minutes() * 60
            batch_size = get_health_poll_batch_size()
            strategy = get_health_poll_strategy()
            lease_ttl = max(120.0, tick_seconds * 1.5)
            try:
                if self.store.try_acquire_lease(self._owner_id, ttl_seconds=lease_ttl):
                    repo = get_server_repository()
                    try:
                        result = await self.start_poll_run(
                            repo,
                            level=None,
                            limit=batch_size,
                            stale_only=True,
                            strategy=strategy,
                            source="scheduled",
                            apply_spread=(strategy == "spread"),
                            wait=True,
                        )
                        if result["polled"] > 0:
                            logger.info("Scheduled health poll batch complete: %s", result)
                    except HTTPException as exc:
                        if exc.status_code == 409:
                            logger.info("Skipping scheduled poll tick because a poll run is already active.")
                        else:
                            raise
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Scheduled health poll iteration failed: %s", exc)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=tick_seconds)
            except TimeoutError:
                continue


_HEALTH_SERVICE: HealthMonitorService | None = None
_SERVICE_LOCK = threading.Lock()


def get_health_service() -> HealthMonitorService:
    global _HEALTH_SERVICE
    if _HEALTH_SERVICE is None:
        with _SERVICE_LOCK:
            if _HEALTH_SERVICE is None:
                _HEALTH_SERVICE = HealthMonitorService()
    return _HEALTH_SERVICE


def reset_health_service() -> None:
    """Reset the singleton health service (primarily for isolated tests)."""
    global _HEALTH_SERVICE
    with _SERVICE_LOCK:
        _HEALTH_SERVICE = None


def health_json_response(
    report: ServerHealthReport,
    *,
    is_liveness: bool = False,
    strict_http: bool = False,
) -> JSONResponse:
    """Build a JSONResponse applying standard HTTP status semantics."""
    status_code = 200
    if is_liveness:
        status_code = 200 if report.status in ("pass", "warn") else 503
    elif strict_http and report.status == "fail":
        status_code = 503
    return JSONResponse(content=report.model_dump(mode="json"), status_code=status_code)


def fleet_json_response(summary: FleetHealthSummary, *, strict_http: bool = False) -> JSONResponse:
    """Build a JSONResponse for a fleet summary."""
    status_code = 503 if strict_http and summary.status == "fail" else 200
    return JSONResponse(content=summary.model_dump(mode="json"), status_code=status_code)


def main_poll() -> None:
    """CLI entrypoint (``fairproxy-poll-health``) for external CronJobs/schedulers."""
    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(description="Poll backend server health/status into the SQLite store.")
    parser.add_argument("--platform", default=None, help="Filter by platform (socrata, nada, dataverse, ckan)")
    parser.add_argument("--country", default=None, help="Filter by country code or spatial label")
    parser.add_argument("--query", "-q", default=None, help="Filter by server id/name/host substring")
    parser.add_argument("--level", choices=["liveness", "health", "status"], default="status")
    parser.add_argument(
        "--strategy",
        choices=["spread", "stalest_first", "adaptive_backoff"],
        default=None,
        help="Polling strategy override",
    )
    parser.add_argument("--limit", "--batch-size", dest="limit", type=int, default=None, help="Maximum servers to poll")
    parser.add_argument(
        "--stale-only",
        action="store_true",
        help="Only poll servers older than their resolved interval (or never polled)",
    )
    args = parser.parse_args()

    service = get_health_service()
    repo = get_server_repository()
    result = asyncio.run(
        service.poll_servers(
            repo,
            level=args.level,
            platform=args.platform,
            country=args.country,
            q=args.query,
            limit=args.limit,
            stale_only=args.stale_only,
            strategy=args.strategy,
            source="scheduled",
        )
    )
    print(json.dumps(result, indent=2))
