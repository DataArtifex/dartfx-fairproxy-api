"""Offline unit tests for IHSN NADA integration in dartfx-fairproxy-api."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from fairproxy_api.main import app
from fairproxy_api.models import Platform, ResourceInfo
from fairproxy_api.utils import resolve_resource
from fastapi.testclient import TestClient

from dartfx.nada import NadaServer

client = TestClient(app)

AFG_XML_PATH = Path(__file__).parents[2] / "ddi-toolkit" / "tests" / "data" / "codebook" / "AFG_2021_WBCS_v01_M.xml"

SAMPLE_AFG_XML = """<?xml version="1.0" encoding="UTF-8"?>
<codeBook version="2.5" ID="AFG_2021_WBCS_v01_M" xml:lang="en" xmlns="ddi:codebook:2_5">
  <stdyDscr>
    <citation>
      <titlStmt><titl>World Bank Group Country Survey 2021</titl><IDNo agency="doi">10.48529/afg-2021</IDNo></titlStmt>
      <distStmt><distDate date="2021-05-27">2021-05-27</distDate></distStmt>
    </citation>
    <stdyInfo>
      <abstract>Afghanistan country survey sample metadata.</abstract>
      <sumDscr><nation abbr="AFG">Afghanistan</nation></sumDscr>
    </stdyInfo>
  </stdyDscr>
  <fileDscr ID="F1"><fileTxt><fileName>afg_2021.csv</fileName></fileTxt></fileDscr>
  <dataDscr>
    <var ID="V1" name="v1" files="F1" dcml="0"><labl>Var 1</labl><varFormat type="numeric"/></var>
    <var ID="V2" name="v2" files="F1"><labl>Var 2</labl><catgry><catValu>1</catValu><labl>Yes</labl></catgry></var>
    <var ID="V3" name="v3" files="F1"><labl>Var 3</labl><varFormat type="character"/></var>
    <var ID="V4" name="v4" files="F1"><labl>Var 4</labl><varFormat type="numeric"/></var>
    <var ID="V5" name="v5" files="F1"><labl>Var 5</labl><varFormat type="numeric"/></var>
    <var ID="V6" name="v6" files="F1"><labl>Var 6</labl><varFormat type="numeric"/></var>
    <var ID="V7" name="v7" files="F1"><labl>Var 7</labl><varFormat type="numeric"/></var>
    <var ID="V8" name="v8" files="F1"><labl>Var 8</labl><varFormat type="numeric"/></var>
  </dataDscr>
</codeBook>
"""

MULTI_FILE_DDI_XML = """<?xml version="1.0" encoding="UTF-8"?>
<codeBook version="2.5" ID="MULTI_NADA_2025" xml:lang="en" xmlns="ddi:codebook:2_5">
  <stdyDscr>
    <citation>
      <titlStmt>
        <titl>Multi-File NADA Survey 2025</titl>
        <IDNo agency="doi">10.48529/multi.2025</IDNo>
      </titlStmt>
      <distStmt>
        <distDate date="2025-05-01">2025-05-01</distDate>
      </distStmt>
    </citation>
    <stdyInfo>
      <abstract>Multi-file survey for testing FairProxy NADA endpoints.</abstract>
      <sumDscr><nation abbr="KEN">Kenya</nation></sumDscr>
    </stdyInfo>
  </stdyDscr>
  <fileDscr ID="F1">
    <fileTxt><fileName>hh.csv</fileName><dimensns><caseQnty>50</caseQnty><varQnty>1</varQnty></dimensns></fileTxt>
  </fileDscr>
  <fileDscr ID="F2">
    <fileTxt><fileName>ind.csv</fileName><dimensns><caseQnty>200</caseQnty><varQnty>3</varQnty></dimensns></fileTxt>
  </fileDscr>
  <dataDscr>
    <var ID="V1" name="hh_id" files="F1" dcml="0"><labl>HH ID</labl><varFormat type="numeric"/></var>
    <var ID="V2" name="person_id" files="F2" dcml="0"><labl>Person ID</labl><varFormat type="numeric"/></var>
    <var ID="V3" name="age" files="F2" dcml="0"><labl>Age</labl><varFormat type="numeric"/></var>
    <var ID="V4" name="sex" files="F2">
      <labl>Sex</labl>
      <catgry><catValu>1</catValu><labl>Female</labl></catgry>
      <catgry><catValu>2</catValu><labl>Male</labl></catgry>
    </var>
  </dataDscr>
