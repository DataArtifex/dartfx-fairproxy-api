# Dataverse

`fairproxy-api` integrates with **Dataverse** repositories (e.g., Harvard Dataverse, Borealis, DataverseNL, DataverseNO) using `dartfx-dataverse` and its `dartfx-crosswalk` plugin.

## URI Format

- Catalog: `urn:dataverse:<host>` or `dataverse:<host>`
- Dataset: `urn:dataverse:<host>:<persistent-id>` or `dataverse:<host>:<persistent-id>`

Example:

- `dataverse:dataverse.harvard.edu:doi:10.7910/DVN/TJCLKP`

## Optional Authentication

Requests to both `/dataverse/...` and `/datasets/dataverse:...` accept an optional `X-Dataverse-key` HTTP header, which is forwarded directly to the upstream Dataverse server. Server instances initialized with a per-request API key are never placed in the global LRU cache.

When no header is supplied, `dartfx-dataverse` falls back to `DARTFX_DATAVERSE_API_KEY` / `DATAVERSE_API_KEY` environment variables or anonymous access.

## Native Endpoints (`/dataverse`)

- `GET /dataverse/{host}/search` (`output=native|cdif`)
- `GET /dataverse/{host}/dcat`
- `GET /dataverse/{host}/info`
- `GET /dataverse/{host}/collections/{alias}`
- `GET /dataverse/{host}/{pid}/native`
- `GET /dataverse/{host}/{pid}/dcat`
- `GET /dataverse/{host}/{pid}/cdif` & `/cdif/{profile}`
- `GET /dataverse/{host}/{pid}/croissant` (`source=crosswalk|ddi|native|auto`)
- `GET /dataverse/{host}/{pid}/ddi/codebook` (`source=xml|json|auto`)
- `GET /dataverse/{host}/{pid}/ddi/lifecycle`
- `GET /dataverse/{host}/{pid}/ddi/cdif`
- `GET /dataverse/{host}/{pid}/fairschema`
- `GET /dataverse/{host}/{pid}/fair-metadata`
- `GET /dataverse/{host}/{pid}/markdown`
- `GET /dataverse/{host}/{pid}/syntax/{environment}`
- `GET /dataverse/{host}/{pid}/files`
- `GET /dataverse/{host}/{pid}/variables`
- `GET /dataverse/{host}/{pid}/schema-org`
- `GET /dataverse/{host}/{pid}/export/{exporter}`
- Validation endpoints (`/validate`, `/dcat/validate`, `/cdif/.../validate`, `/croissant/validate`, `/fairschema/validate`, `/ddi/.../validate`)
