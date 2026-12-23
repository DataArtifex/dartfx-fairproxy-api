"""Native IHSN NADA endpoints."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from dartfx.dcat import serialize_dcat_graph
from fairproxy_api.adapters.nada import (
    NadaAdapter,
    NadaCatalogAdapter,
    build_truncation_headers,
    search_nada_catalog,
)
from fairproxy_api.dependencies import get_nada_server
from fairproxy_api.health import authorize_host_probe, get_health_service, health_json_response
from fairproxy_api.utils import get_rdf_format
from fairproxy_api.validation import (
    ValidationFormat,
    ValidationMinSeverity,
    ValidationMode,
    run_adapter_validation,
    run_multi_adapter_validation,
)

router = APIRouter(prefix="/nada", tags=["IHSN NADA Native"])


def get_nada_adapter(host: str, idno: str) -> NadaAdapter:
    server = get_nada_server(host)
    return NadaAdapter(server, idno)


@router.get("/{host}/search")
async def search_catalog(
    host: str,
    request: Request,
    q: str | None = None,
    country: str | None = None,
    from_year: int | None = None,
    to_year: int | None = None,
    collection: str | None = None,
    dtype: str | None = None,
    item_type: Annotated[str | None, Query(alias="type")] = None,
    ps: int = 15,
    page: int = 1,
    sort_by: str | None = None,
    sort_order: str | None = None,
    output: Annotated[
        str,
        Query(description="Output mode: 'native' (NADA Search JSON) or 'cdif' (CDIF 2.0 Discovery)."),
    ] = "native",
) -> Response:
    """Search an IHSN NADA catalog, optionally formatted as CDIF 2.0 Discovery."""
    server = get_nada_server(host)
    rdf_format, mimetype = get_rdf_format(request)
    content = search_nada_catalog(
        server=server,
        q=q,
        country=country,
        from_year=from_year,
        to_year=to_year,
        collection=collection,
        dtype=dtype,
        resource_type=item_type,
        ps=ps,
        page=page,
        sort_by=sort_by,
        sort_order=sort_order,
        output=output,
        rdf_format=rdf_format,
    )
    media_type = "application/json" if output.strip().lower() == "native" else mimetype
    return Response(content=content, media_type=media_type)


@router.get("/{host}/collections")
async def list_collections(host: str) -> Response:
    """List collections configured on a NADA repository."""
    server = get_nada_server(host)
    try:
        collections = server.get_collections()
    except Exception as err:
        raise HTTPException(status_code=502, detail=f"Failed retrieving NADA collections: {err}") from err
    return Response(content=json.dumps(collections, default=str), media_type="application/json")


@router.get("/{host}/dcat")
async def get_catalog_dcat(
    host: str,
    request: Request,
    profile: Annotated[
        str,
        Query(description="DCAT application profile: 'ap-hvd' (default, DCAT-AP HVD), 'ap', 'us', or 'w3c'."),
    ] = "ap-hvd",
) -> Response:
    """W3C DCAT catalog-level metadata for a NADA repository."""
    server = get_nada_server(host)
    catalog_adapter = NadaCatalogAdapter(server)
    graph = await catalog_adapter.get_dcat_graph(profile=profile)
    rdf_format, mimetype = get_rdf_format(request)
    return Response(content=serialize_dcat_graph(graph, rdf_format), media_type=mimetype)


@router.get("/{host}/healthz")
async def get_host_healthz(host: str, request: Request, refresh: bool = False, force: bool = False) -> JSONResponse:
    """Fast liveness check for an IHSN NADA server (200 when healthy/warn, 503 on fail)."""
    allow_live = authorize_host_probe(request, host, refresh=refresh, force=force)
    report = await get_health_service().check_server(
        platform="nada",
        host=host,
        server_id=host,
        level="liveness",
        refresh=refresh,
        force=force,
        allow_live=allow_live,
    )
    return health_json_response(report, is_liveness=True)


@router.get("/{host}/health")
async def get_host_health(
    host: str, request: Request, refresh: bool = False, force: bool = False, strict_http: bool = False
) -> JSONResponse:
    """Harmonized health report for an IHSN NADA server."""
    allow_live = authorize_host_probe(request, host, refresh=refresh, force=force)
    report = await get_health_service().check_server(
        platform="nada", host=host, server_id=host, level="health", refresh=refresh, force=force, allow_live=allow_live
    )
    return health_json_response(report, strict_http=strict_http)


@router.get("/{host}/status")
async def get_host_status(
    host: str, request: Request, refresh: bool = False, force: bool = False, strict_http: bool = False
) -> JSONResponse:
    """Detailed operational status report for an IHSN NADA server."""
    allow_live = authorize_host_probe(request, host, refresh=refresh, force=force)
    report = await get_health_service().check_server(
        platform="nada", host=host, server_id=host, level="status", refresh=refresh, force=force, allow_live=allow_live
    )
    return health_json_response(report, strict_http=strict_http)


# --- Validation endpoints (declared before greedy study/path routes) ---


@router.get("/{host}/{idno:path}/ddi/cdif/validate")
async def validate_ddi_cdif(
    host: str,
    idno: str,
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
    """Validate DDI-CDI metadata for a NADA study."""
    extra: dict[str, Any] = {"use_skos": use_skos}
    if files is not None:
        extra["files"] = files
    if strict_limit:
        extra["strict_limit"] = strict_limit
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/ddi/codebook/validate")
async def validate_ddi_codebook(
    host: str,
    idno: str,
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
    """Validate DDI Codebook XML metadata for a NADA study."""
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/ddi/lifecycle/validate")
async def validate_ddi_lifecycle(
    host: str,
    idno: str,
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
    """Validate DDI-Lifecycle metadata for a NADA study."""
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/cdif/discovery/validate")
async def validate_cdif_discovery(
    host: str,
    idno: str,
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
    """Validate CDIF 2.0 Discovery profile metadata for a NADA study."""
    extra: dict[str, Any] = {"files": files} if files is not None else {}
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/cdif/data_description/validate")
async def validate_cdif_data_description(
    host: str,
    idno: str,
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
    """Validate CDIF 2.0 Data Description profile metadata for a NADA study."""
    extra: dict[str, Any] = {"files": files} if files is not None else {}
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/cdif/{profile}/validate")
async def validate_cdif_profile(
    host: str,
    idno: str,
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
    """Validate CDIF 2.0 profile metadata for a NADA study."""
    extra: dict[str, Any] = {"files": files} if files is not None else {}
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/cdif/validate")
async def validate_cdif_unified(
    host: str,
    idno: str,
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
    """Validate unified CDIF 2.0 metadata for a NADA study."""
    extra: dict[str, Any] = {}
    if files is not None:
        extra["files"] = files
    if profiles is not None:
        extra["profiles"] = [profiles]
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/croissant/validate")
async def validate_croissant_endpoint(
    host: str,
    idno: str,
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
    """Validate MLCommons Croissant metadata for a NADA study."""
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/dcat/validate")
async def validate_dcat_endpoint(
    host: str,
    idno: str,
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
    """Validate W3C DCAT metadata for a NADA study."""
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/fairschema/validate")
async def validate_fairschema_endpoint(
    host: str,
    idno: str,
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
    """Validate FAIRSchema JSON metadata for a NADA study."""
    extra: dict[str, Any] = {"file_id": file_id} if file_id is not None else {}
    return await run_adapter_validation(
        adapter=get_nada_adapter(host, idno),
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


@router.get("/{host}/{idno:path}/validate")
async def validate_nada_multi(
    host: str,
    idno: str,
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
    """Validate a NADA study across multiple standards concurrently."""
    return await run_multi_adapter_validation(
        adapter=get_nada_adapter(host, idno),
        subject=f"nada://{host}/{idno}",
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


# NOTE: /{host}/{idno:path}/ddi/cdif MUST be declared before /{host}/{idno:path}/cdif
@router.get("/{host}/{idno:path}/ddi/cdif")
async def get_ddi_cdif(
    host: str,
    idno: str,
    request: Request,
    use_skos: bool = True,
    files: str | None = None,
    include_variables: bool = True,
    max_variables: int | None = None,
    strict_limit: bool = False,
) -> Response:
    """DDI-CDI metadata following the DDI profile recommended by CDIF (converted from DDI-Codebook)."""
    adapter = get_nada_adapter(host, idno)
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


@router.get("/{host}/{idno:path}/ddi/json")
async def get_ddi_json(host: str, idno: str) -> Response:
    """NADA proprietary DDI/Metadata JSON (``/api/catalog/json/{idno}``) for this study."""
    adapter = get_nada_adapter(host, idno)
    ddi_json = await adapter.get_ddi_json()
    return Response(content=json.dumps(ddi_json, default=str), media_type="application/json")


@router.get("/{host}/{idno:path}/ddi/codebook")
async def get_ddi_codebook(
    host: str,
    idno: str,
    pretty: bool = False,
    codebook_version: str = "2.6",
    include_variables: bool = True,
    max_variables: int | None = None,
    source: Annotated[
        Literal["xml", "json", "auto"],
        Query(
            description=(
                "Metadata source: 'json' (default, synthesized from NADA JSON), "
                "'xml' (official NADA server XML), or 'auto' (upstream XML with JSON synthesis fallback)."
            )
        ),
    ] = "json",
) -> Response:
    """DDI-Codebook XML metadata for this NADA study."""
    adapter = get_nada_adapter(host, idno)
    xml_content = await adapter.get_ddi_codebook_xml(
        pretty=pretty,
        codebook_version=codebook_version,
        include_variables=include_variables,
        max_variables=max_variables,
        source=source,
    )
    return Response(content=xml_content, media_type="application/xml")


@router.get("/{host}/{idno:path}/ddi/lifecycle")
async def get_ddi_lifecycle(
    host: str,
    idno: str,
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
    """DDI-Lifecycle metadata for this NADA study (4.0 JSON/XML or 3.3 multi-namespace XML)."""
    adapter = get_nada_adapter(host, idno)
    content, media_type = await adapter.get_ddi_lifecycle(
        version=version,
        packaging=packaging,
        include_variables=include_variables,
        max_variables=max_variables,
        output_format=output_format,
    )
    return Response(content=content, media_type=media_type)


@router.get("/{host}/{idno:path}/cdif/discovery")
async def get_cdif_discovery(
    host: str,
    idno: str,
    request: Request,
    include_variables: bool = True,
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """CDIF 2.0 Discovery profile metadata for this NADA study."""
    adapter = get_nada_adapter(host, idno)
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


@router.get("/{host}/{idno:path}/cdif/data_description")
async def get_cdif_data_description(
    host: str,
    idno: str,
    request: Request,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """CDIF 2.0 Data Description profile metadata for this NADA study."""
    adapter = get_nada_adapter(host, idno)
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


@router.get("/{host}/{idno:path}/cdif/{profile}")
async def get_cdif_profile(
    host: str,
    idno: str,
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
    adapter = get_nada_adapter(host, idno)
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


@router.get("/{host}/{idno:path}/cdif")
async def get_cdif(
    host: str,
    idno: str,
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
    adapter = get_nada_adapter(host, idno)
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


@router.get("/{host}/{idno:path}/croissant")
async def get_croissant(
    host: str,
    idno: str,
    request: Request,
    source: Annotated[
        str,
        Query(description="Metadata source: 'ddi' (default, via dartfx-crosswalk), 'native', or 'auto'."),
    ] = "ddi",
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
    """MLCommons Croissant metadata for this NADA study."""
    rdf_format, mimetype = get_rdf_format(request)
    if rdf_format not in ["json", "json-ld"]:
        raise HTTPException(
            status_code=501,
            detail=f"Serialization format '{rdf_format}' not supported for Croissant. Only JSON-LD is available.",
        )
    adapter = get_nada_adapter(host, idno)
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


@router.get("/{host}/{idno:path}/dcat")
async def get_dcat(
    host: str,
    idno: str,
    request: Request,
    profile: Annotated[
        str,
        Query(description="DCAT application profile: 'ap-hvd' (default, DCAT-AP HVD), 'ap', 'us', or 'w3c'."),
    ] = "ap-hvd",
) -> Response:
    """W3C DCAT metadata for this NADA study."""
    adapter = get_nada_adapter(host, idno)
    graph = await adapter.get_dcat_graph(profile=profile)
    rdf_format, mimetype = get_rdf_format(request)
    return Response(content=serialize_dcat_graph(graph, rdf_format), media_type=mimetype)


@router.get("/{host}/{idno:path}/fairschema")
async def get_fairschema(
    host: str,
    idno: str,
    file_id: Annotated[
        str | None,
        Query(description="Optional data file identifier (for multi-file studies)."),
    ] = None,
    include_variables: bool = True,
    max_variables: int | None = None,
) -> Response:
    """FAIRSchema JSON metadata (DataSchema / FileSchema) for this NADA study."""
    adapter = get_nada_adapter(host, idno)
    fairschema_dict = await adapter.get_fairschema(
        file_id=file_id,
        include_variables=include_variables,
        max_variables=max_variables,
    )
    return Response(content=json.dumps(fairschema_dict, default=str), media_type="application/json")


@router.get("/{host}/{idno:path}/fair-concepts")
async def get_fair_metadata(host: str, idno: str) -> Response:
    """Resolved FAIR metadata concepts for this NADA study."""
    adapter = get_nada_adapter(host, idno)
    fair_meta = await adapter.get_fair_metadata()
    return Response(content=json.dumps(fair_meta, default=str), media_type="application/json")


@router.get("/{host}/{idno:path}/markdown")
async def get_markdown(host: str, idno: str, sections: str | None = None) -> Response:
    """Markdown-formatted description of this NADA study."""
    adapter = get_nada_adapter(host, idno)
    section_list = [s.strip() for s in sections.split(",") if s.strip()] if sections else None
    md_content = await adapter.get_markdown(sections=section_list)
    return Response(content=md_content, media_type="text/markdown")


@router.get("/{host}/{idno:path}/syntax/{environment}")
async def get_syntax(host: str, idno: str, environment: str) -> Response:
    """Client code snippet to access this NADA study."""
    adapter = get_nada_adapter(host, idno)
    code = await adapter.get_code_snippet(environment)
    return Response(content=code, media_type="text/plain")


@router.get("/{host}/{idno:path}/native")
async def get_native(host: str, idno: str, include_variables: bool = True) -> Response:
    """NADA-native study JSON metadata."""
    adapter = get_nada_adapter(host, idno)
    native_data = await adapter.get_native_data(include_variables=include_variables)
    return Response(content=json.dumps(native_data, default=str), media_type="application/json")


@router.get("/{host}/{idno:path}/resources")
async def get_resources(host: str, idno: str) -> Response:
    """External resources (questionnaires, reports, documentation) for this NADA study."""
    adapter = get_nada_adapter(host, idno)
    resources = await adapter.get_resources()
    return Response(content=json.dumps(resources, default=str), media_type="application/json")


@router.get("/{host}/{idno:path}/schema")
async def get_schema_org(host: str, idno: str) -> Response:
    """Schema.org JSON-LD extracted from the NADA study landing page."""
    adapter = get_nada_adapter(host, idno)
    schema = await adapter.get_schema_org()
    return Response(content=json.dumps(schema, default=str), media_type="application/ld+json")


@router.get("/{host}/{idno:path}/files")
async def get_data_files(host: str, idno: str) -> Response:
    """Data files documented for this NADA study."""
    adapter = get_nada_adapter(host, idno)
    files_list = await adapter.get_data_files()
    return Response(content=json.dumps(files_list, default=str), media_type="application/json")


@router.get("/{host}/{idno:path}/variables")
async def get_variables(host: str, idno: str, file_id: str | None = None) -> Response:
    """Variables documented for this NADA study (optionally filtered by ``file_id``)."""
    adapter = get_nada_adapter(host, idno)
    vars_list = await adapter.get_variables(file_id=file_id)
    return Response(content=json.dumps(vars_list, default=str), media_type="application/json")
