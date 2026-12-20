from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

from fairproxy_api.dependencies import get_socrata_server
from fairproxy_api.main import app
from fastapi.testclient import TestClient

from dartfx.socrata import SocrataServer

client = TestClient(app)


TABULAR_DATASET_PAYLOAD: dict[str, Any] = {
    "id": "abcd-1234",
    "name": "Sample Civic Incidents",
    "assetType": "dataset",
    "description": "<p>Synthetic tabular dataset for testing CDIF and DCAT profiles.</p>",
    "category": "Public Safety",
    "tags": ["incidents", "safety"],
    "createdAt": 1700000000,
    "publicationDate": 1700100000,
    "rowsUpdatedAt": 1700200000,
    "viewLastModified": 1700200000,
    "licenseId": "CC_BY_4_0",
    "license": {
        "name": "Creative Commons Attribution 4.0",
        "termsLink": "https://creativecommons.org/licenses/by/4.0/",
    },
    "grants": [{"inherited": False, "type": "viewer", "flags": ["public"]}],
    "rowIdentifierColumnId": 101,
    "metadata": {
        "custom_fields": {
            "Publishing Details": {
                "Publishing frequency": "Daily",
                "Department": "Office of Civic Innovation",
            }
        }
    },
    "columns": [
        {
            "id": 101,
            "name": "Incident ID",
            "fieldName": "incident_id",
            "dataTypeName": "number",
            "renderTypeName": "number",
            "description": "Unique numeric incident identifier",
            "position": 1,
            "cachedContents": {
                "count": 250,
                "non_null": 250,
                "null": 0,
                "cardinality": 250,
                "smallest": "1",
                "largest": "250",
            },
        },
        {
            "id": 102,
            "name": "Status",
            "fieldName": "status",
            "dataTypeName": "text",
            "renderTypeName": "text",
            "description": "Current status of the incident",
            "position": 2,
            "cachedContents": {
                "count": 250,
                "non_null": 245,
                "null": 5,
                "cardinality": 2,
                "top": [
                    {"item": "Closed", "count": "200"},
                    {"item": "Open", "count": "45"},
                ],
            },
        },
    ],
}

NON_TABULAR_DATASET_PAYLOAD: dict[str, Any] = {
    "id": "file-9876",
    "name": "Annual Civic Report PDF",
    "assetType": "file",
    "description": "A non-tabular PDF report asset.",
    "createdAt": 1700000000,
    "viewLastModified": 1700200000,
    "blobFilename": "annual_report.pdf",
    "blobMimeType": "application/pdf",
    "blobFileSize": 1048576,
    "columns": [],
}

SEARCH_RESULTS_PAYLOAD: dict[str, Any] = {
    "results": [
        {
            "resource": {
                "id": "abcd-1234",
                "name": "Sample Civic Incidents",
                "description": "Synthetic search result.",
                "updatedAt": "2026-11-20T00:00:00.000Z",
                "createdAt": "2026-01-01T00:00:00.000Z",
                "columns_field_name": ["incident_id", "status"],
                "columns_name": ["Incident ID", "Status"],
                "columns_datatype": ["Number", "Text"],
                "columns_description": ["Unique ID", "Incident status"],
            },
            "classification": {
                "domain_category": "Public Safety",
                "domain_tags": ["incidents"],
            },
            "metadata": {
                "domain": "data.sfgov.org",
                "license": "https://creativecommons.org/licenses/by/4.0/",
            },
            "permalink": "https://data.sfgov.org/d/abcd-1234",
        }
    ]
}


def _make_mock_server(host: str = "data.sfgov.org") -> SocrataServer:
    server = SocrataServer(host=host)
    server.memory_cache["abcd-1234"] = TABULAR_DATASET_PAYLOAD
    server.memory_cache["file-9876"] = NON_TABULAR_DATASET_PAYLOAD
    return server


def test_cdif_discovery_and_data_description_tabular() -> None:
    server = _make_mock_server()
    get_socrata_server.cache_clear()
    with patch("fairproxy_api.adapters.socrata.create_socrata_server", return_value=server):
        # 1. Discovery profile (JSON-LD framed)
        res_disc = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/cdif/discovery")
        assert res_disc.status_code == 200
        assert res_disc.headers["content-type"] == "application/ld+json"
        disc_json = res_disc.json()
        assert "@context" in disc_json
        conforms = [c["@id"] for c in disc_json["schema:subjectOf"]["dcterms:conformsTo"]]
        assert "https://w3id.org/cdif/discovery/2.0" in conforms
        assert "https://w3id.org/cdif/data_description/2.0" not in conforms

        # 2. Data description profile with codes and Turtle serialization
        res_dd_ttl = client.get(
            "/socrata/data.sfgov.org/abcd-1234/cdif/data_description?include_stats=true&include_codes=true&format=ttl"
        )
        assert res_dd_ttl.status_code == 200
        assert res_dd_ttl.headers["content-type"] == "text/turtle; charset=utf-8"
        assert "cdi:" in res_dd_ttl.text or "schema:" in res_dd_ttl.text

        # 3. Profile alias (/cdif/data-description)
        res_alias = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/cdif/data-description")
        assert res_alias.status_code == 200
        alias_json = res_alias.json()
        assert "schema:variableMeasured" in alias_json

        # 4. Unified combined /cdif endpoint (declares core + discovery + data_description)
        res_all = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/cdif")
        assert res_all.status_code == 200
        all_json = res_all.json()
        conforms_all = [c["@id"] for c in all_json["schema:subjectOf"]["dcterms:conformsTo"]]
        assert "https://w3id.org/cdif/core/2.0" in conforms_all
        assert "https://w3id.org/cdif/discovery/2.0" in conforms_all
        assert "https://w3id.org/cdif/data_description/2.0" in conforms_all
        assert "schema:variableMeasured" in all_json

        # 5. Invalid CDIF profile returns 400
        res_bad = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/cdif/unknown_profile")
        assert res_bad.status_code == 400


