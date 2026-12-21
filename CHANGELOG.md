# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.8.3] - 2026-12-21

### Fixed
- **Interactive API Playground JS Syntax Error**: Changed `} else {` to `} else if (activeTab === 'catalog') {` (with fallback `return '';`) in `buildCurrentTargetPath()` in `templates/index.html`, resolving the `SyntaxError: Unexpected token 'else'` that prevented the Playground script from initializing.
- **Template JS Regression Test**: Added `test_template_scripts_valid_javascript()` in `tests/test_api.py` to syntax-check all inline `<script>` blocks in `index.html` and `monitor.html` using `node --check`.

## [0.8.2] - 2026-12-19

### Fixed
- **NADA XML Fallback in DDI-Lifecycle & FAIRSchema**: Passed `source="xml"` in `NadaAdapter.get_ddi_lifecycle()` and `NadaAdapter.get_fairschema()` when `ddi_json` is unavailable, so XML-only NADA studies no longer fail with HTTP `422` after the default `source="json"` switch.
- **NADA Codebook Test Alignment**: Updated `tests/test_nada.py` and `tests/test_crosswalk_router.py` to match the `source="json"` default on `/ddi/codebook` (explicit `?source=xml` for XML-only mocks, `?source=auto` coverage, and `200` with DDI `2.6` on JSON-only studies).

## [0.8.1] - 2026-12-19

### Added
- **Read-Only Public Mode & Localhost Dev Waiver**: Made polling (`POST /servers/health/poll`), poll cancellation, `mode=live`, `?refresh=true`, and `?force=true` fail-closed on public deployments (`403` if `FAIRPROXY_ADMIN_API_KEY` is unset, `401` if invalid) and waived the lock only for direct, non-proxied loopback requests (`FAIRPROXY_ALLOW_LOCALHOST_ADMIN=true`). Public `mode=auto` and per-server `GET`s never fire outbound live probes.
- **SSRF Guard on Platform Host Routes**: Added `is_registered_host()` and `authorize_host_probe()` rejecting unauthenticated health probes on unregistered hosts (`403`) across `/socrata`, `/nada`, and `/dataverse`.
- **Page-Scoped Polling via JSON Body**: Added `HealthPollBody(server_ids=...)` on `POST /servers/health/poll` (preserving comma-separated query param compatibility) and removed the 50-server cap in `/monitor`'s `pollFiltered()`.

### Fixed
- **Subpath Preservation & Eliminating Indeterminate States**: Passed `srv.home` (`target_url`) to `nada`/`ckan` probes, persisted `fail` reports on `TimeoutError`, `HTTPException`, and unexpected exceptions, normalized indeterminate `unknown` live reports to `warn`/`fail`, and added `bypass_min_repoll=True` inside batch sweeps.
- **Multi-Worker Queue Safety & UI Polish**: Added `updated_at` heartbeat column, atomic `create_poll_run_if_idle()` (`BEGIN IMMEDIATE`), heartbeat-aware `recover_orphaned_runs()` (with `120s` grace under `WEB_CONCURRENCY > 1`), hard wall-clock probe timeout, `anyio.to_thread.run_sync()` for `get_all_latest()`, read-only `.admin-only` UI mode in `monitor.html`, and non-overlapping `watchInFlight` polling that preserves status banners.

## [0.8.0] - 2026-12-19

### Added
- **Harmonized Server Health & Status API (`src/dartfx/fairproxy_api/health.py`)**:
  - Added API-level `GET /health` and fleet endpoints `GET /servers/health`, `GET /servers/status`, `GET /servers/health/poller`, `POST /servers/health/poll` (`202` async, `?wait=true` for `200`, `409 Conflict` when already running), `POST /servers/health/poll/cancel`, `GET /servers/health/poll/{run_id}`, and `POST /servers/health/poll/{run_id}/cancel`.
  - Added per-server `/healthz`, `/health`, `/status` (with `force`), and `/status/history` routes under `/servers/...` and `/{host}/...` across `/socrata`, `/nada`, and `/dataverse` routers.
  - Added SQLite WAL-mode `HealthStatusStore` (`server_health_latest` with `next_check_at`, `server_health_history`, `health_poller_lease`, `health_poll_runs`) and `HealthMonitorService` with single-flight coalescing, bounded concurrency, `auto`/`cached`/`live` modes, strict 2-letter ISO `country_code` filtering vs >2-char spatial substring matching, sorting, paging, `spread`/`stalest_first`/`adaptive_backoff` polling strategies, hierarchical global → platform → per-server policies (60m default), and error-category-aware `next_check_at` backoff delays.
  - Added backend `FAIRPROXY_ADMIN_API_KEY` protection for forced repolls (not exposed in the web UI).
  - Added `fairproxy-poll-health` CLI script and `.env.example` documenting all environment variables and defaults (moved `python-dotenv>=1.0.0` to runtime dependencies and called `load_dotenv()` on startup).
