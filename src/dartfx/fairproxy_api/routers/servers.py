from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from dartfx.utils.health import (
    AvailabilityState,
    HealthErrorCategory,
    HealthStatus,
    ProbeLevel,
    ServerHealthHistoryPoint,
)
from fairproxy_api.dependencies import get_server_repository
from fairproxy_api.health import (
    HealthMode,
    HistoryWindow,
    PollStrategy,
    ServerSortField,
    SortOrder,
    _filter_servers,
    fleet_json_response,
    get_allow_localhost_admin,
    get_health_service,
    health_json_response,
    is_admin_authorized,
    sort_server_infos,
    verify_admin_key,
)
from fairproxy_api.models import Platform, ServerInfo
from fairproxy_api.repositories.server import ServerRepository

router = APIRouter(prefix="/servers", tags=["Servers"])


class HealthPollBody(BaseModel):
    """Optional JSON body for POST /servers/health/poll."""

    server_ids: list[str] | None = None


def _verify_poll_token(request: Request) -> None:
    verify_admin_key(request)


@router.get("/")
def search_servers(
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
    platform: Annotated[
        str | None,
        Query(description="Filter servers by platform type (e.g. 'socrata', 'nada', 'ihsnnada', 'dataverse', 'ckan')"),
    ] = None,
    country: Annotated[
        str | None,
        Query(description="Filter servers by ISO country code (e.g. 'US', 'KE') or spatial label substring"),
    ] = None,
    q: Annotated[
        str | None,
        Query(description="Case-insensitive substring search against server id, name, host, or description"),
    ] = None,
    sort_by: Annotated[
        str,
        Query(description="Sort field: 'name', 'server_id', or 'platform'"),
    ] = "name",
    sort_order: SortOrder = "asc",
    limit: Annotated[
        int | None,
        Query(ge=1, le=5000, description="Optional maximum number of servers to return"),
    ] = None,
    offset: Annotated[
        int,
        Query(ge=0, description="Pagination offset"),
    ] = 0,
) -> list[ServerInfo]:
    """Retrieve backend servers with optional filtering, sorting, and pagination."""
    if platform:
        try:
            Platform[platform.strip().upper()]
        except KeyError as err:
            raise HTTPException(status_code=400, detail=f"Unknown platform '{platform}'.") from err
    filtered = _filter_servers(repository.get_all(), platform=platform, country=country, q=q)
    filtered = sort_server_infos(filtered, sort_by=sort_by, sort_order=sort_order)
    if limit is None:
        return filtered[offset:] if offset else filtered
    return filtered[offset : offset + limit]


# --- Fleet health & status routes (declared BEFORE /{server_id}) ---


@router.get("/health")
async def get_servers_health(
    request: Request,
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
    platform: str | None = None,
    country: str | None = None,
    q: str | None = None,
    status: HealthStatus | None = None,
    availability: AvailabilityState | None = None,
    error_category: HealthErrorCategory | None = None,
    sort_by: ServerSortField = "server_id",
    sort_order: SortOrder = "asc",
    mode: HealthMode = "auto",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    refresh: bool = False,
    strict_http: bool = False,
) -> JSONResponse:
    """Retrieve harmonized health summary and per-server reports across registered backends."""
    if mode == "live" or refresh:
        verify_admin_key(request)
    summary = await get_health_service().get_fleet_health(
        repository,
        level="health",
        mode=mode,
        platform=platform,
        country=country,
        q=q,
        status_filter=status,
        availability_filter=availability,
        error_category_filter=error_category,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
        refresh=refresh,
        allow_live=is_admin_authorized(request),
    )
    return fleet_json_response(summary, strict_http=strict_http)


@router.get("/status")
async def get_servers_status(
    request: Request,
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
    platform: str | None = None,
    country: str | None = None,
    q: str | None = None,
    status: HealthStatus | None = None,
    availability: AvailabilityState | None = None,
    error_category: HealthErrorCategory | None = None,
    sort_by: ServerSortField = "server_id",
    sort_order: SortOrder = "asc",
    mode: HealthMode = "auto",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    refresh: bool = False,
    strict_http: bool = False,
) -> JSONResponse:
    """Retrieve full operational status summary and per-server reports across registered backends."""
    if mode == "live" or refresh:
        verify_admin_key(request)
    summary = await get_health_service().get_fleet_health(
        repository,
        level="status",
        mode=mode,
        platform=platform,
        country=country,
        q=q,
        status_filter=status,
        availability_filter=availability,
        error_category_filter=error_category,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
        refresh=refresh,
        allow_live=is_admin_authorized(request),
    )
    return fleet_json_response(summary, strict_http=strict_http)


@router.get("/health/poller")
def get_poller_status(
    request: Request,
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
) -> dict[str, Any]:
    """Return background health poller configuration, active run, recent runs, and coverage metrics."""
    status = get_health_service().get_poller_status(repository)
    status["admin_actions_allowed"] = is_admin_authorized(request)
    status["allow_localhost_admin"] = get_allow_localhost_admin()
    return status


