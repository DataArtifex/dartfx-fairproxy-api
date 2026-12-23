import json
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from dartfx.dcat import serialize_dcat_graph
from fairproxy_api.adapters.socrata import (
    SocrataAdapter,
    get_socrata_server_profile,
    search_socrata_catalog,
)
from fairproxy_api.dependencies import get_socrata_server
from fairproxy_api.health import authorize_host_probe, get_health_service, health_json_response
from fairproxy_api.utils import get_rdf_format
from fairproxy_api.validation import (
    ValidationFormat,
    ValidationMinSeverity,
    ValidationMode,
    run_adapter_validation,
    run_multi_adapter_validation,
)

router = APIRouter(prefix="/socrata", tags=["Socrata Native"])


def get_socrata_adapter(host: str, dataset_id: str) -> SocrataAdapter:
    server = get_socrata_server(host)
    return SocrataAdapter(server, dataset_id)


def _build_code_options(
    limit: int = 5000,
    where: str | None = None,
    select: str | None = None,
    app_token: str | None = None,
) -> dict[str, object]:
    options: dict[str, object] = {"limit": limit}
    if where is not None:
        options["where"] = where
    if select is not None:
        options["select"] = select
    if app_token is not None:
        options["app_token"] = app_token
    return options


@router.get("/{host}/search")
async def search_catalog(
    host: str,
    request: Request,
    q: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
    order: str | None = None,
    sort_order: str | None = None,
    categories: str | None = None,
    domains: str | None = None,
    output: Annotated[
        str,
        Query(description="Output mode: 'native' (Socrata Discovery API JSON) or 'cdif' (CDIF 2.0 Discovery)."),
    ] = "native",
) -> Response:
    """Search a Socrata portal catalog via the Discovery API, optionally formatted as CDIF 2.0 Discovery."""
    server = get_socrata_server(host)
    rdf_format, mimetype = get_rdf_format(request)
    content = search_socrata_catalog(
        server=server,
        q=q,
        limit=limit,
        offset=offset,
        order=order,
        sort_order=sort_order,
        categories=categories,
        domains=domains,
        output=output,
        rdf_format=rdf_format,
    )
    media_type = "application/json" if output.strip().lower() == "native" else mimetype
    return Response(content=content, media_type=media_type)


@router.get("/{host}/profile")
async def get_server_profile(host: str) -> Response:
    """Retrieve the bundled SKOS custom-fields profile for a Socrata portal."""
    profile = get_socrata_server_profile(host)
    return Response(content=json.dumps(profile, default=str), media_type="application/json")


@router.get("/{host}/healthz")
async def get_host_healthz(host: str, request: Request, refresh: bool = False, force: bool = False) -> JSONResponse:
    """Fast liveness check for a Socrata portal (200 when healthy/warn, 503 on fail)."""
    allow_live = authorize_host_probe(request, host, refresh=refresh, force=force)
    report = await get_health_service().check_server(
        platform="socrata",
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
    """Harmonized health report for a Socrata portal."""
    allow_live = authorize_host_probe(request, host, refresh=refresh, force=force)
    report = await get_health_service().check_server(
        platform="socrata",
        host=host,
        server_id=host,
        level="health",
        refresh=refresh,
        force=force,
        allow_live=allow_live,
    )
    return health_json_response(report, strict_http=strict_http)


@router.get("/{host}/status")
async def get_host_status(
    host: str, request: Request, refresh: bool = False, force: bool = False, strict_http: bool = False
) -> JSONResponse:
    """Detailed operational status report for a Socrata portal."""
    allow_live = authorize_host_probe(request, host, refresh=refresh, force=force)
    report = await get_health_service().check_server(
        platform="socrata",
        host=host,
        server_id=host,
        level="status",
        refresh=refresh,
        force=force,
        allow_live=allow_live,
    )
    return health_json_response(report, strict_http=strict_http)


# --- Validation endpoints (declared before greedy dataset/path routes) ---


@router.get("/{host}/{dataset_id}/ddi/cdif/validate")
async def validate_ddi_cdif(
    host: str,
    dataset_id: str,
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
) -> Response:
    """Validate DDI-CDI metadata for a Socrata dataset."""
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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
        extra_kwargs={"use_skos": use_skos},
    )


@router.get("/{host}/{dataset_id}/ddi/codebook/validate")
async def validate_ddi_codebook(
    host: str,
    dataset_id: str,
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
) -> Response:
    """Validate DDI Codebook XML metadata for a Socrata dataset."""
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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
        extra_kwargs={"codebook_version": codebook_version},
    )


