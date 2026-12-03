#!/usr/bin/env bash
set -euo pipefail

# Default configuration
DEFAULT_REGISTRY="docker.io"  # Docker Hub
DEFAULT_NAMESPACE="dartfx"
IMAGE_NAME="fairproxy-api"
LOCAL_IMAGE="dartfx/fairproxy-api:latest"
DEFAULT_PLATFORM="linux/amd64,linux/arm64"

# Helper for showing usage
usage() {
  echo "Usage: $0 [options]"
  echo "Options:"
  echo "  -n, --namespace <name>  Docker Hub namespace/username (default: $DEFAULT_NAMESPACE)"
  echo "  -t, --tag <tag>          Additional custom tag to push"
  echo "  -r, --registry <url>     Target container registry (default: $DEFAULT_REGISTRY)"
  echo "  -p, --platform <plat>    Target platform (e.g. linux/amd64, linux/arm64) (default: $DEFAULT_PLATFORM)"
  echo "  -b, --base-image <img>   Override BASE_IMAGE build arg"
  echo "  -s, --skip-verification  Skip running verify_image.sh before pushing"
  echo "  -f, --rebuild, --force   Force a clean rebuild with --no-cache"
  echo "  -h, --help               Show this help message"
  exit "${1:-1}"
}

# Parse arguments
NAMESPACE="$DEFAULT_NAMESPACE"
CUSTOM_TAG=""
REGISTRY="$DEFAULT_REGISTRY"
SKIP_VERIFICATION=false
REBUILD=false
BASE_IMAGE=""
PLATFORM="$DEFAULT_PLATFORM"

while [[ $# -gt 0 ]]; do
  case "$1" in
    -n|--namespace)
      NAMESPACE="$2"
      shift 2
      ;;
    -b|--base-image)
      BASE_IMAGE="$2"
      shift 2
      ;;
    -t|--tag)
      CUSTOM_TAG="$2"
      shift 2
      ;;
    -r|--registry)
      REGISTRY="$2"
      shift 2
      ;;
    -p|--platform)
      PLATFORM="$2"
      shift 2
      ;;
    -s|--skip-verification)
      SKIP_VERIFICATION=true
      shift
      ;;
    -f|--rebuild|--force)
      REBUILD=true
      shift
      ;;
    -h|--help)
      usage 0
      ;;
    *)
      echo "Unknown option: $1"
      usage 1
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

echo "Resolving live upstream Data Artifex toolkit commits..."
TOOLKIT_REFS_HASH=$(resolve_toolkit_refs_hash)
echo "Toolkit Refs Hash: ${TOOLKIT_REFS_HASH:0:16}"

BUILD_ARGS=(--build-arg "TOOLKIT_REFS_HASH=${TOOLKIT_REFS_HASH}")
if [ -n "$BASE_IMAGE" ]; then
  BUILD_ARGS+=("--build-arg" "BASE_IMAGE=${BASE_IMAGE}")
fi

# 1. Build/rebuild the local native image for verification
if [ "$SKIP_VERIFICATION" = false ]; then
  if [ "$REBUILD" = true ]; then
    echo "=== Rebuilding the local image for verification (native host platform) ==="
    docker build --pull --no-cache ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"} -t "${LOCAL_IMAGE}" .
  else
    echo "=== Ensuring the local image is built for verification (native host platform) ==="
    docker build --pull ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"} -t "${LOCAL_IMAGE}" .
  fi

  # 2. Verify image first
  echo "=== Step 1: Verifying the image locally ==="
  if [ -f "./verify_image.sh" ]; then
    ./verify_image.sh "${LOCAL_IMAGE}"
  else
    echo "Warning: verify_image.sh not found. Skipping verification."
  fi
  echo ""
else
  echo "=== Skipping local verification ==="
fi

# 3. Extract version from __about__.py
VERSION=$(sed -n 's/__version__ = "\(.*\)"/\1/p' src/dartfx/fairproxy_api/__about__.py | tr -d '[:space:]')
if [ -z "$VERSION" ]; then
  # Try single quotes
  VERSION=$(sed -n "s/__version__ = '\(.*\)'/\1/p" src/dartfx/fairproxy_api/__about__.py | tr -d '[:space:]')
fi

if [ -z "$VERSION" ]; then
  echo "Warning: Could not extract version from src/dartfx/fairproxy_api/__about__.py"
  VERSION="0.2.0"  # Fallback
fi

# Determine tags to push
TAGS=("latest" "$VERSION")
if [ -n "$CUSTOM_TAG" ]; then
  TAGS+=("$CUSTOM_TAG")
fi

# 4. Prompt / instructions for authentication
echo "=== Step 2: Target Registry Information ==="
echo "Preparing to push to registry: ${REGISTRY}/${NAMESPACE}"
echo "Make sure you are logged in to the target registry."
echo "E.g.: docker login ${REGISTRY}"
echo ""

# 5. Build and push multi-platform images using buildx
echo "=== Step 3: Building and pushing multi-platform images ==="
BUILDX_TAGS=()
for tag in "${TAGS[@]}"; do
  if [ "$REGISTRY" = "docker.io" ]; then
    REMOTE_IMAGE="${NAMESPACE}/${IMAGE_NAME}:${tag}"
  else
    REMOTE_IMAGE="${REGISTRY}/${NAMESPACE}/${IMAGE_NAME}:${tag}"
  fi
  BUILDX_TAGS+=("-t" "${REMOTE_IMAGE}")
  echo "Target remote tag: ${REMOTE_IMAGE}"
done

echo "Building and pushing for platform(s): ${PLATFORM}..."

# Setup builder if building for multiple platforms
if [[ "$PLATFORM" == *","* ]]; then
  if ! docker buildx inspect multi-builder >/dev/null 2>&1; then
    echo "Creating a new buildx builder 'multi-builder' for multi-platform support..."
    docker buildx create --name multi-builder --use >/dev/null 2>&1 || true
  else
    docker buildx use multi-builder >/dev/null 2>&1 || true
  fi
  docker buildx inspect --bootstrap >/dev/null 2>&1 || true
fi

if [ "$REBUILD" = true ]; then
  docker buildx build --platform "${PLATFORM}" --pull --no-cache ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"} "${BUILDX_TAGS[@]}" --push .
else
  docker buildx build --platform "${PLATFORM}" --pull ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"} "${BUILDX_TAGS[@]}" --push .
fi

echo "=== Successfully published all tags! ==="

if [ "$REGISTRY" = "docker.io" ]; then
  echo ""
  echo "Tip: You can update your Docker Hub repository description by copying the contents of DOCKERHUB.md"
  echo "     to the repository overview settings page at:"
  echo "     https://hub.docker.com/r/${NAMESPACE}/${IMAGE_NAME}"
fi
