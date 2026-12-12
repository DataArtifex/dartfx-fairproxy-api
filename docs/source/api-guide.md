# API Developer Guide

This guide covers the routing model, content negotiation, metadata profiles, and error handling for `fairproxy-api`. For interactive OpenAPI schemas, see `/docs` (Swagger UI) or `/redoc` (ReDoc) on your running instance.

## Route Structure

`fairproxy-api` exposes five top-level route groups:

| Prefix | Purpose |
| :--- | :--- |
| `/status`, `/` | Health/version check (`/status`) and interactive Developer Portal (`/`). |
| `/crosswalk/...` | **Crosswalk Engine routes** — stateless spec detection (`/detect`), conversion (`/convert`), static/instance compatibility assessment (`/assess`), pairwise matrices & SSSOM (`/matrix`), and interactive HTML Crosswalk Explorer (`/report`). |
| `/servers/` | List all configured backend portals (`/servers/`) or fetch one by ID (`/servers/{server_id}`). |
| `/datasets/{uri:path}/...` | **Unified FAIR URI routes** — platform-agnostic endpoints accepting URNs such as `socrata:data.sfgov.org:wg3w-h783` or `nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M`. |
| `/socrata/{host}/...` | **Socrata-native routes** — direct host/ID routes, catalog search (`/socrata/{host}/search`), portal profile (`/socrata/{host}/profile`), and views proxy. |
| `/nada/{host}/...` | **IHSN NADA-native routes** — direct host/IDNO routes, catalog search (`/nada/{host}/search`), collections (`/nada/{host}/collections`), and study extras (`resources`, `schema`, `files`, `variables`). |
| `/dataverse/{host}/...` | **Dataverse-native routes** — direct host/PID routes, catalog search (`/dataverse/{host}/search`), catalog DCAT (`/dataverse/{host}/dcat`), server info (`/dataverse/{host}/info`), collections (`/dataverse/{host}/collections/{alias}`), and dataset extras (`files`, `variables`, `schema-org`, `export/{exporter}`). Supports optional `X-Dataverse-key` header forwarding. |

---

## Canonical URI Syntax

Unified `/datasets/{uri:path}/...` endpoints resolve datasets using a canonical URN-style identifier parsed by `resolve_resource()`:

```text
[urn:]<platform>:<host>[:<resource-id>]
```

- **`urn:`** *(optional)*: Case-insensitive URN prefix (`urn:socrata:...` and `socrata:...` are equivalent).
- **`<platform>`**: Case-insensitive platform identifier matching the `Platform` enum (`socrata`, `nada` [alias `ihsnnada`], and `dataverse` are active; `mtnards`, `uscensus`, `ckan`, `opendatasoft`, `dkan`, `kaggle` are reserved/disabled).
- **`<host>`**: Portal domain hostname (for example, `data.sfgov.org`).
- **`<resource-id>`**: Platform-specific resource identifier (for example, Socrata 4x4 dataset ID `wg3w-h783`).

### Resource Type Resolution

| Platform | Syntax | Resolved Type | Notes |
| :--- | :--- | :--- | :--- |
| `socrata` | `urn:socrata:<host>` | `Catalog` | Portal/catalog scope (no dataset ID; `/datasets/{uri}/...` returns `400`). |
| `socrata` | `urn:socrata:<host>:<dataset-id>` | `Dataset` | Target Socrata dataset. Extra colon-separated segments return `400`. |
| `nada` (or `ihsnnada`) | `urn:nada:<host>` | `Catalog` | NADA repository catalog scope. |
| `nada` (or `ihsnnada`) | `urn:nada:<host>:<idno>` | `Dataset` | Target NADA study/resource (colons/slashes in IDNOs such as DOIs are preserved). |
| `dataverse` | `urn:dataverse:<host>` | `Catalog` | Dataverse repository catalog scope. |
| `dataverse` | `urn:dataverse:<host>:<pid>` | `Dataset` | Target Dataverse dataset (colons/slashes in persistent IDs such as `doi:...` or `hdl:...` are preserved). |
| `mtnards` *(disabled)* | `urn:mtnards:<host>` / `...:<catalog>` / `...:<catalog>:<dataset>` | `Server` / `Catalog` / `Dataset` | Returns `501 Not Implemented`. |
| `uscensus` *(disabled)* | `urn:uscensus:<host>:<dataset-id>` | `Dataset` | Returns `501 Not Implemented`. |

### Examples & URL Encoding

Both raw colons and percent-encoded colons (`%3A`) are accepted in `/datasets/{uri}/...` paths:

```text
/datasets/socrata:data.sfgov.org:wg3w-h783/cdif
/datasets/urn:socrata:data.sfgov.org:wg3w-h783/cdif
/datasets/urn%3Asocrata%3Adata.sfgov.org%3Awg3w-h783/cdif
```

