import json
from importlib import import_module
from typing import Any, cast

from fairproxy_api.adapters.base import CatalogProvider, DatasetProvider
from fastapi import HTTPException
from lxml import etree
from rdflib import Graph

SOCRATA_MODULE = "dartfx.socrata"
SOCRATA_CDIF_MODULE = "dartfx.socrata.cdif"
CDIF_COMMON_MODULE = "dartfx.cdif.models.common"
DDI_MODULE = "dartfx.ddi.ddicodebook"
DDI_UTILS_MODULE = "dartfx.ddi.ddicodebook.utils"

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


def _missing_dartfx_dependency_error(err: Exception) -> HTTPException:
    return HTTPException(
        status_code=501,
        detail=(
            "Socrata adapter dependencies are unavailable in this environment. "
            "Required modules include 'dartfx.socrata', 'dartfx.cdif', and 'dartfx.ddi.ddicodebook'. "
            f"Original import error: {err}"
        ),
    )


def _import_socrata_server_class() -> Any:
    try:
        module = import_module(SOCRATA_MODULE)
        return module.SocrataServer
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_dartfx_dependency_error(err) from err


def _import_socrata_dataset_class() -> Any:
    try:
        module = import_module(SOCRATA_MODULE)
        return module.SocrataDataset
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_dartfx_dependency_error(err) from err


def _import_socrata_dcat_generator() -> Any:
    try:
        module = import_module(SOCRATA_MODULE)
        return module.DcatGenerator
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_dartfx_dependency_error(err) from err


def _import_socrata_cdif_module() -> Any:
    try:
        return import_module(SOCRATA_CDIF_MODULE)
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_dartfx_dependency_error(err) from err


def _import_cdif_object_reference() -> Any:
    try:
        module = import_module(CDIF_COMMON_MODULE)
        return module.ObjectReference
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_dartfx_dependency_error(err) from err


def _import_load_server_profile() -> Any:
    try:
        module = import_module(SOCRATA_MODULE)
        return module.load_server_profile
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_dartfx_dependency_error(err) from err


def _import_loadxmlstring() -> Any:
    try:
        module = import_module(DDI_MODULE)
        return module.loadxmlstring
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_dartfx_dependency_error(err) from err


def _import_codebook_to_cdif_graph() -> Any:
    try:
        module = import_module(DDI_UTILS_MODULE)
        return module.codebook_to_cdif_graph
    except (ModuleNotFoundError, AttributeError) as err:
        raise _missing_dartfx_dependency_error(err) from err


def _is_non_tabular_error(err: ValueError) -> bool:
    return "requires a tabular dataset" in str(err)


def _normalize_cdif_profiles(profiles: list[str] | None) -> tuple[bool, list[str]]:
    """Parse requested CDIF profile names into ``(is_all, normalized_profiles)``."""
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


def _serialize_cdif_models(generator: Any, models: Any, rdf_format: str) -> str:
    """Serialize CDIF model(s) preserving JSON-LD framing and supporting all RDF formats."""
    fmt = rdf_format.strip().lower()
    if fmt in ("json", "json-ld", "jsonld"):
        return cast(str, generator.to_jsonld(models, indent=2))
    if fmt == "ntriples":
        return cast(str, generator.serialize(models, flavor="nt"))
    if fmt == "trig":
        graph = generator.to_rdf_graph(models)
        raw = graph.serialize(format="trig")
        return raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
    return cast(str, generator.serialize(models, flavor=fmt))


def create_socrata_server(host: str) -> Any:
    socrata_server_class = _import_socrata_server_class()
    return socrata_server_class(host=host)


def get_socrata_server_profile(host: str) -> dict[str, Any]:
    load_server_profile = _import_load_server_profile()
    profile = load_server_profile(host)
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail=f"No custom-fields profile found for Socrata host '{host}'.",
        )
    if hasattr(profile, "model_dump"):
        return cast(dict[str, Any], profile.model_dump(mode="json"))
    return cast(dict[str, Any], profile)


