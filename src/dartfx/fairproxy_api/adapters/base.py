from abc import ABC, abstractmethod
from typing import Any

from fastapi import HTTPException
from rdflib import Graph


class CatalogProvider(ABC):
    """
    Abstract base class enforcing a contract for catalog/server-scope metadata
    providers across heterogeneous datastores.
    """

    @abstractmethod
    def __init__(self, host: str):
        pass

    @abstractmethod
    async def get_dcat_graph(self, profile: str = "ap-hvd") -> Graph:
        """Return the W3C DCAT catalog metadata as an rdflib Graph."""
        pass


class DatasetProvider(ABC):
    """
    Abstract base class enforcing a contract for heterogeneous datastores
    exposed via the FAIRification API.
    """

    @abstractmethod
    def __init__(self, host: str, dataset_id: str):
        pass

    @abstractmethod
    async def get_cdif(
        self,
        profiles: list[str] | None = None,
        rdf_format: str = "json-ld",
        include_variables: bool = True,
        include_computed: bool = False,
        include_stats: bool = True,
        include_codes: bool = False,
        max_codes: int = 20,
    ) -> str:
        """Return native CDIF 2.0 metadata for one, multiple, or all applicable profiles."""
        pass

    @abstractmethod
    async def get_croissant(
        self,
        include_computed: bool = False,
        include_codes: bool = True,
        max_codes: int = 100,
        croissant_version: str = "1.1",
        include_variables: bool = True,
        max_variables: int | None = None,
    ) -> dict[str, Any]:
        """Return the MLCommons Croissant metadata as a dictionary."""
        pass

    @abstractmethod
    async def get_dcat_graph(self, profile: str = "ap-hvd") -> Graph:
        """Return the W3C DCAT metadata as an rdflib Graph for the requested DCAT profile."""
        pass

    @abstractmethod
    async def get_ddi_cdif_graph(
        self,
        use_skos: bool = True,
        include_variables: bool = True,
    ) -> Graph:
        """Return DDI-CDI metadata following the DDI profile recommended by CDIF as an rdflib Graph."""
        pass

    @abstractmethod
    async def get_ddi_codebook_xml(
        self,
        pretty: bool = False,
        category_count_threshold: int = 500,
        codebook_version: str = "2.6",
        include_variables: bool = True,
        max_variables: int | None = None,
        source: str | None = None,
    ) -> str:
        """Return the DDI Codebook metadata as raw XML."""
        pass

    async def get_ddi_json(self) -> dict[str, Any]:
        """Return platform-specific proprietary DDI JSON metadata (if supported)."""
        raise HTTPException(
            status_code=501,
            detail="Proprietary DDI JSON is not supported for this platform.",
        )

    @abstractmethod
    async def get_ddi_lifecycle(
        self,
        version: str = "4.0",
        packaging: str = "instance",
        include_variables: bool = True,
        max_variables: int | None = None,
        output_format: str | None = None,
    ) -> tuple[str, str]:
        """Return DDI-Lifecycle metadata (4.0 JSON/XML or 3.3 multi-namespace XML) and its media type."""
        pass

    @abstractmethod
    async def get_fairschema(
        self,
        file_id: str | None = None,
        include_variables: bool = True,
        max_variables: int | None = None,
    ) -> dict[str, Any]:
        """Return FAIR Data JSON Schema (fairschema@1.0) metadata as a dictionary."""
        pass

    @abstractmethod
    async def get_fair_metadata(self) -> dict[str, list[dict[str, Any]]]:
        """Return resolved FAIR custom metadata fields for this dataset."""
        pass

    @abstractmethod
    async def get_markdown(self, sections: list[str] | None = None) -> str:
        """Return a markdown-formatted description of this dataset."""
        pass

    @abstractmethod
    async def get_native_data(self, include_variables: bool = True) -> dict[str, Any]:
        """Return platform-native metadata/payload for this dataset."""
        pass

    @abstractmethod
    async def get_code_snippet(self, environment: str, options: dict[str, Any] | None = None) -> str:
        """Return a generated client code snippet for this dataset."""
        pass
