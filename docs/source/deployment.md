# Deployment & Configuration

## Docker & Docker Compose

Official multi-architecture images (`linux/amd64`, `linux/arm64`) are published to Docker Hub as `dartfx/fairproxy-api:latest` (built on `dartfx/api-base:latest`).

```bash
docker run -d --name fairproxy-api -p 8000:8000 dartfx/fairproxy-api:latest
curl http://localhost:8000/status
```

Or using `docker-compose.yaml`:

```yaml
services:
  fairproxy-api:
    image: dartfx/fairproxy-api:latest
    ports:
      - "8000:8000"
    environment:
      - PYTHONPATH=/app/src/dartfx
      - REQUEST_CACHE_BACKEND=memory
    security_opt:
      - no-new-privileges:true
```

---

## Server Registry Configuration (`servers.yaml`)

`YamlServerRepository` resolves the server registry configuration in the following order:

1. `FAIRPROXY_SERVERS_CONFIG` environment variable (if set).
2. `/app/config/servers.yaml` (container mount path).
3. `/etc/fairproxy/servers.yaml` (system path).
4. Embedded default `servers.yaml` — automatically seeded with **62 Socrata portals** (`dartfx-socrata`) and **66 IHSN NADA repositories** (`dartfx-nada`), overlaid with `servers.yaml` entries.

When mounting a custom file in Docker:

```yaml
volumes:
  - ./my-servers.yaml:/app/config/servers.yaml:ro
```

---

## HTTP Caching (`requests-cache`)

Upstream portal requests are cached via `requests-cache`. Configure via environment variables:

| Variable | Description | Default |
| :--- | :--- | :--- |
| `REQUEST_CACHE_BACKEND` | `memory`, `sqlite`, or `sqlalchemy` (PostgreSQL) | `memory` |
| `REQUEST_CACHE_CONNECTION` | SQLite file path or SQLAlchemy connection URI | `/app/cache/http_cache.sqlite` (for `sqlite`) |
| `REQUEST_CACHE_EXPIRE` | Cache TTL in seconds | `3600` |

When persisting `sqlite` cache via a host bind mount, ensure the host directory is owned by `appuser` (UID `10001`).

---

## Reverse Proxy Deployment

The container runs `uvicorn` with `--proxy-headers` and `FORWARDED_ALLOW_IPS="*"`. When serving under a subpath such as `/fairproxy`:

1. Set `UVICORN_ROOT_PATH=/fairproxy` on the container so Swagger UI (`/docs`) and ReDoc (`/redoc`) resolve OpenAPI schemas correctly.
2. Strip the `/fairproxy` prefix in Nginx and forward `X-Forwarded-Prefix`:

```nginx
location /fairproxy/ {
    proxy_pass http://fairproxy-api:8000/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /fairproxy;
}
```
