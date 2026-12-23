"""Native Dataverse endpoints with optional X-Dataverse-key header forwarding."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from dartfx.dcat import serialize_dcat_graph
from fairproxy_api.adapters.dataverse import (
    DataverseAdapter,
    DataverseCatalogAdapter,
    build_truncation_headers,
    search_dataverse_catalog,
)
from fairproxy_api.dependencies import get_dataverse_server
from fairproxy_api.health import authorize_host_probe, get_health_service, health_json_response
from fairproxy_api.utils import get_rdf_format
from fairproxy_api.validation import (
    ValidationFormat,
    ValidationMinSeverity,
    ValidationMode,
    run_adapter_validation,
    run_multi_adapter_validation,
)

router = APIRouter(prefix="/dataverse", tags=["Dataverse Native"])


def _get_api_key(request: Request) -> str | None:
    key = request.headers.get("x-dataverse-key")
    return key.strip() if key and key.strip() else None


def get_dataverse_adapter(host: str, pid: str, request: Request) -> DataverseAdapter:
    server = get_dataverse_server(host, api_key=_get_api_key(request))
    return DataverseAdapter(server, pid)


# --- Catalog-level endpoints ---


@router.get("/{host}/search")
async def search_catalog(
    host: str,
    request: Request,
    q: str | None = None,
    item_type: Annotated[str | None, Query(alias="type")] = None,
    subtree: str | None = None,
    sort: str | None = None,
    order: str | None = None,
    per_page: int = 15,
    start: int = 0,
    fq: Annotated[list[str] | None, Query()] = None,
    output: Annotated[
        str,
        Query(description="Output mode: 'native' (Dataverse Search JSON) or 'cdif' (CDIF 2.0 Discovery)."),
    ] = "native",
) -> Response:
    """Search a Dataverse catalog, optionally formatted as CDIF 2.0 Discovery."""
    server = get_dataverse_server(host, api_key=_get_api_key(request))
    rdf_format, mimetype = get_rdf_format(request)
    content = search_dataverse_catalog(
        server=server,
        q=q,
        resource_type=item_type,
        subtree=subtree,
        sort=sort,
        order=order,
        per_page=per_page,
        start=start,
        fq=fq,
        output=output,
        rdf_format=rdf_format,
    )
    media_type = "application/json" if output.strip().lower() == "native" else mimetype
    return Response(content=content, media_type=media_type)


@router.get("/{host}/dcat")
async def get_catalog_dcat(
    host: str,
    request: Request,
    profile: Annotated[
        str,
        Query(description="DCAT application profile: 'ap-hvd' (default, DCAT-AP HVD), 'ap', 'us', or 'w3c'."),
    ] = "ap-hvd",
) -> Response:
    """W3C DCAT catalog-level metadata for a Dataverse repository."""
    server = get_dataverse_server(host, api_key=_get_api_key(request))
    catalog_adapter = DataverseCatalogAdapter(server)
    graph = await catalog_adapter.get_dcat_graph(profile=profile)
    rdf_format, mimetype = get_rdf_format(request)
    return Response(content=serialize_dcat_graph(graph, rdf_format), media_type=mimetype)


@router.get("/{host}/info")
async def get_server_info(host: str, request: Request) -> Response:
    """Retrieve Dataverse server version and available export formats."""
    server = get_dataverse_server(host, api_key=_get_api_key(request))
    try:
        version_info = server.get_info_version()
    except Exception as err:
        raise HTTPException(status_code=502, detail=f"Failed retrieving Dataverse info: {err}") from err
    export_formats: Any = None
    try:
        export_formats = server.get_info_export_formats()
    except Exception:
        export_formats = None
    payload = {"host": host, "version": version_info, "export_formats": export_formats}
    return Response(content=json.dumps(payload, default=str), media_type="application/json")


@router.get("/{host}/healthz")
async def get_host_healthz(host: str, request: Request, refresh: bool = False, force: bool = False) -> JSONResponse:
    """Fast liveness check for a Dataverse server (200 when healthy/warn, 503 on fail)."""
    allow_live = authorize_host_probe(request, host, refresh=refresh, force=force)
    report = await get_health_service().check_server(
        platform="dataverse",
        host=host,
        server_id=host,
        level="liveness",
        refresh=refresh,
        force=force,
        allow_live=allow_live,
        api_key=_get_api_key(request),
    )
    return health_json_response(report, is_liveness=True)


@router.get("/{host}/health")
async def get_host_health(
    host: str, request: Request, refresh: bool = False, force: bool = False, strict_http: bool = False
) -> JSONResponse:
    """Harmonized health report for a Dataverse server."""
    allow_live = authorize_host_probe(request, host, refresh=refresh, force=force)
    report = await get_health_service().check_server(
        platform="dataverse",
        host=host,
        server_id=host,
        level="health",
        refresh=refresh,
        force=force,
        allow_live=allow_live,
        api_key=_get_api_key(request),
    )
    return health_json_response(report, strict_http=strict_http)


@router.get("/{host}/status")
async def get_host_status(
    host: str, request: Request, refresh: bool = False, force: bool = False, strict_http: bool = False
) -> JSONResponse:
    """Detailed operational status report for a Dataverse server."""
    allow_live = authorize_host_probe(request, host, refresh=refresh, force=force)
    report = await get_health_service().check_server(
        platform="dataverse",
        host=host,
        server_id=host,
        level="status",
        refresh=refresh,
        force=force,
        allow_live=allow_live,
        api_key=_get_api_key(request),
    )
    return health_json_response(report, strict_http=strict_http)


@router.get("/{host}/collections/{alias}")
async def get_collection(host: str, alias: str, request: Request) -> Response:
    """Retrieve metadata and contents for a Dataverse collection (e.g. ':root')."""
    server = get_dataverse_server(host, api_key=_get_api_key(request))
    try:
        collection = server.get_dataverse(alias)
        contents = server.get_dataverse_contents(alias)
    except Exception as err:
        raise HTTPException(status_code=502, detail=f"Failed retrieving Dataverse collection '{alias}': {err}") from err
    payload = {"collection": collection, "contents": contents}
    return Response(content=json.dumps(payload, default=str), media_type="application/json")


# --- Validation endpoints (declared before greedy dataset/path routes) ---


@router.get("/{host}/{pid:path}/ddi/cdif/validate")
async def validate_ddi_cdif(
    host: str,
    pid: str,
    request: Request,
    profile: str | None = "cdif",
    strict: bool = False,
    include_profile: bool = True,
    include_shacl: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
    use_skos: bool = True,
    files: str | None = None,
    strict_limit: bool = False,
) -> Response:
    """Validate DDI-CDI metadata for a Dataverse dataset."""
    extra: dict[str, Any] = {"use_skos": use_skos}
    if files is not None:
        extra["files"] = files
    if strict_limit:
        extra["strict_limit"] = strict_limit
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="ddi-cdi",
        request=request,
        profile=profile,
        strict=strict,
        include_profile=include_profile,
        include_shacl=include_shacl,
        include_variables=include_variables,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
        extra_kwargs=extra,
    )


@router.get("/{host}/{pid:path}/ddi/codebook/validate")
async def validate_ddi_codebook(
    host: str,
    pid: str,
    request: Request,
    profile: str = "recommended",
    strict: bool = False,
    include_profile: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
    codebook_version: str = "2.6",
    source: Annotated[Literal["xml", "json", "auto"], Query()] = "xml",
) -> Response:
    """Validate DDI Codebook XML metadata for a Dataverse dataset."""
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="ddi-c",
        request=request,
        profile=profile,
        strict=strict,
        include_profile=include_profile,
        include_shacl=False,
        include_variables=include_variables,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
        extra_kwargs={"codebook_version": codebook_version, "source": source},
    )


@router.get("/{host}/{pid:path}/ddi/lifecycle/validate")
async def validate_ddi_lifecycle(
    host: str,
    pid: str,
    request: Request,
    version: str = "4.0",
    packaging: Literal["instance", "resource_package"] = "instance",
    profile: str = "recommended",
    strict: bool = False,
    include_profile: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
) -> Response:
    """Validate DDI-Lifecycle metadata for a Dataverse dataset."""
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="ddi-l",
        request=request,
        profile=profile,
        strict=strict,
        include_profile=include_profile,
        include_shacl=False,
        include_variables=include_variables,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
        extra_kwargs={"version": version, "packaging": packaging},
    )


@router.get("/{host}/{pid:path}/cdif/discovery/validate")
async def validate_cdif_discovery(
    host: str,
    pid: str,
    request: Request,
    strict: bool = False,
    include_profile: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
    files: str | None = None,
) -> Response:
    """Validate CDIF 2.0 Discovery profile metadata for a Dataverse dataset."""
    extra: dict[str, Any] = {"files": files} if files is not None else {}
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="cdif",
        request=request,
        profile="discovery",
        strict=strict,
        include_profile=include_profile,
        include_shacl=False,
        include_variables=include_variables,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
        extra_kwargs=extra,
    )


@router.get("/{host}/{pid:path}/cdif/data_description/validate")
async def validate_cdif_data_description(
    host: str,
    pid: str,
    request: Request,
    strict: bool = False,
    include_profile: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
    files: str | None = None,
) -> Response:
    """Validate CDIF 2.0 Data Description profile metadata for a Dataverse dataset."""
    extra: dict[str, Any] = {"files": files} if files is not None else {}
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="cdif",
        request=request,
        profile="data_description",
        strict=strict,
        include_profile=include_profile,
        include_shacl=False,
        include_variables=True,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
        extra_kwargs=extra,
    )


@router.get("/{host}/{pid:path}/cdif/{profile}/validate")
async def validate_cdif_profile(
    host: str,
    pid: str,
    profile: str,
    request: Request,
    strict: bool = False,
    include_profile: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
    files: str | None = None,
) -> Response:
    """Validate CDIF 2.0 profile metadata for a Dataverse dataset."""
    extra: dict[str, Any] = {"files": files} if files is not None else {}
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="cdif",
        request=request,
        profile=profile,
        strict=strict,
        include_profile=include_profile,
        include_shacl=False,
        include_variables=include_variables,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
        extra_kwargs=extra,
    )


@router.get("/{host}/{pid:path}/cdif/validate")
async def validate_cdif_unified(
    host: str,
    pid: str,
    request: Request,
    profiles: str | None = None,
    strict: bool = False,
    include_profile: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
    files: str | None = None,
) -> Response:
    """Validate unified CDIF 2.0 metadata for a Dataverse dataset."""
    extra: dict[str, Any] = {}
    if files is not None:
        extra["files"] = files
    if profiles is not None:
        extra["profiles"] = [profiles]
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="cdif",
        request=request,
        profile=None,
        strict=strict,
        include_profile=include_profile,
        include_shacl=False,
        include_variables=include_variables,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
        extra_kwargs=extra,
    )


@router.get("/{host}/{pid:path}/croissant/validate")
async def validate_croissant_endpoint(
    host: str,
    pid: str,
    request: Request,
    profile: str | None = None,
    strict: bool = False,
    include_profile: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
    croissant_version: str = "1.1",
) -> Response:
    """Validate MLCommons Croissant metadata for a Dataverse dataset."""
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="croissant",
        request=request,
        profile=profile,
        strict=strict,
        include_profile=include_profile,
        include_shacl=False,
        include_variables=include_variables,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
        extra_kwargs={"croissant_version": croissant_version},
    )


@router.get("/{host}/{pid:path}/dcat/validate")
async def validate_dcat_endpoint(
    host: str,
    pid: str,
    request: Request,
    profile: str = "ap-hvd",
    strict: bool = False,
    include_profile: bool = True,
    include_shacl: bool = True,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
) -> Response:
    """Validate W3C DCAT metadata for a Dataverse dataset."""
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="dcat",
        request=request,
        profile=profile,
        strict=strict,
        include_profile=include_profile,
        include_shacl=include_shacl,
        include_variables=False,
        max_variables=None,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
    )


@router.get("/{host}/{pid:path}/fairschema/validate")
async def validate_fairschema_endpoint(
    host: str,
    pid: str,
    request: Request,
    profile: str = "recommended",
    strict: bool = False,
    include_profile: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
    file_id: str | None = None,
) -> Response:
    """Validate FAIRSchema JSON metadata for a Dataverse dataset."""
    extra: dict[str, Any] = {"file_id": file_id} if file_id is not None else {}
    return await run_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        spec="fairschema",
        request=request,
        profile=profile,
        strict=strict,
        include_profile=include_profile,
        include_shacl=False,
        include_variables=include_variables,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
        extra_kwargs=extra,
    )


@router.get("/{host}/{pid:path}/validate")
async def validate_dataverse_multi(
    host: str,
    pid: str,
    request: Request,
    specs: str | None = None,
    strict: bool = False,
    include_profile: bool = True,
    include_shacl: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
) -> Response:
    """Validate a Dataverse dataset across multiple standards concurrently."""
    return await run_multi_adapter_validation(
        adapter=get_dataverse_adapter(host, pid, request),
        subject=f"dataverse://{host}/{pid}",
        specs=specs,
        request=request,
        strict=strict,
        include_profile=include_profile,
        include_shacl=include_shacl,
        include_variables=include_variables,
        max_variables=max_variables,
        max_issues=max_issues,
        level=level,
        force=force,
        mode=mode,
        fmt=fmt,
    )


# --- Dataset metadata endpoints ---
# NOTE: /{host}/{pid:path}/ddi/cdif MUST be declared before /{host}/{pid:path}/cdif


@router.get("/{host}/{pid:path}/ddi/cdif")
async def get_ddi_cdif(
    host: str,
    pid: str,
    request: Request,
    use_skos: bool = True,
    files: str | None = None,
    include_variables: bool = True,
    max_variables: int | None = None,
    strict_limit: bool = False,
) -> Response:
    """DDI-CDI metadata following the DDI profile recommended by CDIF (converted from DDI-Codebook)."""
    adapter = get_dataverse_adapter(host, pid, request)
    graph = await adapter.get_ddi_cdif_graph(
        use_skos=use_skos,
        files=files,
        max_variables=max_variables,
        strict_limit=strict_limit,
        include_variables=include_variables,
    )
    rdf_format, mimetype = get_rdf_format(request)
    headers = build_truncation_headers(adapter.last_allocation_stats)
    return Response(content=graph.serialize(format=rdf_format, indent=4), media_type=mimetype, headers=headers)


@router.get("/{host}/{pid:path}/ddi/codebook")
async def get_ddi_codebook(
    host: str,
    pid: str,
    request: Request,
    pretty: bool = False,
    codebook_version: str = "2.6",
    include_variables: bool = True,
    max_variables: int | None = None,
    source: Annotated[
        Literal["xml", "json", "auto"],
        Query(
            description=(
                "Metadata source: 'xml' (default, official Dataverse DDI export), "
                "'json' (synthesized from Dataverse JSON), or 'auto' (XML with JSON fallback)."
            )
        ),
    ] = "xml",
) -> Response:
    """DDI-Codebook XML metadata for this Dataverse dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    xml_content = await adapter.get_ddi_codebook_xml(
        pretty=pretty,
        codebook_version=codebook_version,
        include_variables=include_variables,
        max_variables=max_variables,
        source=source,
    )
    return Response(content=xml_content, media_type="application/xml")