- **Monitoring Dashboard (`GET /monitor`, `templates/monitor.html`)**:
  - Added standalone dark/light server monitoring dashboard with auto-updating single-row filters, combined Platforms/Issues rollup pills, clickable KPIs, compact table layout with `Ctry` column, refresh icon probe button, pulsing `Polling…` / `Queued` badges, external home-page `↗` links, sortable columns, poll progress bar with Cancel Poll button, and Inspector Drawer with `Next Check`, `Country`, sub-checks, `extended` metadata, and 24h SVG sparkline.
- **Developer Portal & Full Registry Expansion**:
  - Added `Server Health & Status` Playground tab, `Monitor` nav link, and updated API Endpoint Directory in `templates/index.html`.
  - Updated `YamlServerRepository` to merge `fetch_dataverse_installations()` and load `fetch_ckan_installations()` (948 total servers: 666 CKAN, 154 Dataverse, 64 Socrata, 64 NADA).
  - Added `ServerHealthPolicy` and `ServerInfo.health` models, `get_health_polling_config()`, `tests/test_health_endpoints.py`, and updated `IMPLEMENTATION.md`.

### Changed
- Updated metadata adapters (`adapters/base.py`, `dataverse.py`, `nada.py`, `socrata.py`), routers (`crosswalk.py`, `datasets.py`), `utils.py`, `validation.py`, and corresponding tests (`tests/test_api.py`, `tests/test_validation_endpoints.py`).

## [0.7.1] - 2026-12-16

### Added
- **Playground Lightweight HTML Response Viewer**: Added an `HTML | Raw` toggle in `templates/index.html` with structured spec-aware summary cards for Validation reports, CDIF 2.0 (including `cdif:physicalDataType` and `WebAPI` distributions), DCAT-3, ML Croissant, FAIR Concepts, and DDI Codebook XML, plus collapsible JSON trees, Markdown/XML/RDF/sandboxed-HTML previews, and HTTP/network error cards. Non-canonical RDF serializations (`ttl`, `n3`, `n-triples`, RDF `xml`) disable the HTML toggle and show an info banner above the Raw payload.
- **Supported Data Platforms & Standards Cards**: Added a **Supported Data Platforms** card section (`Dataverse`, `IHSN NADA`, `Socrata`) and expanded **Supported Metadata Standards & Profiles** to 12 cards (including `FAIRSchema`, `DDI Codebook` 2.6/2.5, `DDI-Lifecycle` 4.0/3.3, and `Validation & QA`) with home-icon links to standard/platform homepages.
- **Playground UX Improvements**: Added a multi-select checkbox dropdown for `/validate` specs, conditional visibility of `Report`/`Mode` options, backend Dataset Page / Portal links (`#open-source-btn`), iconized Copy/Raw/Home URL-bar actions with HTTP-origin clipboard fallback, alphabetical platform dropdowns defaulting to Dataverse, higher-contrast dark/light themes, URL wrapping, and a GitHub Issues Feedback link.

### Fixed
- **CDIF Validation `complete` Profile Alias**: Added `"complete"` and `"combined"` to `_CDIF_PROFILE_ALIASES` across `SocrataAdapter`, `NadaAdapter`, and `DataverseAdapter`, resolving `Unsupported CDIF profile 'complete'` when `/validate?specs=...,cdif,...` resolves `cdif` to `cdif@2.0:complete`.

## [0.7.0] - 2026-12-12

