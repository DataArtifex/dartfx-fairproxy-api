# Supported Backend Platforms

`fairproxy-api` uses an **Adapter Pattern** (`DatasetProvider` and `CatalogProvider` in `fairproxy_api.adapters.base`) to expose heterogeneous data catalogs behind a unified FAIR API.

## Active Platforms

| Platform | ID | Status | URI Format |
| :--- | :--- | :--- | :--- |
| **Socrata** (Tyler Technologies Data & Insights) | `socrata` | **Active** | `socrata:<host>:<dataset-id>` or `urn:socrata:<host>:<dataset-id>` |

### Socrata (`socrata`)

Socrata powers hundreds of government and institutional open data portals worldwide. `fairproxy-api` wraps `dartfx-socrata` (v0.4.0+) and `dartfx-cdif` to provide:

- **Bundled Portal Registry**: When running with the default embedded configuration, `YamlServerRepository` seeds all **62 live-verified Socrata portals** from `dartfx-socrata` (including ROR custodian IDs, GeoNames spatial coverage, country codes, and topical domains) and overlays any custom entries from `servers.yaml`.
- **SKOS FAIR Custom-Field Crosswalk**: Portal-specific `metadata.custom_fields` are automatically normalized against a shared SKOS ConceptScheme (`fair-metadata` and `/socrata/{host}/profile`), enriching CDIF, DCAT, Croissant, and DDI Codebook outputs.
- **Tabular vs. Non-Tabular Assets**:
  - **Tabular datasets** (`assetType == "dataset"`): Support all endpoints (`cdif`, `cdif/discovery`, `cdif/data_description`, `dcat`, `croissant`, `ddi/codebook`, `ddi/cdif`, `fair-metadata`, `syntax/{environment}`, `markdown`, `native`).
  - **Non-tabular assets** (`file`, `href`, `map`, `story`, etc.): Support `cdif` (gracefully returning `discovery`), `cdif/discovery`, `dcat`, `fair-metadata`, `markdown`, and `native`. Tabular-only endpoints (`cdif/data_description`, `croissant`, `ddi/codebook`, `ddi/cdif`, `syntax/{environment}`) return **HTTP 422 Unprocessable Entity**.
- **Catalog Search & Direct Proxy**:
  - `GET /socrata/{host}/search` queries the Socrata Discovery API (`/api/catalog/v1`) and can return either native JSON or framed CDIF 2.0 Discovery metadata (`output=cdif`).
  - `GET /socrata/{host}/{path:path}` proxies direct requests to `https://{host}/api/views/{path}`.

---

## Disabled & Reserved Platforms

| Platform | ID | Current Behavior |
| :--- | :--- | :--- |
| **MTNA Rich Data Services** | `mtnards` | Disabled — returns **HTTP 501 Not Implemented** |
| **U.S. Census Bureau** | `uscensus` | Disabled — returns **HTTP 501 Not Implemented** |
| **CKAN**, **Dataverse**, **IHSN NADA**, **Opendatasoft**, **DKAN**, **Kaggle** | `ckan`, `dataverse`, `ihsnnada`, `opendatasoft`, `dkan`, `kaggle` | Reserved in `Platform` enum — returns **HTTP 501 Not Implemented** |

---

## Adding a New Platform Adapter

To integrate a new datastore platform:

1. **Implement `DatasetProvider`** (and optionally `CatalogProvider`) in `src/dartfx/fairproxy_api/adapters/<platform>.py`.
2. **Update URI Resolution** in `resolve_resource()` (`src/dartfx/fairproxy_api/utils.py`) to parse the platform's URN/URL structure into `ResourceInfo`.
3. **Wire Dependency Injection** in `get_dataset_adapter()` (`src/dartfx/fairproxy_api/dependencies.py`) to instantiate the new adapter for that `Platform`.
4. **Add Tests** in `tests/` using mocked client payloads so the adapter is verified offline.
