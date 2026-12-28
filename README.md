# jetson-ota

[![CI](https://github.com/wehappyfew/jetson-ota/actions/workflows/ci.yml/badge.svg)](https://github.com/wehappyfew/jetson-ota/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

Signed, rollback-safe OTA updates for Jetson edge devices that work with
intermittent or no connectivity: update bundles are cosign-signed, staged
A/B, health-checked, and auto-rolled-back on failure — no cloud dependency.

Companion project: [airgap-k8s-bundle](https://github.com/wehappyfew/airgap-k8s-bundle)
(air-gapped Kubernetes delivery). Same trust model: signed artifacts,
verify before install, never trust transport.

## Why

Field hardware — drones, sensors, vehicles, ground stations — cannot phone
home to a cloud update service, and a bad update bricks a deployed asset.
Requirements: authenticity (signed bundles), atomicity (A/B, never
half-updated), recoverability (automatic rollback), auditability (what ran
when), offline transport (USB / local network / intermittent link).

## How it works

```
build (connected)                device (any connectivity)
─────────────────                ─────────────────────────
docker build + push              inbox/  ← bundle.tar.zst + .sha256 + .sig
cosign sign image + SBOM    ──►  agent verifies checksum + signature
bundle: manifest + image         stages new version in inactive slot
  tar + SBOM, tar.zst,           health-check gate (/healthz + /version)
  sha256, cosign sign-blob       switch proxy only on pass
                                 failure → auto-rollback, audit-logged
```

- **Agent** (`agent/ota_agent.py`, Python stdlib, systemd unit): watches
  `inbox/`, verifies before acting, A/B slots as docker containers,
  reverse proxy on :18080, `/status`, `POST /rollback`, append-only
  JSONL audit log.
- **Bundle**: `manifest.json` (version, image, image_id, digest),
  `image.tar`, `sbom.spdx.json` — tar.zst with sha256 + cosign signature.
- **Failure behaviour, verified on device**: tampered bundle rejected;
  unhealthy release auto-rolled-back; agent killed mid-update recovers
  to last good version.

![Architecture](docs/architecture.svg)

![Demo](docs/demo.svg)

## Quickstart (Jetson)

```bash
./scripts/install.sh                 # agent as systemd service
./scripts/build-bundle.sh 1.0.0      # build + sign bundle into dist/
cp dist/ota-demo-1.0.0.tar.zst* inbox/
curl -s http://127.0.0.1:18080/status
curl -s http://127.0.0.1:18080/version
./scripts/verify.sh                  # happy path + 3 failure demos
```

## Status & limitations

Verified on a Jetson Orin Nano (container-level OTA, one device).
Honest limits: **not OS-level** (no rootfs A/B — design only, needs spare
boot media to test safely); **single device**, no fleet server or staged
rollout yet; demo app is a stdlib HTTP service, not a real workload;
signing key custody is root-only file on the build device (HSM/KMS is the
production answer); transport security is deliberately not relied upon —
authenticity comes from the signature.

## Layout

- `agent/` — update agent (stdlib Python)
- `demo-app/` — versioned demo workload
- `scripts/` — `build-bundle.sh`, `install.sh`, `verify.sh`
- `docs/` — architecture, threat model, runbook, release notes
- `policies/cosign.pub` — bundle/image signing public key
- `tests/` — agent unit tests

## License

Apache-2.0
