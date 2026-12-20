# Technical Implementation Details

This document describes the technical architecture and implementation details of `fairproxy-api`.

## Architecture Overview

`fairproxy-api` acts as a FAIRification proxy over heterogeneous datastores (**Socrata**, **IHSN NADA**, and **Dataverse**; MTNA RDS and US Census are disabled). It exposes standardized dataset metadata (**CDIF 2.0**, **DCAT**, **Croissant**, **DDI Codebook**, **DDI-CDI**) and native payloads through a single unified API surface.

The architecture relies on the **Adapter Pattern** to dynamically resolve dataset URIs and instantiate the correct data provider (Adapter) to process requests.

```mermaid
graph TD
    Client[Client Request] --> API[FastAPI Routing]
    API --> Deps[Dependency Injection]
    Deps --> Resolver[resolve_resource URI]
    Deps --> Repo[ServerRepository]
    Deps --> Adapter[Dataset/Catalog Adapter]
    Adapter --> Socrata[SocrataAdapter]
    Adapter --> NADA[NadaAdapter]
    Adapter --> Dataverse[DataverseAdapter]
```

## CDIF 2.0 vs DDI-CDI (`/cdif` vs `/ddi/cdif`)

* **`/cdif` & `/cdif/{profile}`**: Native CDIF 2.0 metadata generated via `dartfx-cdif`, `socrata-toolkit`, and `nada-toolkit` (`discovery`, `data_description`, or combined profiles). Preserves framed JSON-LD directly via `to_jsonld()` and supports RDF serialization (`turtle`, `xml`, `pretty-xml`, `n3`, `ntriples`, `trig`).
* **`/ddi/cdif`**: DDI-CDI metadata following the DDI profile recommended by CDIF, generated via `dartfx-ddi`'s `codebook_to_cdif_graph()` (for NADA, resolved from NADA DDI/Metadata JSON as primary source of truth with XML fallback).
* **`/nada/{host}/{idno}/ddi/json` & `/ddi/codebook?source=`**: Exposes NADA's proprietary metadata JSON (`/api/catalog/json/{idno}`) directly at `/ddi/json`, while `/ddi/codebook` defaults to official upstream NADA XML (`source=xml`) with optional JSON synthesis (`source=json` or `source=auto`). `NadaAdapter.get_ddi_lifecycle()` and `get_fairschema()` convert from NADA JSON via `CrosswalkEngine` (`source_spec="nada"`).

## Non-Tabular Asset Handling

Tabular-only metadata operations (`croissant`, `ddi/codebook`, `ddi/cdif`, `cdif/data_description`, `syntax/{env}`) return **HTTP 422 Unprocessable Entity** when invoked on non-tabular Socrata assets (`file`, `href`, `map`, `story`). Unified `/cdif` (without explicit `profiles`) gracefully returns the applicable `discovery` profile for non-tabular assets.

## Repository Pattern & Configuration

The application uses the `ServerRepository` to retrieve metadata and connection info about data servers.

### Configuration Path Precedence

The default repository implementation `YamlServerRepository` parses a local YAML file (`servers.yaml`). To support external configuration (especially in containerized environments like Docker), the repository resolves the configuration file path in the following order:

1. **Environment Override**: The `FAIRPROXY_SERVERS_CONFIG` environment variable (if set).
2. **Container Path**: `/app/config/servers.yaml` (if the file exists).
3. **System Path**: `/etc/fairproxy/servers.yaml` (if the file exists).
4. **Embedded Default**: Packaged default `servers.yaml` resource file.

### Environment Variable & Container Volume Configuration

In a containerized setup, a custom configuration can be provided by mounting a local file to the default container path:

```yaml
services:
  api:
    image: dartfx/fairproxy-api:latest
    volumes:
      - ./my-servers.yaml:/app/config/servers.yaml:ro
```

Alternatively, the file can be mounted anywhere in the container and the environment variable specified:

```yaml
services:
  api:
    image: dartfx/fairproxy-api:latest
    environment:
      - FAIRPROXY_SERVERS_CONFIG=/opt/config/servers.yaml
    volumes:
      - ./my-servers.yaml:/opt/config/servers.yaml:ro
```

## Component Architecture

