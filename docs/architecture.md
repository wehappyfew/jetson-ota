# Architecture

## Components
- **Update agent** (Python stdlib, systemd, MemoryMax 256M): inbox watcher,
  verifier, A/B slot manager, reverse proxy (:18080), /status, rollback API.
- **Slots**: two docker containers `ota-slot-a` (:18081) / `ota-slot-b`
  (:18082), 128M memory limit each. Only the active slot receives proxy
  traffic; the previous slot stays running for instant rollback.
- **State**: `~/.local/state/jetson-ota/state.json`, written atomically
  (tmp + rename) so power loss never leaves torn state. Phase field
  (idle/staging/healthcheck) drives startup recovery.
- **Audit**: append-only `audit.jsonl` — every verify/apply/rollback/reject
  decision with timestamps, versions, bundle sha256.

## Update sequence
1. Bundle + .sha256 + .sig land in `inbox/` (any transport).
2. Agent verifies sha256, then cosign signature (offline, tlog ignored —
   no transparency log in the field), then manifest schema.
3. Image tar loaded; loaded image ID must equal manifest `image_id`.
4. New version started in inactive slot; health gate polls /healthz and
   checks reported version matches manifest, up to 30s.
5. Pass → state switch (proxy follows state per request), previous slot
   retained. Fail → staging slot removed, active untouched, logged.

## Recovery
On startup, a non-idle phase means an interrupted update: staging slot is
removed, active version keeps serving, recovery is audit-logged. If the
active slot is unhealthy and the previous is healthy, startup rolls back.

## Why container-level first
OS/rootfs A/B on Jetson needs boot-media redundancy testing that risks
bricking the only device. Container A/B proves the trust/rollback model
where most edge app updates actually live; rootfs A/B (RAUC-style) is the
documented v2 with spare media.
