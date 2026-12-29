#!/usr/bin/env python3
"""jetson-ota agent: signed, rollback-safe container OTA for edge devices.

Watches an inbox directory for update bundles (tar.zst + .sha256 + .sig).
Verifies checksum and cosign signature before acting, stages the new
version in the inactive A/B slot, health-checks it, switches traffic
only on pass, and auto-rolls-back on failure. Every decision is written
to an append-only JSONL audit log. Stdlib only; no cloud dependency.
"""
import hashlib, json, os, shutil, subprocess, sys, tarfile, threading, time
import urllib.request, urllib.error
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(os.environ.get("OTA_ROOT", Path(__file__).resolve().parent.parent))
STATE_DIR = Path(os.environ.get("OTA_STATE", Path.home() / ".local/state/jetson-ota"))
INBOX = Path(os.environ.get("OTA_INBOX", ROOT / "inbox"))
COSIGN = os.environ.get("OTA_COSIGN", "cosign")
COSIGN_PUB = os.environ.get("OTA_COSIGN_PUB", str(ROOT / "policies/cosign.pub"))
PORT = int(os.environ.get("OTA_PORT", "18080"))
SLOT_PORTS = {"a": 18081, "b": 18082}
HEALTH_TIMEOUT = int(os.environ.get("OTA_HEALTH_TIMEOUT", "30"))
# Test hook: pause mid-stage so interrupted-update recovery can be proven.
STAGE_PAUSE = int(os.environ.get("OTA_STAGE_PAUSE", "0"))

STATE_FILE = STATE_DIR / "state.json"
AUDIT_FILE = STATE_DIR / "audit.jsonl"
lock = threading.Lock()

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def audit(event, **fields):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"ts": now(), "event": event, **fields}
    with open(AUDIT_FILE, "a") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps(rec), flush=True)

def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"active_slot": None, "active_version": None,
            "previous_slot": None, "previous_version": None,
            "phase": "idle", "last_update": None, "last_result": None}

def save_state(state):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(STATE_FILE)  # atomic: power loss never leaves torn state

def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=kw.get("timeout", 300))

def container_name(slot):
    return f"ota-slot-{slot}"

def slot_healthy(slot, version=None, timeout=3):
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{SLOT_PORTS[slot]}/healthz", timeout=timeout) as r:
            body = json.loads(r.read())
            return r.status == 200 and (version is None or body.get("version") == version)
    except Exception:
        return False

def wait_healthy(slot, version, timeout=HEALTH_TIMEOUT):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if slot_healthy(slot, version):
            return True
        time.sleep(1)
    return False

def start_slot(slot, image, version):
    run(["docker", "rm", "-f", container_name(slot)])
    r = run(["docker", "run", "-d", "--name", container_name(slot),
             "--restart", "unless-stopped", "--memory", "128m",
             "-p", f"127.0.0.1:{SLOT_PORTS[slot]}:8000",
             "-e", f"APP_VERSION={version}", image])
    if r.returncode != 0:
        raise RuntimeError(f"docker run failed: {r.stderr.strip()[:300]}")

def stop_slot(slot):
    run(["docker", "rm", "-f", container_name(slot)])

def verify_bundle(bundle: Path):
    """Checksum + cosign signature. Returns manifest dict or raises."""
    sha_file = Path(str(bundle) + ".sha256")
    sig_file = Path(str(bundle) + ".sig")
    if not sha_file.exists() or not sig_file.exists():
        raise ValueError("missing .sha256 or .sig sidecar")
    expected = sha_file.read_text().split()[0]
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    if digest != expected:
        raise ValueError(f"checksum mismatch: {digest} != {expected}")
    r = run([COSIGN, "verify-blob", "--key", COSIGN_PUB,
             "--signature", str(sig_file), "--insecure-ignore-tlog=true",
             str(bundle)])
    if r.returncode != 0:
        raise ValueError(f"cosign verify failed: {(r.stderr or r.stdout).strip()[:300]}")
    return digest

def extract_manifest(bundle: Path, work: Path):
    # tar --zstd: Python 3.10 stdlib has no zstd; system tar does.
    r = run(["tar", "--zstd", "-xf", str(bundle), "-C", str(work)])
    if r.returncode != 0:
        raise ValueError(f"bundle extract failed: {r.stderr.strip()[:300]}")
    manifest = json.loads((work / "manifest.json").read_text())
    for field in ("version", "image", "image_id"):
        if field not in manifest:
            raise ValueError(f"manifest missing {field}")
    return manifest

def load_image(work: Path, manifest):
    tarball = work / manifest.get("image_tar", "image.tar")
    if tarball.exists():
        r = run(["docker", "load", "-i", str(tarball)], timeout=600)
        if r.returncode != 0:
            raise RuntimeError(f"docker load failed: {r.stderr.strip()[:300]}")
    r = run(["docker", "image", "inspect", "-f", "{{.Id}}", manifest["image"]])
    if r.returncode != 0 or r.stdout.strip() != manifest["image_id"]:
        raise ValueError("image_id mismatch: loaded image is not the signed manifest image")

