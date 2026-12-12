# Quickstart

> **Warning — Prototype Status:** `fairproxy-api` is an active prototype intended for **evaluation and testing purposes only**. Do not use it in production workloads — endpoints, schemas, and availability may change without notice.

## Overview

`fairproxy-api` exposes FAIR-oriented metadata and platform-native payloads
through a unified FastAPI interface.

Current platform support (**Socrata**, **IHSN NADA**, and **Dataverse**) includes:

- **CDIF 2.0** profiles (`discovery`, `data_description`, and combined) via `/cdif` and `/cdif/{profile}`
- **DCAT** metadata (`us` [DCAT-US 3.0 default], `w3c`, `ap`, `ap-hvd`) via `/dcat?profile=...`
- **MLCommons Croissant** metadata via `/croissant`
- **DDI Codebook 2.5** XML via `/ddi/codebook`
- **DDI-CDI** graphs (DDI profile recommended by CDIF) via `/ddi/cdif`
- **FAIR Metadata Crosswalks** via `/fair-metadata`
- **Catalog Search** (native or CDIF 2.0 Discovery) via `/socrata/{host}/search`, `/nada/{host}/search`, and `/dataverse/{host}/search`
- **Client Code Snippets** via `/syntax/{environment}`
- **Markdown** summaries via `/markdown`
- **Native dataset payloads** through `/native`

## Run Locally

From the project directory:

```bash
uv sync
uv run uvicorn --app-dir src/dartfx fairproxy_api.main:app --host 0.0.0.0 --port 8000 --reload
```

From the monorepo root:

```bash
uv sync
uv run --package dartfx-fairproxy-api uvicorn --app-dir dartfx-fairproxy-api/src/dartfx fairproxy_api.main:app --host 0.0.0.0 --port 8000 --reload
```

Health check:

```bash
curl http://127.0.0.1:8000/status
```

## Endpoint Examples

### Current Top-Level Routes

- `/status` for health status
- `/servers` for configured data server discovery (`?platform=socrata|nada|dataverse`)
- `/datasets/{uri}` for unified dataset metadata and native payloads
- `/socrata/{host}/...` for Socrata-specific dataset & catalog access
- `/nada/{host}/...` for IHSN NADA-specific study & catalog access
- `/dataverse/{host}/...` for Dataverse-specific dataset & catalog access (supports optional `X-Dataverse-key` header)

Generic routes like `/catalog`, `/resources`, and `/vocab` are intentionally not exposed in the current build.

### Canonical URI Format

The unified `/datasets/{uri}/...` endpoints expect URIs in this format:

`[urn:]<platform>:<host>:<resource-id>`

- **Socrata**: `socrata:data.sfgov.org:wg3w-h783` (or `urn:socrata:...`)
- **IHSN NADA**: `nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M` (or `urn:nada:...`, alias `ihsnnada:...`)
- **Dataverse**: `dataverse:dataverse.harvard.edu:doi:10.7910/DVN/TJCLKP` (or `urn:dataverse:...`)

### Unified dataset routes

```bash
# Socrata
curl "http://127.0.0.1:8000/datasets/socrata:data.sfgov.org:wg3w-h783/cdif"
curl "http://127.0.0.1:8000/datasets/socrata:data.sfgov.org:wg3w-h783/dcat?profile=us"

# IHSN NADA
curl "http://127.0.0.1:8000/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/cdif"
curl "http://127.0.0.1:8000/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/croissant"
curl "http://127.0.0.1:8000/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/ddi/cdif?max_variables=100"

# Dataverse (optional X-Dataverse-key header for restricted datasets)
curl "http://127.0.0.1:8000/datasets/dataverse:dataverse.harvard.edu:doi:10.7910/DVN/TJCLKP/cdif"
curl "http://127.0.0.1:8000/dataverse/dataverse.harvard.edu/search?q=climate&output=cdif"
```

### Platform-specific routes

```bash
# Socrata
curl "http://127.0.0.1:8000/socrata/data.sfgov.org/search?q=311&output=cdif"
curl "http://127.0.0.1:8000/socrata/data.sfgov.org/profile"

# IHSN NADA
curl "http://127.0.0.1:8000/nada/microdata.worldbank.org/search?q=afghanistan&output=cdif"
curl "http://127.0.0.1:8000/nada/microdata.worldbank.org/collections"
curl "http://127.0.0.1:8000/nada/microdata.worldbank.org/AFG_2021_WBCS_v01_M/resources"
```

## Native Endpoint Convention

- `/datasets/{uri}/native` is the platform-agnostic native payload route.
- `/socrata/{host}/{dataset_id}/native` and `/nada/{host}/{idno}/native` are the platform-specific native payload routes.
