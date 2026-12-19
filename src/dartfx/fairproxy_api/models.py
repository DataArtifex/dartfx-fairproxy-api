from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class ServerHealthPolicy(BaseModel):
    """Per-server health polling policy overrides."""

    enabled: bool | None = Field(default=None)
    interval_minutes: int | None = Field(default=None, ge=1)
    level: Literal["liveness", "health", "status"] | None = Field(default=None)
    strategy: Literal["spread", "stalest_first", "adaptive_backoff"] | None = Field(default=None)


class PlatformInfo(BaseModel):
    id: str
    name: str


class Platform(Enum):
    CKAN = PlatformInfo(id="ckan", name="CKAN")
    OPENDATASOFT = PlatformInfo(id="opendatasoft", name="Opendatasoft")
    DKAN = PlatformInfo(id="dkan", name="DKAN")
    DATAVERSE = PlatformInfo(id="dataverse", name="Dataverse")
    NADA = PlatformInfo(id="nada", name="IHSN NADA")
    IHSNNADA = NADA
    KAGGLE = PlatformInfo(id="kaggle", name="Kaggle")
    MTNARDS = PlatformInfo(id="mtnards", name="MTNA Rich Data Services")
    POSTMAN = PlatformInfo(id="postman", name="Postman")
    USCENSUS = PlatformInfo(id="uscensus", name="U.S. Census")
    SOCRATA = PlatformInfo(id="socrata", name="Socrata")


class ServerInfo(BaseModel):
    id: str
    name: str | None = Field(default=None)
    description: str | None = Field(default=None)
    host: str | None = Field(default=None)
    home: str | None = Field(default=None)
    platform: str | None = Field(default=None)
    country_code: str | None = Field(default=None)
    custodian: dict[str, Any] | None = Field(default=None)
    domains: list[str] = Field(default_factory=list)
    publisher: list[str] = Field(default_factory=list)
    spatial: list[str] = Field(default_factory=list)
    version: str | None = Field(default=None)
    postman: dict[str, Any] | None = Field(default=None)
    health: ServerHealthPolicy | None = Field(default=None)

    @model_validator(mode="before")
    @classmethod
    def init_default_values(cls, values: Any) -> Any:
        if values.get("platform") == "ihsnnada":
            values["platform"] = "nada"
        if values.get("host") is None:
            values["host"] = values.get("id")
        if values.get("home") is None:
            values["home"] = f"https://{values.get('host')}"
            if values.get("platform") and values["platform"] == "mtnards":
                values["home"] += "/rds"
        if values.get("name") is None:
            values["name"] = values.get("id")
        return values


class SocrataServerInfo(ServerInfo):
    pass


class ResourceInfo(BaseModel):
    class Type(Enum):
        CATALOG = "Catalog"
        DATASET = "Dataset"
        PLATFORM = "Platform"
        SERVER = "Server"

    uri: str
    type: Type | None = Field(default=None)
    platform: Platform | None = Field(default=None)
    host: str | None = Field(default=None)
    host_resource_id: str | None = Field(default=None)
