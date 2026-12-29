# Threat model (summary)

Protects against:
- **Tampered bundle in transit** — sha256 + cosign signature verified
  before any action; rejection audit-logged.
- **Wrong/unsigned image inside a valid bundle** — loaded image ID must
  match the signed manifest; images also cosign-signed + SBOM-attested
  in the registry.
- **Bad release bricking the device** — A/B staging + health gate +
  automatic rollback; active version never touched until new one proves
  healthy.
- **Power loss / agent crash mid-update** — atomic state writes, phase
  tracking, startup recovery to last good version.
- **Silent updates** — append-only audit log of every decision.

Does not protect against:
- Compromised signing key or build machine (key is a root-only file;
  production: HSM/KMS + rotation/revocation procedure).
- Malicious insider with root on the device.
- Rollback to an old-but-signed vulnerable version (no anti-rollback
  counter yet — v2).
- OS/kernel compromise; container escape.
- Fleet-scale attacks (single device scope).
