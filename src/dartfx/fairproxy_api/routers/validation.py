"""Async validation job status and result endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from fairproxy_api.validation import ValidationFormat, get_job_store, resolve_report_format

router = APIRouter(prefix="/validation", tags=["Validation Jobs"])


@router.get("/jobs/{job_id}")
async def get_validation_job_status(job_id: str) -> dict[str, Any]:
    """Return status and metadata for an asynchronous validation job."""
    job = get_job_store().get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Validation job '{job_id}' not found or expired.")
    return {
        "job_id": job["job_id"],
        "status": job["status"],
        "spec": job["spec"],
        "reason": job["reason"],
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
        "expires_at": job["expires_at"],
        "error": job["error"],
        "result_url": f"/validation/jobs/{job_id}/result" if job["status"] == "completed" else None,
    }


@router.get("/jobs/{job_id}/result")
async def get_validation_job_result(
    job_id: str,
    request: Request,
    fmt: Annotated[
        ValidationFormat | None,
        Query(alias="format", description="Output format: 'json' or 'markdown' (defaults to Accept header or json)."),
    ] = None,
) -> Response:
    """Return the completed ValidationReport (or 202 while running, 500 on failure)."""
    job = get_job_store().get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Validation job '{job_id}' not found or expired.")
    if job["status"] in {"pending", "running"}:
        return JSONResponse(
            status_code=202,
            content={
                "job_id": job_id,
                "status": job["status"],
                "status_url": f"/validation/jobs/{job_id}",
            },
        )
    if job["status"] == "failed":
        raise HTTPException(status_code=500, detail=job["error"] or "Validation job failed.")

    resolved = resolve_report_format(request, fmt)
    if resolved == "markdown":
        return Response(content=job["result_markdown"] or "", media_type="text/markdown; charset=utf-8")
    return Response(content=job["result_json"] or "{}", media_type="application/json")
