"""Offline tests for Dataverse integration in fairproxy-api."""

from __future__ import annotations

from typing import Any

from fairproxy_api import dependencies
from fairproxy_api.main import app
from fairproxy_api.models import Platform, ResourceInfo
from fairproxy_api.utils import resolve_resource
from fastapi.testclient import TestClient

from dartfx.dataverse import DataverseServer, ServerInstallation

SAMPLE_PID = "doi:10.7910/DVN/TEST01"
SAMPLE_HOST = "dataverse.harvard.edu"

SAMPLE_DV_JSON: dict[str, Any] = {
    "status": "OK",
    "data": {
        "identifier": "DVN/TEST01",
        "protocol": "doi",
        "authority": "10.7910",
        "persistentUrl": "https://doi.org/10.7910/DVN/TEST01",
        "publicationDate": "2024-06-15",
        "latestVersion": {
            "versionNumber": 1,
            "versionMinorNumber": 0,
            "datasetPersistentId": SAMPLE_PID,
            "license": {"name": "CC0 1.0", "uri": "http://creativecommons.org/publicdomain/zero/1.0"},
            "metadataBlocks": {
                "citation": {
                    "fields": [
                        {"typeName": "title", "value": "Proxy Dataverse Test Dataset"},
                        {
                            "typeName": "dsDescription",
                            "value": [{"dsDescriptionValue": {"value": "Testing Dataverse adapter."}}],
                        },
                        {
                            "typeName": "author",
                            "value": [{"authorName": {"value": "Smith, Alex"}}],
                        },
                        {"typeName": "subject", "value": ["Social Sciences"]},
                    ]
                }
            },
            "files": [
                {
                    "label": "data.tab",
                    "dataFile": {
                        "id": 42,
                        "filename": "data.tab",
                        "contentType": "text/tab-separated-values",
                        "filesize": 1024,
                        "UNF": "UNF:6:xyz==",
                        "tabularIngest": True,
                    },
                }
            ],
        },
    },
}

SAMPLE_DDI_XML = """<?xml version="1.0" encoding="UTF-8"?>
<codeBook xmlns="ddi:codebook:2_5" version="2.5">
  <stdyDscr><citation><titlStmt><titl>Proxy Dataverse Test Dataset</titl></titlStmt></citation></stdyDscr>
  <fileDscr ID="f42"><fileTxt><fileName>data.tab</fileName></fileTxt></fileDscr>
  <dataDscr>
    <var ID="v1" name="id" files="f42" intrvl="discrete"><labl>ID</labl><varFormat type="numeric"/></var>
  </dataDscr>
</codeBook>
"""


class _FakeDataverseServer(DataverseServer):
    def __init__(self, host: str, api_key: str | None = None) -> None:
        inst = ServerInstallation(hostname=host, name="Harvard Dataverse", country="United States")
        super().__init__(server=inst, api_key=api_key, lookup_installation=False)

    @property
    def host(self) -> str:
        return self.installation.clean_hostname

    def get_dataset(self, identifier: str) -> Any:  # noqa: ARG002
        return SAMPLE_DV_JSON

    def get_dataset_export(self, identifier: str, exporter: str) -> Any:  # noqa: ARG002
        if exporter == "ddi":
            return SAMPLE_DDI_XML
        if exporter == "schema.org":
            return '{"@context": "https://schema.org", "@type": "Dataset", "name": "Proxy Dataverse Test Dataset"}'
        if exporter == "croissant":
            return '{"@context": {"@vocab": "https://schema.org/"}, "@type": "sc:Dataset", "name": "Native Croissant"}'
        return None

    def search(self, parameters: Any) -> Any:  # noqa: ARG002
        return {
            "status": "OK",
            "data": {
                "total_count": 1,
                "items": [
                    {
                        "name": "Proxy Dataverse Test Dataset",
                        "global_id": SAMPLE_PID,
                        "url": f"https://{self.host}/dataset.xhtml?persistentId={SAMPLE_PID}",
                        "publisher": "Harvard Dataverse",
                    }
                ],
            },
        }

    def get_info_version(self) -> Any:
        return {"status": "OK", "data": {"version": "6.3"}}

    def get_info_export_formats(self) -> Any:
        return {"status": "OK", "data": {"ddi": {}}}


def test_resolve_resource_dataverse() -> None:
    cat = resolve_resource(f"urn:dataverse:{SAMPLE_HOST}")
    assert cat.platform == Platform.DATAVERSE
    assert cat.type == ResourceInfo.Type.CATALOG
    assert cat.host == SAMPLE_HOST

    ds = resolve_resource(f"dataverse:{SAMPLE_HOST}:{SAMPLE_PID}")
    assert ds.platform == Platform.DATAVERSE
    assert ds.type == ResourceInfo.Type.DATASET
    assert ds.host == SAMPLE_HOST
    assert ds.host_resource_id == SAMPLE_PID


