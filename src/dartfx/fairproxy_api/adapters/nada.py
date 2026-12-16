"""IHSN NADA adapter implementing DatasetProvider and CatalogProvider."""

from __future__ import annotations

import json
import os
from importlib import import_module
from typing import Any, cast

from fairproxy_api.adapters.base import CatalogProvider, DatasetProvider
from fastapi import HTTPException
from rdflib import Graph

NADA_MODULE = "dartfx.nada"
NADA_CDIF_MODULE = "dartfx.nada.cdif"
NADA_DCAT_MODULE = "dartfx.nada.dcat"
NADA_STUDY_MODULE = "dartfx.nada.study"

DEFAULT_NADA_DDI_CDI_MAX_VARIABLES = 200
DEFAULT_NADA_DDI_CDI_MAX_CEILING = 1000

_CDIF_PROFILE_ALIASES: dict[str, str] = {
    "discovery": "discovery",
    "cdif_discovery": "discovery",
    "cdif-discovery": "discovery",
    "data_description": "data_description",
    "data-description": "data_description",
    "datadescription": "data_description",
    "cdif_data_description": "data_description",
    "cdif-data-description": "data_description",
    "all": "all",
    "complete": "all",
    "combined": "all",
}


def _get_ddi_cdi_ceiling() -> int:
    raw = os.environ.get("FAIRPROXY_DDI_CDI_MAX_VARIABLES")
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return DEFAULT_NADA_DDI_CDI_MAX_CEILING


def _missing_nada_dependency_error(err: Exception) -> HTTPException:
    return HTTPException(
        status_code=501,
        detail=(
            "NADA adapter dependencies are unavailable in this environment. "
            f"Required module: 'dartfx.nada'. Original import error: {err}"
        ),
    )


def _import_nada_module() -> Any:
    try:
        return import_module(NADA_MODULE)
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_nada_dependency_error(err) from err


def _import_nada_cdif_module() -> Any:
    try:
        return import_module(NADA_CDIF_MODULE)
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_nada_dependency_error(err) from err


def _import_nada_dcat_module() -> Any:
    try:
        return import_module(NADA_DCAT_MODULE)
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_nada_dependency_error(err) from err


def _import_nada_study_class() -> Any:
    try:
        return import_module(NADA_STUDY_MODULE).NadaStudy
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_nada_dependency_error(err) from err


def _normalize_cdif_profiles(profiles: list[str] | None) -> tuple[bool, list[str]]:
    if not profiles:
        return True, []
    normalized: list[str] = []
    for raw in profiles:
        for token in raw.split(","):
            key = token.strip().lower()
            if not key:
                continue
            resolved = _CDIF_PROFILE_ALIASES.get(key)
            if resolved is None:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Unsupported CDIF profile '{token.strip()}'. "
                        "Supported profiles: discovery, data_description, all."
                    ),
                )
            if resolved == "all":
                return True, []
            if resolved not in normalized:
                normalized.append(resolved)
    if not normalized:
        return True, []
    return False, normalized


def _parse_files_param(files: str | list[str] | None) -> list[str] | None:
    if not files:
        return None
    tokens: list[str] = []
    raw_list = [files] if isinstance(files, str) else list(files)
    for item in raw_list:
        for part in item.split(","):
            cleaned = part.strip()
            if cleaned and cleaned not in tokens:
                tokens.append(cleaned)
    return tokens or None


def build_truncation_headers(stats: dict[str, Any] | None) -> dict[str, str]:
    """Build ``X-Fairproxy-*`` transparency headers from variable allocation stats."""
    if not stats:
        return {}
    headers: dict[str, str] = {}
    if stats.get("truncated"):
        headers["X-Fairproxy-Truncated"] = "true"
        headers["X-Fairproxy-Total-Variables"] = str(stats.get("total_variables", 0))
        headers["X-Fairproxy-Included-Variables"] = str(stats.get("included_variables", 0))
    per_file = stats.get("per_file")
    if isinstance(per_file, dict) and per_file:
        headers["X-Fairproxy-Files-Included"] = ",".join(f"{fid}:{inc}/{tot}" for fid, (inc, tot) in per_file.items())
    return headers


def _handle_nada_error(err: Exception, context: str) -> HTTPException:
    nada_mod = _import_nada_module()
    nada_api_err = getattr(nada_mod, "NadaApiError", None)
    if nada_api_err and isinstance(err, nada_api_err):
        status = getattr(err, "status_code", None)
        if status == 404:
            return HTTPException(status_code=404, detail=str(err))
        return HTTPException(status_code=502, detail=f"Upstream NADA API error ({context}): {err}")
    if isinstance(err, ValueError):
        msg = str(err).lower()
        if any(k in msg for k in ("microdata", "ddi-codebook", "variable-level", "tabular", "file/variable")):
            return HTTPException(status_code=422, detail=str(err))
        return HTTPException(status_code=400, detail=str(err))
    return HTTPException(status_code=500, detail=f"An error occurred {context}: {err}")


