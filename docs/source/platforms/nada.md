# IHSN NADA (`nada`)

**IHSN NADA** (National Data Archive) is the open-source microdata and research catalog platform maintained by the International Household Survey Network and the World Bank, powering national statistical offices and international organizations worldwide.

`fairproxy-api` wraps `dartfx-nada` (`NadaStudy`, `NadaDcatGenerator`, `NadaCdifGenerator`) alongside `dartfx-ddi`, `dartfx-cdif`, `dartfx-dcat`, and `dartfx-croissant`. Both `nada:<host>:<idno>` (canonical) and `ihsnnada:<host>:<idno>` (legacy alias) are supported.

---

## Metadata Architecture: DDI-Codebook Core + NADA JSON Enrichment & Fallback

1. **Layer 1 — DDI-Codebook XML (Core)**: When a NADA entry exposes DDI-Codebook XML (DDI 1.2.2, 2.5, or 2.6), `ddi-toolkit` extracts a canonical, version-neutral `CodebookMetadata` model covering study citation, methodology, temporal/spatial coverage, data access statements, data files (`<fileDscr>`), and variables/statistics/categories (`<dataDscr>/<var>`).
2. **Layer 2 — NADA Study JSON, Resources & Portal Registry (Always Enriched)**:
   - **Study JSON (`/api/catalog/{idno}`)**: Enriches `numeric_id` (canonical landing page), `doi`, authoritative catalog `changed` timestamp (`dateModified`), `data_access_type` (`open`, `direct`, `public`, `licensed`, `enclave`, `remote`), `repositoryid` (collection), and `type` (`survey`, `document`, `table`, `timeseries`, `geospatial`, etc.).
   - **External Resources (`/api/catalog/resources/{idno}`)**: Questionnaires, technical reports, and supplementary PDFs are mapped to `schema:relatedLink` (`LinkRole`) in CDIF and listed in Markdown.
   - **Server Registry (`data/servers.yaml`)**: **66 NADA repositories** are seeded automatically from `dartfx-nada`, providing custodian organization names, **ROR URIs**, **GeoNames URIs**, and topical domains.
3. **Layer 3 — Graceful Non-DDI Fallback**:
   - NADA catalogs also host non-microdata resources (`document`, `table`, `timeseries`, `geospatial`, `script`, `image`, `video`) without DDI-Codebook XML.
   - **Discovery-level endpoints** (`/cdif`, `/cdif/discovery`, `/dcat`, `/markdown`, `/fair-metadata`, `/native`) synthesize `CodebookMetadata` directly from NADA Study JSON + External Resources + Server Registry.
   - **DDI / tabular-only endpoints** (`/ddi/codebook`, `/ddi/cdif`, `/cdif/data_description`, `/croissant?source=ddi`) return **HTTP 422 Unprocessable Entity**.

---

## Field-by-Field Crosswalk

