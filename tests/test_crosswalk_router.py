"""Tests for the /crosswalk router and new Crosswalk/DDI-L dataset endpoints."""

from __future__ import annotations

from unittest.mock import patch

from fairproxy_api.dependencies import get_nada_server, get_socrata_server
from fairproxy_api.main import app
from fastapi.testclient import TestClient

from tests.test_cdif_and_v04 import _make_mock_server as _make_socrata_mock_server
from tests.test_nada import _build_mock_nada_server

client = TestClient(app)

SAMPLE_DDI_C_XML = """<?xml version="1.0" encoding="UTF-8"?>
<codeBook xmlns="ddi:codebook:2_5" version="2.5">
  <docDscr>
    <citation>
      <titlStmt>
        <titl>Sample Household Survey 2025</titl>
        <IDNo agency="TEST">STUDY-2025-01</IDNo>
      </titlStmt>
    </citation>
  </docDscr>
  <stdyDscr>
    <citation>
      <titlStmt>
        <titl>Sample Household Survey 2025</titl>
        <IDNo agency="TEST">STUDY-2025-01</IDNo>
      </titlStmt>
      <rspStmt>
        <AuthEnty>National Statistics Office</AuthEnty>
      </rspStmt>
      <prodStmt>
        <producer>National Statistics Office</producer>
      </prodStmt>
    </citation>
    <stdyInfo>
      <abstract>A synthetic microdata survey used to test crosswalk conversion endpoints.</abstract>
      <subject>
        <keyword>households</keyword>
        <keyword>income</keyword>
      </subject>
    </stdyInfo>
  </stdyDscr>
  <fileDscr ID="F1">
    <fileTxt>
      <fileName>households.csv</fileName>
    </fileTxt>
  </fileDscr>
  <dataDscr>
    <var ID="V1" name="hh_id" files="F1">
      <labl>Household Identifier</labl>
      <varFormat type="numeric"/>
    </var>
    <var ID="V2" name="region" files="F1">
      <labl>Geographic Region</labl>
      <catgry>
        <catValu>1</catValu>
        <labl>North</labl>
      </catgry>
      <catgry>
        <catValu>2</catValu>
        <labl>South</labl>
      </catgry>
      <varFormat type="numeric"/>
    </var>
  </dataDscr>
</codeBook>
"""


def test_crosswalk_specs_endpoint() -> None:
    res = client.get("/crosswalk/specs")
    assert res.status_code == 200
    payload = res.json()
    spec_map = {item["spec"]: item for item in payload["specs"]}
    assert {"cdif", "croissant", "dcat", "ddi-c", "ddi-cdi", "ddi-l", "fairschema", "socrata"} <= set(spec_map)
    assert spec_map["dcat"]["default_ref"] == "dcat@3.0:ap-hvd"
    assert "3.3" in spec_map["ddi-l"]["versions"]
    assert "4.0" in spec_map["ddi-l"]["versions"]
    bridges = {(b["source"], b["target"]) for b in payload["bridges"]}
    assert ("ddi-c", "ddi-l") in bridges
    assert ("ddi-l", "ddi-l") in bridges


def test_crosswalk_detect_endpoint() -> None:
    res_xml = client.post("/crosswalk/detect", content=SAMPLE_DDI_C_XML, headers={"Content-Type": "application/xml"})
    assert res_xml.status_code == 200
    data = res_xml.json()
    assert data["spec"] == "ddi-c"

    res_empty = client.post("/crosswalk/detect", content="   ")
    assert res_empty.status_code == 400

    res_unknown = client.post("/crosswalk/detect", content="not a known metadata format at all")
    assert res_unknown.status_code == 422


