"""Unit tests for agent state/audit helpers (no docker needed)."""
import importlib.util, json, os, sys, tempfile
from pathlib import Path

tmp = tempfile.mkdtemp()
os.environ["OTA_STATE"] = tmp
spec = importlib.util.spec_from_file_location(
    "ota_agent", Path(__file__).parent.parent / "agent" / "ota_agent.py")
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)

def test_state_roundtrip():
    state = agent.load_state()
    assert state["phase"] == "idle"
    state["active_version"] = "1.0.0"
    agent.save_state(state)
    assert agent.load_state()["active_version"] == "1.0.0"

def test_audit_append_only():
    agent.audit("test_event", version="1.0.0")
    agent.audit("test_event", version="2.0.0")
    lines = Path(tmp, "audit.jsonl").read_text().strip().splitlines()
    assert len(lines) >= 2
    assert json.loads(lines[-1])["version"] == "2.0.0"

def test_rollback_without_previous():
    agent.save_state({"active_slot": "a", "active_version": "1.0.0",
                      "previous_slot": None, "previous_version": None,
                      "phase": "idle", "last_update": None, "last_result": None})
    assert agent.rollback() is False