### Added
- **Dataverse Catalog & Dataset Support**:
  - Added `DataverseAdapter` and `DataverseCatalogAdapter` (`src/dartfx/fairproxy_api/adapters/dataverse.py`) and native router `/dataverse` (`src/dartfx/fairproxy_api/routers/dataverse.py`) exposing catalog search (`output=native|cdif`), catalog DCAT, server info, collection browsing, and dataset metadata/validation/export pass-through endpoints.
  - Wired `Platform.DATAVERSE` in `resolve_resource()` (`urn:dataverse:<host>` and `dataverse:<host>:<pid>` preserving colons and slashes in DOIs/Handles) and `dependencies.py`.
  - Added optional `X-Dataverse-key` request header forwarding across both `/dataverse/...` and `/datasets/dataverse:...` endpoints; authenticated `DataverseServer` instances are never stored in the global LRU cache.
  - Seeded `YamlServerRepository` with known Dataverse installations from `dartfx-dataverse` (`get_known_servers()`).
  - Added `docs/source/platforms/dataverse.md` and `tests/test_dataverse.py`.

## [0.6.0] - 2026-12-12

### Added
- **Unified Two-Level Validation & QA Endpoints (`/validate`)**:
  - Exposed `GET /{prefix}/{generator}/validate` across `/datasets/{uri}`, `/socrata/{host}/{dataset_id}`, and `/nada/{host}/{idno}` for `dcat`, `cdif`, `cdif/discovery`, `cdif/data_description`, `cdif/{profile}`, `croissant`, `ddi/codebook`, `ddi/lifecycle`, `ddi/cdif`, and `fairschema`.
  - Added multi-standard validation aggregator `GET /{prefix}/validate?specs=dcat:ap-hvd,cdif,croissant` (concurrent execution via `asyncio.Semaphore(4)`).
  - Added `POST /crosswalk/validate` (stateless payload validation with auto-detection and `FAIRPROXY_MAX_VALIDATE_BYTES` limit) and optional `?validate=true` on `POST /crosswalk/convert` attaching `X-Validation-*` summary headers.
  - Added `GET /validation/jobs/{job_id}` and `GET /validation/jobs/{job_id}/result` backed by a SQLite WAL-mode job store (Gunicorn multi-worker safe, 1-hour TTL cleanup).
  - Added Option 3 hybrid heavy-load guardrails: default `mode=sync` returns HTTP `422` above `FAIRPROXY_VALIDATE_SYNC_MAX_VARS_SHACL` (`250`) / `FAIRPROXY_VALIDATE_SYNC_MAX_VARS` (`2000`) with explicit options (`max_variables`, `include_variables=false`, `include_shacl=false`, `mode=async`, `mode=auto`, `force=true`).
  - Added JSON and Markdown output negotiation (`?format=json|markdown` or `Accept: text/markdown`) using `dartfx.utils.validation.ValidationReport`.
- **Developer Portal Validation UI**: Added `Validate (/validate)` toggles, multi-standard `/validate` option, Report Format (`json|markdown`) and Mode (`sync|auto|async`) selectors, plus validation entries in the Endpoints Reference table of `templates/index.html`.
- **Explicit NADA DDI JSON Endpoint**: Added `GET /nada/{host}/{idno:path}/ddi/json` and `GET /datasets/{uri:path}/ddi/json` (via `DatasetProvider.get_ddi_json()` / `NadaAdapter.get_ddi_json()`) exposing NADA's proprietary metadata JSON (`/api/catalog/json/{idno}`); non-NADA platforms return HTTP `501`.
- **DDI-Codebook Source Option**: Added `?source=xml|json|auto` (default `xml`, official NADA server XML) on `GET /nada/{host}/{idno:path}/ddi/codebook` and `GET /datasets/{uri:path}/ddi/codebook`.

### Changed
- **NADA JSON as Source of Truth**: `NadaAdapter` (`get_ddi_lifecycle`, `get_fairschema`, plus `NadaStudy`-backed endpoints) now treats NADA DDI/Metadata JSON as primary source of truth via `CrosswalkEngine` (`source_spec="nada"`), falling back to DDI-Codebook XML for legacy servers.

## [0.5.0] - 2026-12-08

### Added
- **Crosswalk Engine Router (`/crosswalk`)**: Exposed the full `dartfx-crosswalk` engine as first-class API endpoints:
  - `GET /crosswalk/specs` — registered specs, versions, profiles, readers, writers, and bridges.
  - `POST /crosswalk/detect` — auto-detect specification, version, and profile from uploaded metadata.
  - `POST /crosswalk/convert` — stateless conversion across all supported specifications (including `ddi-l@3.3 <-> 4.0` version bridging) with `X-Crosswalk-*` fidelity and warning headers.
  - `GET /crosswalk/assess` & `POST /crosswalk/assess` — static schema-level and instance-level compatibility reports (`json`, `markdown`).
  - `GET /crosswalk/matrix` — pairwise compatibility matrices (`json`, `markdown`, `csv`, `latex`) and SSSOM TSV (`sssom`).
  - `GET /crosswalk/report` — in-depth Property × Standard coverage report (interactive offline HTML Crosswalk Explorer by default, plus `json`, `markdown`, `csv`) with `?domains=` and `?tier=` filters; linked from the Developer Portal landing page.