def apply_bundle(bundle: Path):
    state = load_state()
    work = STATE_DIR / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        digest = verify_bundle(bundle)
        manifest = extract_manifest(bundle, work)
        version = manifest["version"]
        audit("bundle_verified", bundle=bundle.name, version=version, sha256=digest)
        load_image(work, manifest)
        inactive = "b" if state["active_slot"] == "a" else "a"
        state.update(phase="staging", staging_slot=inactive, staging_version=version)
        save_state(state)
        start_slot(inactive, manifest["image"], version)
        if STAGE_PAUSE:
            audit("stage_pause", seconds=STAGE_PAUSE)
            time.sleep(STAGE_PAUSE)
        state["phase"] = "healthcheck"
        save_state(state)
        if not wait_healthy(inactive, version):
            stop_slot(inactive)
            if inactive == state.get("previous_slot"):
                state.update(previous_slot=None, previous_version=None)
            state.update(phase="idle", last_update=now(),
                         last_result=f"rolled_back:{version}")
            save_state(state)
            audit("update_rolled_back", version=version,
                  active_version=state["active_version"], reason="health check failed")
            return False
        # Switch: proxy reads active_slot from state per request.
        state.update(previous_slot=state["active_slot"],
                     previous_version=state["active_version"],
                     active_slot=inactive, active_version=version,
                     phase="idle", last_update=now(),
                     last_result=f"updated:{version}")
        save_state(state)
        audit("update_applied", version=version, slot=inactive,
              previous_version=state["previous_version"])
        return True
    except Exception as e:
        state = load_state()
        state.update(phase="idle", last_update=now(), last_result=f"rejected:{e}")
        save_state(state)
        audit("bundle_rejected", bundle=bundle.name, reason=str(e)[:300])
        return False
    finally:
        shutil.rmtree(work, ignore_errors=True)

def rollback():
    state = load_state()
    if not state.get("previous_slot") or not state.get("previous_version"):
        audit("rollback_failed", reason="no previous version")
        return False
    prev, cur = state["previous_slot"], state["active_slot"]
    if not slot_healthy(prev, state["previous_version"]):
        audit("rollback_failed", reason="previous slot not healthy")
        return False
    state.update(active_slot=prev, active_version=state["previous_version"],
                 previous_slot=cur, previous_version=state["active_version"],
                 last_update=now(), last_result=f"manual_rollback:{state['previous_version']}")
    save_state(state)
    audit("manual_rollback", version=state["active_version"], slot=prev)
    return True

def recover():
    """Startup recovery: an interrupted update never leaves a half state."""
    state = load_state()
    if state.get("phase") not in (None, "idle"):
        staging = state.get("staging_slot")
        if staging and staging != state.get("active_slot"):
            stop_slot(staging)
            if staging == state.get("previous_slot"):
                state.update(previous_slot=None, previous_version=None)
        audit("recovered_interrupted_update", phase=state.get("phase"),
              active_version=state.get("active_version"))
        state.update(phase="idle", last_result="recovered_interrupted_update")
        save_state(state)
    # Active slot must be healthy; if not and previous is, roll back.
    if state.get("active_slot") and not slot_healthy(
            state["active_slot"], state["active_version"]):
        if state.get("previous_slot") and slot_healthy(
                state["previous_slot"], state["previous_version"]):
            audit("startup_rollback", reason="active slot unhealthy")
            rollback()

def watch_inbox():
    INBOX.mkdir(parents=True, exist_ok=True)
    seen = {}
    while True:
        for bundle in sorted(INBOX.glob("*.tar.zst")):
            if seen.get(bundle.name) == bundle.stat().st_mtime:
                continue
            # Wait for sidecars to arrive before judging the bundle.
            if not Path(str(bundle) + ".sha256").exists() or \
               not Path(str(bundle) + ".sig").exists():
                continue
            seen[bundle.name] = bundle.stat().st_mtime
            with lock:
                ok = apply_bundle(bundle)
            dest_dir = INBOX / ("processed" if ok else "rejected")
            dest_dir.mkdir(exist_ok=True)
            for suffix in ("", ".sha256", ".sig"):
                src = Path(str(bundle) + suffix)
                if src.exists():
                    src.replace(dest_dir / src.name)
        time.sleep(2)

class Handler(BaseHTTPRequestHandler):
    def _json(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data))); self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        state = load_state()
        if self.path == "/status":
            slot = state.get("active_slot")
            self._json(200, {**state,
                             "healthy": bool(slot and slot_healthy(slot, state["active_version"]))})
        elif self.path in ("/", "/healthz", "/version", "/metrics"):
            slot = state.get("active_slot")
            if not slot:
                self._json(503, {"error": "no active version"})
                return
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{SLOT_PORTS[slot]}{self.path}", timeout=3) as r:
                    data = r.read()
                    self.send_response(r.status)
                    self.send_header("Content-Type", r.headers.get_content_type())
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers(); self.wfile.write(data)
            except urllib.error.HTTPError as e:
                self._json(e.code, {"error": "active slot unhealthy"})
            except Exception:
                self._json(503, {"error": "active slot unreachable"})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/rollback":
            with lock:
                ok = rollback()
            self._json(200 if ok else 409, {"rolled_back": ok, **load_state()})
        else:
            self._json(404, {"error": "not found"})

    def log_message(self, *args):
        pass

def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    recover()
    audit("agent_started", port=PORT, inbox=str(INBOX))
    threading.Thread(target=watch_inbox, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "status":
        print(json.dumps(load_state(), indent=2))
    elif len(sys.argv) > 1 and sys.argv[1] == "rollback":
        sys.exit(0 if rollback() else 1)
    else:
        main()