def test_dataverse_api_key_forwarding_not_cached(monkeypatch: Any) -> None:
    created: list[tuple[str, str | None]] = []

    def _fake_create(host: str, api_key: str | None = None) -> _FakeDataverseServer:
        created.append((host, api_key))
        return _FakeDataverseServer(host, api_key=api_key)

    dependencies._get_cached_dataverse_server.cache_clear()
    monkeypatch.setattr("fairproxy_api.adapters.dataverse.create_dataverse_server", _fake_create)

    anon1 = dependencies.get_dataverse_server(SAMPLE_HOST)
    anon2 = dependencies.get_dataverse_server(SAMPLE_HOST)
    authed = dependencies.get_dataverse_server(SAMPLE_HOST, api_key="secret-token")

    assert anon1 is anon2
    assert authed is not anon1
    assert authed.api_key == "secret-token"
    assert anon1.api_key is None
    assert len(created) == 2


def test_dataverse_native_and_unified_routes(monkeypatch: Any) -> None:
    dependencies._get_cached_dataverse_server.cache_clear()
    monkeypatch.setattr(
        "fairproxy_api.adapters.dataverse.create_dataverse_server",
        lambda host, api_key=None: _FakeDataverseServer(host, api_key=api_key),
    )
    client = TestClient(app)

    # Servers list includes dataverse
    resp = client.get("/servers/?platform=dataverse")
    assert resp.status_code == 200
    assert any(s["id"] == SAMPLE_HOST for s in resp.json())

    # Catalog search (native & cdif)
    r_search = client.get(f"/dataverse/{SAMPLE_HOST}/search?q=test")
    assert r_search.status_code == 200
    assert r_search.json()["data"]["total_count"] == 1

    r_search_cdif = client.get(f"/dataverse/{SAMPLE_HOST}/search?q=test&output=cdif")
    assert r_search_cdif.status_code == 200
    assert "Proxy Dataverse Test Dataset" in r_search_cdif.text

    # Catalog DCAT
    r_cat_dcat = client.get(f"/dataverse/{SAMPLE_HOST}/dcat?format=turtle")
    assert r_cat_dcat.status_code == 200
    assert "dcat" in r_cat_dcat.text.lower()

    # Native dataset endpoints
    r_native = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/native")
    assert r_native.status_code == 200
    assert r_native.json()["data"]["identifier"] == "DVN/TEST01"

    r_ddi = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/ddi/codebook")
    assert r_ddi.status_code == 200
    assert "<codeBook" in r_ddi.text

    r_dcat = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/dcat?format=turtle")
    assert r_dcat.status_code == 200

    r_cdif = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/cdif/discovery")
    assert r_cdif.status_code == 200
    assert "Proxy Dataverse Test Dataset" in r_cdif.text
    assert "Dataverse REST API" in r_cdif.text
    assert "Dataverse Dataset JSON Endpoint" in r_cdif.text
    assert "IHSN NADA" not in r_cdif.text
    assert "NADA Study" not in r_cdif.text

    r_croissant = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/croissant")
    assert r_croissant.status_code == 200
    assert "@context" in r_croissant.json()

    r_croissant_native = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/croissant?source=native")
    assert r_croissant_native.status_code == 200
    assert r_croissant_native.json()["name"] == "Native Croissant"

    r_md = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/markdown")
    assert r_md.status_code == 200

    r_concepts = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/fair-concepts")
    assert r_concepts.status_code == 200
    assert "title" in r_concepts.json()

    r_val = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/dcat/validate")
    assert r_val.status_code == 200

    r_val_multi = client.get(f"/dataverse/{SAMPLE_HOST}/{SAMPLE_PID}/validate?specs=dcat:ap-hvd,cdif,croissant")
    assert r_val_multi.status_code == 200
    cdif_report = r_val_multi.json()["reports"]["cdif"]
    assert not any(iss.get("code") == "api.validation_error" for iss in cdif_report["issues"])

    # Unified /datasets route
    r_unified = client.get(f"/datasets/dataverse:{SAMPLE_HOST}:{SAMPLE_PID}/dcat?format=turtle")
    assert r_unified.status_code == 200
    assert "dcat" in r_unified.text.lower()


def test_landing_page_includes_dataverse() -> None:
    client = TestClient(app)
    res = client.get("/")
    assert res.status_code == 200
    html = res.text
    assert 'value="dataverse"' in html
    assert "dataverse-native-optgroup" in html
    assert "dataverse.harvard.edu" in html
    assert "X-Dataverse-key" in html
    assert "Prototype:" in html
    assert "evaluation and testing purposes only" in html
