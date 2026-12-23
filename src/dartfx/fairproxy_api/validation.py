"""Shared validation orchestration, preflight guardrails, SQLite job store, and response renderers."""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import tempfile
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

import anyio
from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse

from dartfx.utils.validation import MultiSpecValidationReport, ValidationReport
from fairproxy_api.adapters.base import DatasetProvider

logger = logging.getLogger("fairproxy_api.validation")

ValidationMode = Literal["sync", "async", "auto"]
ValidationFormat = Literal["json", "markdown"]
ValidationMinSeverity = Literal["error", "warning", "info"]

_DEFAULT_MAX_BYTES = 25 * 1024 * 1024  # 25 MiB
_DEFAULT_SYNC_MAX_VARS_SHACL = 250
_DEFAULT_SYNC_MAX_VARS = 2000
_DEFAULT_TIMEOUT_SECONDS = 30.0
_DEFAULT_JOB_TTL_SECONDS = 3600
_DEFAULT_MULTI_SPECS = ("dcat:ap-hvd", "cdif", "croissant")

_BACKGROUND_TASKS: set[asyncio.Task[None]] = set()


def get_max_validate_bytes() -> int:
    return int(os.getenv("FAIRPROXY_MAX_VALIDATE_BYTES", str(_DEFAULT_MAX_BYTES)))


def get_sync_max_vars_shacl() -> int:
    return int(os.getenv("FAIRPROXY_VALIDATE_SYNC_MAX_VARS_SHACL", str(_DEFAULT_SYNC_MAX_VARS_SHACL)))


def get_sync_max_vars() -> int:
    return int(os.getenv("FAIRPROXY_VALIDATE_SYNC_MAX_VARS", str(_DEFAULT_SYNC_MAX_VARS)))


def get_validate_timeout_seconds() -> float:
    return float(os.getenv("FAIRPROXY_VALIDATE_TIMEOUT_SECONDS", str(_DEFAULT_TIMEOUT_SECONDS)))


def get_job_ttl_seconds() -> int:
    return int(os.getenv("FAIRPROXY_VALIDATE_JOB_TTL_SECONDS", str(_DEFAULT_JOB_TTL_SECONDS)))


def _resolve_jobs_db_path() -> Path:
    override = os.getenv("FAIRPROXY_VALIDATE_JOBS_DB")
    if override:
        p = Path(override)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    container_dir = Path("/app/cache")
    if container_dir.exists() and os.access(container_dir, os.W_OK):
        return container_dir / "validation_jobs.db"
    fallback_dir = Path(tempfile.gettempdir()) / "fairproxy_validation"
    fallback_dir.mkdir(parents=True, exist_ok=True)
    return fallback_dir / "validation_jobs.db"


