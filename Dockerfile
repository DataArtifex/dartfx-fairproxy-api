ARG BASE_IMAGE="dartfx/api-base:latest"

# --- Builder Stage ---
FROM ${BASE_IMAGE} AS builder

USER root

# Install git and ca-certificates to clone repositories
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install uv for fast package management
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# Copy project configuration files first to optimize layer caching
COPY pyproject.toml ./

# Install project dependencies into the virtual environment /opt/venv
ARG TOOLKIT_REFS_HASH=""
ENV PATH="/opt/venv/bin:$PATH"
RUN echo "Installing Python packages (toolkit refs: ${TOOLKIT_REFS_HASH:-unpinned})..." && \
    uv pip install --no-cache --refresh -r pyproject.toml

# Copy project source code
COPY . /app

# Install the project itself (without reinstalling dependencies)
RUN uv pip install --no-cache --no-deps .

# --- Runtime Stage ---
FROM ${BASE_IMAGE}
WORKDIR /app

USER root
# Create cache directory and ensure proper ownership
RUN mkdir -p /app/cache && chown -R appuser:appgroup /app/cache

# Copy the updated virtual environment and application code with proper ownership
COPY --from=builder --chown=appuser:appgroup /opt/venv /opt/venv
COPY --chown=appuser:appgroup . /app

# Add virtual environment to PATH and set PYTHONPATH so fairproxy_api imports resolve correctly
ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONPATH=/app/src/dartfx
ENV FORWARDED_ALLOW_IPS="*"

# Generate build timestamp inside the application source folder at image build time
RUN date -u +"%Y-%m-%dT%H:%M:%SZ" > /app/src/dartfx/fairproxy_api/build_time.txt && \
    chown appuser:appgroup /app/src/dartfx/fairproxy_api/build_time.txt

# Run as the default non-root user
USER appuser

# Expose default FastAPI/uvicorn port
EXPOSE 8000

# Container healthcheck against the liveness endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://localhost:8000/healthz || exit 1

# Start the service entrypoint
CMD ["uvicorn", "fairproxy_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
