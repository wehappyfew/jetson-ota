#!/usr/bin/env bash
# Build + sign an OTA update bundle for the demo app.
# Usage: build-bundle.sh <version> [healthy|broken]
# Produces dist/ota-demo-<version>.tar.zst (+ .sha256 + .sig)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="${1:?usage: build-bundle.sh <version> [healthy|broken]}"
HEALTHY=1; [ "${2:-healthy}" = "broken" ] && HEALTHY=0
REGISTRY="${OTA_REGISTRY:-127.0.0.1:5000}"
IMAGE="$REGISTRY/ota-demo:$VERSION"
COSIGN="${OTA_COSIGN:-$HOME/airgap/airgap-k8s-bundle/artifacts/cosign}"
SYFT="${OTA_SYFT:-$HOME/airgap/airgap-k8s-bundle/artifacts/syft}"
COSIGN_KEY="${COSIGN_KEY:-/root/.airgap-cosign/cosign.key}"
CA="${OTA_CA:-$HOME/airgap/airgap-k8s-bundle/policies/ca.crt}"
DIST="$ROOT/dist"; mkdir -p "$DIST"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT

echo "==> build $IMAGE (healthy=$HEALTHY)"
docker build -q --build-arg APP_VERSION="$VERSION" \
  --build-arg APP_HEALTHY="$HEALTHY" -t "$IMAGE" "$ROOT/demo-app" >/dev/null
docker push -q "$IMAGE" >/dev/null
IMAGE_ID="$(docker image inspect -f '{{.Id}}' "$IMAGE")"
DIGEST="$(docker image inspect -f '{{index .RepoDigests 0}}' "$IMAGE")"

echo "==> sign image + SBOM"
sudo env COSIGN_PASSWORD="" SSL_CERT_FILE="$CA" "$COSIGN" sign \
  --key "$COSIGN_KEY" --tlog-upload=false --yes "$DIGEST" >/dev/null 2>&1
"$SYFT" "$IMAGE" -o spdx-json="$WORK/sbom.spdx.json" -q
sudo env COSIGN_PASSWORD="" SSL_CERT_FILE="$CA" "$COSIGN" attest \
  --key "$COSIGN_KEY" --type spdxjson --predicate "$WORK/sbom.spdx.json" \
  --tlog-upload=false --yes "$DIGEST" >/dev/null 2>&1

echo "==> package bundle"
docker save "$IMAGE" -o "$WORK/image.tar"
python3 - "$WORK/manifest.json" "$VERSION" "$IMAGE" "$IMAGE_ID" "$DIGEST" <<'PY'
import json, sys
path, version, image, image_id, digest = sys.argv[1:6]
json.dump({"app": "ota-demo", "version": version, "image": image,
           "image_id": image_id, "image_digest": digest,
           "image_tar": "image.tar", "sbom": "sbom.spdx.json",
           "health_path": "/healthz",
           "notes": f"ota-demo {version}"}, open(path, "w"), indent=2)
PY
BUNDLE="$DIST/ota-demo-$VERSION.tar.zst"
tar --zstd -cf "$BUNDLE" -C "$WORK" manifest.json sbom.spdx.json image.tar
(cd "$DIST" && sha256sum "$(basename "$BUNDLE")" > "$(basename "$BUNDLE").sha256")
sudo env COSIGN_PASSWORD="" "$COSIGN" sign-blob --key "$COSIGN_KEY" \
  --tlog-upload=false --yes --output-signature "$BUNDLE.sig" "$BUNDLE" >/dev/null
sudo chown "$(id -u):$(id -g)" "$BUNDLE.sig"
"$COSIGN" verify-blob --key "$ROOT/policies/cosign.pub" \
  --signature "$BUNDLE.sig" --insecure-ignore-tlog=true "$BUNDLE" >/dev/null
echo "==> bundle ready: $BUNDLE ($(du -h "$BUNDLE" | cut -f1)), signature verified"