def create_nada_server(host: str) -> Any:
    nada_mod = _import_nada_module()
    return nada_mod.NadaServer(server=host, use_global_cache=True)


def search_nada_catalog(
    server: Any,
    q: str | None = None,
    country: str | None = None,
    from_year: int | None = None,
    to_year: int | None = None,
    collection: str | None = None,
    dtype: str | None = None,
    resource_type: str | None = None,
    ps: int | None = 15,
    page: int | None = 1,
    sort_by: str | None = None,
    sort_order: str | None = None,
    output: str = "native",
    rdf_format: str = "json-ld",
) -> str:
    """Search a NADA catalog, returning native JSON or CDIF 2.0 Discovery metadata."""
    nada_mod = _import_nada_module()
    params = nada_mod.SearchParameters(
        sk=q or "*",
        country=country,
        from_year=from_year,
        to_year=to_year,
        collection=collection,
        dtype=dtype,
        type=resource_type,
        ps=ps or 15,
        page=page or 1,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    try:
        results = server.search(params)
    except Exception as err:
        raise HTTPException(status_code=502, detail=f"NADA catalog search failed: {err}") from err

    out_mode = output.strip().lower()
    if out_mode == "native":
        return json.dumps(results, default=str)
    if out_mode == "cdif":
        cdif_mod = _import_nada_cdif_module()
        generator = cdif_mod.NadaCdifGenerator(server=server)
        models = generator.build_from_search_results(results)
        return cast(str, generator.serialize(models, flavor=rdf_format))
    raise HTTPException(
        status_code=400,
        detail=f"Unsupported search output '{output}'. Supported values: native, cdif.",
    )


class NadaAdapter(DatasetProvider):
    """Adapter implementing ``DatasetProvider`` for IHSN NADA studies."""

    def __init__(self, server: Any, dataset_id: str) -> None:
        self.server = server
        self.dataset_id = dataset_id
        self._study: Any | None = None
        self.last_allocation_stats: dict[str, Any] = {}

    @property
    def study(self) -> Any:
        if self._study is None:
            study_cls = _import_nada_study_class()
            self._study = study_cls(server=self.server, idno=self.dataset_id)
        return self._study

    async def get_cdif(
        self,
        profiles: list[str] | None = None,
        format: str = "json-ld",
        include_variables: bool = True,
        include_computed: bool = False,
        include_stats: bool = True,
        include_codes: bool = False,
        max_codes: int = 20,
        files: list[str] | str | None = None,
        max_variables: int | None = None,
    ) -> str:
        del include_computed
        self.last_allocation_stats = {}
        try:
            is_all, requested = _normalize_cdif_profiles(profiles)
            cdif_mod = _import_nada_cdif_module()
            generator = cdif_mod.NadaCdifGenerator(server=self.server)
            file_list = _parse_files_param(files)

            if is_all:
                model = generator.build_combined(
                    self.study,
                    include_variables=include_variables,
                    include_stats=include_stats,
                    include_codes=include_codes,
                    max_codes=max_codes,
                    files=file_list,
                    max_variables=max_variables,
                )
            elif requested == ["discovery"]:
                model = generator.build_discovery(
                    self.study,
                    include_variables=include_variables,
                    files=file_list,
                    max_variables=max_variables,
                )
            elif requested == ["data_description"]:
                model = generator.build_data_description(
                    self.study,
                    include_stats=include_stats,
                    include_codes=include_codes,
                    max_codes=max_codes,
                    files=file_list,
                    max_variables=max_variables,
                )
            else:
                model = generator.build_combined(
                    self.study,
                    include_variables=include_variables,
                    include_stats=include_stats,
                    include_codes=include_codes,
                    max_codes=max_codes,
                    files=file_list,
                    max_variables=max_variables,
                )

            self.last_allocation_stats = dict(generator.last_allocation_stats or {})
            return cast(str, generator.serialize(model, flavor=format))
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "generating CDIF") from err

    async def get_croissant(
        self,
        include_computed: bool = False,
        include_codes: bool = True,
        max_codes: int = 100,
        source: str = "ddi",
        files: list[str] | str | None = None,
        max_variables: int | None = None,
        croissant_version: str = "1.1",
        include_variables: bool = True,
    ) -> dict[str, Any]:
        del include_computed
        self.last_allocation_stats = {}
        try:
            file_list = _parse_files_param(files)
            return cast(
                dict[str, Any],
                self.study.get_croissant(
                    source=source,
                    include_codes=include_codes,
                    max_codes=max_codes,
                    files=file_list,
                    max_variables=max_variables,
                    croissant_version=croissant_version,
                    include_variables=include_variables,
                ),
            )
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "generating Croissant") from err

    async def get_dcat_graph(self, profile: str = "ap-hvd") -> Graph:
        self.last_allocation_stats = {}
        try:
            return cast(Graph, self.study.get_dcat_graph(profile=profile))
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "generating DCAT") from err

    async def get_ddi_cdif_graph(
        self,
        use_skos: bool = True,
        files: list[str] | str | None = None,
        max_variables: int | None = None,
        strict_limit: bool = False,
        include_variables: bool = True,
    ) -> Graph:
        self.last_allocation_stats = {}
        try:
            ceiling = _get_ddi_cdi_ceiling()
            effective_limit = (
                min(max_variables, ceiling) if max_variables is not None else DEFAULT_NADA_DDI_CDI_MAX_VARIABLES
            )
            file_list = _parse_files_param(files)

            if strict_limit and include_variables:
                study_vars = self.study.variables
                if file_list:
                    wanted = set(file_list)
                    study_vars = [v for v in study_vars if any(fid in wanted for fid in v.file_ids)]
                if len(study_vars) > effective_limit:
                    file_counts = ", ".join(
                        f"{f.id} ({sum(1 for v in self.study.variables if f.id in v.file_ids)} vars)"
                        for f in self.study.files
                    )
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            f"Study '{self.dataset_id}' has {len(study_vars)} variables, exceeding the "
                            f"limit of {effective_limit}. Use '?files=<file_id>' to select a specific file "
                            f"(available: {file_counts}) or omit 'strict_limit' for water-filling budgeting."
                        ),
                    )

            graph, stats = self.study.get_ddi_cdif_graph_with_stats(
                use_skos=use_skos,
                files=file_list,
                max_variables=effective_limit,
                include_variables=include_variables,
            )
            self.last_allocation_stats = stats
            return cast(Graph, graph)
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "generating DDI-CDI") from err

    async def get_ddi_codebook_xml(
        self,
        pretty: bool = False,
        category_count_threshold: int = 500,
        codebook_version: str = "2.6",
        include_variables: bool = True,
        max_variables: int | None = None,
        source: str = "xml",
    ) -> str:
        del category_count_threshold, codebook_version
        self.last_allocation_stats = {}
        try:
            return cast(
                str,
                self.study.get_ddi_codebook(
                    pretty=pretty,
                    include_variables=include_variables,
                    max_variables=max_variables,
                    source=source,
                ),
            )
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "retrieving DDI Codebook XML") from err

    async def get_ddi_json(self) -> dict[str, Any]:
        """Return NADA's proprietary DDI/Metadata JSON (``/api/catalog/json/{idno}``)."""
        self.last_allocation_stats = {}
        try:
            self.study._ensure_exists()
            djson = self.study.ddi_json
            if not djson:
                raise HTTPException(
                    status_code=404,
                    detail=f"NADA metadata JSON not available for study '{self.dataset_id}'.",
                )
            return cast(dict[str, Any], djson)
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "retrieving NADA DDI JSON") from err

    async def get_ddi_lifecycle(
        self,
        version: str = "4.0",
        packaging: str = "instance",
        include_variables: bool = True,
        max_variables: int | None = None,
    ) -> tuple[str, str]:
        self.last_allocation_stats = {}
        try:
            import json as _json

            from fairproxy_api.routers.crosswalk import get_crosswalk_engine

            self.study._ensure_exists()
            engine = get_crosswalk_engine()
            convert_kwargs: dict[str, Any] = {
                "packaging": packaging,
                "include_variables": include_variables,
            }
            if max_variables is not None:
                convert_kwargs["max_variables"] = max_variables

            if self.study.ddi_json is not None:
                if not self.study.has_ddi:
                    raise ValueError(
                        f"Study '{self.dataset_id}' does not contain microdata/DDI metadata for DDI-Lifecycle."
                    )
                if "nada" in engine.list_readers():
                    result = engine.convert(
                        self.study, source_spec="nada", target_spec=f"ddi-l@{version}", **convert_kwargs
                    )
                    output = result.output
                else:
                    from dartfx.nada.crosswalk import NadaCrosswalkReader

                    ir = NadaCrosswalkReader().read(self.study)
                    output = engine.write(ir, f"ddi-l@{version}", **convert_kwargs)
            else:
                xml_content = self.study.get_ddi_codebook()
                result = engine.convert(
                    xml_content, source_spec="ddi-c", target_spec=f"ddi-l@{version}", **convert_kwargs
                )
                output = result.output

            if isinstance(output, str):
                return output, "application/xml"
            if hasattr(output, "model_dump_json"):
                return str(output.model_dump_json(indent=2, by_alias=True, exclude_none=True)), "application/json"
            return _json.dumps(output, indent=2, default=str), "application/json"
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "generating DDI-Lifecycle") from err

    async def get_fairschema(
        self,
        file_id: str | None = None,
        include_variables: bool = True,
        max_variables: int | None = None,
    ) -> dict[str, Any]:
        self.last_allocation_stats = {}
        try:
            from fairproxy_api.routers.crosswalk import get_crosswalk_engine

            self.study._ensure_exists()
            engine = get_crosswalk_engine()
            kwargs: dict[str, Any] = {"as_dict": True, "include_variables": include_variables}
            if file_id:
                kwargs["file_id"] = file_id
            if max_variables is not None:
                kwargs["max_variables"] = max_variables

            if self.study.ddi_json is not None:
                if not self.study.has_ddi or not self.study.has_variables:
                    raise ValueError(
                        f"Study '{self.dataset_id}' does not contain tabular microdata/DDI metadata for FAIRSchema."
                    )
                if "nada" in engine.list_readers():
                    result = engine.convert(self.study, source_spec="nada", target_spec="fairschema", **kwargs)
                    return cast(dict[str, Any], result.output)
                from dartfx.nada.crosswalk import NadaCrosswalkReader

                ir = NadaCrosswalkReader().read(self.study)
                return cast(dict[str, Any], engine.write(ir, "fairschema", **kwargs))

            xml_content = self.study.get_ddi_codebook()
            result = engine.convert(xml_content, source_spec="ddi-c", target_spec="fairschema", **kwargs)
            return cast(dict[str, Any], result.output)
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "generating FAIRSchema") from err

    async def get_fair_metadata(self) -> dict[str, list[dict[str, Any]]]:
        self.last_allocation_stats = {}
        try:
            return cast(dict[str, list[dict[str, Any]]], self.study.get_fair_metadata())
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "resolving FAIR metadata") from err

    async def get_markdown(self, sections: list[str] | None = None) -> str:
        self.last_allocation_stats = {}
        try:
            return cast(str, self.study.get_markdown(sections=sections))
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "generating Markdown") from err

    async def get_native_data(self, include_variables: bool = True) -> dict[str, Any]:
        self.last_allocation_stats = {}
        try:
            return cast(dict[str, Any], self.study.get_native_data(include_variables=include_variables))
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "retrieving NADA native JSON") from err

    async def get_code_snippet(self, environment: str, options: dict[str, Any] | None = None) -> str:
        self.last_allocation_stats = {}
        try:
            return cast(str, self.study.get_code(environment, options=options))
        except ValueError as err:
            raise HTTPException(status_code=501, detail=str(err)) from err
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, f"generating code snippet for '{environment}'") from err

    async def get_resources(self) -> list[dict[str, Any]]:
        try:
            self.study._ensure_exists()
            return cast(list[dict[str, Any]], self.study.resources)
        except Exception as err:
            raise _handle_nada_error(err, "retrieving external resources") from err

    async def get_schema_org(self) -> dict[str, Any]:
        try:
            schema = self.study.native_schema_org
            if not schema:
                raise HTTPException(
                    status_code=404,
                    detail=f"Schema.org JSON-LD not found for NADA study '{self.dataset_id}'.",
                )
            return cast(dict[str, Any], schema)
        except HTTPException:
            raise
        except Exception as err:
            raise _handle_nada_error(err, "retrieving Schema.org JSON-LD") from err

    async def get_data_files(self) -> list[dict[str, Any]]:
        try:
            self.study._ensure_exists()
            return [f.model_dump(mode="json") for f in self.study.files]
        except Exception as err:
            raise _handle_nada_error(err, "retrieving data files") from err

    async def get_variables(self, file_id: str | None = None) -> list[dict[str, Any]]:
        try:
            self.study._ensure_exists()
            vars_list = self.study.variables
            if file_id:
                vars_list = [v for v in vars_list if file_id in v.file_ids]
            return [v.model_dump(mode="json") for v in vars_list]
        except Exception as err:
            raise _handle_nada_error(err, "retrieving variables") from err


class NadaCatalogAdapter(CatalogProvider):
    """Adapter implementing ``CatalogProvider`` for IHSN NADA catalog metadata."""

    def __init__(self, server: Any) -> None:
        self.server = server

    async def get_dcat_graph(self, profile: str = "ap-hvd") -> Graph:
        try:
            dcat_mod = _import_nada_dcat_module()
            generator = dcat_mod.NadaDcatGenerator(self.server, profile=profile)
            return cast(Graph, generator.get_graph())
        except HTTPException:
            raise
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(
                status_code=500, detail=f"An error occurred generating NADA catalog DCAT: {err}"
            ) from err