@router.get("/{host}/{pid:path}/ddi/lifecycle")
async def get_ddi_lifecycle(
    host: str,
    pid: str,
    request: Request,
    version: Annotated[
        str,
        Query(description="DDI-Lifecycle version: '4.0' (default, JSON) or '3.3' (multi-namespace XML)."),
    ] = "4.0",
    packaging: Annotated[
        Literal["instance", "resource_package"],
        Query(
            description="DDI-Lifecycle packaging: 'instance' (DDIInstance + StudyUnit, default) or 'resource_package'."
        ),
    ] = "instance",
    include_variables: bool = True,
    max_variables: int | None = None,
    output_format: Annotated[
        Literal["json", "xml"] | None,
        Query(
            alias="format",
            description="Serialization format: 'json' (default for 4.0) or 'xml' (4.0 COGS XML or 3.3 XML).",
        ),
    ] = None,
) -> Response:
    """DDI-Lifecycle metadata for this Dataverse dataset (4.0 JSON/XML or 3.3 multi-namespace XML)."""
    adapter = get_dataverse_adapter(host, pid, request)
    content, media_type = await adapter.get_ddi_lifecycle(
        version=version,
        packaging=packaging,
        include_variables=include_variables,
        max_variables=max_variables,
        output_format=output_format,
    )
    return Response(content=content, media_type=media_type)