</codeBook>
"""

STUDY_JSON: dict[str, Any] = {
    "dataset": {
        "id": 4242,
        "idno": "AFG_2021_WBCS_v01_M",
        "title": "World Bank Group Country Survey 2021",
        "doi": "10.48529/afg-2021",
        "type": "survey",
        "repositoryid": "WBCS",
        "data_access_type": "public",
        "changed": "2024-02-10T12:00:00Z",
    }
}

DOC_STUDY_JSON: dict[str, Any] = {
    "dataset": {
        "id": 777,
        "idno": "DOC_ONLY_2025",
        "title": "National Statistical Yearbook 2025",
        "abstract": "Non-microdata PDF report.",
        "type": "document",
        "nation": "Kenya",
        "data_access_type": "open",
        "changed": "2025-02-01",
    }
}


def _build_mock_nada_server(with_ddi: bool = True, multifile: bool = False) -> NadaServer:
    server = NadaServer("microdata.worldbank.org", lookup_installation=True)
    if with_ddi:
        xml = (
            MULTI_FILE_DDI_XML
            if multifile
            else (AFG_XML_PATH.read_text(encoding="utf-8") if AFG_XML_PATH.exists() else SAMPLE_AFG_XML)
        )
        server.get_study = MagicMock(return_value=STUDY_JSON)  # type: ignore[method-assign]
        server.get_study_json = MagicMock(return_value=None)  # type: ignore[method-assign]
        server.get_study_ddi = MagicMock(return_value=xml)  # type: ignore[method-assign]
        server.get_study_resources = MagicMock(  # type: ignore[method-assign]
            return_value=[{"title": "Questionnaire", "filename": "https://microdata.worldbank.org/q.pdf"}]
        )
        server.get_study_croissant = MagicMock(  # type: ignore[method-assign]
            return_value={"@context": "https://schema.org/", "name": "Native NADA Croissant"}
        )
        server.get_study_schema = MagicMock(  # type: ignore[method-assign]
            return_value={"@context": "https://schema.org/", "@type": "Dataset", "name": "Schema.org Study"}
        )
    else:
        server.get_study = MagicMock(return_value=DOC_STUDY_JSON)  # type: ignore[method-assign]
        server.get_study_json = MagicMock(return_value=None)  # type: ignore[method-assign]
        server.get_study_ddi = MagicMock(return_value=None)  # type: ignore[method-assign]
        server.get_study_resources = MagicMock(return_value=[])  # type: ignore[method-assign]
        server.get_study_croissant = MagicMock(return_value=None)  # type: ignore[method-assign]
        server.get_study_schema = MagicMock(return_value=None)  # type: ignore[method-assign]

    server.get_collections = MagicMock(return_value=[{"id": 1, "repositoryid": "WBCS", "title": "WBCS"}])  # type: ignore[method-assign]
    server.search = MagicMock(  # type: ignore[method-assign]
        return_value={
            "result": {
                "total": 1,
                "rows": [
                    {
                        "id": 4242,
                        "idno": "AFG_2021_WBCS_v01_M",
                        "title": "World Bank Group Country Survey 2021",
                        "nation": "Afghanistan",
                        "year_start": 2020,
                        "year_end": 2021,
                        "type": "survey",
                        "data_access_type": "public",
                        "changed": "2024-02-10",
                    }
                ],
            }
        }
    )
    return server


def test_resolve_nada_and_ihsnnada_urns() -> None:
    for prefix in ("nada", "urn:nada", "ihsnnada", "urn:ihsnnada"):
        info = resolve_resource(f"{prefix}:microdata.worldbank.org:AFG_2021_WBCS_v01_M")
        assert info.platform == Platform.NADA
        assert info.type == ResourceInfo.Type.DATASET
        assert info.host == "microdata.worldbank.org"
        assert info.host_resource_id == "AFG_2021_WBCS_v01_M"

    doi_info = resolve_resource("urn:nada:catalog.ihsn.org:doi:10.48529/abc")
    assert doi_info.platform == Platform.NADA
    assert doi_info.host_resource_id == "doi:10.48529/abc"

    cat_info = resolve_resource("nada:microdata.worldbank.org")
    assert cat_info.platform == Platform.NADA
    assert cat_info.type == ResourceInfo.Type.CATALOG


def test_servers_filter_nada_and_ihsnnada() -> None:
    res_nada = client.get("/servers/?platform=nada")
    assert res_nada.status_code == 200
    nada_servers = res_nada.json()
    assert len(nada_servers) >= 50
    assert all(s["platform"] == "nada" for s in nada_servers)

    res_alias = client.get("/servers/?platform=ihsnnada")
    assert res_alias.status_code == 200
    assert len(res_alias.json()) == len(nada_servers)


def test_unified_and_native_nada_endpoints() -> None:
    mock_srv = _build_mock_nada_server(with_ddi=True, multifile=False)
    with (
        patch("fairproxy_api.dependencies.get_nada_server", return_value=mock_srv),
        patch("fairproxy_api.routers.nada.get_nada_server", return_value=mock_srv),
    ):
        # CDIF 2.0 unified & Turtle
        r_cdif = client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/cdif?max_variables=5")
        assert r_cdif.status_code == 200
        cdif_doc = r_cdif.json()
        assert cdif_doc["schema:name"] == "World Bank Group Country Survey 2021"
        assert r_cdif.headers.get("X-Fairproxy-Truncated") == "true"

        r_ttl = client.get(
            "/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/cdif/discovery?format=ttl&max_variables=3"
        )
        assert r_ttl.status_code == 200
        assert "text/turtle" in r_ttl.headers["content-type"]

        # DCAT
        r_dcat = client.get("/datasets/urn:ihsnnada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/dcat?profile=us")
        assert r_dcat.status_code == 200

        # Croissant (ddi default & native)
        r_cr_ddi = client.get("/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/croissant")
        assert r_cr_ddi.status_code == 200
        assert r_cr_ddi.json()["name"] == "World Bank Group Country Survey 2021"

        r_cr_nat = client.get("/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/croissant?source=native")
        assert r_cr_nat.status_code == 200
        assert r_cr_nat.json()["name"] == "Native NADA Croissant"

        # DDI Codebook (mock study is XML-only, so test source=xml and source=auto)
        r_ddi = client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/ddi/codebook?source=xml")
        assert r_ddi.status_code == 200
        assert "<codeBook" in r_ddi.text

        r_ddi_auto = client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/ddi/codebook?source=auto")
        assert r_ddi_auto.status_code == 200
        assert "<codeBook" in r_ddi_auto.text

        # DDI-CDI water-filling + strict_limit=true -> 413
        r_cdi = client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/ddi/cdif?max_variables=5")
        assert r_cdi.status_code == 200
        assert r_cdi.headers.get("X-Fairproxy-Truncated") == "true"
        assert r_cdi.headers.get("X-Fairproxy-Included-Variables") == "5"

        r_cdi_413 = client.get(
            "/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/ddi/cdif?max_variables=5&strict_limit=true"
        )
        assert r_cdi_413.status_code == 413

        # FAIR metadata, markdown, syntax, native, resources, schema, files, variables
        assert client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/fair-concepts").status_code == 200
        assert client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/markdown").status_code == 200
        assert (
            client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/syntax/python-nada").status_code
            == 200
        )
        assert client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/native").status_code == 200
        assert client.get("/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/resources").status_code == 200
        assert client.get("/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/schema").status_code == 200
        assert client.get("/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/files").status_code == 200
        assert client.get("/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/variables").status_code == 200

        # Catalog endpoints
        r_search_cdif = client.get("/nada/microdata.worldbank.org/search?q=afghanistan&output=cdif")
        assert r_search_cdif.status_code == 200
        search_payload = json.loads(r_search_cdif.text)
        first_item = search_payload["@graph"][0] if "@graph" in search_payload else search_payload
        assert first_item["schema:name"] == "World Bank Group Country Survey 2021"
        assert client.get("/nada/microdata.worldbank.org/collections").status_code == 200
        assert client.get("/nada/microdata.worldbank.org/dcat").status_code == 200


def test_multifile_filtering_and_non_ddi_422() -> None:
    mock_multi = _build_mock_nada_server(with_ddi=True, multifile=True)
    with (
        patch("fairproxy_api.dependencies.get_nada_server", return_value=mock_multi),
        patch("fairproxy_api.routers.nada.get_nada_server", return_value=mock_multi),
    ):
        r_f2 = client.get("/nada/microdata.worldbank.org/MULTI_NADA_2025/ddi/cdif?files=F2")
        assert r_f2.status_code == 200
        assert r_f2.headers.get("X-Fairproxy-Files-Included") == "F2:3/3"

        r_vars_f1 = client.get("/nada/microdata.worldbank.org/MULTI_NADA_2025/variables?file_id=F1")
        assert r_vars_f1.status_code == 200
        assert len(r_vars_f1.json()) == 1

    mock_doc = _build_mock_nada_server(with_ddi=False)
    with patch("fairproxy_api.dependencies.get_nada_server", return_value=mock_doc):
        # Discovery / DCAT / Markdown succeed via NADA JSON fallback
        assert client.get("/datasets/nada:microdata.worldbank.org:DOC_ONLY_2025/cdif").status_code == 200
        assert client.get("/datasets/nada:microdata.worldbank.org:DOC_ONLY_2025/dcat").status_code == 200
        assert client.get("/datasets/nada:microdata.worldbank.org:DOC_ONLY_2025/markdown").status_code == 200

        # Tabular/DDI-only endpoints return 422
        assert client.get("/datasets/nada:microdata.worldbank.org:DOC_ONLY_2025/ddi/codebook").status_code == 422
        assert client.get("/datasets/nada:microdata.worldbank.org:DOC_ONLY_2025/ddi/cdif").status_code == 422
        assert (
            client.get("/datasets/nada:microdata.worldbank.org:DOC_ONLY_2025/cdif/data_description").status_code == 422
        )
        assert client.get("/datasets/nada:microdata.worldbank.org:DOC_ONLY_2025/croissant").status_code == 422


def test_landing_page_exposes_multi_platform_playground() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    html = response.text

    # Multi-platform selectors and presets
    assert "dataset-platform-select" in html
    assert "catalog-platform-select" in html
    assert "socrata:data.sfgov.org:wg3w-h783" in html
    assert "nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M" in html
    assert "nada:resources" in html
    assert "nada:variables" in html
    for host in (
        "microdata.worldbank.org",
        "catalog.ihsn.org",
        "microdata.fao.org",
        "statistics.knbs.or.ke",
        "microdata.unhcr.org",
        "microdata.nbs.go.tz",
        "anda.ine.gob.bo",
    ):
        assert host in html

    # No Socrata-only hero/metric copy
    assert "Verified Socrata Portals" not in html
    assert "bridging Socrata portals" not in html
    assert "against datasets or Socrata portals" not in html


def test_nada_json_source_of_truth_and_ddi_json_endpoint() -> None:
    nada_ddi_json: dict[str, Any] = {
        "doc_desc": {"idno": "DOC_JSON_1", "title": "JSON Source Survey 2026"},
        "study_desc": {
            "title_statement": {
                "idno": "KEN_2026_JSON_v01",
                "title": "JSON Source Survey 2026",
                "identifiers": [{"type": "doi", "identifier": "10.48529/ken-json-2026"}],
            },
            "study_info": {
                "abstract": "Survey documented purely in NADA DDI JSON.",
                "nation": [{"name": "Kenya", "abbreviation": "KEN"}],
            },
        },
        "data_files": [{"file_id": "F1", "file_name": "survey.csv", "case_count": 100, "var_count": 2}],
        "variables": [
            {"vid": "V1", "file_id": "F1", "name": "hh_id", "labl": "HH ID", "var_format": {"type": "numeric"}},
            {
                "vid": "V2",
                "file_id": "F1",
                "name": "consent",
                "labl": "Consent",
                "var_format": {"type": "numeric"},
                "var_catgry": [{"value": 1, "label": "Yes"}, {"value": 2, "label": "No"}],
            },
        ],
    }
    mock_srv = _build_mock_nada_server(with_ddi=False)
    mock_srv.get_study = MagicMock(  # type: ignore[method-assign]
        return_value={"dataset": {"id": 999, "idno": "KEN_2026_JSON_v01", "type": "survey", "data_access_type": "open"}}
    )
    mock_srv.get_study_json = MagicMock(return_value=nada_ddi_json)  # type: ignore[method-assign]

    with (
        patch("fairproxy_api.dependencies.get_nada_server", return_value=mock_srv),
        patch("fairproxy_api.routers.nada.get_nada_server", return_value=mock_srv),
    ):
        r_json = client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/ddi/json")
        assert r_json.status_code == 200
        assert r_json.json()["study_desc"]["title_statement"]["title"] == "JSON Source Survey 2026"
        assert len(r_json.json()["variables"]) == 2

        # Unified /datasets/{uri} parity for /ddi/json, /native, and /ddi/codebook?source=
        r_uni_json = client.get("/datasets/nada:microdata.worldbank.org:KEN_2026_JSON_v01/ddi/json")
        assert r_uni_json.status_code == 200
        assert len(r_uni_json.json()["variables"]) == 2

        r_native = client.get("/datasets/nada:microdata.worldbank.org:KEN_2026_JSON_v01/native")
        assert r_native.status_code == 200
        assert len(r_native.json()["variables"]) == 2

        r_native_no_vars = client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/native?include_variables=false")
        assert r_native_no_vars.status_code == 200
        assert "variables" not in r_native_no_vars.json()

        # Default /ddi/codebook synthesizes DDI 2.6 from NADA JSON; ?source=xml returns 422 when XML is absent
        r_default = client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/ddi/codebook")
        assert r_default.status_code == 200
        assert "<codeBook" in r_default.text
        assert 'version="2.6"' in r_default.text
        assert "JSON Source Survey 2026" in r_default.text
        assert client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/ddi/codebook?source=xml").status_code == 422
        r_syn = client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/ddi/codebook?source=json")
        assert r_syn.status_code == 200
        assert "<codeBook" in r_syn.text
        assert "JSON Source Survey 2026" in r_syn.text
        assert (
            client.get("/datasets/nada:microdata.worldbank.org:KEN_2026_JSON_v01/ddi/codebook?source=json").status_code
            == 200
        )
        assert client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/ddi/codebook?source=auto").status_code == 200

        # Downstream FAIR endpoints work purely from JSON
        assert client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/ddi/lifecycle").status_code == 200
        assert client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/fairschema").status_code == 200
        assert client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/cdif").status_code == 200
        assert client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/ddi/cdif").status_code == 200
        assert client.get("/nada/microdata.worldbank.org/KEN_2026_JSON_v01/croissant").status_code == 200

    # Crosswalk /detect recognizes NADA JSON
    r_det = client.post("/crosswalk/detect", json=nada_ddi_json)
    assert r_det.status_code == 200
    assert r_det.json()["spec"] == "nada"
