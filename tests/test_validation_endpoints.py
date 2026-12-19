"""Tests for fairproxy-api /validate endpoints, preflight guardrails, async jobs, and content negotiation."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fairproxy_api import validation as val_mod
from fairproxy_api.dependencies import get_dataset_adapter
from fairproxy_api.main import app
from fastapi.testclient import TestClient
from rdflib import Graph


class _DummyStudy:
    def __init__(self, var_count: int) -> None:
        self.var_count = var_count


class _DummyAdapter:
    def __init__(self, var_count: int = 10) -> None:
        self.study = _DummyStudy(var_count=var_count)
        self.last_allocation_stats: dict[str, Any] = {}

    async def get_dcat_graph(self, profile: str = "ap-hvd") -> Graph:
        del profile
        g = Graph()
        g.parse(
            data="""
            @prefix dcat: <http://www.w3.org/ns/dcat#> .
            @prefix dct: <http://purl.org/dc/terms/> .
            <https://example.org/ds/1> a dcat:Dataset ;
                dct:title "Dummy Dataset" ;
                dct:description "Dummy description" ;
                dct:publisher <https://example.org/org> ;
                dct:license <https://spdx.org/licenses/CC-BY-4.0> ;
                dcat:distribution <https://example.org/dist/1> .
            <https://example.org/dist/1> a dcat:Distribution ;
                dcat:accessURL <https://example.org/data.csv> .
            """,
            format="turtle",
        )
        return g

    async def get_croissant(self, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        return {
            "@context": "https://schema.org/",
            "@type": "sc:Dataset",
            "name": "Dummy Croissant",
            "description": "Test",
        }

    async def get_cdif(self, **kwargs: Any) -> str:
        del kwargs
        return json.dumps(
            {
                "@context": {"schema": "https://schema.org/"},
                "@id": "https://example.org/ds/1",
                "@type": "schema:Dataset",
                "schema:name": "Dummy CDIF",
                "schema:description": "Test",
                "schema:license": "https://spdx.org/licenses/CC-BY-4.0",
            }
        )

    async def get_fairschema(self, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        return {
            "title": "Dummy Schema",
            "type": "object",
            "properties": {"id": {"type": "string"}},
        }


def test_crosswalk_validate_json_and_markdown() -> None:
    client = TestClient(app)
    ttl = """
    @prefix dcat: <http://www.w3.org/ns/dcat#> .
    @prefix dct: <http://purl.org/dc/terms/> .
    <https://example.org/ds/1> a dcat:Dataset ;
        dct:title "Test" ;
        dct:description "Desc" .
    """
    resp = client.post("/crosswalk/validate?spec=dcat:w3c&format=json", content=ttl)
    assert resp.status_code == 200
    assert resp.headers["X-Validation-Valid"] == "true"
    data = resp.json()
    assert data["spec"] == "dcat@3.0:w3c"

    resp_md = client.post(
        "/crosswalk/validate?spec=dcat:w3c",
        content=ttl,
        headers={"Accept": "text/markdown"},
    )
    assert resp_md.status_code == 200
    assert "text/markdown" in resp_md.headers["content-type"]
    assert "# Validation Report:" in resp_md.text


def test_dataset_validate_dcat_and_multi() -> None:
    dummy = _DummyAdapter(var_count=5)
    app.dependency_overrides[get_dataset_adapter] = lambda: dummy
    try:
        client = TestClient(app)
        resp = client.get("/datasets/mock://ds/1/dcat/validate?profile=w3c")
        assert resp.status_code == 200
        assert resp.json()["summary"]["valid"] is True

        resp_multi = client.get("/datasets/mock://ds/1/validate?specs=dcat:w3c,cdif,croissant&format=markdown")
        assert resp_multi.status_code == 200
        assert "Multi-Standard Validation Report" in resp_multi.text
        assert "`dcat:w3c`" in resp_multi.text
        assert "`cdif`" in resp_multi.text
        assert "`croissant`" in resp_multi.text
    finally:
        app.dependency_overrides.clear()


def test_preflight_422_and_async_202_job_lifecycle(tmp_path: Path) -> None:
    val_mod._reset_job_store_for_tests(tmp_path / "jobs.db")
    heavy = _DummyAdapter(var_count=500)
    app.dependency_overrides[get_dataset_adapter] = lambda: heavy
    try:
        client = TestClient(app)
        # Default mode=sync blocks heavy SHACL validation with 422
        resp_422 = client.get("/datasets/mock://heavy/1/ddi/cdif/validate")
        assert resp_422.status_code == 422
        detail = resp_422.json()["detail"]
        assert detail["error"] == "validation_preflight_limit"
        assert detail["estimated_variables"] == 500

        # mode=async returns 202 and completes in SQLite job store
        resp_202 = client.get("/datasets/mock://heavy/1/dcat/validate?profile=w3c&mode=async")
        assert resp_202.status_code == 202
        job_info = resp_202.json()
        job_id = job_info["job_id"]

        for _ in range(50):
            st = client.get(f"/validation/jobs/{job_id}").json()
            if st["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert st["status"] == "completed"
        res = client.get(f"/validation/jobs/{job_id}/result?format=json")
        assert res.status_code == 200
        assert res.json()["summary"]["valid"] is True

        res_md = client.get(f"/validation/jobs/{job_id}/result?format=markdown")
        assert res_md.status_code == 200
        assert "# Validation Report:" in res_md.text
    finally:
        app.dependency_overrides.clear()


def test_validation_level_defaults_to_warning_and_filters_issues() -> None:
    dummy = _DummyAdapter(var_count=5)
    app.dependency_overrides[get_dataset_adapter] = lambda: dummy
    try:
        client = TestClient(app)
        # Default level=warning omits info issues
        res_default = client.get("/datasets/mock://ds/1/dcat/validate?profile=w3c")
        assert res_default.status_code == 200
        severities_default = {i["severity"] for i in res_default.json()["issues"]}
        assert "info" not in severities_default

        # Explicit level=error keeps only error issues
        res_err = client.get("/datasets/mock://ds/1/dcat/validate?profile=w3c&level=error")
        assert res_err.status_code == 200
        severities_err = {i["severity"] for i in res_err.json()["issues"]}
        assert severities_err <= {"error"}

        # Explicit level=info allows info issues through
        res_info = client.get("/datasets/mock://ds/1/dcat/validate?profile=w3c&level=info")
        assert res_info.status_code == 200
        assert res_info.json()["summary"]["valid"] is True
    finally:
        app.dependency_overrides.clear()