@router.get("/{host}/{pid:path}/cdif/discovery")
async def get_cdif_discovery(
    host: str,
    pid: str,
    request: Request,
    include_variables: bool = True,
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """CDIF 2.0 Discovery profile metadata for this Dataverse dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    rdf_format, mimetype = get_rdf_format(request)
    content = await adapter.get_cdif(
        profiles=["discovery"],
        rdf_format=rdf_format,
        include_variables=include_variables,
        files=files,
        max_variables=max_variables,
    )
    headers = build_truncation_headers(adapter.last_allocation_stats)
    return Response(content=content, media_type=mimetype, headers=headers)


@router.get("/{host}/{pid:path}/cdif/data_description")
async def get_cdif_data_description(
    host: str,
    pid: str,
    request: Request,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """CDIF 2.0 Data Description profile metadata for this Dataverse dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    rdf_format, mimetype = get_rdf_format(request)
    content = await adapter.get_cdif(
        profiles=["data_description"],
        rdf_format=rdf_format,
        include_stats=include_stats,
        include_codes=include_codes,
        max_codes=max_codes,
        files=files,
        max_variables=max_variables,
    )
    headers = build_truncation_headers(adapter.last_allocation_stats)
    return Response(content=content, media_type=mimetype, headers=headers)


@router.get("/{host}/{pid:path}/cdif/{profile}")
async def get_cdif_profile(
    host: str,
    pid: str,
    profile: str,
    request: Request,
    include_variables: bool = True,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """CDIF 2.0 metadata for a specific profile."""
    adapter = get_dataverse_adapter(host, pid, request)
    rdf_format, mimetype = get_rdf_format(request)
    content = await adapter.get_cdif(
        profiles=[profile],
        rdf_format=rdf_format,
        include_variables=include_variables,
        include_stats=include_stats,
        include_codes=include_codes,
        max_codes=max_codes,
        files=files,
        max_variables=max_variables,
    )
    headers = build_truncation_headers(adapter.last_allocation_stats)
    return Response(content=content, media_type=mimetype, headers=headers)


@router.get("/{host}/{pid:path}/cdif")
async def get_cdif(
    host: str,
    pid: str,
    request: Request,
    profiles: str | None = None,
    include_variables: bool = True,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """Unified CDIF 2.0 metadata combining one, multiple, or all applicable profiles."""
    adapter = get_dataverse_adapter(host, pid, request)
    rdf_format, mimetype = get_rdf_format(request)
    profile_list = [profiles] if profiles else None
    content = await adapter.get_cdif(
        profiles=profile_list,
        rdf_format=rdf_format,
        include_variables=include_variables,
        include_stats=include_stats,
        include_codes=include_codes,
        max_codes=max_codes,
        files=files,
        max_variables=max_variables,
    )
    headers = build_truncation_headers(adapter.last_allocation_stats)
    return Response(content=content, media_type=mimetype, headers=headers)


@router.get("/{host}/{pid:path}/croissant")
async def get_croissant(
    host: str,
    pid: str,
    request: Request,
    source: Annotated[
        str,
        Query(description="Metadata source: 'crosswalk' (default), 'ddi', 'native', or 'auto'."),
    ] = "crosswalk",
    include_codes: bool = True,
    max_codes: int = 100,
    files: str | None = None,
    include_variables: bool = True,
    max_variables: int | None = None,
    croissant_version: Annotated[
        str,
        Query(description="MLCommons Croissant specification version: '1.1' (default) or '1.0'."),
    ] = "1.1",
) -> Response:
    """MLCommons Croissant metadata for this Dataverse dataset."""
    rdf_format, mimetype = get_rdf_format(request)
    if rdf_format not in ["json", "json-ld"]:
        raise HTTPException(
            status_code=501,
            detail=f"Serialization format '{rdf_format}' not supported for Croissant. Only JSON-LD is available.",
        )
    adapter = get_dataverse_adapter(host, pid, request)
    croissant_dict = await adapter.get_croissant(
        source=source,
        include_codes=include_codes,
        max_codes=max_codes,
        files=files,
        max_variables=max_variables,
        croissant_version=croissant_version,
        include_variables=include_variables,
    )
    return Response(content=json.dumps(croissant_dict, default=str), media_type=mimetype)


@router.get("/{host}/{pid:path}/dcat")
async def get_dcat(
    host: str,
    pid: str,
    request: Request,
    profile: Annotated[
        str,
        Query(description="DCAT application profile: 'ap-hvd' (default, DCAT-AP HVD), 'ap', 'us', or 'w3c'."),
    ] = "ap-hvd",
) -> Response:
    """W3C DCAT metadata for this Dataverse dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    graph = await adapter.get_dcat_graph(profile=profile)
    rdf_format, mimetype = get_rdf_format(request)
    return Response(content=serialize_dcat_graph(graph, rdf_format), media_type=mimetype)


@router.get("/{host}/{pid:path}/fairschema")
async def get_fairschema(
    host: str,
    pid: str,
    request: Request,
    file_id: Annotated[
        str | None,
        Query(description="Optional data file identifier (for multi-file datasets)."),
    ] = None,
    include_variables: bool = True,
    max_variables: int | None = None,
) -> Response:
    """FAIRSchema JSON metadata (DataSchema / FileSchema) for this Dataverse dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    fairschema_dict = await adapter.get_fairschema(
        file_id=file_id,
        include_variables=include_variables,
        max_variables=max_variables,
    )
    return Response(content=json.dumps(fairschema_dict, default=str), media_type="application/json")


@router.get("/{host}/{pid:path}/fair-concepts")
async def get_fair_metadata(host: str, pid: str, request: Request) -> Response:
    """Resolved FAIR metadata concepts for this Dataverse dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    fair_meta = await adapter.get_fair_metadata()
    return Response(content=json.dumps(fair_meta, default=str), media_type="application/json")


@router.get("/{host}/{pid:path}/markdown")
async def get_markdown(host: str, pid: str, request: Request, sections: str | None = None) -> Response:
    """Markdown-formatted description of this Dataverse dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    section_list = [s.strip() for s in sections.split(",") if s.strip()] if sections else None
    md_content = await adapter.get_markdown(sections=section_list)
    return Response(content=md_content, media_type="text/markdown")


@router.get("/{host}/{pid:path}/syntax/{environment}")
async def get_syntax(host: str, pid: str, environment: str, request: Request) -> Response:
    """Client code snippet for accessing this Dataverse dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    snippet = await adapter.get_code_snippet(environment)
    return Response(content=snippet, media_type="text/plain; charset=utf-8")


@router.get("/{host}/{pid:path}/files")
async def get_files(host: str, pid: str, request: Request) -> Response:
    """Data files associated with this Dataverse dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    files = await adapter.get_files()
    return Response(content=json.dumps(files, default=str), media_type="application/json")


@router.get("/{host}/{pid:path}/variables")
async def get_variables(host: str, pid: str, request: Request, file_id: str | None = None) -> Response:
    """Variables extracted from Dataverse DDI-Codebook XML for tabular files."""
    adapter = get_dataverse_adapter(host, pid, request)
    variables = await adapter.get_variables(file_id=file_id)
    return Response(content=json.dumps(variables, default=str), media_type="application/json")


@router.get("/{host}/{pid:path}/schema-org")
async def get_schema_org(host: str, pid: str, request: Request) -> Response:
    """Dataverse native Schema.org JSON-LD export for this dataset."""
    adapter = get_dataverse_adapter(host, pid, request)
    schema = await adapter.get_schema_org()
    return Response(content=json.dumps(schema, default=str), media_type="application/ld+json")


@router.get("/{host}/{pid:path}/export/{exporter}")
async def get_export(host: str, pid: str, exporter: str, request: Request) -> Response:
    """Pass-through to Dataverse's native ``/api/datasets/export/?exporter=...`` endpoint."""
    adapter = get_dataverse_adapter(host, pid, request)
    raw = await adapter.get_export(exporter)
    stripped = raw.lstrip()
    if stripped.startswith("<"):
        media_type = "application/xml"
    elif stripped.startswith(("{", "[")):
        media_type = "application/json"
    else:
        media_type = "text/plain; charset=utf-8"
    return Response(content=raw, media_type=media_type)


@router.get("/{host}/{pid:path}/native")
async def get_native(host: str, pid: str, request: Request, include_variables: bool = True) -> Response:
    """Native Dataverse dataset JSON (optionally enriched with parsed DDI variables)."""
    adapter = get_dataverse_adapter(host, pid, request)
    data = await adapter.get_native_data(include_variables=include_variables)
    return Response(content=json.dumps(data, default=str), media_type="application/json")


@router.get("/{host}/{pid:path}")
async def get_dataset_default(host: str, pid: str, request: Request, include_variables: bool = True) -> Response:
    """Native Dataverse dataset JSON (default dataset endpoint)."""
    adapter = get_dataverse_adapter(host, pid, request)
    data = await adapter.get_native_data(include_variables=include_variables)
    return Response(content=json.dumps(data, default=str), media_type="application/json")
