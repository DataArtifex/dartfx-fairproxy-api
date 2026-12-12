from functools import lru_cache
from typing import Any

from fastapi import HTTPException, Request

from fairproxy_api.adapters.base import CatalogProvider, DatasetProvider
from fairproxy_api.models import Platform
from fairproxy_api.repositories.server import ServerRepository
from fairproxy_api.repositories.yaml_server import YamlServerRepository
from fairproxy_api.utils import resolve_resource


@lru_cache(maxsize=1)
def get_server_repository() -> ServerRepository:
    return YamlServerRepository()


@lru_cache(maxsize=128)
def get_socrata_server(host: str) -> Any:
    from fairproxy_api.adapters.socrata import create_socrata_server

    return create_socrata_server(host)


@lru_cache(maxsize=128)
def get_nada_server(host: str) -> Any:
    from fairproxy_api.adapters.nada import create_nada_server

    return create_nada_server(host)


@lru_cache(maxsize=128)
def _get_cached_dataverse_server(host: str) -> Any:
    from fairproxy_api.adapters.dataverse import create_dataverse_server

    return create_dataverse_server(host)


def get_dataverse_server(host: str, api_key: str | None = None) -> Any:
    """Return a cached anonymous DataverseServer, or a fresh uncached instance when ``api_key`` is supplied."""
    if api_key:
        from fairproxy_api.adapters.dataverse import create_dataverse_server

        return create_dataverse_server(host, api_key=api_key)
    return _get_cached_dataverse_server(host)


def get_dataset_adapter(uri: str, request: Request) -> DatasetProvider:
    """
    FastAPI Dependency to parse a URI string and return the corresponding initialized DatasetProvider.
    Currently only supports Socrata based on current build status.
    """

    try:
        resource_info = resolve_resource(uri)
    except Exception as err:
        raise HTTPException(status_code=400, detail=f"Failed to resolve URN '{uri}': {err}") from err

    if not resource_info or not resource_info.platform:
        raise HTTPException(status_code=400, detail=f"Resource {uri} is not supported or malformed.")

    if resource_info.platform == Platform.SOCRATA:
        # Avoid circular import, delay import of adapters
        from fairproxy_api.adapters.socrata import SocrataAdapter

        # Leverage our SocrataServer lru cache
        if not resource_info.host:
            raise HTTPException(status_code=400, detail=f"No host found in URI '{uri}'.")
        server = get_socrata_server(resource_info.host)
        if resource_info.host_resource_id is None:
            raise HTTPException(status_code=400, detail=f"No dataset ID found in URI '{uri}'.")
        return SocrataAdapter(server, resource_info.host_resource_id)

    elif resource_info.platform == Platform.NADA:
        from fairproxy_api.adapters.nada import NadaAdapter

        if not resource_info.host:
            raise HTTPException(status_code=400, detail=f"No host found in URI '{uri}'.")
        server = get_nada_server(resource_info.host)
        if not resource_info.host_resource_id:
            raise HTTPException(status_code=400, detail=f"No study IDNO found in URI '{uri}'.")
        return NadaAdapter(server, resource_info.host_resource_id)

    elif resource_info.platform == Platform.DATAVERSE:
        from fairproxy_api.adapters.dataverse import DataverseAdapter

        if not resource_info.host:
            raise HTTPException(status_code=400, detail=f"No host found in URI '{uri}'.")
        api_key = request.headers.get("x-dataverse-key") or None
        server = get_dataverse_server(resource_info.host, api_key=api_key)
        if not resource_info.host_resource_id:
            raise HTTPException(status_code=400, detail=f"No dataset persistent ID found in URI '{uri}'.")
        return DataverseAdapter(server, resource_info.host_resource_id)

    elif resource_info.platform == Platform.MTNARDS:
        raise HTTPException(status_code=501, detail="MTNA RDS integration is experimental and currently disabled.")

    elif resource_info.platform == Platform.USCENSUS:
        raise HTTPException(status_code=501, detail="US Census integration is experimental and currently disabled.")

    else:
        raise HTTPException(
            status_code=501, detail=f"Adapter for platform {resource_info.platform.value.name} is not implemented."
        )


def get_catalog_adapter(uri: str, request: Request) -> CatalogProvider:
    """
    FastAPI Dependency to parse a URI string and return the corresponding initialized catalog-level adapter.
    """

    try:
        resource_info = resolve_resource(uri)
    except Exception as err:
        raise HTTPException(status_code=400, detail=f"Failed to resolve URN '{uri}': {err}") from err

    if not resource_info or not resource_info.platform:
        raise HTTPException(status_code=400, detail=f"Resource {uri} is not supported or malformed.")

    if resource_info.platform == Platform.SOCRATA:
        from fairproxy_api.adapters.socrata import SocrataCatalogAdapter

        if not resource_info.host:
            raise HTTPException(status_code=400, detail=f"No host found in URI '{uri}'.")
        server = get_socrata_server(resource_info.host)
        return SocrataCatalogAdapter(server)

    elif resource_info.platform == Platform.NADA:
        from fairproxy_api.adapters.nada import NadaCatalogAdapter

        if not resource_info.host:
            raise HTTPException(status_code=400, detail=f"No host found in URI '{uri}'.")
        server = get_nada_server(resource_info.host)
        return NadaCatalogAdapter(server)

    elif resource_info.platform == Platform.DATAVERSE:
        from fairproxy_api.adapters.dataverse import DataverseCatalogAdapter

        if not resource_info.host:
            raise HTTPException(status_code=400, detail=f"No host found in URI '{uri}'.")
        api_key = request.headers.get("x-dataverse-key") or None
        server = get_dataverse_server(resource_info.host, api_key=api_key)
        return DataverseCatalogAdapter(server)

    elif resource_info.platform == Platform.MTNARDS:
        raise HTTPException(
            status_code=501,
            detail="MTNA RDS catalog integration is experimental and currently disabled.",
        )

    elif resource_info.platform == Platform.USCENSUS:
        raise HTTPException(
            status_code=501,
            detail="US Census catalog integration is experimental and currently disabled.",
        )

    else:
        raise HTTPException(
            status_code=501,
            detail=(f"Catalog adapter for platform {resource_info.platform.value.name} is not implemented."),
        )
