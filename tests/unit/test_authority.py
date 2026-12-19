"""Unit tests for the authority gate — the three behaviors and the asymmetry."""

import importlib.util
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"


def load_gate():
    spec = importlib.util.spec_from_file_location("authority", SRC / "authority.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["authority"] = module
    spec.loader.exec_module(module)
    return module


mod = load_gate()
CONFIG = mod.load_config(SRC / "authority.yaml")


def make_gate(mode="HITL_HIGH_TIER"):
    config = dict(CONFIG)
    config["mode"] = mode
    return mod.Gate(config)


# --- REFUSE ------------------------------------------------------------------

def test_probation_blocks_everything():
    gate = make_gate()
    assert gate.authorize("a1", "restart-pod", cost=5)["allowed"] is False


def test_ceiling_arithmetic_is_the_policy():
    gate = make_gate()
    gate.agent("a1").tier = "T1"  # ceiling 25
    assert gate.authorize("a1", "clear-logs", cost=25)["allowed"] is True
    assert gate.authorize("a1", "scale-service", cost=26)["allowed"] is False


def test_refusal_carries_the_snapshot():
    gate = make_gate()
    decision = gate.authorize("a1", "deploy-prod", cost=100)
    assert decision == {
        "allowed": False, "tier": "T0", "ceiling": 0,
        "reason": "cost exceeds earned ceiling",
        "journal_ts": decision["journal_ts"],
    }


# --- EARN --------------------------------------------------------------------

def test_promotion_requires_threshold():
    gate = make_gate(mode="FULL_AUTO")
    for _ in range(2):
        gate.record_outcome("a1", "act", verified=True)
    assert gate.agent("a1").tier == "T0"          # 2 < 3
    gate.record_outcome("a1", "act", verified=True)
    assert gate.agent("a1").tier == "T1"          # 3 >= 3


def test_earned_ceiling_unlocks_actions():
    gate = make_gate(mode="FULL_AUTO")
    for _ in range(3):
        gate.record_outcome("a1", "act", verified=True)
    assert gate.authorize("a1", "clear-logs", cost=25)["allowed"] is True


def test_hitl_blocks_high_tier_until_ratified():
    gate = make_gate(mode="HITL_HIGH_TIER")
    agent = gate.agent("a1")
    agent.tier = "T2"
    agent.verified_outcomes = 25                   # enough for T3
    decision = gate.record_outcome("a1", "act", verified=True)
    assert decision.get("pending_ratification") == "T3"
    assert agent.tier == "T2"                      # still T2, no authority yet
    ratified = gate.ratify("a1", token="human-1")
    assert ratified["ratified"] is True and agent.tier == "T3"


def test_ratify_without_pending_is_rejected():
    gate = make_gate()
    assert gate.ratify("nobody", token="x")["ratified"] is False


# --- REVOKE: the safety asymmetry ---------------------------------------------

def test_unverified_demotes_immediately():
    gate = make_gate()
    agent = gate.agent("a1")
    agent.tier = "T2"
    decision = gate.record_outcome("a1", "bad-action", verified=False)
    assert decision["demoted"] is True and agent.tier == "T1"


def test_demotion_needs_no_human_even_in_hitl():
    gate = make_gate(mode="HITL_HIGH_TIER")
    agent = gate.agent("a1")
    agent.tier = "T4"
    decision = gate.record_outcome("a1", "bad-action", verified=False)
    assert decision["demoted"] is True and agent.tier == "T3"
    assert agent.pending_promotion is None


def test_demotion_resets_the_record():
    gate = make_gate(mode="FULL_AUTO")
    agent = gate.agent("a1")
    agent.tier = "T2"
    agent.verified_outcomes = 12
    gate.record_outcome("a1", "bad-action", verified=False)
    assert agent.verified_outcomes == 0


def test_ground_floor_cannot_demote():
    gate = make_gate()
    decision = gate.record_outcome("a1", "bad", verified=False)
    assert decision["demoted"] is False and gate.agent("a1").tier == "T0"


# --- the journal ----------------------------------------------------------------

def test_every_decision_is_journaled():
    gate = make_gate()
    gate.authorize("a1", "x", cost=0)
    gate.record_outcome("a1", "x", verified=True)
    gate.record_outcome("a1", "y", verified=False)
    events = [e["event"] for e in gate.journal]
    assert "authorize" in events and "outcome" in events
    assert events.count("tier_change") == 0  # T0 -> T0: nothing earned, nothing lost


def test_journal_entries_are_append_only_shape():
    gate = make_gate()
    gate.authorize("a1", "x", cost=1)
    entry = gate.journal[-1]
    assert {"ts", "event", "agent", "action", "cost", "tier",
            "ceiling", "allowed"} <= set(entry)


def test_cannot_grant_authority_by_editing_state_after_journaled_refusal():
    # The refusal snapshot lives in the journal; a later manual tier bump
    # does not rewrite history.
    gate = make_gate()
    gate.authorize("a1", "deploy", cost=100)
    refusal = [e for e in gate.journal if e["event"] == "authorize"][-1]
    assert refusal["allowed"] is False and refusal["ceiling"] == 0
    gate.agent("a1").tier = "T4"  # tamper with live state
    assert refusal["allowed"] is False  # the journal is unchanged


# --- config ---------------------------------------------------------------------

def test_config_has_five_ordered_tiers():
    assert [t["name"] for t in CONFIG["tiers"]] == ["T0", "T1", "T2", "T3", "T4"]
    ceilings = [t["ceiling"] for t in CONFIG["tiers"]]
    assert ceilings == sorted(ceilings)  # authority grows monotonically