@router.get("/{host}/{dataset_id}/ddi/lifecycle/validate")
async def validate_ddi_lifecycle(
    host: str,
    dataset_id: str,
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
    """Validate DDI-Lifecycle metadata for a Socrata dataset."""
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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


@router.get("/{host}/{dataset_id}/cdif/discovery/validate")
async def validate_cdif_discovery(
    host: str,
    dataset_id: str,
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
) -> Response:
    """Validate CDIF 2.0 Discovery profile metadata for a Socrata dataset."""
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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
    )


@router.get("/{host}/{dataset_id}/cdif/data_description/validate")
async def validate_cdif_data_description(
    host: str,
    dataset_id: str,
    request: Request,
    strict: bool = False,
    include_profile: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: Annotated[ValidationFormat | None, Query(alias="format")] = None,
) -> Response:
    """Validate CDIF 2.0 Data Description profile metadata for a Socrata dataset."""
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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
    )


@router.get("/{host}/{dataset_id}/cdif/{profile}/validate")
async def validate_cdif_profile(
    host: str,
    dataset_id: str,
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
) -> Response:
    """Validate CDIF 2.0 profile metadata for a Socrata dataset."""
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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
    )


@router.get("/{host}/{dataset_id}/cdif/validate")
async def validate_cdif_unified(
    host: str,
    dataset_id: str,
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
) -> Response:
    """Validate unified CDIF 2.0 metadata for a Socrata dataset."""
    extra: dict[str, Any] = {"profiles": [profiles]} if profiles is not None else {}
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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


