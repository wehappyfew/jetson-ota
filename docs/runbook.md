# Runbook

## Deliver an update
```bash
./scripts/build-bundle.sh 2.0.0        # on build device
scp dist/ota-demo-2.0.0.tar.zst* jetson:~/jetson-ota/inbox/
curl -s http://127.0.0.1:18080/status  # watch last_result
curl -s http://127.0.0.1:18080/version
```
Transport does not matter (USB, scp, local network): authenticity is the
signature, not the channel.

## Roll back manually
```bash
curl -X POST http://127.0.0.1:18080/rollback
# or: python3 agent/ota_agent.py rollback
```

## Inspect
```bash
systemctl status jetson-ota-agent
tail -f ~/.local/state/jetson-ota/audit.jsonl
docker ps --filter name=ota-slot
```

## Key custody
Signing private key: root-only on build device (`/root/.airgap-cosign/`,
shared identity with airgap-k8s-bundle). Public key in `policies/cosign.pub`
is what devices trust. Rotation: generate new keypair, ship new public key
in a signed bundle signed by the old key, then retire old — procedure
documented, not yet automated.

## If an update is rejected
Check audit log `bundle_rejected` reason: checksum (corrupt transfer),
cosign (wrong key/tamper), image_id (bundle/image mismatch). Re-deliver a
fresh bundle; never bypass verification on the device.
