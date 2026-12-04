# Client Integration Examples

## cURL

### CDIF 2.0 (Combined, Discovery, Data Description)

```bash
# Unified CDIF 2.0 (framed JSON-LD, all applicable profiles)
curl -s "http://127.0.0.1:8000/datasets/socrata:data.sfgov.org:wg3w-h783/cdif"

# CDIF 2.0 Data Description as Turtle with category frequencies
curl -s "http://127.0.0.1:8000/datasets/socrata:data.sfgov.org:wg3w-h783/cdif/data_description?include_stats=true&include_codes=true&format=ttl"

# CDIF 2.0 Discovery via Accept header
curl -s -H "Accept: text/turtle" \
  "http://127.0.0.1:8000/socrata/data.sfgov.org/wg3w-h783/cdif/discovery"
```

### DCAT Profiles & Catalog Search

```bash
# DCAT-AP HVD profile in Turtle
curl -s "http://127.0.0.1:8000/datasets/socrata:data.sfgov.org:wg3w-h783/dcat?profile=ap-hvd&format=ttl"

# Search a Socrata portal and return CDIF 2.0 Discovery JSON-LD
curl -s "http://127.0.0.1:8000/socrata/data.sfgov.org/search?q=housing&limit=5&output=cdif"

# Search an IHSN NADA repository and return CDIF 2.0 Discovery JSON-LD
curl -s "http://127.0.0.1:8000/nada/microdata.worldbank.org/search?q=afghanistan&ps=5&output=cdif"

# NADA study Croissant (DDI-Codebook default) and DDI-CDI with per-file water-filling
curl -s "http://127.0.0.1:8000/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/croissant"
curl -s -D - "http://127.0.0.1:8000/datasets/nada:microdata.worldbank.org:AFG_2021_WBCS_v01_M/ddi/cdif?max_variables=100"
```

---

## Python (`httpx` + `rdflib`)

```python
import httpx
from rdflib import Graph

BASE_URL = "http://127.0.0.1:8000"
DATASET_URI = "socrata:data.sfgov.org:wg3w-h783"

with httpx.Client(base_url=BASE_URL, timeout=30.0) as client:
    # 1. Fetch framed CDIF 2.0 JSON-LD
    cdif_resp = client.get(f"/datasets/{DATASET_URI}/cdif")
    if cdif_resp.status_code == 422:
        print("Non-tabular asset:", cdif_resp.json()["detail"])
    else:
        cdif_resp.raise_for_status()
        cdif_doc = cdif_resp.json()
        print("Conforms to:", cdif_doc["schema:subjectOf"]["dcterms:conformsTo"])

    # 2. Fetch DCAT-US 3.0 as Turtle and load into an rdflib Graph
    dcat_resp = client.get(f"/datasets/{DATASET_URI}/dcat", params={"profile": "us", "format": "ttl"})
    dcat_resp.raise_for_status()
    graph = Graph().parse(data=dcat_resp.text, format="turtle")
    print(f"Loaded {len(graph)} DCAT triples")

    # 3. Fetch resolved SKOS FAIR custom fields
    fair_meta = client.get(f"/datasets/{DATASET_URI}/fair-metadata").json()
    print("FAIR concepts:", list(fair_meta.keys()))
```

---

## JavaScript (`fetch`)

```javascript
const baseUrl = "http://127.0.0.1:8000";
const datasetUri = encodeURIComponent("socrata:data.sfgov.org:wg3w-h783");

async function fetchCdifMetadata() {
  const res = await fetch(`${baseUrl}/datasets/${datasetUri}/cdif?include_codes=true`);
  if (res.status === 422) {
    const err = await res.json();
    console.warn("Tabular profile unavailable:", err.detail);
    return null;
  }
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return await res.json();
}

fetchCdifMetadata().then((doc) => console.log(doc));
```