@router.get("/{host}/{dataset_id}/croissant/validate")
async def validate_croissant_endpoint(
    host: str,
    dataset_id: str,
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
    """Validate MLCommons Croissant metadata for a Socrata dataset."""
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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


@router.get("/{host}/{dataset_id}/dcat/validate")
async def validate_dcat_endpoint(
    host: str,
    dataset_id: str,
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
    """Validate W3C DCAT metadata for a Socrata dataset."""
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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


@router.get("/{host}/{dataset_id}/fairschema/validate")
async def validate_fairschema_endpoint(
    host: str,
    dataset_id: str,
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
) -> Response:
    """Validate FAIRSchema JSON metadata for a Socrata dataset."""
    return await run_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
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
    )


@router.get("/{host}/{dataset_id}/validate")
async def validate_socrata_multi(
    host: str,
    dataset_id: str,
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
    """Validate a Socrata dataset across multiple standards concurrently."""
    return await run_multi_adapter_validation(
        adapter=get_socrata_adapter(host, dataset_id),
        subject=f"socrata://{host}/{dataset_id}",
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


@router.get("/{host}/{dataset_id}/cdif/discovery")
async def get_cdif_discovery(
    host: str,
    dataset_id: str,
    request: Request,
    include_variables: bool = True,
    include_computed: bool = False,
) -> Response:
    """CDIF 2.0 Discovery profile metadata for this dataset."""
    adapter = get_socrata_adapter(host, dataset_id)
    rdf_format, mimetype = get_rdf_format(request)
    content = await adapter.get_cdif(
        profiles=["discovery"],
        rdf_format=rdf_format,
        include_variables=include_variables,
        include_computed=include_computed,
    )
    return Response(content=content, media_type=mimetype)


@router.get("/{host}/{dataset_id}/cdif/data_description")
async def get_cdif_data_description(
    host: str,
    dataset_id: str,
    request: Request,
    include_computed: bool = False,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
) -> Response:
    """CDIF 2.0 Data Description profile metadata (variables, types, keys, and statistics)."""
    adapter = get_socrata_adapter(host, dataset_id)
    rdf_format, mimetype = get_rdf_format(request)
    content = await adapter.get_cdif(
        profiles=["data_description"],
        rdf_format=rdf_format,
        include_computed=include_computed,
        include_stats=include_stats,
        include_codes=include_codes,
        max_codes=max_codes,
    )
    return Response(content=content, media_type=mimetype)


@router.get("/{host}/{dataset_id}/cdif/{profile}")
async def get_cdif_profile(
    host: str,
    dataset_id: str,
    profile: str,
    request: Request,
    include_variables: bool = True,
    include_computed: bool = False,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
) -> Response:
    """CDIF 2.0 metadata for a specific profile (e.g. discovery, data_description, data-description)."""
    adapter = get_socrata_adapter(host, dataset_id)
    rdf_format, mimetype = get_rdf_format(request)
    content = await adapter.get_cdif(
        profiles=[profile],
        rdf_format=rdf_format,
        include_variables=include_variables,
        include_computed=include_computed,
        include_stats=include_stats,
        include_codes=include_codes,
        max_codes=max_codes,
    )
    return Response(content=content, media_type=mimetype)


@router.get("/{host}/{dataset_id}/cdif")
async def get_cdif(
    host: str,
    dataset_id: str,
    request: Request,
    profiles: Annotated[
        str | None,
        Query(
            description=(
                "Comma-separated CDIF profiles to combine (e.g. 'discovery,data_description', 'all'). "
                "Defaults to all applicable profiles for the dataset."
            )
        ),
    ] = None,
    include_variables: bool = True,
    include_computed: bool = False,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
) -> Response:
    """Unified CDIF 2.0 metadata combining one, multiple, or all applicable profiles."""
    adapter = get_socrata_adapter(host, dataset_id)
    rdf_format, mimetype = get_rdf_format(request)
    profile_list = [profiles] if profiles else None
    content = await adapter.get_cdif(
        profiles=profile_list,
        rdf_format=rdf_format,
        include_variables=include_variables,
        include_computed=include_computed,
        include_stats=include_stats,
        include_codes=include_codes,
        max_codes=max_codes,
    )
    return Response(content=content, media_type=mimetype)


@router.get("/{host}/{dataset_id}/croissant")
async def get_croissant(
    host: str,
    dataset_id: str,
    request: Request,
    include_computed: bool = False,
    include_codes: bool = True,
    max_codes: int = 100,
    include_variables: bool = True,
    max_variables: int | None = None,
    croissant_version: Annotated[
        str,
        Query(description="MLCommons Croissant specification version: '1.1' (default) or '1.0'."),
    ] = "1.1",
) -> Response:
    """MLCommons Croissant metadata for this dataset."""
    rdf_format, mimetype = get_rdf_format(request)
    if rdf_format not in ["json", "json-ld"]:
        raise HTTPException(
            status_code=501,
            detail=f"Serialization format '{rdf_format}' not supported for Croissant. Only JSON-LD is available.",
        )
    adapter = get_socrata_adapter(host, dataset_id)
    croissant_dict = await adapter.get_croissant(
        include_computed=include_computed,
        include_codes=include_codes,
        max_codes=max_codes,
        croissant_version=croissant_version,
        include_variables=include_variables,
        max_variables=max_variables,
    )
    return Response(content=json.dumps(croissant_dict, default=str), media_type=mimetype)


@router.get("/{host}/{dataset_id}/dcat")
async def get_dcat(
    host: str,
    dataset_id: str,
    request: Request,
    profile: Annotated[
        str,
        Query(description="DCAT application profile: 'ap-hvd' (default, DCAT-AP HVD), 'ap', 'us', or 'w3c'."),
    ] = "ap-hvd",
) -> Response:
    """W3C DCAT metadata for this dataset (supports ap-hvd, ap, us, w3c profiles)."""
    adapter = get_socrata_adapter(host, dataset_id)
    graph = await adapter.get_dcat_graph(profile=profile)
    rdf_format, mimetype = get_rdf_format(request)

    response_data = serialize_dcat_graph(graph, rdf_format)
    return Response(content=response_data, media_type=mimetype)


@router.get("/{host}/{dataset_id}/ddi/cdif")
async def get_ddi_cdif(
    host: str,
    dataset_id: str,
    request: Request,
    use_skos: bool = True,
    include_variables: bool = True,
) -> Response:
    """DDI-CDI metadata following the DDI profile recommended by CDIF (generated via DDI Codebook)."""
    adapter = get_socrata_adapter(host, dataset_id)
    graph = await adapter.get_ddi_cdif_graph(use_skos=use_skos, include_variables=include_variables)
    rdf_format, mimetype = get_rdf_format(request)

    response_data = serialize_dcat_graph(graph, rdf_format)
    return Response(content=response_data, media_type=mimetype)


@router.get("/{host}/{dataset_id}/ddi/codebook")
async def get_ddi_codebook(
    host: str,
    dataset_id: str,
    pretty: bool = False,
    category_count_threshold: int = 500,
    codebook_version: str = "2.6",
    include_variables: bool = True,
    max_variables: int | None = None,
) -> Response:
    """DDI Codebook XML metadata for this dataset."""
    adapter = get_socrata_adapter(host, dataset_id)
    xml_content = await adapter.get_ddi_codebook_xml(
        pretty=pretty,
        category_count_threshold=category_count_threshold,
        codebook_version=codebook_version,
        include_variables=include_variables,
        max_variables=max_variables,
    )
    return Response(content=xml_content, media_type="application/xml")


@router.get("/{host}/{dataset_id}/ddi/lifecycle")
async def get_ddi_lifecycle(
    host: str,
    dataset_id: str,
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
    """DDI-Lifecycle metadata for this dataset (4.0 JSON/XML or 3.3 multi-namespace XML)."""
    adapter = get_socrata_adapter(host, dataset_id)
    content, media_type = await adapter.get_ddi_lifecycle(
        version=version,
        packaging=packaging,
        include_variables=include_variables,
        max_variables=max_variables,
        output_format=output_format,
    )
    return Response(content=content, media_type=media_type)


@router.get("/{host}/{dataset_id}/fairschema")
async def get_fairschema(
    host: str,
    dataset_id: str,
    file_id: Annotated[
        str | None,
        Query(description="Optional data file identifier."),
    ] = None,
    include_variables: bool = True,
    max_variables: int | None = None,
) -> Response:
    """FAIRSchema JSON metadata (DataSchema / FileSchema) for this dataset."""
    adapter = get_socrata_adapter(host, dataset_id)
    fairschema_dict = await adapter.get_fairschema(
        file_id=file_id,
        include_variables=include_variables,
        max_variables=max_variables,
    )
    return Response(content=json.dumps(fairschema_dict, default=str), media_type="application/json")


@router.get("/{host}/{dataset_id}/fair-concepts")
async def get_fair_metadata(host: str, dataset_id: str) -> Response:
    """Resolved SKOS FAIR custom metadata fields for this dataset."""
    adapter = get_socrata_adapter(host, dataset_id)
    fair_meta = await adapter.get_fair_metadata()
    return Response(content=json.dumps(fair_meta, default=str), media_type="application/json")


@router.get("/{host}/{dataset_id}/markdown")
async def get_markdown(
    host: str,
    dataset_id: str,
    sections: Annotated[
        str | None,
        Query(description="Optional comma-separated sections to include (e.g. 'links,variables')."),
    ] = None,
) -> Response:
    """Markdown-formatted description of this dataset."""
    adapter = get_socrata_adapter(host, dataset_id)
    section_list = [s.strip() for s in sections.split(",") if s.strip()] if sections else None
    md_content = await adapter.get_markdown(sections=section_list)
    return Response(content=md_content, media_type="text/markdown")


@router.get("/{host}/{dataset_id}/syntax/{environment}")
async def get_syntax(
    host: str,
    dataset_id: str,
    environment: str,
    limit: int = 5000,
    where: str | None = None,
    select: str | None = None,
    app_token: str | None = None,
) -> Response:
    """Code snippets to use this dataset in the specified environment's syntax."""
    adapter = get_socrata_adapter(host, dataset_id)
    options = _build_code_options(limit=limit, where=where, select=select, app_token=app_token)
    code = await adapter.get_code_snippet(environment, options=options)
    return Response(content=code, media_type="text/plain")


@router.get("/{host}/{dataset_id}/native")
async def get_native(host: str, dataset_id: str, include_variables: bool = True) -> Response:
    """Socrata native metadata for this dataset."""
    adapter = get_socrata_adapter(host, dataset_id)
    native_data = await adapter.get_native_data(include_variables=include_variables)
    return Response(content=json.dumps(native_data, default=str), media_type="application/json")


@router.get("/{host}/{path:path}")
async def view_proxy(host: str, path: str, request: Request) -> Response:
    """
    Proxies a direct request back to the Socrata API backend.
    """
    url = f"https://{host}/api/views/{path}"

    # Filter out Host header to prevent mismatches upstream
    headers = {k: v for k, v in request.headers.items() if k.lower() != "host"}
    params = dict(request.query_params)

    async with httpx.AsyncClient() as client:
        try:
            proxy_res = await client.request(
                method=request.method, url=url, headers=headers, params=params, timeout=10.0
            )
            proxy_res.raise_for_status()
        except httpx.HTTPStatusError as err:
            status = err.response.status_code if err.response else 502
            raise HTTPException(
                status_code=status if status >= 500 else 502,
                detail=f"Socrata proxy API exception: {err}",
            ) from err
        except httpx.RequestError as err:
            raise HTTPException(
                status_code=502,
                detail=f"Failed connecting to Socrata host proxy {host}: {err}",
            ) from err

    excluded_headers = ["content-encoding", "content-length", "transfer-encoding", "connection"]
    res_headers = {k: v for k, v in proxy_res.headers.items() if k.lower() not in excluded_headers}

    return Response(content=proxy_res.content, status_code=proxy_res.status_code, headers=res_headers)
