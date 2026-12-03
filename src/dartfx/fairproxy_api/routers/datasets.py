import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from fairproxy_api.adapters.base import DatasetProvider
from fairproxy_api.dependencies import get_dataset_adapter
from fairproxy_api.utils import get_rdf_format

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


# NOTE: /{uri:path}/ddi/cdif MUST be declared before /{uri:path}/cdif so that
# Starlette does not match ".../ddi/cdif" against "/{uri:path}/cdif".
@router.get("/{uri:path}/ddi/cdif")
async def get_ddi_cdif(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    use_skos: bool = True,
) -> Response:
    """DDI-CDI metadata following the DDI profile recommended by CDIF (generated via DDI Codebook)."""
    graph = await adapter.get_ddi_cdif_graph(use_skos=use_skos)
    rdf_format, mimetype = get_rdf_format(request)

    response_data = graph.serialize(format=rdf_format, indent=4)
    return Response(content=response_data, media_type=mimetype)


@router.get("/{uri:path}/ddi/codebook")
async def get_ddi_codebook(
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    pretty: bool = False,
    category_count_threshold: int = 500,
    codebook_version: str = "2.5",
) -> Response:
    """DDI Codebook XML metadata for this dataset."""
    xml_content = await adapter.get_ddi_codebook_xml(
        pretty=pretty,
        category_count_threshold=category_count_threshold,
        codebook_version=codebook_version,
    )
    return Response(content=xml_content, media_type="application/xml")


@router.get("/{uri:path}/cdif/discovery")
async def get_cdif_discovery(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    include_variables: bool = True,
    include_computed: bool = False,
) -> Response:
    """CDIF 2.0 Discovery profile metadata for this dataset."""
    rdf_format, mimetype = get_rdf_format(request)
    content = await adapter.get_cdif(
        profiles=["discovery"],
        format=rdf_format,
        include_variables=include_variables,
        include_computed=include_computed,
    )
    return Response(content=content, media_type=mimetype)


@router.get("/{uri:path}/cdif/data_description")
async def get_cdif_data_description(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    include_computed: bool = False,
    include_stats: bool = True,
    include_codes: bool = False,
    max_codes: int = 20,
) -> Response:
    """CDIF 2.0 Data Description profile metadata (variables, types, keys, and statistics)."""
    rdf_format, mimetype = get_rdf_format(request)
    content = await adapter.get_cdif(
        profiles=["data_description"],
        format=rdf_format,
        include_computed=include_computed,
        include_stats=include_stats,
        include_codes=include_codes,
        max_codes=max_codes,
    )
    return Response(content=content, media_type=mimetype)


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
) -> Response:
    """CDIF 2.0 metadata for a specific profile (e.g. discovery, data_description, data-description)."""
    rdf_format, mimetype = get_rdf_format(request)
    content = await adapter.get_cdif(
        profiles=[profile],
        format=rdf_format,
        include_variables=include_variables,
        include_computed=include_computed,
        include_stats=include_stats,
        include_codes=include_codes,
        max_codes=max_codes,
    )
    return Response(content=content, media_type=mimetype)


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
) -> Response:
    """Unified CDIF 2.0 metadata combining one, multiple, or all applicable profiles."""
    rdf_format, mimetype = get_rdf_format(request)
    profile_list = [profiles] if profiles else None
    content = await adapter.get_cdif(
        profiles=profile_list,
        format=rdf_format,
        include_variables=include_variables,
        include_computed=include_computed,
        include_stats=include_stats,
        include_codes=include_codes,
        max_codes=max_codes,
    )
    return Response(content=content, media_type=mimetype)


@router.get("/{uri:path}/croissant")
async def get_croissant(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    include_computed: bool = False,
    include_codes: bool = True,
    max_codes: int = 100,
) -> Response:
    """MLCommons Croissant metadata for this dataset."""
    rdf_format, mimetype = get_rdf_format(request)

    if rdf_format not in ["json", "json-ld"]:
        raise HTTPException(
            status_code=501,
            detail=f"Serialization format '{rdf_format}' not supported for Croissant. Only JSON-LD is available.",
        )

    croissant_dict = await adapter.get_croissant(
        include_computed=include_computed,
        include_codes=include_codes,
        max_codes=max_codes,
    )
    response_data = json.dumps(croissant_dict, default=str)

    return Response(content=response_data, media_type=mimetype)


@router.get("/{uri:path}/dcat")
async def get_dcat(
    request: Request,
    adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)],
    profile: Annotated[
        str,
        Query(description="DCAT application profile: 'us' (default, DCAT-US 3.0), 'w3c', 'ap', or 'ap-hvd'."),
    ] = "us",
) -> Response:
    """W3C DCAT metadata for this dataset (supports us, w3c, ap, ap-hvd profiles)."""
    graph = await adapter.get_dcat_graph(profile=profile)
    rdf_format, mimetype = get_rdf_format(request)

    response_data = graph.serialize(format=rdf_format, indent=4)
    return Response(content=response_data, media_type=mimetype)


@router.get("/{uri:path}/fair-metadata")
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
async def get_native(uri: str, adapter: Annotated[DatasetProvider, Depends(get_dataset_adapter)]) -> Response:
    """Platform-native metadata for this dataset."""
    del uri
    native_data = await adapter.get_native_data()
    response_data = json.dumps(native_data, default=str)
    return Response(content=response_data, media_type="application/json")
