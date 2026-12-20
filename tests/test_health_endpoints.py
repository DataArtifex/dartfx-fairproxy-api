"""Tests for backend server /healthz, /health, /status endpoints, store, polling, and portal UI."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fairproxy_api.dependencies import get_server_repository
from fairproxy_api.health import HealthStatusStore, reset_health_service
from fairproxy_api.main import app
from fairproxy_api.models import Platform, ServerInfo
from fairproxy_api.repositories.server import ServerRepository
from fastapi.testclient import TestClient

from dartfx.utils.health import ProbeCheck, ServerHealthReport


class _FakeServerRepo(ServerRepository):
    def __init__(self, servers: list[ServerInfo]) -> None:
        self._servers = servers

    def get_all(self, platform: Platform | None = None) -> list[ServerInfo]:
        if platform is None:
            return list(self._servers)
        return [s for s in self._servers if s.platform == platform.value.id]

    def get_by_id(self, server_id: str) -> ServerInfo | None:
        for s in self._servers:
            if s.id == server_id:
                return s
        return None


def _make_report(
    platform: str,
    host: str,
    *,
    status: str = "pass",
    level: str = "health",
    dataset_count: int | None = 42,
    availability: str | None = None,
    error_category: str | None = None,
    blocking_provider: str | None = None,
    tls_status: str = "valid",
) -> ServerHealthReport:
    healthy = status in ("pass", "warn")
    resolved_avail = availability or ("accessible" if healthy else "offline")
    resolved_err = error_category if error_category is not None else (None if healthy else "http_error")
    return ServerHealthReport(
        server_id=host,
        host=host,
        url=f"https://{host}",
        platform=platform,
        status=status,  # type: ignore[arg-type]
        healthy=healthy,
        availability=resolved_avail,  # type: ignore[arg-type]
        level=level,  # type: ignore[arg-type]
        source="live",
        reachable=healthy or resolved_avail == "restricted",
        http_status=200 if healthy else 403 if resolved_avail == "restricted" else 503,
        latency_ms=25.0,
        tls_valid=True if tls_status in ("valid", "repaired_aia") else False,
        tls_status=tls_status,  # type: ignore[arg-type]
        blocking_provider=blocking_provider,
        dataset_count=dataset_count if healthy else None,
        error=None if healthy else "upstream down",
        error_category=resolved_err,  # type: ignore[arg-type]
        checks={"api": ProbeCheck(status=status, http_status=200 if healthy else 503)},  # type: ignore[arg-type]
    )


@pytest.fixture
def isolated_health(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "health_test.db"
    monkeypatch.setenv("FAIRPROXY_HEALTH_DB", str(db_path))
    monkeypatch.setenv("FAIRPROXY_HEALTH_CACHE_TTL", "60")
    monkeypatch.setenv("FAIRPROXY_HEALTH_MAX_LIVE_PAGE", "5")
    reset_health_service()

    fake_servers = [
        ServerInfo(
            id="data.chicago.test",
            host="data.chicago.test",
            name="Chicago Open Data",
            platform="socrata",
            country_code="US",
        ),
        ServerInfo(
            id="microdata.kenya.test",
            host="microdata.kenya.test",
            name="Kenya NADA",
            platform="nada",
            country_code="KE",
        ),
        ServerInfo(
            id="dv.down.test", host="dv.down.test", name="Down Dataverse", platform="dataverse", country_code="CA"
        ),
    ]
    app.dependency_overrides[get_server_repository] = lambda: _FakeServerRepo(fake_servers)
    try:
        with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
            yield client, db_path
    finally:
        app.dependency_overrides.pop(get_server_repository, None)
        reset_health_service()


def test_proxy_health_endpoint(isolated_health) -> None:
    client, _ = isolated_health
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "pass"


def test_platform_healthz_health_status_and_http_semantics(isolated_health) -> None:
    client, _ = isolated_health

    def _fake_probe(
        platform: str,
        host: str,
        *,
        level: str,
        **_kwargs: object,
    ):
        if host == "dv.down.test":
            return _make_report(platform, host, status="fail", level=level)
        return _make_report(platform, host, status="pass", level=level)

    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_fake_probe):
        # Healthy Socrata
        r_ok = client.get("/socrata/data.chicago.test/healthz")
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "pass"

        r_st = client.get("/socrata/data.chicago.test/status")
        assert r_st.status_code == 200
        assert r_st.json()["level"] == "status"
        assert r_st.json()["dataset_count"] == 42

        # Failing Dataverse
        r_fail_z = client.get("/dataverse/dv.down.test/healthz")
        assert r_fail_z.status_code == 503
        assert r_fail_z.json()["status"] == "fail"

        r_fail_h = client.get("/dataverse/dv.down.test/health")
        assert r_fail_h.status_code == 200
        assert r_fail_h.json()["status"] == "fail"

        r_fail_strict = client.get("/dataverse/dv.down.test/health?strict_http=true")
        assert r_fail_strict.status_code == 503


def test_fleet_filtering_paging_and_modes(isolated_health) -> None:
    client, _ = isolated_health

    # Cached mode before any probes returns unknown without calling upstream
    r_cached = client.get("/servers/status?mode=cached")
    assert r_cached.status_code == 200
    body = r_cached.json()
    assert body["total"] == 3
    assert body["matched"] == 3
    assert body["counts"]["unknown"] == 3

    # Live mode exceeding max_live_page returns 422
    r_422 = client.get("/servers/health?mode=live&limit=10")
    assert r_422.status_code == 422

    # Poll all servers into store
    def _fake_probe(
        platform: str,
        host: str,
        *,
        level: str,
        **_kwargs: object,
    ):
        return _make_report(platform, host, status="fail" if host == "dv.down.test" else "pass", level=level)

    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_fake_probe):
        r_poll = client.post("/servers/health/poll?wait=true")
    assert r_poll.status_code == 200
    assert r_poll.json()["polled"] == 3
    assert r_poll.json()["counts"]["pass"] == 2
    assert r_poll.json()["counts"]["fail"] == 1

    # Filter by country
    r_ke = client.get("/servers/status?mode=cached&country=KE")
    assert r_ke.status_code == 200
    assert r_ke.json()["matched"] == 1
    assert r_ke.json()["servers"][0]["server_id"] == "microdata.kenya.test"

    # Filter by status and name substring
    r_fail = client.get("/servers/health?mode=cached&status=fail")
    assert r_fail.status_code == 200
    assert r_fail.json()["matched"] == 1
    assert r_fail.json()["servers"][0]["server_id"] == "dv.down.test"

    # Paging
    r_page = client.get("/servers/health?mode=cached&limit=1&offset=1")
    assert r_page.status_code == 200
    assert len(r_page.json()["servers"]) == 1
    assert r_page.json()["matched"] == 3

    # History endpoint
    r_hist = client.get("/servers/data.chicago.test/status/history?window=24h")
    assert r_hist.status_code == 200
    assert len(r_hist.json()) == 1
    assert r_hist.json()[0]["healthy"] is True

    # GET /servers/ supports filtering & paging while keeping full list default
    assert len(client.get("/servers/").json()) == 3
    assert len(client.get("/servers/?country=US").json()) == 1
    assert len(client.get("/servers/?q=kenya").json()) == 1
    assert len(client.get("/servers/?limit=2&offset=0").json()) == 2


def test_poll_token_protection(isolated_health, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = isolated_health
    monkeypatch.setenv("FAIRPROXY_HEALTH_POLL_TOKEN", "topsecret")
    assert client.post("/servers/health/poll", headers={"Host": "public.example.org"}).status_code == 401
    with patch(
        "fairproxy_api.health._probe_platform_sync",
        side_effect=lambda platform, host, **kw: _make_report(platform, host, level=kw["level"]),
    ):
        r_ok = client.post("/servers/health/poll?wait=true", headers={"Authorization": "Bearer topsecret"})
    assert r_ok.status_code == 200


def test_sqlite_store_consecutive_failures_and_lease(tmp_path: Path) -> None:
    store = HealthStatusStore(db_path=tmp_path / "store.db")
    rep1 = store.record_report(_make_report("socrata", "a.test", status="fail"))
    assert rep1.consecutive_failures == 1
    rep2 = store.record_report(_make_report("socrata", "a.test", status="fail"))
    assert rep2.consecutive_failures == 2
    rep3 = store.record_report(_make_report("socrata", "a.test", status="pass"))
    assert rep3.consecutive_failures == 0
    assert rep3.uptime_24h == pytest.approx(33.33)

    assert store.try_acquire_lease("worker-1", ttl_seconds=30.0) is True
    assert store.try_acquire_lease("worker-2", ttl_seconds=30.0) is False
    assert store.try_acquire_lease("worker-1", ttl_seconds=30.0) is True


def test_developer_portal_exposes_health_controls(isolated_health) -> None:
    client, _ = isolated_health
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    assert 'data-tab="health"' in html
    assert 'id="tab-health"' in html
    assert "/servers/health" in html
    assert "/servers/status" in html
    assert "/{platform}/{host}/healthz|health|status" in html
    assert 'id="health-availability-select"' in html
    assert 'id="health-error-cat-select"' in html
    assert 'id="nav-monitor"' in html


def test_monitoring_dashboard_page(isolated_health) -> None:
    client, _ = isolated_health
    resp = client.get("/monitor")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    html = resp.text
    assert 'id="fleet-table"' in html
    assert 'id="kpi-accessible"' in html
    assert 'id="kpi-restricted"' in html
    assert 'id="poll-btn"' in html
    assert 'id="cancel-poll-btn"' in html
    assert 'data-sort="latency_ms"' in html
    assert "b-polling" in html
    assert "b-queued" in html
    assert 'id="inspector-drawer"' in html


def test_fleet_availability_and_error_category_filters_and_aia(isolated_health) -> None:
    client, _ = isolated_health

    def _fake_probe(platform: str, host: str, *, level: str, **_kwargs: object):
        if host == "data.chicago.test":
            return _make_report(platform, host, status="warn", level=level, tls_status="repaired_aia")
        if host == "microdata.kenya.test":
            return _make_report(
                platform,
                host,
                status="fail",
                level=level,
                availability="restricted",
                error_category="cloudflare_challenge",
                blocking_provider="cloudflare",
            )
        return _make_report(
            platform, host, status="fail", level=level, availability="offline", error_category="timeout"
        )

    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_fake_probe):
        r_poll = client.post("/servers/health/poll?wait=true")
    assert r_poll.status_code == 200

    r_all = client.get("/servers/status?mode=cached")
    assert r_all.status_code == 200
    body = r_all.json()
    assert body["by_availability"]["accessible"] == 1
    assert body["by_availability"]["restricted"] == 1
    assert body["by_availability"]["offline"] == 1
    assert body["by_error_category"]["cloudflare_challenge"] == 1
    assert body["by_error_category"]["timeout"] == 1

    r_restricted = client.get("/servers/health?mode=cached&availability=restricted")
    assert r_restricted.status_code == 200
    assert r_restricted.json()["matched"] == 1
    assert r_restricted.json()["servers"][0]["blocking_provider"] == "cloudflare"

    r_cf = client.get("/servers/health?mode=cached&error_category=cloudflare_challenge")
    assert r_cf.status_code == 200
    assert r_cf.json()["matched"] == 1

    r_aia = client.get("/servers/health?mode=cached&availability=accessible")
    assert r_aia.status_code == 200
    assert r_aia.json()["matched"] == 1
    assert r_aia.json()["servers"][0]["tls_status"] == "repaired_aia"


def test_poller_status_and_staleness_batched_polling(isolated_health) -> None:
    client, _ = isolated_health
    probed: list[str] = []

    def _fake_probe(platform: str, host: str, *, level: str, **_kwargs: object):
        probed.append(host)
        return _make_report(platform, host, status="pass", level=level)

    # Initial poller status defaults (60m interval, 5m tick, 50/batch)
    r_status = client.get("/servers/health/poller")
    assert r_status.status_code == 200
    ps = r_status.json()
    assert ps["interval_minutes"] == 60
    assert ps["tick_minutes"] == 5
    assert ps["batch_size"] == 50
    assert ps["total_servers"] == 3
    assert ps["polled_servers"] == 0
    assert ps["stale_servers"] == 3
    assert ps["coverage_pct"] == 0.0

    # Batch 1: stale_only + limit=2 polls 2 never-polled servers
    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_fake_probe):
        r_b1 = client.post("/servers/health/poll?stale_only=true&limit=2&wait=true")
    assert r_b1.status_code == 200
    assert r_b1.json()["polled"] == 2
    assert r_b1.json()["skipped_fresh"] == 0

    # Batch 2: stale_only + limit=2 polls ONLY the remaining 1 never-polled server
    probed.clear()
    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_fake_probe):
        r_b2 = client.post("/servers/health/poll?stale_only=true&limit=2&wait=true")
    assert r_b2.status_code == 200
    assert r_b2.json()["polled"] == 1
    assert r_b2.json()["skipped_fresh"] == 2

    # Batch 3: all 3 are fresh, so stale_only polls 0
    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_fake_probe):
        r_b3 = client.post("/servers/health/poll?stale_only=true&limit=2&wait=true")
    assert r_b3.status_code == 200
    assert r_b3.json()["polled"] == 0
    assert r_b3.json()["skipped_fresh"] == 3

    ps_after = client.get("/servers/health/poller").json()
    assert ps_after["polled_servers"] == 3
    assert ps_after["fresh_servers"] == 3
    assert ps_after["stale_servers"] == 0
    assert ps_after["coverage_pct"] == 100.0


def test_poll_queue_conflict_and_cancel(isolated_health) -> None:
    import time

    client, _ = isolated_health
    from fairproxy_api.health import get_health_service

    svc = get_health_service()
    # Simulate an active poll run directly in SQLite store
    run = svc.store.create_poll_run(
        run_id="run-active-1",
        source="live",
        level="status",
        strategy="spread",
        filters={},
        total=10,
        status="running",
    )
    assert run["status"] == "running"

    # A second poll request returns 409 Conflict with active_run details
    r_conflict = client.post("/servers/health/poll")
    assert r_conflict.status_code == 409
    assert r_conflict.json()["detail"]["active_run"]["run_id"] == "run-active-1"

    # GET run status
    r_get = client.get("/servers/health/poll/run-active-1")
    assert r_get.status_code == 200
    assert r_get.json()["run_id"] == "run-active-1"
    assert "in_progress_servers" in r_get.json()
    assert "queued_servers" in r_get.json()

    # Cancel active run
    r_cancel = client.post("/servers/health/poll/cancel")
    assert r_cancel.status_code == 200
    assert r_cancel.json()["cancel_requested"] is True

    # Finish cancelled run so subsequent tests start clean
    svc.store.finish_poll_run(
        "run-active-1",
        status="cancelled",
        completed=0,
        counts={"pass": 0, "warn": 0, "fail": 0, "unknown": 0},
    )
    assert client.post("/servers/health/poll/cancel").status_code == 404

    # Async poll returns 202 when targets exist
    def _slow_probe(platform: str, host: str, *, level: str, **_kwargs: object):
        time.sleep(0.05)
        return _make_report(platform, host, status="pass", level=level)

    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_slow_probe):
        r_async = client.post("/servers/health/poll?limit=1")
        assert r_async.status_code == 202
        rid = r_async.json()["run_id"]
        # Wait briefly for task completion
        for _ in range(20):
            cur = client.get(f"/servers/health/poll/{rid}").json()
            if cur["status"] in ("completed", "cancelled", "failed"):
                break
            time.sleep(0.05)
        assert cur["status"] == "completed"


def test_hierarchical_poll_policy_and_sorting(isolated_health, monkeypatch: pytest.MonkeyPatch) -> None:
    from fairproxy_api.health import _effective_interval_seconds, resolve_server_poll_policy
    from fairproxy_api.models import ServerHealthPolicy

    client, _ = isolated_health
    monkeypatch.setenv("FAIRPROXY_HEALTH_POLL_PLATFORM_INTERVALS", "nada:120")

    srv_default = ServerInfo(id="s1.test", host="s1.test", platform="socrata")
    srv_plat = ServerInfo(id="n1.test", host="n1.test", platform="nada")
    srv_override = ServerInfo(
        id="n2.test",
        host="n2.test",
        platform="nada",
        health=ServerHealthPolicy(enabled=False, interval_minutes=15, level="health", strategy="adaptive_backoff"),
    )

    assert resolve_server_poll_policy(srv_default)["interval_minutes"] == 60
    assert resolve_server_poll_policy(srv_plat)["interval_minutes"] == 120
    pol_ov = resolve_server_poll_policy(srv_override)
    assert pol_ov["enabled"] is False
    assert pol_ov["interval_minutes"] == 15
    assert pol_ov["level"] == "health"
    assert pol_ov["strategy"] == "adaptive_backoff"
    assert _effective_interval_seconds(60, "adaptive_backoff", 0) == 3600.0
    assert _effective_interval_seconds(60, "adaptive_backoff", 3) == 7200.0
    assert _effective_interval_seconds(60, "adaptive_backoff", 6) == 14400.0

    # Sorting before pagination
    def _varied_probe(platform: str, host: str, *, level: str, **_kwargs: object):
        lat_map = {"data.chicago.test": 300.0, "microdata.kenya.test": 50.0, "dv.down.test": 150.0}
        ds_map = {"data.chicago.test": 100, "microdata.kenya.test": 500, "dv.down.test": 20}
        rep = _make_report(platform, host, status="pass", level=level, dataset_count=ds_map[host])
        return rep.model_copy(update={"latency_ms": lat_map[host]})

    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_varied_probe):
        client.post("/servers/health/poll?wait=true")

    r_lat_asc = client.get("/servers/status?mode=cached&sort_by=latency_ms&sort_order=asc&limit=1")
    assert r_lat_asc.status_code == 200
    assert r_lat_asc.json()["servers"][0]["server_id"] == "microdata.kenya.test"

    r_ds_desc = client.get("/servers/status?mode=cached&sort_by=dataset_count&sort_order=desc&limit=1")
    assert r_ds_desc.status_code == 200
    assert r_ds_desc.json()["servers"][0]["server_id"] == "microdata.kenya.test"

    r_srv_desc = client.get("/servers/?sort_by=server_id&sort_order=desc&limit=1")
    assert r_srv_desc.status_code == 200
    assert r_srv_desc.json()[0]["id"] == "microdata.kenya.test"


def test_country_filter_two_letter_iso_only() -> None:
    from fairproxy_api.health import _filter_servers

    servers = [
        ServerInfo(id="ca.gov", host="ca.gov", platform="ckan", country_code="CA", spatial=["Canada"]),
        ServerInfo(id="sf.gov", host="sf.gov", platform="socrata", country_code="US", spatial=["California, USA"]),
    ]
    assert [s.id for s in _filter_servers(servers, country="CA")] == ["ca.gov"]
    assert [s.id for s in _filter_servers(servers, country="ca")] == ["ca.gov"]
    assert [s.id for s in _filter_servers(servers, country="California")] == ["sf.gov"]
    assert [s.id for s in _filter_servers(servers, country="Canada")] == ["ca.gov"]


def test_error_aware_repoll_delays_and_admin_key(isolated_health, monkeypatch: pytest.MonkeyPatch) -> None:
    from fairproxy_api.health import compute_next_check_delay_seconds

    assert compute_next_check_delay_seconds(healthy=True, error_category=None, consecutive_failures=0) == 3600.0
    assert compute_next_check_delay_seconds(healthy=False, error_category="timeout", consecutive_failures=1) == 300.0
    assert compute_next_check_delay_seconds(healthy=False, error_category="timeout", consecutive_failures=2) == 900.0
    assert compute_next_check_delay_seconds(healthy=False, error_category="timeout", consecutive_failures=3) == 3600.0
    assert compute_next_check_delay_seconds(healthy=False, error_category="timeout", consecutive_failures=4) == 14400.0
    assert (
        compute_next_check_delay_seconds(healthy=False, error_category="cloudflare_challenge", consecutive_failures=1)
        == 21600.0
    )
    assert (
        compute_next_check_delay_seconds(healthy=False, error_category="cloudflare_challenge", consecutive_failures=2)
        == 86400.0
    )
    assert (
        compute_next_check_delay_seconds(healthy=False, error_category="ssl_error", consecutive_failures=1) == 21600.0
    )
    assert (
        compute_next_check_delay_seconds(healthy=False, error_category="ssl_error", consecutive_failures=2) == 43200.0
    )
    assert (
        compute_next_check_delay_seconds(healthy=False, error_category="parked_domain", consecutive_failures=1)
        == 86400.0
    )
    assert compute_next_check_delay_seconds(healthy=False, error_category="retired", consecutive_failures=2) == 259200.0

    client, _ = isolated_health
    monkeypatch.setenv("FAIRPROXY_HEALTH_MIN_REPOLL_SECONDS", "60")

    def _probe(platform: str, host: str, *, level: str, **_kwargs: object):
        return _make_report(platform, host, status="pass", level=level)

    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_probe):
        r1 = client.post("/servers/health/poll?wait=true")
        assert r1.status_code == 200
        assert r1.json()["polled"] == 3

        # Immediate second manual poll respects cooldown and skips all 3
        r2 = client.post("/servers/health/poll?wait=true")
        assert r2.status_code == 200
        assert r2.json()["polled"] == 0
        assert r2.json()["skipped_fresh"] == 3

        # Stored report exposes next_check_at
        rep = client.get("/servers/data.chicago.test/status").json()
        assert rep["next_check_at"] is not None

        # Admin key protects poll, cancel, and ?force=true on non-localhost requests
        pub_hdr = {"Host": "public.example.org"}
        monkeypatch.setenv("FAIRPROXY_ADMIN_API_KEY", "adm-secret")
        assert client.post("/servers/health/poll?force=true&wait=true", headers=pub_hdr).status_code == 401
        assert client.get("/servers/data.chicago.test/status?force=true", headers=pub_hdr).status_code == 401
        assert client.post("/servers/health/poll/cancel", headers=pub_hdr).status_code == 401

        r_forced = client.post(
            "/servers/health/poll?force=true&wait=true",
            headers={"X-Admin-Key": "adm-secret"},
        )
        assert r_forced.status_code == 200
        assert r_forced.json()["polled"] == 3

        r_single_forced = client.get(
            "/servers/data.chicago.test/status?force=true",
            headers={"X-Admin-Key": "adm-secret"},
        )
        assert r_single_forced.status_code == 200


def test_poll_targets_explicit_server_ids_and_persists_errors(isolated_health) -> None:
    client, _ = isolated_health
    probed: list[str] = []

    def _probe(platform: str, host: str, *, level: str, **_kwargs: object):
        probed.append(host)
        if host == "dv.down.test":
            raise RuntimeError("boom unexpected error")
        return _make_report(platform, host, status="pass", level=level)

    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_probe):
        r = client.post("/servers/health/poll?server_ids=microdata.kenya.test,dv.down.test&wait=true")
        assert r.status_code == 200
        body = r.json()
        assert body["polled"] == 2
        assert probed == ["microdata.kenya.test", "dv.down.test"]

    # Unexpected exception must persist as fail instead of remaining unknown
    dv = client.get("/servers/dv.down.test/status?refresh=false").json()
    assert dv["status"] == "fail"
    assert dv["error"] == "boom unexpected error"
    # Untargeted server remains unknown
    chi = client.get("/servers/status?mode=cached&q=chicago").json()
    assert chi["servers"][0]["status"] == "unknown"


def test_read_only_public_mode_and_localhost_waiver(isolated_health, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from fairproxy_api.health import is_localhost_admin_allowed

    client, _ = isolated_health
    monkeypatch.delenv("FAIRPROXY_ADMIN_API_KEY", raising=False)
    monkeypatch.delenv("FAIRPROXY_HEALTH_POLL_TOKEN", raising=False)
    monkeypatch.delenv("FAIRPROXY_ALLOW_LOCALHOST_ADMIN", raising=False)

    # 1. Non-localhost with no admin key -> fail-closed 403
    pub_hdr = {"Host": "public.example.org"}
    assert client.get("/servers/health/poller", headers=pub_hdr).json()["admin_actions_allowed"] is False
    assert client.post("/servers/health/poll", headers=pub_hdr).status_code == 403
    assert client.post("/servers/health/poll/cancel", headers=pub_hdr).status_code == 403
    assert client.get("/servers/status?mode=live", headers=pub_hdr).status_code == 403
    assert client.get("/servers/data.chicago.test/status?refresh=true", headers=pub_hdr).status_code == 403

    # 2. Non-localhost with FAIRPROXY_ADMIN_API_KEY -> 401 without key, 200 with key
    monkeypatch.setenv("FAIRPROXY_ADMIN_API_KEY", "pub-secret")
    assert client.post("/servers/health/poll?wait=true", headers=pub_hdr).status_code == 401
    with patch(
        "fairproxy_api.health._probe_platform_sync",
        side_effect=lambda platform, host, *, level, **_kw: _make_report(platform, host, status="pass", level=level),
    ):
        assert (
            client.post(
                "/servers/health/poll?limit=1&wait=true", headers={**pub_hdr, "X-Admin-Key": "pub-secret"}
            ).status_code
            == 200
        )
        assert (
            client.get("/servers/health/poller", headers={**pub_hdr, "X-Admin-Key": "pub-secret"}).json()[
                "admin_actions_allowed"
            ]
            is True
        )

    # 3. Direct localhost without key -> allowed
    monkeypatch.delenv("FAIRPROXY_ADMIN_API_KEY", raising=False)
    local_hdr = {"Host": "localhost:8000"}
    assert client.get("/servers/health/poller", headers=local_hdr).json()["admin_actions_allowed"] is True
    with patch(
        "fairproxy_api.health._probe_platform_sync",
        side_effect=lambda platform, host, *, level, **_kw: _make_report(platform, host, status="pass", level=level),
    ):
        assert client.post("/servers/health/poll?limit=1&wait=true", headers=local_hdr).status_code == 200

    # 4. Localhost WITH reverse-proxy header -> blocked
    proxied_hdr = {"Host": "localhost:8000", "X-Forwarded-For": "203.0.113.5"}
    assert client.get("/servers/health/poller", headers=proxied_hdr).json()["admin_actions_allowed"] is False
    assert client.post("/servers/health/poll", headers=proxied_hdr).status_code == 403

    # 5. Localhost with FAIRPROXY_ALLOW_LOCALHOST_ADMIN=false -> blocked
    monkeypatch.setenv("FAIRPROXY_ALLOW_LOCALHOST_ADMIN", "false")
    assert client.get("/servers/health/poller", headers=local_hdr).json()["admin_actions_allowed"] is False
    assert client.post("/servers/health/poll", headers=local_hdr).status_code == 403

    # Unit check for non-loopback client IP even with Host: localhost
    monkeypatch.delenv("FAIRPROXY_ALLOW_LOCALHOST_ADMIN", raising=False)
    fake_req = SimpleNamespace(client=SimpleNamespace(host="203.0.113.9"), headers={"host": "localhost:8000"})
    assert is_localhost_admin_allowed(fake_req) is False  # type: ignore[arg-type]


def test_recover_orphaned_poll_runs(isolated_health) -> None:
    from fairproxy_api.health import get_health_service

    client, _ = isolated_health
    svc = get_health_service()

    svc.store.create_poll_run(
        run_id="orphan-1",
        source="live",
        level="status",
        strategy="spread",
        filters={},
        total=21,
        status="running",
    )
    assert svc.store.get_active_poll_run() is not None

    # Recover clears stale active run
    recovered = svc.store.recover_orphaned_runs()
    assert recovered == 1
    assert svc.store.get_active_poll_run() is None
    assert svc.store.get_poll_run("orphan-1")["status"] == "failed"

    # Calling cancel twice on an orphaned run (no live task) finalizes it as cancelled
    svc.store.create_poll_run(
        run_id="orphan-2",
        source="live",
        level="status",
        strategy="spread",
        filters={},
        total=5,
        status="running",
    )
    r1 = client.post("/servers/health/poll/cancel")
    assert r1.status_code == 200
    assert r1.json()["cancel_requested"] is True
    r2 = client.post("/servers/health/poll/cancel")
    assert r2.status_code == 200
    assert r2.json()["status"] == "cancelled"
    assert svc.store.get_active_poll_run() is None


def test_poll_json_body_server_ids_and_http_exception_persists_fail(isolated_health) -> None:
    from fastapi import HTTPException

    client, _ = isolated_health
    probed: list[str] = []

    def _probe(platform: str, host: str, *, level: str, **_kwargs: object):
        probed.append(host)
        if host == "dv.down.test":
            raise HTTPException(status_code=501, detail="Not available")
        return _make_report(platform, host, status="pass", level=level)

    with patch("fairproxy_api.health._probe_platform_sync", side_effect=_probe):
        r = client.post(
            "/servers/health/poll?wait=true",
            json={"server_ids": ["dv.down.test", "microdata.kenya.test"]},
        )
        assert r.status_code == 200
        assert r.json()["polled"] == 2
        assert set(probed) == {"dv.down.test", "microdata.kenya.test"}

    dv = client.get("/servers/dv.down.test/status?refresh=false").json()
    assert dv["status"] == "fail"
    assert "501" in dv["error"]
    assert "Not available" in dv["error"]


def test_public_auto_mode_ssrf_guard_and_atomic_poll_lock(isolated_health, monkeypatch: pytest.MonkeyPatch) -> None:
    from fairproxy_api.health import get_health_service

    client, _ = isolated_health
    monkeypatch.delenv("FAIRPROXY_ADMIN_API_KEY", raising=False)
    monkeypatch.delenv("FAIRPROXY_HEALTH_POLL_TOKEN", raising=False)
    pub_hdr = {"Host": "public.example.org"}

    # 1. Public default mode=auto and per-server GET never trigger outbound probing
    with patch("fairproxy_api.health._probe_platform_sync") as mock_probe:
        r_fleet = client.get("/servers/status", headers=pub_hdr)
        assert r_fleet.status_code == 200
        assert r_fleet.json()["servers"][0]["status"] == "unknown"
        r_one = client.get("/servers/data.chicago.test/status", headers=pub_hdr)
        assert r_one.status_code == 200
        assert r_one.json()["status"] == "unknown"
        mock_probe.assert_not_called()

    # 2. Public unregistered host returns 403 (SSRF guard)
    assert client.get("/socrata/169.254.169.254/status", headers=pub_hdr).status_code == 403

    # 3. Atomic create_poll_run_if_idle rejects a second concurrent run
    svc = get_health_service()
    created, conflict = svc.store.create_poll_run_if_idle(
        run_id="atomic-1",
        source="live",
        level="status",
        strategy="spread",
        filters={},
        total=3,
    )
    assert created is not None
    assert conflict is None

    created2, conflict2 = svc.store.create_poll_run_if_idle(
        run_id="atomic-2",
        source="live",
        level="status",
        strategy="spread",
        filters={},
        total=3,
    )
    assert created2 is None
    assert conflict2 is not None
    assert conflict2["run_id"] == "atomic-1"

    # Heartbeat-aware recovery preserves fresh runs and reaps stale ones
    assert svc.store.recover_orphaned_runs(stale_after_seconds=60.0) == 0
    assert svc.store.recover_orphaned_runs(stale_after_seconds=0.0) == 1
    assert svc.store.get_active_poll_run() is None
