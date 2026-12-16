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