> **Note:** HTTP/HTTPS URLs (e.g., `https://data.sfgov.org/d/wg3w-h783`) are not supported as `{uri}` values at this time and return **HTTP 400**. Unknown platforms, malformed URNs, or catalog-only URNs passed to dataset endpoints also return **HTTP 400**.

---

## Content Negotiation (RDF & JSON-LD)

All RDF-capable endpoints (`cdif`, `cdif/{profile}`, `dcat`, `ddi/cdif`, and `search?output=cdif`) support both a `?format=` query parameter (takes precedence) and the HTTP `Accept` header.

| `?format=` value | `Accept` header | Returned `Content-Type` | Serialization |
| :--- | :--- | :--- | :--- |
| `json`, `json-ld` *(default)* | *(default)* | `application/ld+json` | Framed JSON-LD |
| `turtle`, `ttl` | `text/turtle` | `text/turtle` | Turtle |
| `xml`, `pretty-xml` | `application/rdf+xml` | `application/xml` | RDF/XML |
| `n3` | — | `text/n3` | Notation3 |
| `ntriples`, `nt` | — | `text/plain` | N-Triples |
| `trig` | — | `application/trig` | TriG |

> **Note:** Croissant (`/croissant`) only supports `json` and `json-ld` (other formats return HTTP `501`).

---

## CDIF 2.0 vs. DDI-CDI (`/cdif` vs. `/ddi/cdif`)

`fairproxy-api` intentionally separates native **CDIF 2.0** profiles from **DDI-CDI**:

| Endpoint | Standard & Engine | Description |
| :--- | :--- | :--- |
| `/cdif`, `/cdif/{profile}` | **CDIF 2.0** (`dartfx-cdif` + `CdifGenerator`) | Native Cross-Domain Interoperability Framework models (`discovery`, `data_description`, or combined), validated with `validate_conformance(strict=True)` and preserving framed JSON-LD. |
| `/ddi/cdif` | **DDI-CDI** (`dartfx-ddi` `codebook_to_cdif_graph`) | DDI-CDI RDF graph following the DDI profile recommended by CDIF, converted from DDI Codebook XML (capped at 100 variables by default). |

### CDIF 2.0 Endpoints & Parameters

- **`GET .../cdif`** — Unified endpoint combining one, multiple, or all applicable profiles:
  - `profiles` *(optional)*: Comma-separated list (`discovery`, `data_description`, `data-description`, `all`). When omitted on a tabular dataset, combines `discovery` + `data_description` and declares `core/2.0`, `discovery/2.0`, and `data_description/2.0` in `schema:subjectOf.dcterms:conformsTo`. On non-tabular assets, gracefully falls back to `discovery`.
  - `include_variables` (`bool`, default `true`), `include_computed` (`bool`, default `false`), `include_stats` (`bool`, default `true`), `include_codes` (`bool`, default `false`), `max_codes` (`int`, default `20`).
- **`GET .../cdif/discovery`** — CDIF 2.0 Discovery profile (`include_variables`, `include_computed`). Works on both tabular and non-tabular assets.
- **`GET .../cdif/data_description`** *(or `/cdif/data-description`)* — CDIF 2.0 Data Description profile (`include_computed`, `include_stats`, `include_codes`, `max_codes`). Tabular datasets only (`422` otherwise).

---

## Other Metadata & Utility Endpoints

