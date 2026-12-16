# Supported Standards & Specifications

`fairproxy-api` translates platform-native dataset and catalog metadata into widely adopted, machine-actionable **FAIR** metadata standards.

## What is FAIR?

The **FAIR Data Principles** ([GO FAIR Foundation](https://www.gofair.foundation/) · [GO FAIR Principles](https://www.go-fair.org/fair-principles/)) define four foundational qualities that make data valuable for both humans and automated systems:

- **Findable**: Datasets have persistent identifiers and rich, structured metadata so search engines, catalogs, and AI agents can discover them.
- **Accessible**: Metadata and data can be retrieved over standard, open protocols (such as HTTP/REST) with clear access conditions and licensing.
- **Interoperable**: Metadata uses shared vocabularies and formal schemas (JSON-LD, RDF, XML) so datasets from different portals can be combined and reasoned over without custom one-off parsers.
- **Reusable**: Provenance, licensing, column-level semantics, and summary statistics are documented clearly enough for others to trust and reuse the data.

Most open data portals publish metadata in proprietary JSON formats. `fairproxy-api` acts as a non-invasive **FAIRification layer** on top of those portals, translating their native metadata on the fly into the standards below.

---

## Overview

| Standard / Specification | Endpoint(s) | Serialization | Spec / Reference |
| :--- | :--- | :--- | :--- |
| **CDIF 2.0** (`discovery`, `data_description`, combined) | `/cdif`, `/cdif/{profile}` | JSON-LD (framed), Turtle, RDF/XML, N3, N-Triples, TriG | [CODATA CDIF](https://cdif.codata.org) · [CDIF Book](https://book.cdif.org/) |
| **W3C DCAT 3 & Profiles** (`ap-hvd`, `ap`, `us`, `w3c`) | `/dcat` | JSON-LD, Turtle, RDF/XML, N3, N-Triples, TriG | [W3C DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) |
| **MLCommons Croissant 1.1 / 1.0** | `/croissant` | JSON-LD | [MLCommons Croissant](https://mlcommons.org/working-groups/data/croissant/) |
| **FAIRSchema 1.0** | `/fairschema` | JSON | [FAIRSchema Toolkit](https://github.com/DataArtifex/fairschema-toolkit) |
| **DDI Codebook 2.6 / 2.5** | `/ddi/codebook` | XML | [DDI Codebook](https://ddialliance.org/create-a-codebook) |
| **DDI-Lifecycle 4.0 / 3.3** | `/ddi/lifecycle` | JSON (`4.0`), XML (`3.3`) | [DDI-Lifecycle](https://ddialliance.org/Specification/DDI-Lifecycle/) |
| **Crosswalk Engine & Explorer** | `/crosswalk/*` | HTML, JSON, XML, Turtle, CSV, TSV (SSSOM) | [Crosswalk Toolkit](https://github.com/DataArtifex/crosswalk-toolkit) |
| **DDI-CDI** (CDIF DDI profile) | `/ddi/cdif` | JSON-LD, Turtle, RDF/XML, N3, N-Triples, TriG | [DDI-CDI](https://ddialliance.org/ddi-cdi) |
| **SKOS FAIR Crosswalk** | `/fair-concepts`, `/socrata/{host}/profile` | JSON | [W3C SKOS](https://www.w3.org/TR/skos-reference/) |
| **Markdown Summary** | `/markdown` | `text/markdown` | [CommonMark](https://commonmark.org/) |
| **Client Code Snippets** | `/syntax/{environment}` | `text/plain` | 13 language/tool templates |

---

## Cross-Domain Interoperability Framework (CDIF 2.0)

**Domain & When to Use:** Developed by [CODATA](https://cdif.codata.org) and the WorldFAIR initiative ([CDIF Documentation](https://book.cdif.org/)), **CDIF** provides a practical, domain-neutral metadata standard built on Schema.org, DCAT, and DDI-CDI. Use **`/cdif`** when you want a modern, single-envelope JSON-LD (or RDF) document that works across scientific, government, and institutional boundaries—especially for **cross-domain dataset discovery**, **automated ingestion pipelines**, or **variable-level schema & statistics inspection** without adopting domain-specific XML.

Generated via `dartfx-cdif` and validated with `validate_conformance(strict=True)`:

- **Discovery Profile (`https://w3id.org/cdif/discovery/2.0`)** — Dataset-level discovery metadata (identifiers, distributions, licenses/access conditions, publishers, providers, spatial/temporal coverage, keywords, and variable listings) for both tabular and non-tabular assets.
- **Data Description Profile (`https://w3id.org/cdif/data_description/2.0`)** — Extends Core + Discovery with `CdifInstanceVariable` definitions, XSD / GeoSPARQL physical datatypes, primary keys (`CdifKey`), and optional `StatisticsCollection` (counts, non-null/null counts, cardinality, min/max, and top category frequencies).
- **Combined (`/cdif`)** — Returns `CdifDataDescriptionDataset` declaring `core/2.0`, `discovery/2.0`, and `data_description/2.0` in `schema:subjectOf.dcterms:conformsTo` on tabular datasets, and gracefully falls back to `discovery/2.0` on non-tabular assets.

---

## W3C DCAT & Application Profiles

**Domain & When to Use:** **[W3C DCAT 3](https://www.w3.org/TR/vocab-dcat-3/)** (Data Catalog Vocabulary) is the W3C standard for publishing and federating **data catalogs** on the Semantic Web. It focuses on datasets, distributions (download URLs, media types), and data services rather than column-level schemas. Use **`/dcat`** when integrating with **government open data aggregators** (such as data.gov or data.europa.eu), **RDF triple stores**, or **federated catalog harvesters** that expect DCAT-US or DCAT-AP compliance.

Generated via `dartfx-dcat` with profile selection via `?profile=`:

- **`ap-hvd`** *(default)* — **[DCAT-AP HVD 3.0.0](https://semiceu.github.io/DCAT-AP/releases/3.0.0-hvd/)** (High-Value Datasets implementing regulation, adding `applicableLegislation` and HVD compliance metadata).
- **`ap`** — **[DCAT-AP 3.0.1](https://semiceu.github.io/DCAT-AP/releases/3.0.1/)** (European Application Profile).
- **`us`** — **[DCAT-US 3.0](https://resources.data.gov/resources/dcat-us/)**, including `accessRestriction` mapped from platform access grants/types (e.g. Socrata grants or NADA `data_access_type`) and `GeographicBoundingBox` when available.
- **`w3c`** — **[W3C DCAT 3](https://www.w3.org/TR/vocab-dcat-3/)** base vocabulary.

---

## MLCommons Croissant

**Domain & When to Use:** **[MLCommons Croissant](https://mlcommons.org/working-groups/data/croissant/)** ([GitHub specification](https://github.com/mlcommons/croissant)) is a metadata format designed specifically for **machine learning and AI workflows** (supported by Hugging Face, Kaggle, TensorFlow Datasets, and PyTorch ecosystems). It describes how to locate, parse, and map tabular files into ML-ready `RecordSet`s and typed features. Use **`/croissant`** when feeding open data into **ML training pipelines, feature stores, AutoML tools, or AI dataset registries**.

Generated via `dartfx-crosswalk` (`mlcroissant`, supporting Croissant `1.1` by default and `1.0` via `?croissant_version=1.0`) for tabular/microdata datasets (`422` otherwise), describing `FileObject` distributions, `RecordSet` schemas, column datatypes, and optional value-label/frequency code lists (`include_codes`, `max_codes`). For IHSN NADA, `?source=ddi` (default), `native`, and `auto` are supported.

---

## DDI Codebook (2.6 / 2.5), DDI-Lifecycle & DDI-CDI

**Domain & When to Use:** Maintained by the **[DDI Alliance](https://ddialliance.org/)**, DDI is the gold standard in **social sciences, official statistics, public health, and survey/census research**:

- **[DDI Codebook 2.6 / 2.5](https://ddialliance.org/create-a-codebook) (`/ddi/codebook`)**: An XML standard (`2.6` default, `2.5` via `?codebook_version=2.5`) long used by data archives (such as ICPSR, CESSDA, and NADA catalogs) to document studies, methodology, file dimensions, and variable codebooks. Use it when integrating with **social-science archives, statistical repositories, or XML-based metadata pipelines**.
- **[DDI-Lifecycle 4.0 / 3.3](https://ddialliance.org/Specification/DDI-Lifecycle/) (`/ddi/lifecycle`)**: Supports DDI-Lifecycle `4.0` (JSON, default) and `3.3` (multi-namespace XML) with `instance` or `resource_package` packaging.
- **[DDI-CDI](https://ddialliance.org/ddi-cdi) (`/ddi/cdif`)**: DDI's newer RDF-based **Cross-Domain Integration** specification, designed for fine-grained variable lineage and cross-dataset integration. Here, `/ddi/cdif` produces a DDI-CDI RDF graph following the DDI profile recommended by CDIF (converted from DDI Codebook XML via `dartfx-ddi`, with per-file `?files=` filtering and water-filling variable budgeting). Use it when tooling specifically expects **DDI-CDI RDF**, and use **`/cdif`** when you want **native CDIF 2.0 JSON-LD/RDF**.

For Socrata, both endpoints enrich output with SKOS FAIR custom fields; for IHSN NADA, DDI-Codebook is the primary source enriched with NADA study JSON, external resources, and server registry metadata.

---

## FAIR Metadata Crosswalks (`/fair-concepts`)

**Domain & When to Use:** **[W3C SKOS](https://www.w3.org/TR/skos-reference/)** and normalized FAIR concept dictionaries bridge heterogeneous repository schemas. For Socrata, `dartfx-socrata` maps portal custom fields to a shared SKOS ConceptScheme (`/fair-concepts` and `/socrata/{host}/profile`). For IHSN NADA, `dartfx-nada` resolves normalized FAIR concepts from DDI-Codebook, NADA study JSON, and portal registry metadata. Use **`/fair-concepts`** when **auditing metadata completeness** or **inspecting how platform-specific fields map to FAIR standards**.

---

## Human-Readable & Developer Outputs

**Domain & When to Use:** Beyond formal semantic standards, developers and analysts often need quick inspection or ready-to-run code:

- **[Markdown](https://commonmark.org/) (`/markdown`)**: Human-readable summary of dataset descriptions and visible variables — ideal for **LLM/RAG context injection, GitHub READMEs, or documentation portals**.
- **Client Code Snippets (`/syntax/{environment}`)**: Ready-to-run data access scripts for 13 environments (`python-polars`, `python-pandas`, `python-requests`, `r-socrata`, `duckdb`, `curl`, `javascript`, `jquery`, `soda-ruby`, `soda-dotnet`, `stata`, `sas`, `powershell`) with optional `limit`, `where`, `select`, and `app_token` parameters — ideal for **onboarding data analysts and notebooks**.
- **Native (`/native`)**: Unmodified platform-native JSON metadata payload — useful for **debugging or accessing vendor-specific fields**.

## Standard Validation Support

All exposed metadata standards support unified two-level validation (`schema` + `profile`) via `/validate`:

| Standard | Endpoint Suffix | Level 1 (`schema`) | Level 2 (`profile`) |
| :--- | :--- | :--- | :--- |
| **DCAT** | `/dcat/validate` | RDF + bundled SHACL (`w3c`, `ap`, `ap-hvd`, `us`) | SPARQL integrity + HVD/rights/coverage rules |
| **CDIF 2.0** | `/cdif/validate`, `/cdif/{profile}/validate` | Pydantic (`load_cdif`) + JSON-LD structure | `validate_conformance()` + profile QA rules |
| **Croissant** | `/croissant/validate` | `mlcroissant` errors & warnings + offline JSON-LD expansion | Default & `rai` profile rules |
| **DDI-Codebook** | `/ddi/codebook/validate` | XML-to-Pydantic + NCName IDs (no XSD) | YAML profiles (`recommended`, `cessda`, `ddi-lite`, `cdif`, `schema`) |
| **DDI-Lifecycle** | `/ddi/lifecycle/validate` | Pydantic (`4.0` JSON / `3.3` XML, no XSD) | Agency/ID/version integrity + DDI 3.3 compatibility |
| **DDI-CDI** | `/ddi/cdif/validate` | RDF + cached `model_1_0_0.shacl.ttl` (`pyshacl`) | SPARQL referential integrity + CDIF alignment |
| **FAIRSchema** | `/fairschema/validate` | JSON Schema + strict `fair:` dialect + `$ref` pointers | Declarative YAML QA profiles (`recommended`, `cdif`, `ai-ready`, etc.) |
