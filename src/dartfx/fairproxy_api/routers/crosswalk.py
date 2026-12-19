"""Crosswalk Engine endpoints: specs, auto-detect, convert, assess, matrix, and interactive HTML report."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse

from dartfx.crosswalk import CrosswalkEngine, SpecRef
from fairproxy_api.validation import (
    ValidationFormat,
    ValidationMinSeverity,
    ValidationMode,
    build_validation_headers,
    run_payload_validation,
)

router = APIRouter(prefix="/crosswalk", tags=["Crosswalk Engine"])


@lru_cache(maxsize=1)
def get_crosswalk_engine() -> CrosswalkEngine:
    """Return a cached CrosswalkEngine singleton (including entry-point plugins)."""
    return CrosswalkEngine(load_plugins=True)


def _serialize_crosswalk_output(output: Any, target_spec: str, rdf_format: str = "turtle") -> tuple[str, str]:
    """Serialize CrosswalkEngine output and infer an appropriate HTTP media type."""
    if isinstance(output, str):
        stripped = output.lstrip()
        if stripped.startswith("<"):
            return output, "application/xml"
        if stripped.startswith(("{", "[")):
            return output, "application/ld+json" if target_spec in {"cdif", "croissant"} else "application/json"
        if rdf_format == "turtle":
            return output, "text/turtle"
        return output, "text/plain; charset=utf-8"

    if isinstance(output, dict):
        media = "application/ld+json" if target_spec in {"croissant", "cdif"} else "application/json"
        return json.dumps(output, indent=2, default=str), media

    if hasattr(output, "serialize"):
        serialized = str(output.serialize(format=rdf_format))
        media_map = {
            "turtle": "text/turtle",
            "json-ld": "application/ld+json",
            "xml": "application/rdf+xml",
            "nt": "application/n-triples",
        }
        return serialized, media_map.get(rdf_format, "text/turtle")

    if hasattr(output, "_cogs_type") and hasattr(output, "to_json"):
        return str(output.to_json(indent=2)), "application/json"

    if hasattr(output, "model_dump_json"):
        return str(output.model_dump_json(indent=2, by_alias=True, exclude_none=True)), "application/json"

    if hasattr(output, "to_xml_string"):
        return str(output.to_xml_string(pretty=True)), "application/xml"

    return str(output), "text/plain; charset=utf-8"


@router.get("/specs")
async def list_crosswalk_specs() -> dict[str, Any]:
    """List all registered crosswalk specifications, versions, profiles, readers, writers, and bridges."""
    engine = get_crosswalk_engine()
    readers = set(engine.list_readers())
    writers = set(engine.list_writers())
    specs_out: list[dict[str, Any]] = []
    for doc in engine.registry.list_specs():
        resolved_default = SpecRef.parse(doc.spec).resolved()
        specs_out.append(
            {
                "spec": doc.spec,
                "label": doc.label,
                "versions": list(doc.versions),
                "default_ref": str(resolved_default),
                "profiles": dict(doc.profiles),
                "has_reader": doc.spec in readers,
                "has_writer": doc.spec in writers,
            }
        )
    return {
        "specs": specs_out,
        "bridges": [{"source": s, "target": t} for s, t in engine.list_bridges()],
    }


@router.post("/detect")
async def detect_metadata_spec(request: Request) -> dict[str, Any]:
    """Auto-detect the specification, version, and profile of an uploaded metadata payload."""
    body = (await request.body()).decode("utf-8", errors="replace")
    if not body.strip():
        raise HTTPException(status_code=400, detail="Request body is empty.")
    engine = get_crosswalk_engine()
    try:
        ref = engine.detect_spec(body)
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    return {
        "spec": ref.spec,
        "version": ref.version,
        "profile": ref.profile,
        "ref": str(ref),
    }


@router.post("/convert")
async def convert_metadata(
    request: Request,
    to: Annotated[str, Query(description="Target SpecRef (e.g. croissant@1.1, dcat:ap-hvd, cdif:complete, ddi-l@4.0)")],
    from_spec: Annotated[
        str | None,
        Query(alias="from", description="Optional source SpecRef (auto-detected from payload if omitted)."),
    ] = None,
    strategy: Annotated[
        Literal["auto", "ir", "direct"],
        Query(description="Conversion strategy: 'auto' (default), 'ir', or 'direct'."),
    ] = "auto",
    rdf_format: Annotated[
        str,
        Query(description="RDF serialization when output is an RDF graph or CDIF (turtle, json-ld, xml)."),
    ] = "turtle",
    strict: Annotated[
        bool,
        Query(description="Enforce strict compatibility (e.g. reject DDI 4.0-only fields for ddi-l@3.3)."),
    ] = False,
    include_variables: Annotated[
        bool,
        Query(description="Include variable/field definitions in the converted output (default true)."),
    ] = True,
    max_variables: Annotated[
        int | None,
        Query(description="Optional maximum number of variables to emit."),
    ] = None,
    packaging: Annotated[
        Literal["instance", "resource_package"],
        Query(
            description="DDI-Lifecycle packaging: 'instance' (DDIInstance + StudyUnit, default) or 'resource_package'."
        ),
    ] = "instance",
    validate: Annotated[
        bool,
        Query(description="When true, validate converted output and attach X-Validation-* summary headers."),
    ] = False,
) -> Response:
    """Statelessly convert an uploaded metadata payload from one specification to another."""
    body = (await request.body()).decode("utf-8", errors="replace")
    if not body.strip():
        raise HTTPException(status_code=400, detail="Request body is empty.")

    engine = get_crosswalk_engine()
    try:
        tgt_ref = SpecRef.parse(to).resolved()
        convert_kwargs: dict[str, Any] = {"include_variables": include_variables}
        if max_variables is not None:
            convert_kwargs["max_variables"] = max_variables
        if tgt_ref.spec == "cdif":
            convert_kwargs["format"] = rdf_format
        if tgt_ref.spec == "ddi-l":
            convert_kwargs["strict"] = strict
            convert_kwargs["packaging"] = packaging
        result = engine.convert(
            body,
            source_spec=from_spec,
            target_spec=tgt_ref,
            strategy=strategy,
            **convert_kwargs,
        )
    except (ValueError, KeyError) as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    except ImportError as err:
        raise HTTPException(status_code=501, detail=str(err)) from err

    rendered, media_type = _serialize_crosswalk_output(result.output, tgt_ref.spec, rdf_format=rdf_format)
    headers = {
        "X-Crosswalk-Source": result.report.source,
        "X-Crosswalk-Target": result.report.target,
        "X-Crosswalk-Strategy": result.report.strategy,
        "X-Crosswalk-Fidelity": f"{result.report.fidelity_score:.4f}",
        "X-Crosswalk-Lost-Count": str(len(result.report.lost)),
        "X-Crosswalk-Missing-Required": str(len(result.report.missing_required)),
    }
    if result.report.warnings:
        headers["X-Crosswalk-Warnings"] = str(len(result.report.warnings))
    if validate:
        try:
            v_report = engine.validate(result.output, spec=tgt_ref)
            headers.update(build_validation_headers(v_report))
        except Exception:
            headers["X-Validation-Valid"] = "unknown"
    return Response(content=rendered, media_type=media_type, headers=headers)


@router.post("/validate")
async def validate_metadata_payload(
    request: Request,
    spec: Annotated[
        str | None,
        Query(description="Optional SpecRef (e.g. dcat:ap-hvd, cdif, croissant@1.1). Auto-detected if omitted."),
    ] = None,
    profile: Annotated[
        str | None,
        Query(description="Optional profile override (e.g. ap-hvd, cessda, rai, recommended)."),
    ] = None,
    strict: Annotated[bool, Query(description="Treat warnings as errors.")] = False,
    include_profile: Annotated[bool, Query(description="Run Level 2 profile & quality checks.")] = True,
    include_shacl: Annotated[bool, Query(description="Run SHACL checks where supported.")] = True,
    max_issues: Annotated[int, Query(ge=1, le=1000, description="Maximum issues returned.")] = 200,
    level: Annotated[
        ValidationMinSeverity,
        Query(description="Minimum issue severity included in report: 'error', 'warning' (default), or 'info'."),
    ] = "warning",
    mode: Annotated[
        ValidationMode,
        Query(description="Execution mode: 'sync' (default), 'async' (202 job), or 'auto'."),
    ] = "sync",
    fmt: Annotated[
        ValidationFormat | None,
        Query(alias="format", description="Output format: 'json' or 'markdown' (defaults to Accept header or json)."),
    ] = None,
) -> Response:
    """Validate an uploaded metadata payload against its specification and profile rules."""
    body_bytes = await request.body()
    return await run_payload_validation(
        body_bytes=body_bytes,
        request=request,
        spec=spec,
        profile=profile,
        strict=strict,
        include_profile=include_profile,
        include_shacl=include_shacl,
        max_issues=max_issues,
        level=level,
        mode=mode,
        fmt=fmt,
    )


@router.get("/assess")
async def assess_static_compatibility(
    from_spec: Annotated[str, Query(alias="from", description="Source SpecRef (e.g. ddi-c@2.6, ddi-l@4.0).")],
    to_spec: Annotated[str, Query(alias="to", description="Target SpecRef (e.g. dcat:ap-hvd, croissant@1.1).")],
    fmt: Annotated[
        Literal["json", "markdown"],
        Query(alias="format", description="Output format: 'json' (default) or 'markdown'."),
    ] = "json",
) -> Response:
    """Assess static schema-level compatibility, loss, and profile gaps between two specifications."""
    engine = get_crosswalk_engine()
    try:
        report = engine.assess_compatibility(from_spec, to_spec)
    except (ValueError, KeyError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    if fmt == "markdown":
        return Response(content=report.to_markdown(), media_type="text/markdown; charset=utf-8")
    return Response(content=report.to_json(), media_type="application/json")


@router.post("/assess")
async def assess_instance_compatibility(
    request: Request,
    to_spec: Annotated[str, Query(alias="to", description="Target SpecRef (e.g. dcat:ap-hvd, croissant@1.1).")],
    from_spec: Annotated[
        str | None,
        Query(alias="from", description="Optional source SpecRef (auto-detected from payload if omitted)."),
    ] = None,
    fmt: Annotated[
        Literal["json", "markdown"],
        Query(alias="format", description="Output format: 'json' (default) or 'markdown'."),
    ] = "json",
) -> Response:
    """Assess instance-level fidelity, loss, and target profile gaps for an uploaded metadata payload."""
    body = (await request.body()).decode("utf-8", errors="replace")
    if not body.strip():
        raise HTTPException(status_code=400, detail="Request body is empty.")

    engine = get_crosswalk_engine()
    try:
        report = engine.assess_instance(body, source_spec=from_spec, target_spec=to_spec)
    except (ValueError, KeyError) as err:
        raise HTTPException(status_code=422, detail=str(err)) from err

    if fmt == "markdown":
        return Response(content=report.to_markdown(), media_type="text/markdown; charset=utf-8")
    return Response(content=report.to_json(), media_type="application/json")


@router.get("/matrix")
async def get_compatibility_matrix(
    specs: Annotated[str | None, Query(description="Optional comma-separated SpecRef list.")] = None,
    all_versions: Annotated[
        bool,
        Query(alias="all", description="Include all declared versions of every registered specification."),
    ] = False,
    fmt: Annotated[
        Literal["json", "markdown", "csv", "latex", "sssom"],
        Query(alias="format", description="Export format: json (default), markdown, csv, latex, or sssom."),
    ] = "json",
) -> Response:
    """Generate a pairwise cross-specification compatibility matrix or SSSOM TSV mapping table."""
    engine = get_crosswalk_engine()
    spec_list: list[str] | None = [s.strip() for s in specs.split(",") if s.strip()] if specs else None

    try:
        if fmt == "sssom":
            if spec_list is None and all_versions:
                spec_list = [
                    f"{d.spec}@{ver}"
                    for d in engine.registry.list_specs()
                    for ver in (d.versions or [SpecRef.parse(d.spec).resolved().version or ""])
                    if ver
                ]
            rendered = engine.assessor.export_sssom_tsv(spec_list)  # type: ignore[arg-type]
            return Response(content=rendered, media_type="text/tab-separated-values; charset=utf-8")

        mat = engine.generate_matrix(spec_list, include_all_versions=all_versions)  # type: ignore[arg-type]
    except (ValueError, KeyError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    if fmt == "markdown":
        return Response(content=mat.to_markdown(), media_type="text/markdown; charset=utf-8")
    if fmt == "csv":
        return Response(content=mat.to_csv(), media_type="text/csv; charset=utf-8")
    if fmt == "latex":
        return Response(content=mat.to_latex(), media_type="application/x-latex; charset=utf-8")
    return Response(content=mat.to_json(), media_type="application/json")


@router.get("/report")
async def get_crosswalk_report(
    specs: Annotated[str | None, Query(description="Optional comma-separated SpecRef list.")] = None,
    all_versions: Annotated[
        bool,
        Query(alias="all", description="Include all declared versions of every registered specification."),
    ] = False,
    domains: Annotated[
        str | None,
        Query(description="Optional comma-separated IR domains (e.g. variables,codelists,questions,practices)."),
    ] = None,
    tier: Annotated[
        Literal["all", "core", "extended"],
        Query(description="Filter IR properties by tier: all (default), core, or extended."),
    ] = "all",
    fmt: Annotated[
        Literal["html", "json", "markdown", "csv"],
        Query(alias="format", description="Output format: html (interactive explorer, default), json, markdown, csv."),
    ] = "html",
    title: Annotated[str, Query(description="HTML explorer page title.")] = "Data Artifex Crosswalk Explorer",
    include_paths: Annotated[bool, Query(description="Include native element paths in Markdown cells.")] = True,
) -> Response:
    """Serve an in-depth Property × Standard crosswalk coverage report (interactive HTML explorer by default)."""
    engine = get_crosswalk_engine()
    spec_list: list[str] | None = [s.strip() for s in specs.split(",") if s.strip()] if specs else None
    domain_list: list[str] | None = [d.strip() for d in domains.split(",") if d.strip()] if domains else None

    try:
        use_all_versions = all_versions or (fmt == "html" and spec_list is None)
        use_all_profiles = fmt == "html" and spec_list is None
        rep = engine.generate_report(
            spec_list,  # type: ignore[arg-type]
            include_all_versions=use_all_versions,
            include_all_profiles=use_all_profiles,
            domains=domain_list,
            tier=tier,
        )
    except (ValueError, KeyError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    if fmt == "html":
        return HTMLResponse(content=rep.to_html(title=title))
    if fmt == "markdown":
        return Response(content=rep.to_markdown(include_paths=include_paths), media_type="text/markdown; charset=utf-8")
    if fmt == "csv":
        return Response(content=rep.to_csv(), media_type="text/csv; charset=utf-8")
    return Response(content=rep.to_json(), media_type="application/json")
