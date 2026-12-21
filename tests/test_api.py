from fairproxy_api.__about__ import __version__
from fairproxy_api.dependencies import get_server_repository
from fairproxy_api.main import app
from fairproxy_api.repositories.yaml_server import YamlServerRepository
from fastapi.testclient import TestClient

client = TestClient(app)


def test_status_endpoint() -> None:
    response = client.get("/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "pass"
    assert data["version"] == __version__
    assert "releaseId" in data
    assert data["releaseId"] == "development"


def test_healthz_endpoint() -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "pass"
    assert data["version"] == __version__


def test_root_endpoint_landing_page() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "FAIRification Proxy API" in response.text


def test_landing_page_playground_html_viewer() -> None:
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    assert "sandbox-html-viewer" in html
    assert "sandbox-raw-wrapper" in html
    assert "view-html-btn" in html
    assert "view-raw-btn" in html
    assert "renderSuccessHtml" in html
    assert "renderErrorHtml" in html
    assert "renderValidationCard" in html
    assert "renderCatalogSearchCard" in html
    assert "renderDcatCard" in html
    assert "renderMetadataCard" in html
    assert "renderFairConceptsCard" in html
    assert "renderFairSchemaCard" in html
    assert "renderDdiCodebookCard" in html
    assert "renderDdiLifecycleJsonCard" in html
    assert "renderDdiLifecycleXmlCard" in html
    assert "syncCodebookVersionState" in html
    assert "syncCroissantVersionState" in html
    assert "json (synthesized, default)" in html
    assert "raw from backend" in html
    assert 'data-try-format="fairschema"' in html
    assert 'data-try-format="ddi/lifecycle"' in html
    assert 'data-try-format="validate"' in html
    assert "DDI Codebook" in html
    assert "DDI-Lifecycle" in html
    assert "FAIRSchema" in html
    assert "opt-validate-specs" in html
    assert "opt-validate-spec-cb" in html
    assert "https://github.com/DataArtifex/dartfx-fairproxy-api/issues" in html
    assert 'id="platforms"' in html
    assert 'data-try-platform="dataverse"' in html
    assert 'data-try-platform="nada"' in html
    assert 'data-try-platform="socrata"' in html
    assert "open-source-btn" in html
    assert "buildBackendLandingUrl" in html
    assert 'id="link-status"' not in html
    assert "ALPHA" in html
    assert "dataverse:{host}:{pid}" in html
    assert "nada:{host}:{idno}" in html
    assert "socrata:{host}:{id}" in html
    assert "opt-validate-level" in html
    assert "opt-ddil-format" in html
    assert "syncDdilFormatState" in html
    assert (
        '<select id="opt-validate-format">\n                            <option value="markdown">markdown</option>'
        in html
    )


def test_socrata_dcat() -> None:
    response = client.get("/socrata/data.cityofnewyork.us/uvpi-gqnh/dcat")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/ld+json"


def test_socrata_unified_dcat() -> None:
    response = client.get("/datasets/urn:socrata:data.cityofnewyork.us:uvpi-gqnh/dcat")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/ld+json"


def test_unsupported_unified_platform() -> None:
    response = client.get("/datasets/urn:mtnards:rds.highvalueata.net:catalog:dataset/dcat")
    assert response.status_code == 501
    assert "experimental" in response.json()["detail"]


def test_resources_endpoint_removed() -> None:
    response = client.get("/resources/")
    assert response.status_code == 404


def test_vocab_endpoint_removed() -> None:
    response = client.get("/vocab/")
    assert response.status_code == 404


# Servers Route Tests
def override_get_server_repository() -> YamlServerRepository:
    return YamlServerRepository()


app.dependency_overrides[get_server_repository] = override_get_server_repository


def test_servers_get_all() -> None:
    response = client.get("/servers/")
    assert response.status_code == 200
    servers = response.json()
    assert isinstance(servers, list)
    assert len(servers) > 0  # servers.yaml has multiple entries


def test_servers_get_by_id() -> None:
    response = client.get("/servers/data.cityofchicago.org")
    assert response.status_code == 200
    server = response.json()
    assert server["id"] == "data.cityofchicago.org"
    assert server["platform"] == "socrata"


def test_servers_get_by_id_missing() -> None:
    response = client.get("/servers/does_not_exist_at_all")
    assert response.status_code == 404


# Catalog Route Tests
def test_catalog_endpoint_removed() -> None:
    response = client.get("/catalog/urn:socrata:data.cityofnewyork.us/dcat")
    assert response.status_code == 404


def test_yaml_server_repository_path_resolution(tmp_path) -> None:
    import os
    from unittest.mock import patch

    # Create a temporary yaml configuration file
    temp_yaml = tmp_path / "custom_servers.yaml"
    temp_yaml.write_text("""
servers:
  custom.server.org:
    platform: socrata
    name: Custom Test Server
""")

    # 1. Test environment variable override
    with patch.dict(os.environ, {"FAIRPROXY_SERVERS_CONFIG": str(temp_yaml)}):
        repo = YamlServerRepository()
        assert repo.file_path == str(temp_yaml)
        servers = repo.get_all()
        assert len(servers) == 1
        assert servers[0].id == "custom.server.org"
        assert servers[0].name == "Custom Test Server"

    # 2. Test fallback check paths using mock of os.path.exists
    with patch("os.path.exists") as mock_exists:
        # Mock /app/config/servers.yaml exists
        mock_exists.side_effect = lambda p: p == "/app/config/servers.yaml"
        repo = YamlServerRepository()
        assert repo.file_path == "/app/config/servers.yaml"

        # Mock /etc/fairproxy/servers.yaml exists
        mock_exists.side_effect = lambda p: p == "/etc/fairproxy/servers.yaml"
        repo = YamlServerRepository()
        assert repo.file_path == "/etc/fairproxy/servers.yaml"


def test_serialize_dcat_graph_natural_order() -> None:
    import json

    from rdflib import DCAT, DCTERMS, FOAF, RDF, Graph, Literal, URIRef

    from dartfx.dcat import serialize_dcat_graph

    g = Graph()
    g.bind("dcat", DCAT)
    g.bind("dct", DCTERMS)
    g.bind("foaf", FOAF)

    agent = URIRef("https://example.org/org")
    dist = URIRef("https://example.org/dist.csv")
    svc = URIRef("https://example.org/api")
    ds = URIRef("https://example.org/dataset/1")
    cat = URIRef("https://example.org/catalog")

    # Insert in reverse/scrambled order
    g.add((agent, RDF.type, FOAF.Agent))
    g.add((agent, FOAF.name, Literal("Example Org")))
    g.add((dist, RDF.type, DCAT.Distribution))
    g.add((dist, DCAT.downloadURL, URIRef("https://example.org/data.csv")))
    g.add((svc, RDF.type, DCAT.DataService))
    g.add((svc, DCAT.endpointURL, URIRef("https://example.org/api")))
    g.add((ds, RDF.type, DCAT.Dataset))
    g.add((ds, DCTERMS.title, Literal("Test Dataset")))
    g.add((cat, RDF.type, DCAT.Catalog))
    g.add((cat, DCTERMS.title, Literal("Test Catalog")))

    nodes = json.loads(serialize_dcat_graph(g, "json-ld"))
    assert isinstance(nodes, list)
    ordered_types = [t for node in nodes for t in node.get("@type", [])]
    assert ordered_types == [
        str(DCAT.Catalog),
        str(DCAT.Dataset),
        str(DCAT.DataService),
        str(DCAT.Distribution),
        str(FOAF.Agent),
    ]

    expected_subjects = [
        "https://example.org/catalog",
        "https://example.org/dataset/1",
        "https://example.org/api",
        "https://example.org/dist.csv",
        "https://example.org/org",
    ]

    for fmt in ("turtle", "n3", "trig"):
        text = serialize_dcat_graph(g, fmt)
        positions = [text.index(f"<{uri}> a ") for uri in expected_subjects]
        assert positions == sorted(positions), f"{fmt} not in DCAT order: {positions}"

    xml_text = serialize_dcat_graph(g, "xml")
    xml_positions = [xml_text.index(f'rdf:about="{uri}"') for uri in expected_subjects]
    assert xml_positions == sorted(xml_positions)

    pretty_xml_text = serialize_dcat_graph(g, "pretty-xml")
    pretty_positions = [pretty_xml_text.index(f'rdf:about="{uri}"') for uri in expected_subjects]
    assert pretty_positions == sorted(pretty_positions)

    nt_text = serialize_dcat_graph(g, "ntriples")
    nt_positions = [nt_text.index(f"<{uri}> <") for uri in expected_subjects]
    assert nt_positions == sorted(nt_positions)


def test_serialize_ddi_lifecycle_output_json_and_xml() -> None:
    import json

    import pytest
    from fairproxy_api.utils import serialize_ddi_lifecycle_output
    from fastapi import HTTPException

    from dartfx.ddi.ddicodebook.converters.ddil_converter import CodebookToLifecycleConverter
    from dartfx.ddi.ddicodebook.model import loadxmlstring

    cb_xml = (
        '<codeBook version="2.5" ID="S1" xmlns="ddi:codebook:2_5">'
        "<stdyDscr><citation><titlStmt><titl>Study 1</titl></titlStmt></citation></stdyDscr>"
        "</codeBook>"
    )
    inst = CodebookToLifecycleConverter(
        codebook=loadxmlstring(cb_xml),
        agency="org.example",
        version="1.0.0",
    ).to_ddi4_instance(packaging="instance")

    json_body, json_ct = serialize_ddi_lifecycle_output(inst, "4.0", None)
    assert json_ct == "application/json"
    parsed = json.loads(json_body)
    assert parsed["$type"] == "DDIInstance"
    assert "StudyUnitReference" in parsed

    xml_body, xml_ct = serialize_ddi_lifecycle_output(inst, "4.0", "xml")
    assert xml_ct == "application/xml"
    assert "<DDIInstance" in xml_body
    assert "https://ddialliance.org/ddi" in xml_body
    assert "<StudyUnitReference" in xml_body

    with pytest.raises(HTTPException) as exc_info:
        serialize_ddi_lifecycle_output("<DDIInstance/>", "3.3", "json")
    assert exc_info.value.status_code == 406


def test_template_scripts_valid_javascript() -> None:
    import re
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    templates_dir = Path(__file__).parents[1] / "src" / "dartfx" / "fairproxy_api" / "templates"
    for name in ("index.html", "monitor.html"):
        html = (templates_dir / name).read_text(encoding="utf-8")
        scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
        for idx, script in enumerate(scripts):
            if not script.strip():
                continue
            with tempfile.NamedTemporaryFile(suffix=".js", mode="w", encoding="utf-8") as tmp:
                tmp.write(script)
                tmp.flush()
                res = subprocess.run([node, "--check", tmp.name], capture_output=True, text=True)
            assert res.returncode == 0, f"JS syntax error in {name} script #{idx}:\n{res.stderr}"
