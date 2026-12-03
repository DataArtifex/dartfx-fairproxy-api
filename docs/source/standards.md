# Supported Standards & Specifications

`fairproxy-api` translates platform-native dataset and catalog metadata into widely adopted, machine-actionable FAIR metadata standards.

## Overview

| Standard / Specification | Endpoint(s) | Serialization | Spec / Reference |
| :--- | :--- | :--- | :--- |
| **CDIF 2.0** (`discovery`, `data_description`, combined) | `/cdif`, `/cdif/{profile}` | JSON-LD (framed), Turtle, RDF/XML, N3, N-Triples, TriG | [CDIF Book](https://book.cdif.org/) |
| **W3C DCAT 3 & Profiles** (`us`, `w3c`, `ap`, `ap-hvd`) | `/dcat` | JSON-LD, Turtle, RDF/XML, N3, N-Triples, TriG | [W3C DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) |
| **MLCommons Croissant** | `/croissant` | JSON-LD | [Croissant Spec](https://mlcommons.org/working-groups/data/croissant/) |
| **DDI Codebook 2.5** | `/ddi/codebook` | XML | [DDI Codebook](https://ddialliance.org/create-a-codebook) |
| **DDI-CDI** (CDIF DDI profile) | `/ddi/cdif` | JSON-LD, Turtle, RDF/XML, N3, N-Triples, TriG | [DDI-CDI](https://ddialliance.org/ddi-cdi) |
| **SKOS FAIR Crosswalk** | `/fair-metadata`, `/socrata/{host}/profile` | JSON | [W3C SKOS](https://www.w3.org/TR/skos-reference/) |
| **Markdown Summary** | `/markdown` | `text/markdown` | [CommonMark](https://commonmark.org/) |
| **Client Code Snippets** | `/syntax/{environment}` | `text/plain` | 13 language/tool templates |

---

## Cross-Domain Interoperability Framework (CDIF 2.0)

Native CDIF 2.0 profiles generated via `dartfx-cdif` and validated with `validate_conformance(strict=True)`:

- **Discovery Profile (`https://w3id.org/cdif/discovery/2.0`)** — Dataset-level discovery metadata (identifiers, distributions, licenses/access conditions, publishers, providers, spatial/temporal coverage, keywords, and variable listings) for both tabular and non-tabular assets.
- **Data Description Profile (`https://w3id.org/cdif/data_description/2.0`)** — Extends Core + Discovery with `CdifInstanceVariable` definitions, XSD / GeoSPARQL physical datatypes, primary keys (`CdifKey`), and optional `StatisticsCollection` (counts, non-null/null counts, cardinality, min/max, and top category frequencies).
- **Combined (`/cdif`)** — Returns `CdifDataDescriptionDataset` declaring `core/2.0`, `discovery/2.0`, and `data_description/2.0` in `schema:subjectOf.dcterms:conformsTo` on tabular datasets, and gracefully falls back to `discovery/2.0` on non-tabular assets.

---

## W3C DCAT & Application Profiles

Generated via `dartfx-dcat` with profile selection via `?profile=`:

- **`us`** *(default)* — **DCAT-US 3.0**, including `accessRestriction` mapped from Socrata dataset grants.
- **`w3c`** — **W3C DCAT 3** base vocabulary.
- **`ap`** — **DCAT-AP 3.0.1** (European Application Profile).
- **`ap-hvd`** — **DCAT-AP HVD 3.0.0** (High-Value Datasets implementing regulation, adding `applicableLegislation` and HVD compliance metadata).

---

## MLCommons Croissant

Machine-learning-ready JSON-LD metadata (`mlcroissant`) describing CSV `FileObject` distributions, `RecordSet` schemas, column datatypes, and optional top-value code lists (`include_codes`, `max_codes`). Available for tabular datasets only (`422` otherwise).

---

## DDI Codebook 2.5 & DDI-CDI

- **DDI Codebook 2.5 (`/ddi/codebook`)**: Structured XML study and variable documentation (`docDscr`, `stdyDscr`, `fileDscr`, `dataDscr`) enriched with SKOS FAIR custom fields (producer, distribution date, temporal/spatial coverage, update frequency, license/rights). Tabular datasets only.
- **DDI-CDI (`/ddi/cdif`)**: DDI-CDI RDF graph following the DDI profile recommended by CDIF, derived from DDI Codebook XML via `dartfx-ddi` (`codebook_to_cdif_graph`). Distinct from the native CDIF 2.0 endpoints (`/cdif`) and capped at 100 variables by default (`413` if exceeded).

---

## SKOS FAIR Custom Metadata

Open data portals frequently store rich governance and provenance attributes in platform-specific custom fields. `dartfx-socrata` maps these fields to a shared **SKOS ConceptScheme** (`exactMatch`, `closeMatch`, `broadMatch`, `narrowMatch`, `relatedMatch`) across 62 verified Socrata portals:

- **`/fair-metadata`** exposes the normalized FAIR concepts resolved for a specific dataset.
- **`/socrata/{host}/profile`** exposes a portal's documented custom fields, coverage percentages, and SKOS mappings.

---

## Human-Readable & Developer Outputs

- **Markdown (`/markdown`)**: Clean Markdown summary of dataset description and visible variables (with optional `sections` filtering).
- **Client Code Snippets (`/syntax/{environment}`)**: Ready-to-run data access scripts for 13 environments (`python-polars`, `python-pandas`, `python-requests`, `r-socrata`, `duckdb`, `curl`, `javascript`, `jquery`, `soda-ruby`, `soda-dotnet`, `stata`, `sas`, `powershell`) with optional `limit`, `where`, `select`, and `app_token` parameters.
- **Native (`/native`)**: Unmodified platform-native JSON metadata payload.
