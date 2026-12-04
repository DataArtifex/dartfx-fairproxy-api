# Socrata (`socrata`)

**Socrata** (Tyler Technologies Data & Insights) powers hundreds of government and institutional open data portals worldwide. `fairproxy-api` wraps `dartfx-socrata` and `dartfx-cdif` to expose Socrata datasets and portals through both unified `/datasets/socrata:<host>:<id>/...` and native `/socrata/{host}/...` endpoints.

## Key Capabilities

- **Bundled Portal Registry**: When running with the default embedded configuration, `YamlServerRepository` seeds **62 live-verified Socrata portals** from `dartfx-socrata` (including ROR custodian IDs, GeoNames spatial coverage, country codes, and topical domains) and overlays any custom entries from `servers.yaml`.
- **SKOS FAIR Custom-Field Crosswalk**: Portal-specific `metadata.custom_fields` are automatically normalized against a shared SKOS ConceptScheme (`/datasets/.../fair-metadata` and `/socrata/{host}/profile`), enriching CDIF 2.0, DCAT, Croissant, and DDI Codebook outputs.
- **Tabular vs. Non-Tabular Assets**:
  - **Tabular datasets** (`assetType == "dataset"`): Support all endpoints (`cdif`, `cdif/discovery`, `cdif/data_description`, `dcat`, `croissant`, `ddi/codebook`, `ddi/cdif`, `fair-metadata`, `syntax/{environment}`, `markdown`, `native`).
  - **Non-tabular assets** (`file`, `href`, `map`, `story`, etc.): Support `cdif` (gracefully returning `discovery`), `cdif/discovery`, `dcat`, `fair-metadata`, `markdown`, and `native`. Tabular-only endpoints (`cdif/data_description`, `croissant`, `ddi/codebook`, `ddi/cdif`, `syntax/{environment}`) return **HTTP 422 Unprocessable Entity**.
- **Catalog Search & Direct Proxy**:
  - `GET /socrata/{host}/search` queries the Socrata Discovery API (`/api/catalog/v1`) and returns either native JSON or framed CDIF 2.0 Discovery metadata (`output=cdif`).
  - `GET /socrata/{host}/{path:path}` proxies direct requests to `https://{host}/api/views/{path}`.

## Socrata-Specific Routes

| Endpoint | Description |
| :--- | :--- |
| `GET /socrata/{host}/search` | Catalog search (`q`, `limit`, `offset`, `categories`, `domains`, `output=native\|cdif`, RDF `format`). |
| `GET /socrata/{host}/profile` | Bundled SKOS custom-fields profile and coverage statistics for the portal. |
| `GET /socrata/{host}/{dataset_id}/...` | Direct dataset routes mirroring `/datasets/socrata:{host}:{dataset_id}/...`. |
| `GET /socrata/{host}/{path:path}` | Direct views API proxy to `https://{host}/api/views/{path}`. |