class ValidationJobStore:
    """Lightweight SQLite WAL-mode job store safe across Gunicorn workers."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or _resolve_jobs_db_path()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS validation_jobs (
                    job_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    spec TEXT,
                    reason TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    result_json TEXT,
                    result_markdown TEXT,
                    error TEXT
                )
                """
            )

    def _prune_expired(self, conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM validation_jobs WHERE expires_at < ?", (time.time(),))

    def create_job(self, *, spec: str | None = None, reason: str | None = None) -> str:
        job_id = uuid.uuid4().hex
        now = time.time()
        expires = now + get_job_ttl_seconds()
        with self._connect() as conn:
            self._prune_expired(conn)
            conn.execute(
                """
                INSERT INTO validation_jobs (job_id, status, spec, reason, created_at, updated_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, "pending", spec, reason, now, now, expires),
            )
        return job_id

    def update_job(
        self,
        job_id: str,
        *,
        status: str,
        result_json: str | None = None,
        result_markdown: str | None = None,
        error: str | None = None,
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE validation_jobs
                SET status = ?, updated_at = ?, result_json = ?, result_markdown = ?, error = ?
                WHERE job_id = ?
                """,
                (status, now, result_json, result_markdown, error, job_id),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            self._prune_expired(conn)
            row = conn.execute("SELECT * FROM validation_jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        return dict(row)


_JOB_STORE: ValidationJobStore | None = None


def get_job_store() -> ValidationJobStore:
    global _JOB_STORE
    if _JOB_STORE is None:
        _JOB_STORE = ValidationJobStore()
    return _JOB_STORE


def _reset_job_store_for_tests(db_path: Path) -> ValidationJobStore:
    global _JOB_STORE
    _JOB_STORE = ValidationJobStore(db_path=db_path)
    return _JOB_STORE


def _schedule_async_job(
    *,
    spec: str,
    reason: str,
    runner: Callable[[], Awaitable[ValidationReport | MultiSpecValidationReport]],
) -> JSONResponse:
    store = get_job_store()
    job_id = store.create_job(spec=spec, reason=reason)

    async def _worker() -> None:
        store.update_job(job_id, status="running")
        try:
            report = await runner()
            store.update_job(
                job_id,
                status="completed",
                result_json=report.to_json(),
                result_markdown=report.to_markdown(),
            )
        except Exception as exc:
            logger.exception("Async validation job %s failed", job_id)
            store.update_job(job_id, status="failed", error=str(exc))

    def _thread_entry() -> None:
        asyncio.run(_worker())

    thread = threading.Thread(target=_thread_entry, name=f"val-job-{job_id[:8]}", daemon=True)
    thread.start()

    return JSONResponse(
        status_code=202,
        content={
            "job_id": job_id,
            "status": "pending",
            "spec": spec,
            "reason": reason,
            "status_url": f"/validation/jobs/{job_id}",
            "result_url": f"/validation/jobs/{job_id}/result",
        },
    )


def estimate_variable_count(adapter: DatasetProvider) -> int | None:
    """Best-effort variable count lookup without triggering heavy metadata generation."""
    study = getattr(adapter, "study", None)
    if study is not None:
        for attr in ("var_count", "variable_count", "num_variables"):
            val = getattr(study, attr, None)
            if isinstance(val, int) and val >= 0:
                return val
        variables = getattr(study, "variables", None)
        if isinstance(variables, (list, dict)):
            return len(variables)
        data_files = getattr(study, "data_files", None)
        if isinstance(data_files, list) and data_files:
            total = 0
            found = False
            for df in data_files:
                vc = df.get("var_count") if isinstance(df, dict) else getattr(df, "var_count", None)
                if isinstance(vc, int):
                    total += vc
                    found = True
            if found:
                return total
    stats = getattr(adapter, "last_allocation_stats", None)
    if isinstance(stats, dict) and isinstance(stats.get("total_variables"), int):
        return int(stats["total_variables"])
    return None


def check_preflight_or_enqueue(
    *,
    spec: str,
    estimated_vars: int | None,
    include_variables: bool,
    max_variables: int | None,
    include_shacl: bool,
    force: bool,
    mode: ValidationMode,
    runner: Callable[[], Awaitable[ValidationReport | MultiSpecValidationReport]],
) -> JSONResponse | None:
    """Enforce Option 3 (hybrid): 422 preflight guardrail on sync, 202 on async/auto."""
    if mode == "async":
        return _schedule_async_job(
            spec=spec,
            reason=f"Asynchronous validation explicitly requested for '{spec}'.",
            runner=runner,
        )

    threshold = get_sync_max_vars_shacl() if include_shacl else get_sync_max_vars()
    is_heavy = (
        estimated_vars is not None
        and estimated_vars > threshold
        and include_variables
        and max_variables is None
        and not force
    )
    if not is_heavy:
        return None

    reason = (
        f"Dataset has approximately {estimated_vars} variables, exceeding the synchronous "
        f"threshold of {threshold} for '{spec}'."
    )
    if mode == "auto":
        return _schedule_async_job(spec=spec, reason=reason, runner=runner)

    raise HTTPException(
        status_code=422,
        detail={
            "error": "validation_preflight_limit",
            "message": reason,
            "spec": spec,
            "estimated_variables": estimated_vars,
            "sync_threshold": threshold,
            "options": [
                f"?max_variables={threshold} (sample validation; report marked truncated=true)",
                "?include_variables=false (dataset/study-level validation only)",
                "?include_shacl=false (skip SHACL where supported)" if include_shacl else None,
                "?mode=async (run full validation as a background job, returns 202)",
                "?mode=auto (run sync when small, async when heavy)",
                "?force=true (explicitly run full validation synchronously)",
            ],
        },
    )


def resolve_report_format(request: Request | None, fmt: ValidationFormat | None) -> ValidationFormat:
    if fmt is not None:
        return fmt
    if request is not None:
        accept = (request.headers.get("accept") or "").lower()
        if "text/markdown" in accept or "text/x-markdown" in accept:
            return "markdown"
    return "json"


def build_validation_headers(report: ValidationReport) -> dict[str, str]:
    s = report.summary
    headers = {
        "X-Validation-Valid": "true" if s.valid else "false",
        "X-Validation-Errors": str(s.errors_count),
        "X-Validation-Warnings": str(s.warnings_count),
    }
    if s.profile_conforms is not None:
        headers["X-Validation-Profile-Conforms"] = "true" if s.profile_conforms else "false"
    if s.grade is not None:
        headers["X-Validation-Grade"] = s.grade
    if report.truncated:
        headers["X-Validation-Truncated"] = "true"
    return headers


def render_validation_response(
    report: ValidationReport | MultiSpecValidationReport,
    request: Request | None = None,
    fmt: ValidationFormat | None = None,
) -> Response:
    resolved = resolve_report_format(request, fmt)
    headers = build_validation_headers(report) if isinstance(report, ValidationReport) else {}
    if resolved == "markdown":
        return Response(content=report.to_markdown(), media_type="text/markdown; charset=utf-8", headers=headers)
    return Response(content=report.to_json(), media_type="application/json", headers=headers)


async def _run_sync_with_timeout(fn: Callable[[], Any]) -> Any:
    timeout = get_validate_timeout_seconds()
    try:
        return await asyncio.wait_for(anyio.to_thread.run_sync(fn), timeout=timeout)
    except TimeoutError as exc:
        raise HTTPException(
            status_code=504,
            detail=f"Validation timed out after {timeout:.1f}s. Retry with ?mode=async or ?max_variables=...",
        ) from exc


def _apply_truncation_from_adapter(report: ValidationReport, adapter: DatasetProvider) -> ValidationReport:
    stats = getattr(adapter, "last_allocation_stats", None)
    if isinstance(stats, dict) and stats.get("truncated"):
        report.truncated = True
        total_v = stats.get("total_variables", "?")
        incl_v = stats.get("included_variables", "?")
        report.truncation_note = f"Validated {incl_v} of {total_v} variables (allocation limit applied)."
    return report


async def run_adapter_validation(
    *,
    adapter: DatasetProvider,
    spec: str,
    request: Request,
    profile: str | None = None,
    strict: bool = False,
    include_profile: bool = True,
    include_shacl: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: ValidationFormat | None = None,
    extra_kwargs: dict[str, Any] | None = None,
) -> Response:
    """Orchestrate preflight, in-memory generation, threaded validation, and response rendering."""
    kwargs = dict(extra_kwargs or {})

    async def _execute() -> ValidationReport:
        if spec == "dcat":
            from dartfx.dcat.validator import validate_dcat

            graph = await adapter.get_dcat_graph(profile=profile or "ap-hvd")
            rep = await _run_sync_with_timeout(
                lambda: validate_dcat(
                    graph,
                    profile=profile or "ap-hvd",
                    strict=strict,
                    include_shacl=include_shacl,
                    include_profile=include_profile,
                    max_issues=max_issues,
                    min_severity=level,
                )
            )
            return _apply_truncation_from_adapter(rep, adapter)

        if spec == "cdif":
            from dartfx.cdif.validator import validate_cdif

            cdif_kwargs: dict[str, Any] = {
                "rdf_format": "json-ld",
                "include_variables": include_variables,
            }
            if profile:
                cdif_kwargs["profiles"] = [profile]
            if max_variables is not None:
                cdif_kwargs["max_variables"] = max_variables
            cdif_kwargs.update(kwargs)
            content = await adapter.get_cdif(**cdif_kwargs)
            rep = await _run_sync_with_timeout(
                lambda: validate_cdif(
                    content,
                    profile=profile,
                    strict=strict,
                    include_profile=include_profile,
                    max_issues=max_issues,
                    min_severity=level,
                )
            )
            return _apply_truncation_from_adapter(rep, adapter)

        if spec == "croissant":
            from dartfx.croissant.validator import validate_croissant

            cr_kwargs: dict[str, Any] = {"include_variables": include_variables}
            if max_variables is not None:
                cr_kwargs["max_variables"] = max_variables
            cr_kwargs.update(kwargs)
            croissant_dict = await adapter.get_croissant(**cr_kwargs)
            rep = await _run_sync_with_timeout(
                lambda: validate_croissant(
                    croissant_dict,
                    version=str(cr_kwargs.get("croissant_version", "1.1")),
                    profile=profile,
                    strict=strict,
                    include_profile=include_profile,
                    max_issues=max_issues,
                    min_severity=level,
                )
            )
            return _apply_truncation_from_adapter(rep, adapter)

        if spec == "ddi-c":
            from dartfx.ddi.ddicodebook.utils import validate_codebook

            cb_kwargs: dict[str, Any] = {"include_variables": include_variables}
            if max_variables is not None:
                cb_kwargs["max_variables"] = max_variables
            cb_kwargs.update(kwargs)
            xml_content = await adapter.get_ddi_codebook_xml(**cb_kwargs)
            rep = await _run_sync_with_timeout(
                lambda: validate_codebook(
                    xml_content,
                    profile=profile or "recommended",
                    strict=strict,
                    include_profile=include_profile,
                    max_issues=max_issues,
                    min_severity=level,
                )
            )
            return _apply_truncation_from_adapter(rep, adapter)

        if spec == "ddi-l":
            from dartfx.ddi.ddilifecycle.validator import validate_lifecycle

            lc_kwargs: dict[str, Any] = {"include_variables": include_variables}
            if max_variables is not None:
                lc_kwargs["max_variables"] = max_variables
            lc_kwargs.update(kwargs)
            content, _media_type = await adapter.get_ddi_lifecycle(**lc_kwargs)
            rep = await _run_sync_with_timeout(
                lambda: validate_lifecycle(
                    content,
                    version=str(lc_kwargs.get("version", "4.0")),
                    profile=profile or "recommended",
                    strict=strict,
                    include_profile=include_profile,
                    max_issues=max_issues,
                    min_severity=level,
                )
            )
            return _apply_truncation_from_adapter(rep, adapter)

        if spec == "ddi-cdi":
            from dartfx.ddi.ddicdi.utils import validate_ddi_cdi

            cdi_kwargs: dict[str, Any] = {"include_variables": include_variables}
            if max_variables is not None:
                cdi_kwargs["max_variables"] = max_variables
            cdi_kwargs.update(kwargs)
            graph = await adapter.get_ddi_cdif_graph(**cdi_kwargs)
            rep = await _run_sync_with_timeout(
                lambda: validate_ddi_cdi(
                    graph,
                    profile=profile or "cdif",
                    strict=strict,
                    include_shacl=include_shacl,
                    include_profile=include_profile,
                    max_issues=max_issues,
                    min_severity=level,
                )
            )
            return _apply_truncation_from_adapter(rep, adapter)

        if spec == "fairschema":
            from dartfx.fairschema.qa import validate_fairschema

            fs_kwargs: dict[str, Any] = {"include_variables": include_variables}
            if max_variables is not None:
                fs_kwargs["max_variables"] = max_variables
            fs_kwargs.update(kwargs)
            fs_dict = await adapter.get_fairschema(**fs_kwargs)
            rep = await _run_sync_with_timeout(
                lambda: validate_fairschema(
                    fs_dict,
                    profile=profile or "recommended",
                    strict=strict,
                    include_profile=include_profile,
                    max_issues=max_issues,
                    min_severity=level,
                )
            )
            return _apply_truncation_from_adapter(rep, adapter)

        raise HTTPException(status_code=400, detail=f"Unsupported validation spec: '{spec}'.")

    est_vars = estimate_variable_count(adapter)
    uses_shacl = include_shacl and spec in {"dcat", "ddi-cdi"}
    preflight = check_preflight_or_enqueue(
        spec=spec,
        estimated_vars=est_vars,
        include_variables=include_variables,
        max_variables=max_variables,
        include_shacl=uses_shacl,
        force=force,
        mode=mode,
        runner=_execute,
    )
    if preflight is not None:
        return preflight

    report = await _execute()
    return render_validation_response(report, request=request, fmt=fmt)


async def run_multi_adapter_validation(
    *,
    adapter: DatasetProvider,
    subject: str,
    specs: str | None,
    request: Request,
    strict: bool = False,
    include_profile: bool = True,
    include_shacl: bool = True,
    include_variables: bool = True,
    max_variables: int | None = None,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    force: bool = False,
    mode: ValidationMode = "sync",
    fmt: ValidationFormat | None = None,
) -> Response:
    """Validate one dataset across multiple standards concurrently (Semaphore(4))."""
    from dartfx.crosswalk.spec import SpecRef

    spec_tokens = [s.strip() for s in specs.split(",") if s.strip()] if specs else list(_DEFAULT_MULTI_SPECS)

    async def _execute_multi() -> MultiSpecValidationReport:
        t0 = time.perf_counter()
        sem = asyncio.Semaphore(4)

        async def _one(token: str) -> tuple[str, ValidationReport]:
            async with sem:
                ref = SpecRef.parse(token).resolved()
                try:
                    resp = await run_adapter_validation(
                        adapter=adapter,
                        spec=ref.spec,
                        request=request,
                        profile=ref.profile,
                        strict=strict,
                        include_profile=include_profile,
                        include_shacl=include_shacl,
                        include_variables=include_variables,
                        max_variables=max_variables,
                        max_issues=max_issues,
                        level=level,
                        force=True,
                        mode="sync",
                        fmt="json",
                    )
                    rep = ValidationReport.model_validate_json(bytes(resp.body))
                    return token, rep
                except HTTPException as exc:
                    from dartfx.utils.validation import ValidationIssue, ValidationLevel, ValidationSeverity

                    return token, ValidationReport.from_issues(
                        spec=str(ref),
                        profile=ref.profile,
                        issues=[
                            ValidationIssue(
                                code="api.validation_error",
                                level=ValidationLevel.SCHEMA,
                                severity=ValidationSeverity.ERROR,
                                message=str(exc.detail),
                                engine="fairproxy-api",
                            )
                        ],
                    )
                except Exception as exc:
                    from dartfx.utils.validation import ValidationIssue, ValidationLevel, ValidationSeverity

                    return token, ValidationReport.from_issues(
                        spec=str(ref),
                        profile=ref.profile,
                        issues=[
                            ValidationIssue(
                                code="api.validation_exception",
                                level=ValidationLevel.SCHEMA,
                                severity=ValidationSeverity.ERROR,
                                message=str(exc),
                                engine="fairproxy-api",
                            )
                        ],
                    )

        results = await asyncio.gather(*(_one(tok) for tok in spec_tokens))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return MultiSpecValidationReport(
            subject=subject,
            duration_ms=round(elapsed_ms, 2),
            reports=dict(results),
        )

    est_vars = estimate_variable_count(adapter)
    uses_shacl = include_shacl and any(s.startswith(("dcat", "ddi-cdi")) for s in spec_tokens)
    preflight = check_preflight_or_enqueue(
        spec=",".join(spec_tokens),
        estimated_vars=est_vars,
        include_variables=include_variables,
        max_variables=max_variables,
        include_shacl=uses_shacl,
        force=force,
        mode=mode,
        runner=_execute_multi,
    )
    if preflight is not None:
        return preflight

    multi_report = await _execute_multi()
    return render_validation_response(multi_report, request=request, fmt=fmt)


async def run_payload_validation(
    *,
    body_bytes: bytes,
    request: Request,
    spec: str | None = None,
    profile: str | None = None,
    strict: bool = False,
    include_profile: bool = True,
    include_shacl: bool = True,
    max_issues: int = 200,
    level: ValidationMinSeverity = "warning",
    mode: ValidationMode = "sync",
    fmt: ValidationFormat | None = None,
) -> Response:
    """Validate an uploaded raw metadata payload via CrosswalkEngine."""
    max_bytes = get_max_validate_bytes()
    if len(body_bytes) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Payload size ({len(body_bytes)} bytes) exceeds limit ({max_bytes} bytes).",
        )
    text = body_bytes.decode("utf-8", errors="replace")
    if not text.strip():
        raise HTTPException(status_code=400, detail="Request body is empty.")

    from dartfx.crosswalk import CrosswalkEngine

    engine = CrosswalkEngine(load_plugins=True)

    async def _execute() -> ValidationReport:
        return await _run_sync_with_timeout(
            lambda: engine.validate(
                text,
                spec=spec,
                profile=profile,
                strict=strict,
                include_profile=include_profile,
                include_shacl=include_shacl,
                max_issues=max_issues,
                min_severity=level,
            )
        )

    if mode == "async":
        return _schedule_async_job(
            spec=spec or "auto",
            reason="Asynchronous validation explicitly requested.",
            runner=_execute,
        )

    try:
        report = await _execute()
    except (ValueError, KeyError) as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    except ImportError as err:
        raise HTTPException(status_code=501, detail=str(err)) from err

    return render_validation_response(report, request=request, fmt=fmt)
