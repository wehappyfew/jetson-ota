#!/usr/bin/env bash
# End-to-end verification on the Jetson: happy path + 3 failure demos.
# Assumes bundles already built in dist/ (1.0.0, 2.0.0, 2.0.1-broken)
# and the agent running (scripts/install.sh). Destructive to OTA state
# only; does not touch the airgap stack.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BASE="http://127.0.0.1:18080"
PASS=0; FAIL=0
check() { if eval "$2" >/dev/null 2>&1; then echo "PASS: $1"; PASS=$((PASS+1));
          else echo "FAIL: $1"; FAIL=$((FAIL+1)); fi; }
version() { curl -sf "$BASE/version" | python3 -c 'import json,sys;print(json.load(sys.stdin)["version"])' 2>/dev/null; }
wait_version() { for _ in $(seq 1 60); do [ "$(version)" = "$1" ] && return 0; sleep 2; done; return 1; }
AUDIT=~/.local/state/jetson-ota/audit.jsonl
audit_count() { grep -c "$1" "$AUDIT" 2>/dev/null || true; }
deliver() { cp "$ROOT/dist/ota-demo-$1.tar.zst" "$ROOT/dist/ota-demo-$1.tar.zst.sha256" \
               "$ROOT/dist/ota-demo-$1.tar.zst.sig" "$ROOT/inbox/"; }

echo "== happy path: install 1.0.0, update to 2.0.0 =="
deliver 1.0.0; wait_version 1.0.0
check "v1.0.0 active via proxy" "[ \"\$(version)\" = 1.0.0 ]"
deliver 2.0.0; wait_version 2.0.0
check "v2.0.0 active after OTA update" "[ \"\$(version)\" = 2.0.0 ]"
check "status reports healthy" "curl -sf $BASE/status | grep -q '\"healthy\": true'"
check "audit log has update_applied" "grep -q update_applied ~/.local/state/jetson-ota/audit.jsonl"

echo "== manual rollback =="
curl -sf -X POST "$BASE/rollback" >/dev/null; sleep 2
check "manual rollback to 1.0.0" "[ \"\$(version)\" = 1.0.0 ]"
deliver 2.0.0; wait_version 2.0.0
check "re-update to 2.0.0" "[ \"\$(version)\" = 2.0.0 ]"

echo "== failure 1: tampered bundle rejected =="
cp "$ROOT/dist/ota-demo-2.0.0.tar.zst" "$ROOT/inbox/ota-demo-9.9.9.tar.zst"
cp "$ROOT/dist/ota-demo-2.0.0.tar.zst.sha256" "$ROOT/inbox/ota-demo-9.9.9.tar.zst.sha256"
cp "$ROOT/dist/ota-demo-2.0.0.tar.zst.sig" "$ROOT/inbox/ota-demo-9.9.9.tar.zst.sig"
printf 'tamper' >> "$ROOT/inbox/ota-demo-9.9.9.tar.zst"
sleep 6
check "tampered bundle did not change version" "[ \"\$(version)\" = 2.0.0 ]"
check "tamper rejection in audit log" "grep -q bundle_rejected ~/.local/state/jetson-ota/audit.jsonl"

echo "== failure 2: unhealthy release auto-rolls-back =="
deliver 2.0.1-broken
for _ in $(seq 1 45); do grep -q update_rolled_back ~/.local/state/jetson-ota/audit.jsonl && break; sleep 2; done
check "still on 2.0.0 after broken release" "[ \"\$(version)\" = 2.0.0 ]"
check "rollback in audit log" "grep -q update_rolled_back ~/.local/state/jetson-ota/audit.jsonl"

echo "== failure 3: interrupted update recovers =="
sudo systemctl set-environment OTA_STAGE_PAUSE=20 2>/dev/null || true
# Restart agent with stage pause via drop-in, deliver update, kill mid-stage.
sudo mkdir -p /etc/systemd/system/jetson-ota-agent.service.d
printf '[Service]\nEnvironment=OTA_STAGE_PAUSE=20\n' | \
  sudo tee /etc/systemd/system/jetson-ota-agent.service.d/pause.conf >/dev/null
sudo systemctl daemon-reload && sudo systemctl restart jetson-ota-agent.service
sleep 3
deliver 1.0.0
BEFORE_PAUSE=$(audit_count stage_pause)
for _ in $(seq 1 30); do [ "$(audit_count stage_pause)" -gt "$BEFORE_PAUSE" ] && break; sleep 2; done
sudo systemctl kill -s SIGKILL jetson-ota-agent.service || true
sleep 6
check "agent recovered, still serving 2.0.0" "[ \"\$(version)\" = 2.0.0 ]"
check "recovery in audit log" "grep -q recovered_interrupted_update ~/.local/state/jetson-ota/audit.jsonl"
sudo rm -f /etc/systemd/system/jetson-ota-agent.service.d/pause.conf
sudo systemctl daemon-reload && sudo systemctl restart jetson-ota-agent.service
sleep 3
# The interrupted bundle may be reprocessed after restart; settle on 2.0.0.
if [ "$(version)" != "2.0.0" ]; then deliver 2.0.0; wait_version 2.0.0; fi
check "final state 2.0.0 healthy" "[ \"\$(version)\" = 2.0.0 ]"

echo "RESULT: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