| Concept | DDI-Codebook Source | NADA JSON / Registry Enrichment | CDIF 2.0 | DCAT (`us`/`w3c`/`ap`/`ap-hvd`) | Croissant (`source=ddi`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Identifier & DOI** | `codeBook/@ID`, `titlStmt/IDNo` | `idno`, `doi` | `schema:identifier`, `schema:sameAs` | `dcterms:identifier` | `id` |
| **Title & Abstract** | `titl`, `subTitl`, `abstract` | `title`, `study_info.abstract` | `schema:name`, `schema:description` | `dcterms:title`, `dcterms:description` | `name`, `description` |
| **Timestamps** | `distDate`, `prodDate`, `verStmt/version/@date` | `created`, `changed` | `schema:datePublished`, `schema:dateModified` | `dcterms:issued`, `dcterms:modified` | `datePublished`, `dateModified` |
| **Agents & Funding** | `AuthEnty`, `producer`, `distrbtr`, `fundAg`, `grantNo` | `ServerInstallation.custodian` (ROR) | `schema:creator`, `schema:publisher`, `schema:provider`, `schema:funding` | `dcterms:creator`, `dcterms:publisher` | `creators`, `publisher` |
| **Spatial Coverage** | `nation`, `geogCover`, `geoBndBox` | `nation`, `geocoverage.geonames` | `schema:spatialCoverage` (`Place`, `GeoShape`) | `dcterms:spatial` (`GeographicBoundingBox` in `us`) | — |
| **Temporal Coverage** | `collDate` (`start`/`end`), `timePrd` | `year_start`, `year_end` | `schema:temporalCoverage` (ISO-8601) | — | — |
| **Access & License** | `dataAccs/useStmt`, `metadataAccs/license` | `data_access_type`, `data_access_url` | `schema:license`, `schema:conditionsOfAccess` | `dcterms:license`, `dcat-us:accessRestriction` | `license` |
| **Files & Variables** | `fileDscr`, `dataDscr/var`, `sumStat`, `catgry` | `resources` (`LinkRole`) | `schema:distribution`, `schema:variableMeasured`, `cdif:statistics` | `dcat:distribution`, `dcat:DataService` | `FileObject` + `RecordSet` + code-list `RecordSet`s |

---

## Multi-File Surveys, `?files=` Filtering & Water-Filling Budgeting

Unlike single-table Socrata datasets, NADA microdata surveys often contain multiple `<fileDscr>` data files (e.g., `F1` Household, `F2` Individual) and hundreds or thousands of variables.

- **Every `<fileDscr>` is always listed** (unless explicitly filtered with `?files=F1,F2`).
- **Optional File Filter (`?files=F1,F2`)**: Supported on `/ddi/cdif`, `/cdif*`, and `/croissant`.
- **Water-Filling Per-File Variable Budgeting** (on `/ddi/cdif` by default with `max_variables=200`, ceiling `FAIRPROXY_DDI_CDI_MAX_VARIABLES=1000`; optional via `?max_variables=` on `/cdif*` and `/croissant`):
  - Every non-empty file receives an equal base share of the variable budget.
  - Small files keep **100%** of their variables, and unused capacity is redistributed evenly across larger files.
  - **Transparency Headers**: Whenever budgeting truncates or filters variables, responses include:
    - `X-Fairproxy-Truncated: true`
    - `X-Fairproxy-Total-Variables: <total>`
    - `X-Fairproxy-Included-Variables: <included>`
    - `X-Fairproxy-Files-Included: F1:10/10,F2:80/120,...`
  - **Strict Mode (`?strict_limit=true`)**: Returns **HTTP 413 Payload Too Large** with per-file variable counts and a `?files=` hint instead of truncating.

---

## Croissant Source Modes (`?source=`)

- **`ddi`** *(default)*: Generates MLCommons Croissant JSON-LD (version `1.1` by default, or `1.0` via `?croissant_version=1.0`) from enriched `CodebookMetadata` via `dartfx-crosswalk`, creating one `FileObject` and `RecordSet` per data file plus value-label `RecordSet`s for coded variables (works uniformly across NADA v4 and v5).
- **`native`**: Fetches and normalizes NADA's native `/api/catalog/croissant/{idno}` endpoint (`422` if unavailable).
- **`auto`**: Uses `ddi` when variable-level DDI metadata is present, otherwise falls back to `native`.

---

## Subpath Installations, API Keys & NADA-Specific Routes

- **Subpath-Hosted NADA Servers**: `NadaServer` automatically resolves subpaths (e.g. `apps.who.int/healthinfo/systems/surveydata`, `censusindia.gov.in/nada`) from the bundled registry.
- **Authenticated / Restricted Catalogs**: `dartfx-nada` resolves API keys from `.nada_tokens.json`, `NADA_API_TOKEN_<HOST>`, or `NADA_API_KEY` / `DARTFX_NADA_API_KEY`.

| Endpoint | Description |
| :--- | :--- |
| `GET /nada/{host}/search` | Search NADA catalog (`q`, `country`, `from_year`, `to_year`, `collection`, `dtype`, `type`, `ps`, `page`, `output=native\|cdif`, RDF `format`). |
| `GET /nada/{host}/collections` | List collections configured on the NADA repository. |
| `GET /nada/{host}/dcat` | Catalog-level DCAT graph (`?profile=us\|w3c\|ap\|ap-hvd`). |
| `GET /nada/{host}/{idno}/resources` | External resources (questionnaires, reports, documentation). |
| `GET /nada/{host}/{idno}/schema` | Schema.org JSON-LD extracted from the NADA study landing page. |
| `GET /nada/{host}/{idno}/files` | Data files summary (`FileSummary` list). |
| `GET /nada/{host}/{idno}/variables` | Variable summaries (optional `?file_id=`). |