def test_crosswalk_convert_endpoints() -> None:
    # DDI-C -> Croissant 1.1
    res_croissant = client.post(
        "/crosswalk/convert?to=croissant@1.1",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_croissant.status_code == 200
    assert "application/ld+json" in res_croissant.headers["content-type"]
    assert "X-Crosswalk-Fidelity" in res_croissant.headers
    croissant_doc = res_croissant.json()
    assert croissant_doc.get("name") == "Sample Household Survey 2025"

    # DDI-C -> FAIRSchema
    res_fs = client.post(
        "/crosswalk/convert?to=fairschema",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_fs.status_code == 200
    assert "application/json" in res_fs.headers["content-type"]
    fs_doc = res_fs.json()
    assert isinstance(fs_doc, dict)

    # DDI-C -> DCAT (default ap-hvd, Turtle)
    res_dcat = client.post(
        "/crosswalk/convert?to=dcat",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_dcat.status_code == 200
    assert "text/turtle" in res_dcat.headers["content-type"]
    assert "dcat:Dataset" in res_dcat.text

    # DDI-C -> DDI-L 4.0 (JSON) and DDI-L 3.3 (multi-namespace XML)
    res_ddil4 = client.post(
        "/crosswalk/convert?to=ddi-l@4.0",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_ddil4.status_code == 200
    assert "application/json" in res_ddil4.headers["content-type"]

    res_ddil33 = client.post(
        "/crosswalk/convert?to=ddi-l@3.3",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_ddil33.status_code == 200
    assert "application/xml" in res_ddil33.headers["content-type"]
    assert "ddi:instance:3_3" in res_ddil33.text

    # DDI-L 3.3 XML -> DDI-L 4.0 JSON via version bridge
    res_bridge = client.post(
        "/crosswalk/convert?from=ddi-l@3.3&to=ddi-l@4.0",
        content=res_ddil33.text,
        headers={"Content-Type": "application/xml"},
    )
    assert res_bridge.status_code == 200
    assert float(res_bridge.headers["X-Crosswalk-Fidelity"]) == 1.0


def test_crosswalk_assess_static_and_instance() -> None:
    res_static = client.get("/crosswalk/assess?from=ddi-l@3.3&to=ddi-l@4.0")
    assert res_static.status_code == 200
    static_doc = res_static.json()
    assert static_doc["fidelity_score"] == 1.0

    res_md = client.get("/crosswalk/assess?from=ddi-c@2.6&to=dcat:ap-hvd&format=markdown")
    assert res_md.status_code == 200
    assert "text/markdown" in res_md.headers["content-type"]
    assert "ddi-c@2.6" in res_md.text

    res_instance = client.post(
        "/crosswalk/assess?to=croissant@1.1",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_instance.status_code == 200
    inst_doc = res_instance.json()
    assert "fidelity_score" in inst_doc


def test_crosswalk_matrix_formats() -> None:
    res_json = client.get("/crosswalk/matrix?specs=ddi-c,dcat,croissant@1.1")
    assert res_json.status_code == 200
    assert "application/json" in res_json.headers["content-type"]

    res_csv = client.get("/crosswalk/matrix?specs=ddi-c,dcat&format=csv")
    assert res_csv.status_code == 200
    assert "text/csv" in res_csv.headers["content-type"]

    res_sssom = client.get("/crosswalk/matrix?specs=ddi-c,dcat&format=sssom")
    assert res_sssom.status_code == 200
    assert "text/tab-separated-values" in res_sssom.headers["content-type"]
    assert "subject_id" in res_sssom.text


def test_crosswalk_report_formats_and_landing_link() -> None:
    res_html = client.get("/crosswalk/report?specs=ddi-c,ddi-l@3.3,ddi-l@4.0,dcat")
    assert res_html.status_code == 200
    assert "text/html" in res_html.headers["content-type"]
    assert "Data Artifex Crosswalk Explorer" in res_html.text

    res_json = client.get("/crosswalk/report?specs=ddi-c,dcat&domains=variables,practices&tier=core&format=json")
    assert res_json.status_code == 200
    data = res_json.json()
    assert isinstance(data, dict)

    res_csv = client.get("/crosswalk/report?specs=ddi-c,dcat&format=csv")
    assert res_csv.status_code == 200
    assert "text/csv" in res_csv.headers["content-type"]

    res_home = client.get("/")
    assert res_home.status_code == 200
    assert "crosswalk/report" in res_home.text

    # Default HTML explorer includes all versions/profiles with defaults enabled & secondary toggles
    res_all_html = client.get("/crosswalk/report")
    assert res_all_html.status_code == 200
    assert "default_specs" in res_all_html.text
    assert "secondary-spec-pills" in res_all_html.text
    assert "ddi-l@3.3" in res_all_html.text
    assert "dcat@3.0:us" in res_all_html.text


def test_socrata_new_endpoints_croissant_11_fairschema_and_ddil() -> None:
    server = _make_socrata_mock_server()
    get_socrata_server.cache_clear()
    with patch("fairproxy_api.adapters.socrata.create_socrata_server", return_value=server):
        # Croissant 1.1 (default) via CrosswalkEngine
        res_cr11 = client.get("/socrata/data.sfgov.org/abcd-1234/croissant?croissant_version=1.1")
        assert res_cr11.status_code == 200
        cr11 = res_cr11.json()
        assert cr11.get("conformsTo") == "http://mlcommons.org/croissant/1.1"

        # FAIRSchema (unified + native)
        res_fs = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/fairschema")
        assert res_fs.status_code == 200
        assert isinstance(res_fs.json(), dict)

        res_fs_native = client.get("/socrata/data.sfgov.org/abcd-1234/fairschema")
        assert res_fs_native.status_code == 200

        # DDI-Lifecycle 4.0 (JSON) and 3.3 (XML)
        res_l4 = client.get("/datasets/urn:socrata:data.sfgov.org:abcd-1234/ddi/lifecycle?version=4.0")
        assert res_l4.status_code == 200
        assert "application/json" in res_l4.headers["content-type"]

        res_l33 = client.get("/socrata/data.sfgov.org/abcd-1234/ddi/lifecycle?version=3.3")
        assert res_l33.status_code == 200
        assert "application/xml" in res_l33.headers["content-type"]
        assert "ddi:instance:3_3" in res_l33.text

        # Non-tabular asset returns 422 on tabular-only endpoints
        assert client.get("/datasets/urn:socrata:data.sfgov.org:file-9876/fairschema").status_code == 422
        assert client.get("/datasets/urn:socrata:data.sfgov.org:file-9876/ddi/lifecycle").status_code == 422


def test_nada_new_endpoints_fairschema_and_ddil() -> None:
    server = _build_mock_nada_server()
    get_nada_server.cache_clear()
    with patch("fairproxy_api.adapters.nada.create_nada_server", return_value=server):
        res_fs = client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/fairschema")
        assert res_fs.status_code == 200
        assert isinstance(res_fs.json(), dict)

        res_fs_native = client.get("/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/fairschema")
        assert res_fs_native.status_code == 200

        res_l4 = client.get("/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/ddi/lifecycle?version=4.0")
        assert res_l4.status_code == 200
        assert "application/json" in res_l4.headers["content-type"]

        res_l33 = client.get("/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/ddi/lifecycle?version=3.3")
        assert res_l33.status_code == 200
        assert "application/xml" in res_l33.headers["content-type"]
        assert "ddi:instance:3_3" in res_l33.text


def test_include_variables_max_variables_and_ddil_packaging_across_endpoints() -> None:
    # 1. /crosswalk/convert options
    res_cr = client.post(
        "/crosswalk/convert?to=croissant@1.1&include_variables=false",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_cr.status_code == 200
    assert not res_cr.json().get("recordSet")

    res_fs = client.post(
        "/crosswalk/convert?to=fairschema&include_variables=false",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_fs.status_code == 200
    assert res_fs.json()["properties"] == {}

    res_l33_rp = client.post(
        "/crosswalk/convert?to=ddi-l@3.3&packaging=resource_package",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_l33_rp.status_code == 200
    assert "ResourcePackage" in res_l33_rp.text
    assert "StudyUnit" not in res_l33_rp.text

    res_l33_no_vars = client.post(
        "/crosswalk/convert?to=ddi-l@3.3&include_variables=false",
        content=SAMPLE_DDI_C_XML,
        headers={"Content-Type": "application/xml"},
    )
    assert res_l33_no_vars.status_code == 200
    assert "LogicalProduct" not in res_l33_no_vars.text

    # 2. Socrata dataset endpoints
    socrata_server = _make_socrata_mock_server()
    get_socrata_server.cache_clear()
    with patch("fairproxy_api.adapters.socrata.create_socrata_server", return_value=socrata_server):
        res_s_cb = client.get("/socrata/data.sfgov.org/abcd-1234/ddi/codebook?include_variables=false")
        assert res_s_cb.status_code == 200
        assert "<dataDscr>" not in res_s_cb.text

        res_s_cr = client.get("/socrata/data.sfgov.org/abcd-1234/croissant?include_variables=false")
        assert res_s_cr.status_code == 200
        assert not res_s_cr.json().get("recordSet")

        res_s_fs = client.get("/socrata/data.sfgov.org/abcd-1234/fairschema?include_variables=false")
        assert res_s_fs.status_code == 200
        assert res_s_fs.json()["properties"] == {}

        res_s_l33_rp = client.get(
            "/datasets/urn:socrata:data.sfgov.org:abcd-1234/ddi/lifecycle?version=3.3&packaging=resource_package"
        )
        assert res_s_l33_rp.status_code == 200
        assert "ResourcePackage" in res_s_l33_rp.text

    # 3. NADA dataset endpoints
    nada_server = _build_mock_nada_server()
    get_nada_server.cache_clear()
    with patch("fairproxy_api.adapters.nada.create_nada_server", return_value=nada_server):
        res_n_cb = client.get(
            "/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/ddi/codebook?source=xml&include_variables=false"
        )
        assert res_n_cb.status_code == 200
        assert "dataDscr" not in res_n_cb.text

        res_n_l33_rp = client.get(
            "/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/ddi/lifecycle?version=3.3&packaging=resource_package&include_variables=false"
        )
        assert res_n_l33_rp.status_code == 200
        assert "ResourcePackage" in res_n_l33_rp.text
        assert "LogicalProduct" not in res_n_l33_rp.text