@router.post("/health/poll")
async def trigger_health_poll(
    request: Request,
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
    body: Annotated[HealthPollBody | None, Body()] = None,
    platform: str | None = None,
    country: str | None = None,
    q: str | None = None,
    server_ids: str | None = None,
    level: ProbeLevel = "status",
    strategy: PollStrategy | None = None,
    limit: Annotated[int | None, Query(ge=1, le=500)] = None,
    stale_only: bool = False,
    respect_cooldown: bool = True,
    force: bool = False,
    wait: bool = False,
) -> JSONResponse:
    """Start a health/status poll run (202 async by default, 200 when wait=true, 409 if already running)."""
    verify_admin_key(request)
    raw_ids: list[str] = []
    if server_ids:
        raw_ids.extend(sid.strip() for sid in server_ids.split(",") if sid.strip())
    if body and body.server_ids:
        raw_ids.extend(sid.strip() for sid in body.server_ids if sid and sid.strip())
    merged_ids = list(dict.fromkeys(raw_ids)) or None
    run = await get_health_service().start_poll_run(
        repository,
        level=level,
        platform=platform,
        country=country,
        q=q,
        server_ids=merged_ids,
        limit=limit,
        stale_only=stale_only,
        respect_cooldown=respect_cooldown,
        force=force,
        strategy=strategy,
        source="live",
        wait=wait,
    )
    status_code = 200 if (wait or run.get("status") == "completed") else 202
    return JSONResponse(content=run, status_code=status_code)


@router.post("/health/poll/cancel")
def cancel_active_health_poll(request: Request) -> dict[str, Any]:
    """Cancel the currently active poll run (404 if no run is active)."""
    _verify_poll_token(request)
    return get_health_service().cancel_poll_run(None)


@router.get("/health/poll/{run_id}")
def get_health_poll_run(run_id: str) -> dict[str, Any]:
    """Retrieve status and progress for a specific poll run."""
    return get_health_service().get_poll_run(run_id)


@router.post("/health/poll/{run_id}/cancel")
def cancel_health_poll_run(run_id: str, request: Request) -> dict[str, Any]:
    """Request cancellation of a specific poll run."""
    _verify_poll_token(request)
    return get_health_service().cancel_poll_run(run_id)


# --- Single-server routes ---


@router.get("/{server_id}")
def get_server(server_id: str, repository: Annotated[ServerRepository, Depends(get_server_repository)]) -> ServerInfo:
    """Retrieve a specific backend server via its ID."""
    server = repository.get_by_id(server_id)
    if not server:
        raise HTTPException(status_code=404, detail=f"Server {server_id} not found.")
    return server


@router.get("/{server_id}/healthz")
async def get_server_healthz(
    server_id: str,
    request: Request,
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
    refresh: bool = False,
    force: bool = False,
) -> JSONResponse:
    """Fast liveness check for a registered backend server (200 when healthy/warn, 503 on fail)."""
    if refresh or force:
        verify_admin_key(request)
    server = repository.get_by_id(server_id)
    if not server:
        raise HTTPException(status_code=404, detail=f"Server {server_id} not found.")
    report = await get_health_service().check_server(
        platform=server.platform or "",
        host=server.host or server.id,
        server_id=server.id,
        target_url=server.home,
        level="liveness",
        refresh=refresh,
        force=force,
        allow_live=is_admin_authorized(request),
    )
    return health_json_response(report, is_liveness=True)


@router.get("/{server_id}/health")
async def get_server_health(
    server_id: str,
    request: Request,
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
    refresh: bool = False,
    force: bool = False,
    strict_http: bool = False,
) -> JSONResponse:
    """Harmonized health check report for a registered backend server."""
    if refresh or force:
        verify_admin_key(request)
    server = repository.get_by_id(server_id)
    if not server:
        raise HTTPException(status_code=404, detail=f"Server {server_id} not found.")
    report = await get_health_service().check_server(
        platform=server.platform or "",
        host=server.host or server.id,
        server_id=server.id,
        target_url=server.home,
        level="health",
        refresh=refresh,
        force=force,
        allow_live=is_admin_authorized(request),
    )
    return health_json_response(report, strict_http=strict_http)


@router.get("/{server_id}/status")
async def get_server_status(
    server_id: str,
    request: Request,
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
    refresh: bool = False,
    force: bool = False,
    strict_http: bool = False,
) -> JSONResponse:
    """Detailed operational status report for a registered backend server."""
    if refresh or force:
        verify_admin_key(request)
    server = repository.get_by_id(server_id)
    if not server:
        raise HTTPException(status_code=404, detail=f"Server {server_id} not found.")
    report = await get_health_service().check_server(
        platform=server.platform or "",
        host=server.host or server.id,
        server_id=server.id,
        target_url=server.home,
        level="status",
        refresh=refresh,
        force=force,
        allow_live=is_admin_authorized(request),
    )
    return health_json_response(report, strict_http=strict_http)


@router.get("/{server_id}/status/history")
def get_server_status_history(
    server_id: str,
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
    window: HistoryWindow = "24h",
    limit: Annotated[int, Query(ge=1, le=2000)] = 200,
) -> list[ServerHealthHistoryPoint]:
    """Return historical health observations for a registered backend server."""
    server = repository.get_by_id(server_id)
    if not server:
        raise HTTPException(status_code=404, detail=f"Server {server_id} not found.")
    return get_health_service().get_history(server_id, window=window, limit=limit)