- **DDI-Lifecycle (`4.0` & `3.3`) Dataset Endpoints**: Added `GET .../ddi/lifecycle?version=4.0|3.3` (returning `4.0` JSON or `3.3` multi-namespace XML) across `/datasets/{uri}`, `/nada/{host}/{idno}`, and `/socrata/{host}/{dataset_id}`.
- **FAIRSchema Dataset Endpoints**: Added `GET .../fairschema` (`fairschema@1.0` JSON) across `/datasets/{uri}`, `/nada/{host}/{idno}`, and `/socrata/{host}/{dataset_id}`.
- **Socrata Croissant 1.1**: Upgraded `SocrataAdapter.get_croissant()` to generate MLCommons Croissant `1.1` via `CrosswalkEngine` and exposed `?croissant_version=1.1|1.0` on `/socrata/{host}/{dataset_id}/croissant`.
- **Tests**: Added `tests/test_crosswalk_router.py` covering all `/crosswalk/*` endpoints and the new Socrata/NADA `/ddi/lifecycle`, `/fairschema`, and Croissant 1.1 routes.

### Changed
- Aligned default DCAT profile to `ap-hvd` (DCAT-AP HVD 3.0.0) and default DDI-Codebook version to `2.6` across adapters and routers.

## [0.4.0] - 2026-12-06

### Changed
- Adopted `dartfx-crosswalk[all]` as the metadata crosswalk layer for NADA DDI-Codebook → DCAT, CDIF, and MLCommons Croissant conversions.
- Added `?croissant_version=1.1|1.0` (defaulting to `1.1`) on `/nada/{host}/{idno}/croissant` and `/datasets/{uri}/croissant`, and updated documentation references from `croissant-toolkit` to `dartfx-crosswalk`.

## [0.3.0] - 2026-12-04

### Added
- **IHSN NADA Platform Support (`nada`, alias `ihsnnada`)**:
  - `NadaAdapter` and `NadaCatalogAdapter` in `adapters/nada.py` backed by `dartfx-nada` (`NadaStudy`, `NadaDcatGenerator`, `NadaCdifGenerator`), `dartfx-ddi`, `dartfx-cdif`, `dartfx-dcat`, and `dartfx-croissant`.
  - Dedicated `/nada/{host}/...` router (`search`, `collections`, `dcat`, plus study routes `/cdif*`, `/dcat`, `/croissant`, `/ddi/codebook`, `/ddi/cdif`, `/fair-metadata`, `/markdown`, `/syntax/{env}`, `/native`, `/resources`, `/schema`, `/files`, `/variables`).
  - Unified `/datasets/nada:<host>:<idno>/...` (and legacy `ihsnnada:`) resolution, plus 66 bundled NADA repositories seeded in `YamlServerRepository`.
  - Multi-file `?files=` filtering and water-filling per-file variable budgeting on `/ddi/cdif` (default `200`, ceiling `FAIRPROXY_DDI_CDI_MAX_VARIABLES=1000`) with `X-Fairproxy-*` transparency headers and `?strict_limit=true` for HTTP `413`.
  - DDI-Codebook core metadata enriched with NADA study JSON, external resources, and portal registry metadata, plus graceful NADA JSON fallback for non-microdata resources.
- **Platform-Generic Documentation**: Restructured Sphinx docs under `docs/source/platforms/` (`index.md`, `socrata.md`, `nada.md`) and updated the Developer Portal UI (`templates/index.html`) for both Socrata and IHSN NADA.

## [0.2.0] - 2026-12-03