| Endpoint | Key Query Parameters | Notes |
| :--- | :--- | :--- |
| `GET .../dcat` | `profile`: `ap-hvd` *(default, DCAT-AP HVD)*, `ap`, `us`, `w3c` | Returns RDF in negotiated format. |
| `GET .../croissant` | `croissant_version` (`1.1` default \| `1.0`), `include_variables` (`true`), `max_variables`, `include_computed` (`false`), `include_codes` (`true`), `max_codes` (`100`), `source` (`ddi`\|`native`\|`auto`, NADA), `files` | JSON-LD only; tabular/microdata datasets only (`422` otherwise). |
| `GET .../fairschema` | `file_id` *(optional)*, `include_variables` (`true`), `max_variables` | Returns FAIR Data JSON Schema (`fairschema@1.0`) JSON; tabular/microdata only (`422` otherwise). |
| `GET .../ddi/codebook` | `pretty` (`false`), `category_count_threshold` (`500`), `codebook_version` (`2.6` default \| `2.5`), `include_variables` (`true`), `max_variables` | Returns `application/xml`; tabular/microdata only (`422` otherwise). |
| `GET .../ddi/lifecycle` | `version`: `4.0` *(default, JSON)* or `3.3` *(multi-namespace XML)*; `packaging`: `instance` *(default, DDIInstance + StudyUnit)* or `resource_package`; `include_variables` (`true`), `max_variables` | Returns DDI-Lifecycle metadata via `dartfx-crosswalk` and `dartfx-ddi`; tabular/microdata only (`422` otherwise). |
| `GET .../ddi/cdif` | `use_skos` (`true`), `files`, `include_variables` (`true`), `max_variables`, `strict_limit` (`false`) + RDF `format` | Returns DDI-CDI RDF graph; tabular/microdata only (`422` otherwise, `413` on Socrata >100 vars or NADA when `strict_limit=true`). Emits `X-Fairproxy-*` truncation headers. |
| `GET .../fair-metadata` | — | Returns resolved SKOS FAIR custom-field mappings as JSON. |
| `GET .../syntax/{environment}` | `limit` (`5000`), `where`, `select`, `app_token` | Supports 13 environments (`python-polars`, `python-pandas`, `python-requests`, `r-socrata`, `duckdb`, `curl`, `javascript`, `jquery`, `soda-ruby`, `soda-dotnet`, `stata`, `sas`, `powershell`) and aliases (`py`, `pl`, `sql`, `js`, `bash`, etc.). |
| `GET .../markdown` | `sections` *(comma-separated, e.g. `links,variables`)* | Returns `text/markdown`. |
| `GET .../native` | — | Returns platform-native JSON payload. |
| `GET /socrata/{host}/search` | `q`, `limit`, `offset`, `order`, `sort_order`, `categories`, `domains`, `output` (`native` \| `cdif`) + RDF `format` | Searches the Socrata Discovery API; `output=cdif` returns framed CDIF 2.0 Discovery `@graph`. |
| `GET /socrata/{host}/profile` | — | Returns the portal's bundled SKOS custom-fields profile JSON (`404` if none). |

---

## HTTP Error Codes

| Status | Meaning |
| :--- | :--- |
| `400` | Malformed URN, unsupported CDIF/DCAT profile, or invalid `output` mode. |
| `404` | Dataset not found on upstream host, unknown server ID, or missing portal custom-fields profile. |
| `406` | Unsupported `?format=` query parameter. |
| `413` | Dataset exceeds the 100-variable limit on `/ddi/cdif`. |
| `422` | Tabular-only endpoint (`cdif/data_description`, `croissant`, `ddi/codebook`, `ddi/cdif`, `syntax/{env}`) called on a non-tabular asset. |
| `501` | Platform is disabled (`mtnards`, `uscensus`) or not yet implemented; unsupported codegen environment or non-JSON-LD format for Croissant. |
| `502` | Upstream Socrata API or proxy connection failure. |

## Validation & Quality Assurance Endpoints

Every standard generator exposes a `/validate` endpoint returning a unified two-level `ValidationReport` (`dartfx.utils.validation`) in JSON (`application/json`) or Markdown (`text/markdown`) via `?format=json|markdown` or the HTTP `Accept` header.

### Routes

- `GET /datasets/{uri}/{generator}/validate` (also under `/socrata/{host}/{dataset_id}/...` and `/nada/{host}/{idno}/...`) for:
  `dcat`, `cdif`, `cdif/discovery`, `cdif/data_description`, `cdif/{profile}`, `croissant`, `ddi/codebook`, `ddi/lifecycle`, `ddi/cdif`, `fairschema`.
- `GET /datasets/{uri}/validate?specs=dcat:ap-hvd,cdif,croissant` — multi-standard aggregator executed concurrently (`asyncio.Semaphore(4)`).
- `POST /crosswalk/validate` — stateless validation of an uploaded payload (`?spec=`, `?profile=`, `?strict=`, `?include_profile=`, `?include_shacl=`, `?max_issues=`, `?mode=sync|auto|async`, `?format=json|markdown`).
- `POST /crosswalk/convert?validate=true` — appends `X-Validation-*` summary headers without changing the metadata body.
- `GET /validation/jobs/{job_id}` & `GET /validation/jobs/{job_id}/result?format=json|markdown` — poll HTTP `202` async validation jobs.

### Response Headers

- `X-Validation-Valid`: `true` / `false` (Level 1 schema validity)
- `X-Validation-Profile-Conforms`: `true` / `false` (Level 2 profile conformance, when evaluated)
- `X-Validation-Errors`: total error count
- `X-Validation-Warnings`: total warning count
- `X-Validation-Grade`: `A`–`F` (when scored)
- `X-Validation-Truncated`: `true` (when explicit `max_variables` capped the input)

### Heavy-Load Guardrails

Under default `mode=sync`, datasets exceeding `FAIRPROXY_VALIDATE_SYNC_MAX_VARS_SHACL` (`250`) or `FAIRPROXY_VALIDATE_SYNC_MAX_VARS` (`2000`) return HTTP `422` listing explicit options (`max_variables`, `include_variables=false`, `include_shacl=false`, `mode=async`, `mode=auto`, `force=true`).
