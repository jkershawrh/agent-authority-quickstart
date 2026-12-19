"""End-to-end: the gate over HTTP, one full agent lifecycle."""

import importlib.util
import json
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def server():
    mod = load("authority_e2e", SRC / "authority.py")
    config = mod.load_config(SRC / "authority.yaml")
    config["mode"] = "FULL_AUTO"
    mod.CONFIG_PATH = str(SRC / "authority.yaml")
    mod.JOURNAL_PATH = ""  # keep the journal in memory
    gate = mod.Gate(config)
    mod.GATE = gate
    server = mod.Server(("127.0.0.1", 0), mod.Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield mod, port, gate
    server.shutdown()


def post(port, path, payload):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def get(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
        return response.status, json.loads(response.read())


def test_full_lifecycle_earn_refuse_revoke(server):
    mod, port, gate = server
    agent = "lifecycle-agent"

    # probation: everything refused
    status, body = post(port, "/api/v1/actions", {"agent_id": agent, "action_id": "a", "cost": 1})
    assert status == 403 and body["allowed"] is False

    # earn T1 (threshold 3)
    for i in range(3):
        status, body = post(port, "/api/v1/outcomes", {"agent_id": agent, "action_id": f"ok{i}", "verified": True})
    assert body["tier"] == "T1" or gate.agent(agent).tier == "T1"

    # the earned ceiling unlocks cost-25 actions, refuses cost-26
    status, body = post(port, "/api/v1/actions", {"agent_id": agent, "action_id": "b", "cost": 25})
    assert status == 200 and body["allowed"] is True
    status, body = post(port, "/api/v1/actions", {"agent_id": agent, "action_id": "c", "cost": 26})
    assert status == 403

    # revoke: one unverified outcome, immediately back down
    status, body = post(port, "/api/v1/outcomes", {"agent_id": agent, "action_id": "bad", "verified": False})
    assert body["demoted"] is True
    status, body = post(port, "/api/v1/actions", {"agent_id": agent, "action_id": "d", "cost": 25})
    assert status == 403  # the ceiling is gone with the tier


def test_authority_endpoint_reports_state(server):
    mod, port, gate = server
    status, body = get(port, "/api/v1/authority/lifecycle-agent")
    assert status == 200
    assert {"agent_id", "tier", "ceiling", "verified_outcomes"} <= set(body)


def test_ratify_does_not_require_action_id(server):
    # regression: the live run on 2026-12-19 caught the shared field
    # validation demanding action_id on /ratify, which uses only agent_id
    # and the ratification token. Found live, fixed, pinned here.
    mod, port, gate = server
    mod.GATE.mode = "HITL_HIGH_TIER"
    agent = mod.GATE.agent("ratify-agent")
    agent.tier = "T2"
    agent.verified_outcomes = 25
    decision = mod.GATE.record_outcome("ratify-agent", "act", verified=True)
    assert decision.get("pending_ratification") == "T3"
    status, body = post(port, "/api/v1/ratify", {"agent_id": "ratify-agent",
                                                 "token": "human-1"})
    assert status == 200 and body["ratified"] is True
    mod.GATE.mode = "FULL_AUTO"


def test_bad_input_is_rejected(server):
    mod, port, gate = server
    status, _ = post(port, "/api/v1/actions", {"agent_id": "x", "cost": "big"})
    assert status == 400
    status, _ = post(port, "/api/v1/actions", {"action_id": "x", "cost": 1})
    assert status == 400