### Added
- **Native CDIF 2.0 Profile Endpoints** (via `dartfx-cdif` and `socrata-toolkit` v0.4.0), distinct from `/ddi/cdif`:
  - `GET /datasets/{uri}/cdif` & `GET /socrata/{host}/{dataset_id}/cdif` — unified endpoint combining one, multiple, or all applicable CDIF 2.0 profiles (`?profiles=discovery,data_description|all`), preserving framed JSON-LD and supporting RDF serialization (`json-ld`, `ttl`, `xml`, `pretty-xml`, `n3`, `ntriples`, `trig`).
  - `GET .../cdif/discovery` — CDIF 2.0 Discovery profile (`include_variables`, `include_computed`).
  - `GET .../cdif/data_description` (and `/cdif/{profile}` with `data-description` alias) — CDIF 2.0 Data Description profile (`include_computed`, `include_stats`, `include_codes`, `max_codes`).
- **DCAT Application Profiles**: Added `?profile=us|w3c|ap|ap-hvd` (defaulting to `us` / DCAT-US 3.0) on `/datasets/{uri}/dcat` and `/socrata/{host}/{dataset_id}/dcat`.
- **SKOS FAIR Custom Metadata & Portal Profiles**:
  - `GET .../fair-metadata` — resolved SKOS FAIR concepts mapped from Socrata custom fields.
  - `GET /socrata/{host}/profile` — bundled custom-fields profile and coverage statistics for a Socrata portal.
- **Socrata Catalog Search**: `GET /socrata/{host}/search` wrapping the Socrata Discovery API with `output=native|cdif` (CDIF 2.0 Discovery) and RDF content negotiation.
- **Unified Code Snippet Endpoint & Options**: Added `GET /datasets/{uri}/syntax/{environment}` and exposed `limit`, `where`, `select`, `app_token` query parameters across all 13 `socrata-toolkit` code templates.
- **Additional Metadata Parameters**: Exposed `include_computed`, `include_codes`, `max_codes` on `/croissant`; `category_count_threshold`, `codebook_version` on `/ddi/codebook`; and `sections` on `/markdown`.
- **Enriched Server Registry**: Seeded `YamlServerRepository` from `dartfx-socrata`'s bundled 62-portal registry when using the embedded default configuration, and extended `ServerInfo` with `country_code`, `custodian`, and `domains`.
- **Developer Portal UI Redesign**: Updated `templates/index.html` with lightweight High-Value Data Network (`https://highvaluedata.net/`) branding, dark/light theme toggle, interactive standards cards, tabbed Dataset & Catalog Playground, contextual query options, live URL/cURL preview, and response download.
- **Offline Unit Tests**: Added `tests/test_cdif_and_v04.py` covering CDIF profiles, DCAT profiles, non-tabular 422 handling, catalog search, FAIR metadata, server profiles, and disabled platforms.

### Changed
- **Dynamic Version Wiring**: `main.py` now reads `version` from `fairproxy_api.__about__.__version__` instead of hardcoding `"0.1.0"`.
- **Non-Tabular Asset Handling**: Tabular-only endpoints (`croissant`, `ddi/codebook`, `ddi/cdif`, `cdif/data_description`, `syntax/{env}`) now return HTTP `422 Unprocessable Entity` on non-tabular Socrata assets instead of `500`/`501`, while unified `/cdif` gracefully falls back to `discovery`.
- **Dependencies**: Added explicit `dartfx-cdif` and `dartfx-dcat` dependencies to `pyproject.toml`.

### Removed / Disabled
- Dropped the Postman collection endpoints (`/datasets/{uri}/postman/collection` and `/socrata/{host}/{dataset_id}/postman/collection`) and removed the `dartfx-postman` dependency.
- Removed unused `adapters/mtna.py` and `adapters/uscensus.py` stub files and commented out `mtnards`/`uscensus` entries in `repositories/servers.yaml` (`urn:mtnards:...` and `urn:uscensus:...` requests continue to return `501 Not Implemented`).

## [0.1.0] - 2026-06-29

### Added
- Initial FAIRification Proxy API release with unified `/datasets/{uri}/...` and `/socrata/{host}/{dataset_id}/...` routes for DCAT, MLCommons Croissant, DDI Codebook, DDI-CDI (`/ddi/cdif`), Markdown, Postman collections, and native payloads.
- `YamlServerRepository` with `FAIRPROXY_SERVERS_CONFIG` and container/system config path resolution.
- `requests-cache` integration supporting `memory`, `sqlite`, and PostgreSQL (`sqlalchemy`) backends.
- Developer portal landing page, reverse-proxy `UVICORN_ROOT_PATH` support, and multi-platform Docker build.