- **`models.py`**: Defines Pydantic data schemas for platforms, servers, and configuration details.
- **`dependencies.py`**: Defines FastAPI dependency providers for resolving resources (`get_dataset_adapter`, `get_catalog_adapter`, etc.).
- **`validation.py`**: Shared validation orchestration, Option 3 preflight guardrails (`422` sync threshold / `202` async job), SQLite WAL-mode `ValidationJobStore` (Gunicorn multi-worker safe), content negotiation (`?format=json|markdown` + `Accept`), and `X-Validation-*` headers.
- **`repositories/`**: Houses abstract interfaces (`ServerRepository`) and implementations (`YamlServerRepository`) to load data server registry configurations.
- **`adapters/`**: Platform-specific client wrappers matching the `DatasetProvider` and `CatalogProvider` interfaces.
- **`routers/`**: Handles request mapping to the corresponding adapters.
- **`templates/index.html`**: Developer portal and Interactive API Playground featuring platform/standard cards, live URL/cURL builder, multi-standard `/validate` spec selector, backend landing page links, and a lightweight zero-dependency HTML response viewer (`HTML | Raw` toggle with spec summary cards for canonical formats and structured error views).

## Metadata Validation & QA Endpoints

All validation endpoints emit the unified two-level `dartfx.utils.validation.ValidationReport` (Level 1: `schema`, Level 2: `profile`) as JSON (`application/json`) or Markdown (`text/markdown`), selectable via `?format=json|markdown` or the HTTP `Accept` header.

- **`POST /crosswalk/validate`**: Stateless validation of an uploaded payload (`?spec=...&profile=...&strict=...&include_profile=...&include_shacl=...&mode=sync|async|auto&format=json|markdown`). Enforces `FAIRPROXY_MAX_VALIDATE_BYTES` (default 25 MiB → HTTP `413`).
- **`POST /crosswalk/convert?validate=true`**: Attaches `X-Validation-*` summary headers without changing the metadata payload body.
- **`GET /{prefix}/{generator}/validate`**: Available across `/datasets/{uri}`, `/socrata/{host}/{dataset_id}`, and `/nada/{host}/{idno}` for `dcat`, `cdif`, `cdif/discovery`, `cdif/data_description`, `cdif/{profile}`, `croissant`, `ddi/codebook`, `ddi/lifecycle`, `ddi/cdif`, and `fairschema`.
- **`GET /{prefix}/validate?specs=dcat:ap-hvd,cdif,croissant`**: Multi-standard aggregator running validations concurrently with `asyncio.Semaphore(4)`.
- **`GET /validation/jobs/{job_id}` & `/result`**: Polling endpoints for HTTP `202` asynchronous validation jobs.

### Heavy-Load Guardrails (Hybrid Mode)

No silent variable truncation is performed on `/validate`. Under default `mode=sync`, datasets exceeding `FAIRPROXY_VALIDATE_SYNC_MAX_VARS_SHACL` (default `250`) or `FAIRPROXY_VALIDATE_SYNC_MAX_VARS` (default `2000`) return HTTP `422` explaining the exact variable count and explicit options (`?max_variables=N`, `?include_variables=false`, `?include_shacl=false`, `?mode=async`, `?mode=auto`, or `?force=true`).

## Server Health & Monitoring

Harmonized backend health/status probing is implemented in the underlying toolkits using shared Pydantic models from `dartfx.utils.health` (`ProbeCheck`, `ServerHealthReport`, `ServerHealthHistoryPoint`, `FleetHealthSummary`) and network/TLS diagnostics isolated in `dartfx.utils.network` (`diagnose_http_response`, `classify_ssl_error`, `resolve_aia_intermediate_ca`, `classify_availability`, `bypass_requests_cache`). Every toolkit probe executes inside `bypass_requests_cache()` so the global `requests-cache` layer never serves stale health responses.

