import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from fairproxy_api.__about__ import __version__
from fairproxy_api.cache import setup_cache
from fairproxy_api.health import get_health_service
from fairproxy_api.landing import get_landing_page, get_monitor_page
from fairproxy_api.routers import get_router

logger = logging.getLogger(__name__)

# Load local .env file if present (existing environment variables take precedence)
load_dotenv()

# Initialize cache configuration
setup_cache()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Start and stop the optional background server health poller."""
    health_service = get_health_service()
    workers = int(os.getenv("WEB_CONCURRENCY", "1") or "1")
    health_service.store.recover_orphaned_runs(stale_after_seconds=120.0 if workers > 1 else 0.0)
    health_service.start_background_poller()
    try:
        yield
    finally:
        await health_service.stop_background_poller()


app = FastAPI(
    title="FAIRification API",
    description=(
        "A FAIRification proxy API exposing CDIF 2.0, DCAT-3 (AP-HVD), Croissant 1.1, FAIRSchema, "
        "DDI Codebook 2.6, DDI-Lifecycle 3.3/4.0, DDI-CDI, and the Crosswalk Engine over heterogeneous "
        "datastores (Socrata, IHSN NADA, Dataverse)."
    ),
    version=__version__,
    lifespan=lifespan,
)

_cors_origins_env = os.getenv("CORS_ALLOW_ORIGINS", "").strip()
_cors_origins = [o.strip() for o in _cors_origins_env.split(",") if o.strip()] if _cors_origins_env else ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(get_router())


@app.get("/", response_class=HTMLResponse)
async def root() -> HTMLResponse:
    """Developer portal landing page."""
    return HTMLResponse(content=get_landing_page())


@app.get("/monitor", response_class=HTMLResponse)
async def monitor() -> HTMLResponse:
    """Server health & connectivity monitoring dashboard."""
    return HTMLResponse(content=get_monitor_page())


@app.get("/status")
async def status() -> dict[str, str]:
    """Health status API."""
    release_id = "development"
    build_time_file = Path(__file__).parent / "build_time.txt"
    if build_time_file.exists():
        try:
            release_id = build_time_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            logger.debug("Could not read build_time.txt: %s", exc)

    return {
        "status": "pass",
        "version": __version__,
        "releaseId": release_id,
    }


@app.get("/health")
async def health() -> dict[str, str]:
    """Proxy health endpoint."""
    return await status()


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness/readiness endpoint probed by Docker, Kubernetes, and reverse proxies."""
    return await status()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "fairproxy_api.main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        reload=True,
    )
