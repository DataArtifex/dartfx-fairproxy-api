# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