def search_socrata_catalog(
    server: Any,
    q: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
    order: str | None = None,
    sort_order: str | None = None,
    categories: str | None = None,
    domains: str | None = None,
    output: str = "native",
    rdf_format: str = "json-ld",
) -> str:
    """Search a Socrata catalog via the Discovery API, returning native JSON or CDIF Discovery metadata."""
    try:
        results = server.search_datasets(
            q=q,
            limit=limit,
            offset=offset,
            order=order,
            sort_order=sort_order,
            categories=categories,
            domains=domains,
        )
    except Exception as err:
        raise HTTPException(status_code=502, detail=f"Socrata catalog search failed: {err}") from err

    out_mode = output.strip().lower()
    if out_mode == "native":
        return json.dumps(results, default=str)
    if out_mode == "cdif":
        cdif_mod = _import_socrata_cdif_module()
        generator = cdif_mod.CdifGenerator(server=server)
        models = generator.build_from_search_results(results)
        return _serialize_cdif_models(generator, models, rdf_format=rdf_format)
    raise HTTPException(
        status_code=400,
        detail=f"Unsupported search output '{output}'. Supported values: native, cdif.",
    )


class SocrataAdapter(DatasetProvider):
    """
    Adapter implementing the DatasetProvider interface for Socrata datasets.
    Wraps the dartfx logic for Socrata into asynchronous FastAPI-compatible methods.
    """

    def __init__(self, server: Any, dataset_id: str):
        self.server = server
        self.dataset_id = dataset_id
        self._dataset: Any | None = None

    @property
    def dataset(self) -> Any:
        if self._dataset is None:
            try:
                socrata_dataset_class = _import_socrata_dataset_class()
                self._dataset = socrata_dataset_class(server=self.server, id=self.dataset_id)
            except HTTPException:
                raise
            except Exception as err:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"Dataset {self.dataset_id} could not be initialized or found on "
                        f"Socrata host {self.server.host}. Error: {err}"
                    ),
                ) from err
        return self._dataset

    async def get_cdif(
        self,
        profiles: list[str] | None = None,
        format: str = "json-ld",
        include_variables: bool = True,
        include_computed: bool = False,
        include_stats: bool = True,
        include_codes: bool = False,
        max_codes: int = 20,
    ) -> str:
        try:
            is_all, requested = _normalize_cdif_profiles(profiles)
            cdif_mod = _import_socrata_cdif_module()
            generator = cdif_mod.CdifGenerator(server=self.dataset.server)

            if is_all:
                active = ["discovery", "data_description"] if self.dataset.is_tabular else ["discovery"]
            else:
                active = requested

            if active == ["discovery"]:
                model = generator.build_discovery(
                    self.dataset,
                    include_variables=include_variables,
                    include_computed=include_computed,
                )
            elif active == ["data_description"]:
                model = generator.build_data_description(
                    self.dataset,
                    include_computed=include_computed,
                    include_stats=include_stats,
                    include_codes=include_codes,
                    max_codes=max_codes,
                )
            else:
                # Combined discovery + data_description: CdifDataDescriptionDataset already
                # carries all Core + Discovery fields plus variable/statistics descriptions.
                model = generator.build_data_description(
                    self.dataset,
                    include_computed=include_computed,
                    include_stats=include_stats,
                    include_codes=include_codes,
                    max_codes=max_codes,
                )
                object_ref_cls = _import_cdif_object_reference()
                desired_uris = [
                    cdif_mod.CDIF_CORE_PROFILE_URI,
                    cdif_mod.CDIF_DISCOVERY_PROFILE_URI,
                    cdif_mod.CDIF_DATA_DESCRIPTION_PROFILE_URI,
                ]
                if model.subject_of is not None:
                    model.subject_of.conforms_to = [object_ref_cls(id=uri) for uri in desired_uris]
                model.validate_conformance(strict=True)

            return _serialize_cdif_models(generator, model, rdf_format=format)
        except HTTPException:
            raise
        except ValueError as err:
            if _is_non_tabular_error(err):
                raise HTTPException(status_code=422, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred generating CDIF: {err}") from err

    async def get_croissant(
        self,
        include_computed: bool = False,
        include_codes: bool = True,
        max_codes: int = 100,
        croissant_version: str = "1.1",
        include_variables: bool = True,
        max_variables: int | None = None,
    ) -> dict[str, Any]:
        try:
            if not getattr(self.dataset, "is_tabular", True):
                raise HTTPException(
                    status_code=422,
                    detail=f"Croissant generation requires a tabular dataset; '{self.dataset_id}' is not tabular.",
                )
            if croissant_version.startswith("1.1"):
                from fairproxy_api.routers.crosswalk import get_crosswalk_engine

                engine = get_crosswalk_engine()
                convert_kwargs: dict[str, Any] = {
                    "include_computed": include_computed,
                    "include_codes": include_codes,
                    "max_codes": max_codes,
                    "include_variables": include_variables,
                }
                if max_variables is not None:
                    convert_kwargs["max_variables"] = max_variables
                res = engine.convert(
                    self.dataset,
                    source_spec="socrata@2.1",
                    target_spec=f"croissant@{croissant_version}",
                    **convert_kwargs,
                )
                return cast(dict[str, Any], res.output)

            croissant = self.dataset.get_croissant(
                include_computed=include_computed,
                include_codes=include_codes,
                max_codes=max_codes,
                include_variables=include_variables,
                max_variables=max_variables,
            )
            if croissant is None:
                raise HTTPException(status_code=500, detail="Failed to generate Croissant metadata.")
            return cast(dict[str, Any], croissant.to_json())
        except HTTPException:
            raise
        except ValueError as err:
            if _is_non_tabular_error(err):
                raise HTTPException(status_code=422, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred generating Croissant: {err}") from err

    async def get_dcat_graph(self, profile: str = "ap-hvd") -> Graph:
        try:
            dcat_generator_class = _import_socrata_dcat_generator()
            generator = dcat_generator_class(self.dataset.server, profile=profile)
            generator.add_dataset(self.dataset)
            return cast(Graph, generator.get_graph())
        except HTTPException:
            raise
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred generating DCAT: {err}") from err

    async def get_ddi_cdif_graph(
        self,
        use_skos: bool = True,
        cdif_variable_count_limit: int = 100,
        include_variables: bool = True,
    ) -> Graph:
        try:
            if include_variables and len(self.dataset.variables) > cdif_variable_count_limit:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        "This service does not support datasets with more than "
                        f"{cdif_variable_count_limit} variables due to size limitations."
                    ),
                )

            xml_content = self.dataset.get_ddi_codebook(include_variables=include_variables)
            loadxmlstring = _import_loadxmlstring()
            codebook_to_cdif_graph = _import_codebook_to_cdif_graph()
            codebook = loadxmlstring(xml_content)
            return cast(Graph, codebook_to_cdif_graph(codebook, use_skos=use_skos, include_variables=include_variables))
        except HTTPException:
            raise
        except ValueError as err:
            if _is_non_tabular_error(err):
                raise HTTPException(status_code=422, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred generating DDI-CDIF: {err}") from err

    async def get_ddi_codebook_xml(
        self,
        pretty: bool = False,
        category_count_threshold: int = 500,
        codebook_version: str = "2.6",
        include_variables: bool = True,
        max_variables: int | None = None,
        source: str = "xml",
    ) -> str:
        del source
        try:
            xml_content = self.dataset.get_ddi_codebook(
                category_count_threshold=category_count_threshold,
                codebook_version=codebook_version,
                include_variables=include_variables,
                max_variables=max_variables,
            )
            if not xml_content:
                raise HTTPException(status_code=500, detail="DDI Codebook XML is empty.")

            if pretty:
                try:
                    xml_content_bytes = xml_content.encode("utf-8") if isinstance(xml_content, str) else xml_content
                    root = etree.fromstring(xml_content_bytes)
                    etree.indent(root, space="  ")
                    return etree.tostring(root, encoding="utf-8").decode("utf-8")
                except etree.XMLSyntaxError:
                    # Fallback to raw if pretty printing fails
                    pass
            return cast(str, xml_content)
        except HTTPException:
            raise
        except ValueError as err:
            if _is_non_tabular_error(err):
                raise HTTPException(status_code=422, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred generating DDI Codebook: {err}") from err

    async def get_ddi_lifecycle(
        self,
        version: str = "4.0",
        packaging: str = "instance",
        include_variables: bool = True,
        max_variables: int | None = None,
    ) -> tuple[str, str]:
        try:
            import json as _json

            from fairproxy_api.routers.crosswalk import get_crosswalk_engine

            xml_content = self.dataset.get_ddi_codebook()
            engine = get_crosswalk_engine()
            convert_kwargs: dict[str, Any] = {
                "packaging": packaging,
                "include_variables": include_variables,
            }
            if max_variables is not None:
                convert_kwargs["max_variables"] = max_variables
            result = engine.convert(xml_content, source_spec="ddi-c", target_spec=f"ddi-l@{version}", **convert_kwargs)
            output = result.output
            if isinstance(output, str):
                return output, "application/xml"
            if hasattr(output, "model_dump_json"):
                return str(output.model_dump_json(indent=2, by_alias=True, exclude_none=True)), "application/json"
            return _json.dumps(output, indent=2, default=str), "application/json"
        except HTTPException:
            raise
        except ValueError as err:
            if _is_non_tabular_error(err):
                raise HTTPException(status_code=422, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred generating DDI-Lifecycle: {err}") from err

    async def get_fairschema(
        self,
        file_id: str | None = None,
        include_variables: bool = True,
        max_variables: int | None = None,
    ) -> dict[str, Any]:
        try:
            if not getattr(self.dataset, "is_tabular", True):
                raise HTTPException(
                    status_code=422,
                    detail=f"FAIRSchema generation requires a tabular dataset; '{self.dataset_id}' is not tabular.",
                )
            from fairproxy_api.routers.crosswalk import get_crosswalk_engine

            engine = get_crosswalk_engine()
            kwargs: dict[str, Any] = {"as_dict": True, "include_variables": include_variables}
            if file_id:
                kwargs["file_id"] = file_id
            if max_variables is not None:
                kwargs["max_variables"] = max_variables
            result = engine.convert(self.dataset, source_spec="socrata@2.1", target_spec="fairschema", **kwargs)
            return cast(dict[str, Any], result.output)
        except HTTPException:
            raise
        except ValueError as err:
            if _is_non_tabular_error(err):
                raise HTTPException(status_code=422, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred generating FAIRSchema: {err}") from err

    async def get_fair_metadata(self) -> dict[str, list[dict[str, Any]]]:
        try:
            fair_meta = self.dataset.get_fair_metadata()
            result: dict[str, list[dict[str, Any]]] = {}
            for concept_id, items in fair_meta.items():
                result[concept_id] = [
                    item.model_dump(mode="json") if hasattr(item, "model_dump") else dict(item) for item in items
                ]
            return result
        except HTTPException:
            raise
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred resolving FAIR metadata: {err}") from err

    async def get_markdown(self, sections: list[str] | None = None) -> str:
        try:
            md_content = self.dataset.get_markdown(sections=sections)
            if md_content is None:
                raise HTTPException(status_code=500, detail="Markdown response is unexpectedly None.")
            return cast(str, md_content)
        except HTTPException:
            raise
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred generating Markdown: {err}") from err

    async def get_native_socrata_data(self) -> dict[str, Any]:
        try:
            return cast(dict[str, Any], self.dataset.data)
        except Exception as err:
            raise HTTPException(
                status_code=500,
                detail=f"An error occurred retrieving Socrata native data: {err}",
            ) from err

    async def get_native_data(self, include_variables: bool = True) -> dict[str, Any]:
        data = await self.get_native_socrata_data()
        if not include_variables and "columns" in data:
            trimmed = dict(data)
            trimmed.pop("columns", None)
            return trimmed
        return data

    async def get_code_snippet(self, environment: str, options: dict[str, Any] | None = None) -> str:
        try:
            code = self.dataset.get_code(environment, options=options)
            if code is None:
                raise HTTPException(
                    status_code=501,
                    detail=(
                        f"Code snippet for environment '{environment}' is not available "
                        "or not implemented for this dataset."
                    ),
                )
            return cast(str, code)
        except ValueError as err:
            if _is_non_tabular_error(err):
                raise HTTPException(status_code=422, detail=str(err)) from err
            raise HTTPException(status_code=501, detail=str(err)) from err
        except HTTPException:
            raise
        except Exception as err:
            raise HTTPException(
                status_code=500, detail=f"An error occurred getting code snippet for env '{environment}': {err}"
            ) from err


class SocrataCatalogAdapter(CatalogProvider):
    """
    Adapter implementing the CatalogProvider interface for Socrata catalog/server metadata.
    """

    def __init__(self, server: Any):
        self.server = server

    async def get_dcat_graph(self, profile: str = "ap-hvd") -> Graph:
        try:
            dcat_generator_class = _import_socrata_dcat_generator()
            generator = dcat_generator_class(self.server, profile=profile)
            return cast(Graph, generator.get_graph())
        except HTTPException:
            raise
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"An error occurred generating catalog DCAT: {err}") from err
