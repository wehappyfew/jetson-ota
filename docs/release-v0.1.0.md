# jetson-ota v0.1.0

Signed, rollback-safe container OTA for Jetson edge devices.

## Included
- Update agent (Python stdlib, systemd): inbox intake, sha256 + cosign
  verification, A/B slot staging, health-check gate, auto-rollback,
  manual rollback, /status, append-only audit log, startup recovery.
- Bundle builder: docker build/push, cosign image signing, Syft SBOM +
  attestation, signed tar.zst bundle with manifest.
- Demo app with /healthz, /version, /metrics.
- verify.sh: happy path + tampered-bundle, unhealthy-release and
  interrupted-update failure demos — all verified on Jetson Orin Nano.

## Limitations
Container-level, single device; no OS/rootfs A/B, fleet server, staged
rollout or anti-rollback counter yet. See README Status & limitations.