- **Monitoring Dashboard UI**: `GET /monitor` serves a standalone dashboard (`templates/monitor.html`) with clickable availability KPIs, platform & error-category rollups, filtering/paging, `repaired_aia` TLS badges, PHP EOL badges, on-demand `POST /servers/health/poll`, auto-refresh, and a per-server inspector drawer with 24h latency/availability sparklines.
- **Proxy endpoints**: `GET /status`, `GET /health`, `GET /healthz`.
- **Platform native endpoints**: `GET /{socrata|nada|dataverse}/{host}/healthz|health|status` (declared before greedy dataset/study routes; Dataverse forwards optional `X-Dataverse-key`).
- **Fleet & registered server endpoints**:
  - `GET /servers/` (optional `?platform=`, `?country=`, `?q=`, `?limit=`, `?offset=`)
  - `GET /servers/health` & `GET /servers/status` (`?platform=`, `?country=`, `?q=`, `?status=`, `?availability=accessible|restricted|offline|unknown`, `?error_category=`, `?mode=auto|cached|live`, `?limit=`, `?offset=`, `?refresh=true`, `?strict_http=true`)
  - `GET /servers/{server_id}/healthz|health|status` and `GET /servers/{server_id}/status/history?window=24h|7d|30d`
  - `POST /servers/health/poll` (protected by optional `FAIRPROXY_HEALTH_POLL_TOKEN`)
- **HTTP status semantics**: `/healthz` returns `200` for `pass`/`warn` and `503` for `fail`/`unknown`. `/health` and `/status` return `200` by default (`503` on `fail` when `?strict_http=true`).
- **Repoll Delays, Read-Only Public Mode & Admin API Key**: Each probe persists an error-category-aware `next_check_at` timestamp (`pass`/`warn`: `60m`; transient `timeout`/`connection_error`/`server_error`/`http_error`: `5m` → `15m` → `60m` → `4h`; `cloudflare_challenge`/`waf_blocked`/`geo_ip_blocked`/`auth_required`: `6h` → `24h`; `ssl_error`: `6h` → `12h`; permanent `dns_error`/`parked_domain`/`retired`/`invalid_response`: `24h` → `72h`). Single-server `?refresh=true` respects `FAIRPROXY_HEALTH_MIN_REPOLL_SECONDS` (default `60s`). Pass `?force=true` to bypass cooldowns. By default, polling (`POST /servers/health/poll`), poll cancellation, live fleet probes (`mode=live`), `?refresh=true`, and `?force=true` are **read-only / fail-closed** on public deployments (`403` when `FAIRPROXY_ADMIN_API_KEY` is unset, `401` when invalid). The lock is automatically waived for direct, non-proxied loopback requests (`localhost` / `127.0.0.1` / `::1`) when `FAIRPROXY_ALLOW_LOCALHOST_ADMIN=true` (default) and no reverse-proxy headers (`X-Forwarded-For`, `X-Real-IP`, `Forwarded`, `CF-Connecting-IP`) are present. `/monitor` reads `admin_actions_allowed` from `GET /servers/health/poller` and hides polling/probe controls in read-only mode. When `FAIRPROXY_ADMIN_API_KEY` (or legacy `FAIRPROXY_HEALTH_POLL_TOKEN`) is set, supply `X-Admin-Key`, `X-Poll-Token`, or `Authorization: Bearer <key>`.
- **Persistence & polling (`health.py`)**: `HealthStatusStore` uses SQLite WAL mode with latest snapshot, retention-pruned history, uptime calculation, a `health_poll_runs` queue (preventing double polls via HTTP `409 Conflict` and supporting cancellation at `POST /servers/health/poll/{run_id}/cancel` or `/servers/health/poll/cancel`), and an atomic leader lease for multi-worker Gunicorn safety. Scheduled polling supports `spread` (deterministic bucketing across the interval, default), `stalest_first`, and `adaptive_backoff` strategies with hierarchical policies (**global → platform → per-server `health:` in `servers.yaml`**, defaulting to `60` minutes across all platforms). Fleet endpoints support `?sort_by=` and `?sort_order=asc|desc`. Exposed at `GET /servers/health/poller` and configured via `FAIRPROXY_HEALTH_POLL_ENABLED`, `FAIRPROXY_HEALTH_POLL_STRATEGY`, `FAIRPROXY_HEALTH_POLL_INTERVAL_MINUTES`, `FAIRPROXY_HEALTH_POLL_TICK_MINUTES`, `FAIRPROXY_HEALTH_POLL_BATCH_SIZE`, `FAIRPROXY_HEALTH_POLL_PLATFORM_INTERVALS`, and `FAIRPROXY_ADMIN_API_KEY`. External schedulers can invoke `fairproxy-poll-health --stale-only --batch-size 50`.
