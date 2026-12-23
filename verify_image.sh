#!/usr/bin/env bash
set -euo pipefail

IMAGE_NAME="dartfx/fairproxy-api:latest"
DO_BUILD=false
NO_CACHE=false

usage() {
  echo "Usage: $0 [options] [image_name]"
  echo "Options:"
  echo "  -b, --build    Build the image locally before verifying"
  echo "  --no-cache     Disable Docker layer cache when building (use with --build)"
  echo "  -h, --help     Show this help message"
  exit "${1:-1}"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -b|--build)
      DO_BUILD=true
      shift
      ;;
    --no-cache)
      NO_CACHE=true
      shift
      ;;
    -h|--help)
      usage 0
      ;;
    -*)
      echo "Unknown option: $1"
      usage 1
      ;;
    *)
      IMAGE_NAME="$1"
      shift
      ;;
  esac
done

calc_sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum | awk '{print $1}'
  else
    shasum -a 256 | awk '{print $1}'
  fi
}

resolve_toolkit_refs_hash() {
  local refs_str=""
  local failed=false
  while IFS= read -r spec; do
    [ -z "$spec" ] && continue
    local url="${spec#git+}"
    local repo="${url%@*}"
    local ref="${url#*@}"
    [ "$ref" = "$url" ] && ref="HEAD"
    local sha
    sha=$(git ls-remote "$repo" "$ref" 2>/dev/null | awk '{print $1}' | head -n1 || true)
    if [ -z "$sha" ]; then
      failed=true
      break
    fi
    refs_str+="${repo}@${ref}=${sha}"$'\n'
  done < <(grep -oE 'git\+https://[^" ]+' pyproject.toml 2>/dev/null || true)

  if [ "$failed" = true ] || [ -z "$refs_str" ]; then
    echo "uncached-$(date +%s)"
  else
    printf "%s" "$refs_str" | calc_sha256
  fi
}

if [ "$DO_BUILD" = true ]; then
  echo "=== Building Docker Image: ${IMAGE_NAME} ==="
  TOOLKIT_REFS_HASH=$(resolve_toolkit_refs_hash)
  echo "Toolkit Refs Hash: ${TOOLKIT_REFS_HASH:0:16}"
  if [ "$NO_CACHE" = true ]; then
    docker build --pull --no-cache --build-arg "TOOLKIT_REFS_HASH=${TOOLKIT_REFS_HASH}" -t "${IMAGE_NAME}" .
  else
    docker build --pull --build-arg "TOOLKIT_REFS_HASH=${TOOLKIT_REFS_HASH}" -t "${IMAGE_NAME}" .
  fi
fi

echo "=== Verifying Docker Image: ${IMAGE_NAME} ==="

# 1. Check required Python packages and v0.4.0 / CDIF 2.0 symbols
echo "Checking Python packages and symbols..."
IMPORT_CHECKS=(
  "import fairproxy_api"
  "from dartfx.cdif import CdifDiscoveryDataset, CdifDataDescriptionDataset"
  "from dartfx.dcat import dcat, dcat_us, dcat_ap, dcat_ap_hvd"
  "from dartfx.socrata import CdifGenerator, DcatProfile, load_server_profile, get_known_servers"
  "from dartfx.ddi.ddicodebook import loadxmlstring"
)

for stmt in "${IMPORT_CHECKS[@]}"; do
  echo -n "  - ${stmt}... "
  if docker run --rm "${IMAGE_NAME}" python -c "${stmt}" >/dev/null 2>&1; then
    echo "OK"
  else
    echo "FAILED"
    exit 1
  fi
done

echo "Installed package versions:"
docker run --rm "${IMAGE_NAME}" python -c "
import importlib.metadata as md
for pkg in ['dartfx-fairproxy-api', 'dartfx-socrata', 'dartfx-cdif', 'dartfx-dcat', 'dartfx-ddi']:
    try:
        print(f'  - {pkg}: {md.version(pkg)}')
    except Exception:
        print(f'  - {pkg}: (not found)')
"

# 2. Start container and verify HTTP endpoints
echo -n "Checking API HTTP /status endpoint... "
CONTAINER_NAME="fairproxy-api-verify-temp"
TEST_PORT=8099

cleanup() {
  docker rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker run -d --name "${CONTAINER_NAME}" -p "${TEST_PORT}":8000 "${IMAGE_NAME}" >/dev/null

MAX_ATTEMPTS=20
ATTEMPT=0
SUCCESS=false
RESPONSE=""

while [ $ATTEMPT -lt $MAX_ATTEMPTS ]; do
  if RESPONSE=$(curl -s --fail "http://localhost:${TEST_PORT}/status" 2>/dev/null); then
    if echo "$RESPONSE" | grep -q '"status"'; then
      SUCCESS=true
      break
    fi
  fi
  ATTEMPT=$((ATTEMPT + 1))
  sleep 0.5
done

if [ "$SUCCESS" = true ]; then
  echo "OK"
else
  echo "FAILED"
  echo "=== Container logs ==="
  docker logs "${CONTAINER_NAME}"
  exit 1
fi

if [ -f "src/dartfx/fairproxy_api/__about__.py" ]; then
  EXPECTED_VER=$(sed -n 's/__version__ = "\(.*\)"/\1/p' src/dartfx/fairproxy_api/__about__.py | tr -d '[:space:]')
  if [ -n "${EXPECTED_VER}" ] && ! echo "$RESPONSE" | grep -q "\"${EXPECTED_VER}\""; then
    echo "FAILED: /status version does not match expected ${EXPECTED_VER}: ${RESPONSE}"
    exit 1
  fi
  echo "  - /status version matches ${EXPECTED_VER}: OK"
fi

echo -n "Checking liveness probe (GET /healthz)... "
HEALTHZ_JSON=$(curl -s --fail "http://localhost:${TEST_PORT}/healthz")
if echo "$HEALTHZ_JSON" | grep -q '"pass"'; then
  echo "OK"
else
  echo "FAILED"
  exit 1
fi

echo -n "Checking landing page (GET /)... "
HOME_HTML=$(curl -s --fail "http://localhost:${TEST_PORT}/")
if [[ "$HOME_HTML" == *"FAIRification Proxy API"* ]]; then
  echo "OK"
else
  echo "FAILED"
  exit 1
fi

echo -n "Checking servers registry (GET /servers/)... "
SERVERS_JSON=$(curl -s --fail "http://localhost:${TEST_PORT}/servers/")
SERVER_COUNT=$(python3 -c "import json,sys; print(len(json.loads(sys.stdin.read())))" <<< "${SERVERS_JSON}")
if [ "${SERVER_COUNT}" -ge 1 ]; then
  echo "OK (${SERVER_COUNT} servers)"
else
  echo "FAILED (expected >= 1 server)"
  exit 1
fi

echo -n "Checking removed Postman endpoint returns 404... "
POSTMAN_CODE=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:${TEST_PORT}/datasets/urn:socrata:data.sfgov.org:abcd-1234/postman/collection")
if [ "${POSTMAN_CODE}" = "404" ]; then
  echo "OK (404)"
else
  echo "FAILED (expected 404, got ${POSTMAN_CODE})"
  exit 1
fi

echo "=== All checks passed successfully! ==="
