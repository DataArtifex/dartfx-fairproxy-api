from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from fairproxy_api.dependencies import get_server_repository
from fairproxy_api.models import Platform, ServerInfo
from fairproxy_api.repositories.server import ServerRepository

router = APIRouter(prefix="/servers", tags=["Servers"])


@router.get("/")
def search_servers(
    repository: Annotated[ServerRepository, Depends(get_server_repository)],
    platform: Annotated[
        str | None,
        Query(description="Filter servers by platform type (e.g. 'socrata', 'nada', 'ihsnnada', 'dataverse')"),
    ] = None,
) -> list[ServerInfo]:
    """Retrieve backend servers."""
    resolved_platform: Platform | None = None
    if platform:
        try:
            resolved_platform = Platform[platform.strip().upper()]
        except KeyError as err:
            raise HTTPException(status_code=400, detail=f"Unknown platform '{platform}'.") from err
    servers = repository.get_all(platform=resolved_platform)
    return sorted(servers, key=lambda server: (server.name or "").lower())


@router.get("/{server_id}")
def get_server(server_id: str, repository: Annotated[ServerRepository, Depends(get_server_repository)]) -> ServerInfo:
    """Retrieve a specific backend server via its ID."""
    server = repository.get_by_id(server_id)
    if not server:
        raise HTTPException(status_code=404, detail=f"Server {server_id} not found.")
    return server
