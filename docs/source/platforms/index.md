# Supported Backend Platforms

`fairproxy-api` uses an **Adapter Pattern** (`DatasetProvider` and `CatalogProvider` in `fairproxy_api.adapters.base`) to expose heterogeneous data catalogs behind a single unified FAIR API (`/datasets/{uri}/...`) and platform-specific native routes.

```{toctree}
:maxdepth: 2

socrata
nada
dataverse
```

## Active & Reserved Platforms

| Platform | Canonical ID | Aliases | Status | URI Format |
| :--- | :--- | :--- | :--- | :--- |
| **Socrata** (Tyler Technologies Data & Insights) | `socrata` | — | **Active** | `socrata:<host>:<dataset-id>` |
| **IHSN NADA** (National Data Archive) | `nada` | `ihsnnada` | **Active** | `nada:<host>:<idno>` |
| **Dataverse** (Harvard, Borealis, DataverseNL, etc.) | `dataverse` | — | **Active** | `dataverse:<host>:<pid>` |
| **MTNA Rich Data Services** | `mtnards` | — | Disabled (`501`) | `urn:mtnards:<host>:<catalog>:<dataset>` |
| **U.S. Census Bureau** | `uscensus` | — | Disabled (`501`) | `urn:uscensus:<host>:<dataset-id>` |
| **CKAN**, **Opendatasoft**, **DKAN**, **Kaggle** | `ckan`, `opendatasoft`, `dkan`, `kaggle` | — | Reserved (`501`) | `urn:<platform>:<host>:<id>` |

> Both `urn:<platform>:<host>:<id>` and bare `<platform>:<host>:<id>` are accepted identically across `/datasets/{uri}/...`.

---

## Adding a New Platform Adapter

To integrate a new datastore platform:

1. **Implement `DatasetProvider`** (and optionally `CatalogProvider`) in `src/dartfx/fairproxy_api/adapters/<platform>.py`.
2. **Update URI Resolution** in `resolve_resource()` (`src/dartfx/fairproxy_api/utils.py`) to parse the platform's URN/URL structure into `ResourceInfo`.
3. **Wire Dependency Injection** in `get_dataset_adapter()` and `get_catalog_adapter()` (`src/dartfx/fairproxy_api/dependencies.py`).
4. **Seed Server Registry** (optional) in `YamlServerRepository` (`src/dartfx/fairproxy_api/repositories/yaml_server.py`).
5. **Add Tests & Documentation** in `tests/` and `docs/source/platforms/<platform>.md`.