def test_non_tabular_asset_handling() -> None:
    server = _make_mock_server()
    get_socrata_server.cache_clear()
    with patch("fairproxy_api.adapters.socrata.create_socrata_server", return_value=server):
        # Unified /cdif gracefully falls back to discovery for non-tabular assets
        res_cdif = client.get("/datasets/urn:socrata:data.sfgov.org:file-9876/cdif")
        assert res_cdif.status_code == 200
        conforms = [c["@id"] for c in res_cdif.json()["schema:subjectOf"]["dcterms:conformsTo"]]
        assert "https://w3id.org/cdif/discovery/2.0" in conforms
        assert "https://w3id.org/cdif/data_description/2.0" not in conforms

        # Explicit data_description returns 422
        assert client.get("/datasets/urn:socrata:data.sfgov.org:file-9876/cdif/data_description").status_code == 422
        assert (
            client.get("/datasets/urn:socrata:data.sfgov.org:file-9876/cdif?profiles=data_description").status_code
            == 422
        )

        # Tabular-only endpoints return 422 on non-tabular assets
        assert client.get("/datasets/urn:socrata:data.sfgov.org:file-9876/croissant").status_code == 422
        assert client.get("/datasets/urn:socrata:data.sfgov.org:file-9876/ddi/codebook").status_code == 422
        assert client.get("/socrata/data.sfgov.org/file-9876/syntax/python-polars").status_code == 422


def test_ddi_cdif_route_does_not_collide_with_cdif() -> None:
    server = _make_mock_server()
    get_socrata_server.cache_clear()
    with patch("fairproxy_api.adapters.socrata.create_socrata_server", return_value=server):
        # Calling /ddi/cdif on non-tabular hits get_ddi_cdif_graph (422), NOT /cdif (200)
        res = client.get("/datasets/urn:socrata:data.sfgov.org:file-9876/ddi/cdif")
        assert res.status_code == 422
        assert "DDI-Codebook" in res.json()["detail"]


def test_dcat_profiles_and_invalid_profile() -> None:
    server = _make_mock_server()
    get_socrata_server.cache_clear()
    with patch("fairproxy_api.adapters.socrata.create_socrata_server", return_value=server):
        for profile in ("us", "w3c", "ap", "ap-hvd"):
            res = client.get(f"/datasets/urn:socrata:data.sfgov.org:abcd-1234/dcat?profile={profile}&format=ttl")
            assert res.status_code == 200
            assert "dcat:Dataset" in res.text

        res_invalid = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/dcat?profile=invalid")
        assert res_invalid.status_code == 400


def test_syntax_options_and_fair_metadata_and_profile() -> None:
    server = _make_mock_server()
    get_socrata_server.cache_clear()
    with patch("fairproxy_api.adapters.socrata.create_socrata_server", return_value=server):
        # Codegen with new template + options
        res_code = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/syntax/python-polars?limit=100")
        assert res_code.status_code == 200
        assert "polars" in res_code.text.lower()
        assert "100" in res_code.text

        # FAIR custom metadata
        res_fair = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/fair-concepts")
        assert res_fair.status_code == 200
        fair_data = res_fair.json()
        assert isinstance(fair_data, dict)

        # Socrata server profile
        res_profile = client.get("/socrata/data.cityofnewyork.us/profile")
        assert res_profile.status_code == 200
        assert res_profile.json()["hostname"] == "data.cityofnewyork.us"

        res_missing_profile = client.get("/socrata/nonexistent.example.invalid/profile")
        assert res_missing_profile.status_code == 404


def test_socrata_catalog_search_native_and_cdif() -> None:
    server = _make_mock_server()
    get_socrata_server.cache_clear()
    with (
        patch("fairproxy_api.adapters.socrata.create_socrata_server", return_value=server),
        patch.object(SocrataServer, "search_datasets", return_value=SEARCH_RESULTS_PAYLOAD),
    ):
        res_native = client.get("/socrata/data.sfgov.org/search?q=incidents&output=native")
        assert res_native.status_code == 200
        assert len(res_native.json()["results"]) == 1

        res_cdif = client.get("/socrata/data.sfgov.org/search?q=incidents&output=cdif")
        assert res_cdif.status_code == 200
        assert res_cdif.headers["content-type"] == "application/ld+json"
        payload = json.loads(res_cdif.text)
        assert "@context" in payload


def test_disabled_platforms_and_servers_registry() -> None:
    assert client.get("/datasets/urn:mtnards:rds.highvaluedata.net:catalog:dataset/dcat").status_code == 501
    assert client.get("/datasets/urn:uscensus:api.census.gov:acs/dcat").status_code == 501

    res = client.get("/servers/")
    assert res.status_code == 200
    servers = res.json()
    platforms = {s["platform"] for s in servers}
    assert {"socrata", "nada", "dataverse"} <= platforms <= {"socrata", "nada", "dataverse", "ckan"}
    assert len(servers) >= 50  # Seeded from dartfx-socrata's bundled portal registry


def test_postman_endpoint_removed() -> None:
    res = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/postman/collection")
    assert res.status_code == 404
