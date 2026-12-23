import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from dartfx.dcat import serialize_dcat_graph
from fairproxy_api.adapters.base import DatasetProvider
from fairproxy_api.adapters.nada import build_truncation_headers
from fairproxy_api.dependencies import get_dataset_adapter
from fairproxy_api.utils import get_rdf_format
from fairproxy_api.validation import (
    ValidationFormat,
    ValidationMinSeverity,
    ValidationMode,
    run_adapter_validation,
    run_multi_adapter_validation,
)

router = APIRouter(prefix="/datasets", tags=["Unified Datasets"])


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


def _truncation_headers(adapter: DatasetProvider) -> dict[str, str]:
    stats = getattr(adapter, "last_allocation_stats", None)
    return build_truncation_headers(stats) if isinstance(stats, dict) else {}


# --- Validation endpoints (declared before greedy metadata routes) ---


@router.get("/{uri:path}/ddi/cdif/validate")
async def validate_ddi_cdif(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate DDI-CDI metadata generated for this dataset."""
    extra: dict[str, Any] = {"use_skos": use_skos}
    if files is not None:
        extra["files"] = files
    if strict_limit:
        extra["strict_limit"] = strict_limit
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/ddi/codebook/validate")
async def validate_ddi_codebook(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate DDI Codebook XML metadata for this dataset."""
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/ddi/lifecycle/validate")
async def validate_ddi_lifecycle(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate DDI-Lifecycle metadata (4.0 JSON or 3.3 XML) for this dataset."""
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/cdif/discovery/validate")
async def validate_cdif_discovery(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate CDIF 2.0 Discovery profile metadata."""
    extra: dict[str, Any] = {"files": files} if files is not None else {}
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/cdif/data_description/validate")
async def validate_cdif_data_description(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate CDIF 2.0 Data Description profile metadata."""
    extra: dict[str, Any] = {"files": files} if files is not None else {}
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/cdif/{profile}/validate")
async def validate_cdif_profile(
    profile: str,
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate CDIF 2.0 metadata for a specific profile."""
    extra: dict[str, Any] = {"files": files} if files is not None else {}
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/cdif/validate")
async def validate_cdif_unified(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate unified CDIF 2.0 metadata."""
    extra: dict[str, Any] = {}
    if files is not None:
        extra["files"] = files
    if profiles is not None:
        extra["profiles"] = [profiles]
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/croissant/validate")
async def validate_croissant_endpoint(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate MLCommons Croissant metadata for this dataset."""
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/dcat/validate")
async def validate_dcat_endpoint(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate W3C DCAT metadata against SHACL shapes and profile QA rules."""
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/fairschema/validate")
async def validate_fairschema_endpoint(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    """Validate FAIRSchema JSON metadata for this dataset."""
    extra: dict[str, Any] = {"file_id": file_id} if file_id is not None else {}
    return await run_adapter_validation(
        adapter=adapter,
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


@router.get("/{uri:path}/validate")
async def validate_dataset_multi(
    uri: str,
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    specs: Annotated[
        str | None,
        Query(description="Comma-separated target SpecRefs (default: 'dcat:ap-hvd,cdif,croissant')."),
    ] = None,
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
    """Validate this dataset across multiple target standards concurrently."""
    return await run_multi_adapter_validation(
        adapter=adapter,
        subject=uri,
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


# NOTE: /{uri:path}/ddi/cdif MUST be declared before /{uri:path}/cdif so that
# Starlette does not match ".../ddi/cdif" against "/{uri:path}/cdif".
@router.get("/{uri:path}/ddi/cdif")
async def get_ddi_cdif(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    use_skos: bool = True,
    files: str | None = None,
    include_variables: bool = True,
    max_variables: int | None = None,
    strict_limit: bool = False,
) -> Response:
    """DDI-CDI metadata following the DDI profile recommended by CDIF (generated via DDI Codebook)."""
    kwargs: dict[str, Any] = {"use_skos": use_skos, "include_variables": include_variables}
    if files is not None:
        kwargs["files"] = files
    if max_variables is not None:
        kwargs["max_variables"] = max_variables
    if strict_limit:
        kwargs["strict_limit"] = strict_limit
    graph = await adapter.get_ddi_cdif_graph(**kwargs)
    rdf_format, mimetype = get_rdf_format(request)

    response_data = graph.serialize(format=rdf_format, indent=4)
    return Response(content=response_data, media_type=mimetype, headers=_truncation_headers(adapter))


@router.get("/{uri:path}/ddi/json")
async def get_ddi_json(
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
) -> Response:
    """Platform-specific proprietary DDI/Metadata JSON (e.g. IHSN NADA ``/api/catalog/json/{idno}``)."""
    ddi_json = await adapter.get_ddi_json()
    return Response(content=json.dumps(ddi_json, default=str), media_type="application/json")


@router.get("/{uri:path}/ddi/codebook")
async def get_ddi_codebook(
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    pretty: bool = False,
    category_count_threshold: int = 500,
    codebook_version: str = "2.6",
    include_variables: bool = True,
    max_variables: int | None = None,
    source: Annotated[
        Literal["xml", "json", "auto"] | None,
        Query(
            description=(
                "Metadata source: 'json' (default for NADA), 'xml' (default for Dataverse), "
                "or 'auto' (upstream XML with JSON synthesis fallback)."
            )
        ),
    ] = None,
) -> Response:
    """DDI Codebook XML metadata for this dataset."""
    xml_content = await adapter.get_ddi_codebook_xml(
        pretty=pretty,
        category_count_threshold=category_count_threshold,
        codebook_version=codebook_version,
        include_variables=include_variables,
        max_variables=max_variables,
        source=source,
    )
    return Response(content=xml_content, media_type="application/xml")


@router.get("/{uri:path}/ddi/lifecycle")
async def get_ddi_lifecycle(
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    content, media_type = await adapter.get_ddi_lifecycle(
        version=version,
        packaging=packaging,
        include_variables=include_variables,
        max_variables=max_variables,
        output_format=output_format,
    )
    return Response(content=content, media_type=media_type)


@router.get("/{uri:path}/cdif/discovery")
async def get_cdif_discovery(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    include_variables: bool = True,
    include_computed: bool = False,
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """CDIF 2.0 Discovery profile metadata for this dataset."""
    rdf_format, mimetype = get_rdf_format(request)
    kwargs: dict[str, Any] = {
        "profiles": ["discovery"],
        "rdf_format": rdf_format,
        "include_variables": include_variables,
        "include_computed": include_computed,
    }
    if files is not None:
        kwargs["files"] = files
    if max_variables is not None:
        kwargs["max_variables"] = max_variables
    content = await adapter.get_cdif(**kwargs)
    return Response(content=content, media_type=mimetype, headers=_truncation_headers(adapter))


@router.get("/{uri:path}/cdif/data_description")
async def get_cdif_data_description(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    include_computed: bool = False,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """CDIF 2.0 Data Description profile metadata (variables, types, keys, and statistics)."""
    rdf_format, mimetype = get_rdf_format(request)
    kwargs: dict[str, Any] = {
        "profiles": ["data_description"],
        "rdf_format": rdf_format,
        "include_computed": include_computed,
        "include_stats": include_stats,
        "include_codes": include_codes,
        "max_codes": max_codes,
    }
    if files is not None:
        kwargs["files"] = files
    if max_variables is not None:
        kwargs["max_variables"] = max_variables
    content = await adapter.get_cdif(**kwargs)
    return Response(content=content, media_type=mimetype, headers=_truncation_headers(adapter))


@router.get("/{uri:path}/cdif/{profile}")
async def get_cdif_profile(
    profile: str,
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    include_variables: bool = True,
    include_computed: bool = False,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """CDIF 2.0 metadata for a specific profile (e.g. discovery, data_description, data-description)."""
    rdf_format, mimetype = get_rdf_format(request)
    kwargs: dict[str, Any] = {
        "profiles": [profile],
        "rdf_format": rdf_format,
        "include_variables": include_variables,
        "include_computed": include_computed,
        "include_stats": include_stats,
        "include_codes": include_codes,
        "max_codes": max_codes,
    }
    if files is not None:
        kwargs["files"] = files
    if max_variables is not None:
        kwargs["max_variables"] = max_variables
    content = await adapter.get_cdif(**kwargs)
    return Response(content=content, media_type=mimetype, headers=_truncation_headers(adapter))


@router.get("/{uri:path}/cdif")
async def get_cdif(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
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
    files: str | None = None,
    max_variables: int | None = None,
) -> Response:
    """Unified CDIF 2.0 metadata combining one, multiple, or all applicable profiles."""
    rdf_format, mimetype = get_rdf_format(request)
    profile_list = [profiles] if profiles else None
    kwargs: dict[str, Any] = {
        "profiles": profile_list,
        "rdf_format": rdf_format,
        "include_variables": include_variables,
        "include_computed": include_computed,
        "include_stats": include_stats,
        "include_codes": include_codes,
        "max_codes": max_codes,
    }
    if files is not None:
        kwargs["files"] = files
    if max_variables is not None:
        kwargs["max_variables"] = max_variables
    content = await adapter.get_cdif(**kwargs)
    return Response(content=content, media_type=mimetype, headers=_truncation_headers(adapter))


@router.get("/{uri:path}/croissant")
async def get_croissant(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    include_computed: bool = False,
    include_codes: bool = True,
    max_codes: int = 100,
    source: str | None = None,
    files: str | None = None,
    include_variables: bool = True,
    max_variables: int | None = None,
    croissant_version: str = "1.1",
) -> Response:
    """MLCommons Croissant metadata for this dataset."""
    rdf_format, mimetype = get_rdf_format(request)

    if rdf_format not in ["json", "json-ld"]:
        raise HTTPException(
            status_code=501,
            detail=f"Serialization format '{rdf_format}' not supported for Croissant. Only JSON-LD is available.",
        )

    kwargs: dict[str, Any] = {
        "include_computed": include_computed,
        "include_codes": include_codes,
        "max_codes": max_codes,
        "croissant_version": croissant_version,
        "include_variables": include_variables,
    }
    if source is not None:
        kwargs["source"] = source
    if files is not None:
        kwargs["files"] = files
    if max_variables is not None:
        kwargs["max_variables"] = max_variables
    croissant_dict = await adapter.get_croissant(**kwargs)
    response_data = json.dumps(croissant_dict, default=str)

    return Response(content=response_data, media_type=mimetype)


@router.get("/{uri:path}/dcat")
async def get_dcat(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    profile: Annotated[
        str,
        Query(description="DCAT application profile: 'ap-hvd' (default, DCAT-AP HVD), 'ap', 'us', or 'w3c'."),
    ] = "ap-hvd",
) -> Response:
    """W3C DCAT metadata for this dataset (supports ap-hvd, ap, us, w3c profiles)."""
    graph = await adapter.get_dcat_graph(profile=profile)
    rdf_format, mimetype = get_rdf_format(request)

    response_data = serialize_dcat_graph(graph, rdf_format)
    return Response(content=response_data, media_type=mimetype)


@router.get("/{uri:path}/fairschema")
async def get_fairschema(
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    file_id: Annotated[
        str | None,
        Query(description="Optional data file identifier (for multi-file studies)."),
    ] = None,
    include_variables: bool = True,
    max_variables: int | None = None,
) -> Response:
    """FAIRSchema JSON metadata (DataSchema / FileSchema) for this dataset."""
    fairschema_dict = await adapter.get_fairschema(
        file_id=file_id,
        include_variables=include_variables,
        max_variables=max_variables,
    )
    return Response(content=json.dumps(fairschema_dict, default=str), media_type="application/json")


@router.get("/{uri:path}/fair-concepts")
async def get_fair_metadata(adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)]) -> Response:
    """Resolved SKOS FAIR custom metadata fields for this dataset."""
    fair_meta = await adapter.get_fair_metadata()
    return Response(content=json.dumps(fair_meta, default=str), media_type="application/json")


@router.get("/{uri:path}/markdown")
async def get_markdown(
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    sections: Annotated[
        str | None,
        Query(description="Optional comma-separated sections to include (e.g. 'links,variables')."),
    ] = None,
) -> Response:
    """Markdown-formatted description of this dataset."""
    section_list = [s.strip() for s in sections.split(",") if s.strip()] if sections else None
    md_content = await adapter.get_markdown(sections=section_list)
    return Response(content=md_content, media_type="text/markdown")


@router.get("/{uri:path}/syntax/{environment}")
async def get_syntax(
    environment: str,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    limit: int = 5000,
    where: str | None = None,
    select: str | None = None,
    app_token: str | None = None,
) -> Response:
    """Code snippets to access this dataset in the specified environment's syntax."""
    options = _build_code_options(limit=limit, where=where, select=select, app_token=app_token)
    code = await adapter.get_code_snippet(environment, options=options)
    return Response(content=code, media_type="text/plain")


@router.get("/{uri:path}/native")
async def get_native(
    uri: str,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    include_variables: bool = True,
) -> Response:
    """Platform-native metadata for this dataset."""
    del uri
    native_data = await adapter.get_native_data(include_variables=include_variables)
    response_data = json.dumps(native_data, default=str)
    return Response(content=response_data, media_type="application/json")
