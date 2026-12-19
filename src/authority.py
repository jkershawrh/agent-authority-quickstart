"""An authority gate for autonomous agents: authority is earned, bounded, and revocable.

Agents get authority the way people earn trust — by verified outcomes, not
by assignment. The gate enforces three behaviors on top of a five-tier
model (from the agent-promotion pattern):

  EARN    a verified track record raises the agent's tier, through
          per-tier outcome thresholds
  REFUSE  any action whose consequence cost exceeds the agent's ceiling is
          blocked — the agent cannot exceed the authority it earned
  REVOKE  a falsified or failed outcome demotes immediately, in every
          operating mode. This is the safety asymmetry: granting
          authority can wait, pulling it never does.

In HITL_HIGH_TIER mode, promotions to T3 and above additionally require a
human ratification token; demotions never wait for a human.

The gate holds no opinions about what your actions mean: each action
carries an integer consequence cost, each tier a ceiling, and the
arithmetic is the whole policy. Every decision — allowed, refused,
promoted, demoted, ratified — is appended to an append-only journal with
the authority snapshot that produced it, so an audit can replay exactly
why any action happened.

State is process-local by design (a quickstart, not a control plane);
the journal is the durable artifact. Wire the HTTP API in front of your
agent loop, or import the gate directly.
"""

import json
import logging
import os
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yaml

CONFIG_PATH = os.environ.get("AUTHORITY_CONFIG", "/etc/agent-authority/authority.yaml")
JOURNAL_PATH = os.environ.get("AUTHORITY_JOURNAL", "")  # empty = journal in memory only

log = logging.getLogger("agent-authority")

DEMOTE_ON_UNVERIFIED = True  # the safety asymmetry is not configurable


# --- domain ------------------------------------------------------------------

class Agent:
    def __init__(self, agent_id):
        self.agent_id = agent_id
        self.tier = "T0"
        self.verified_outcomes = 0
        self.pending_promotion = None  # tier awaiting human ratification
        self.history = []              # [(timestamp, from_tier, to_tier, cause)]


class Gate:
    """The whole policy: tiers, ceilings, thresholds, and the journal."""

    def __init__(self, config, journal=None):
        self.tiers = config["tiers"]              # ordered list: name -> ceiling
        self.order = [t["name"] for t in self.tiers]
        self.ceiling = {t["name"]: int(t["ceiling"]) for t in self.tiers}
        self.threshold = {t["name"]: int(t.get("threshold", 0)) for t in self.tiers}
        self.mode = config.get("mode", "FULL_AUTO")
        self.hitl_from = config.get("hitl_from_tier", "T3")
        self.agents = {}
        self.journal = journal if journal is not None else []

    # -- journal ---------------------------------------------------------
    def record(self, event, **fields):
        entry = {"ts": time.time(), "event": event, **fields}
        self.journal.append(entry)
        if JOURNAL_PATH:
            with open(JOURNAL_PATH, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
        return entry

    # -- helpers ---------------------------------------------------------
    def agent(self, agent_id):
        if agent_id not in self.agents:
            self.agents[agent_id] = Agent(agent_id)
        return self.agents[agent_id]

    def _above(self, tier, other):
        return self.order.index(tier) > self.order.index(other)

    def ceiling_of(self, agent_id):
        return self.ceiling[self.agent(agent_id).tier]

    # -- the three behaviors ----------------------------------------------
    def authorize(self, agent_id, action_id, cost):
        """REFUSE anything above the agent's earned ceiling."""
        agent = self.agent(agent_id)
        allowed = cost <= self.ceiling[agent.tier]
        entry = self.record(
            "authorize",
            agent=agent_id, action=action_id, cost=cost,
            tier=agent.tier, ceiling=self.ceiling[agent.tier],
            allowed=allowed,
        )
        return {
            "allowed": allowed,
            "tier": agent.tier,
            "ceiling": self.ceiling[agent.tier],
            "reason": "within earned ceiling" if allowed else "cost exceeds earned ceiling",
            "journal_ts": entry["ts"],
        }

    def record_outcome(self, agent_id, action_id, verified):
        """EARN on verified; REVOKE immediately on unverified."""
        agent = self.agent(agent_id)
        if verified:
            agent.verified_outcomes += 1
            self.record("outcome", agent=agent_id, action=action_id, verified=True,
                        total=agent.verified_outcomes)
            return self._maybe_promote(agent)
        # the safety asymmetry: demotion never waits, never needs a human
        if DEMOTE_ON_UNVERIFIED and self._above(agent.tier, self.order[0]):
            demoted = self.order[max(0, self.order.index(agent.tier) - 1)]
            self._set_tier(agent, demoted, cause=f"unverified outcome {action_id}")
            agent.verified_outcomes = 0
            agent.pending_promotion = None
            return {"promoted": False, "demoted": True, "tier": agent.tier}
        self.record("outcome", agent=agent_id, action=action_id, verified=False)
        return {"promoted": False, "demoted": False, "tier": agent.tier}

    def _maybe_promote(self, agent):
        next_index = self.order.index(agent.tier) + 1
        if next_index >= len(self.order):
            return {"promoted": False, "demoted": False, "tier": agent.tier}
        next_tier = self.order[next_index]
        if agent.verified_outcomes < self.threshold[next_tier]:
            return {"promoted": False, "demoted": False, "tier": agent.tier}
        if self.mode == "HITL_HIGH_TIER" and self.order.index(next_tier) >= self.order.index(self.hitl_from):
            agent.pending_promotion = next_tier
            self.record("promotion_pending", agent=agent.agent_id,
                        from_tier=agent.tier, to_tier=next_tier)
            return {"promoted": False, "demoted": False, "tier": agent.tier,
                    "pending_ratification": next_tier}
        self._set_tier(agent, next_tier, cause="verified outcomes reached threshold")
        return {"promoted": True, "demoted": False, "tier": agent.tier}

    def ratify(self, agent_id, token):
        """A human ratifies a pending high-tier promotion."""
        agent = self.agent(agent_id)
        if not agent.pending_promotion:
            return {"ratified": False, "reason": "no pending promotion"}
        self._set_tier(agent, agent.pending_promotion,
                       cause=f"human ratification {token}")
        agent.pending_promotion = None
        return {"ratified": True, "tier": agent.tier}

    def _set_tier(self, agent, tier, cause):
        old = agent.tier
        agent.tier = tier
        agent.history.append((time.time(), old, tier, cause))
        self.record("tier_change", agent=agent.agent_id,
                    from_tier=old, to_tier=tier, cause=cause)


# --- http --------------------------------------------------------------------

GATE = None  # set in main()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _respond(self, status, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802 - http.server naming
        path = self.path.rstrip("/")
        if path in ("/healthz", "/readyz"):
            self._respond(200, {"status": "ok", "mode": GATE.mode,
                                "tiers": GATE.order})
            return
        if path.startswith("/api/v1/authority/"):
            agent_id = path.rsplit("/", 1)[-1]
            agent = GATE.agent(agent_id)
            self._respond(200, {
                "agent_id": agent_id,
                "tier": agent.tier,
                "ceiling": GATE.ceiling[agent.tier],
                "verified_outcomes": agent.verified_outcomes,
                "pending_promotion": agent.pending_promotion,
            })
            return
        self._respond(404, {"error": "not found"})

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return body if isinstance(body, dict) else None

    def do_POST(self):  # noqa: N802 - http.server naming
        path = self.path.rstrip("/")
        body = self._read_body()
        if body is None:
            self._respond(400, {"error": "body is not a JSON object"})
            return
        if path == "/api/v1/actions":
            for field in ("agent_id", "action_id"):
                if not isinstance(body.get(field), str):
                    self._respond(400, {"error": f"{field} is required"})
                    return
            cost = body.get("cost")
            if not isinstance(cost, int) or cost < 0:
                self._respond(400, {"error": "cost must be a non-negative integer"})
                return
            decision = GATE.authorize(body["agent_id"], body["action_id"], cost)
            self._respond(200 if decision["allowed"] else 403, decision)
            return
        if path == "/api/v1/outcomes":
            for field in ("agent_id", "action_id"):
                if not isinstance(body.get(field), str):
                    self._respond(400, {"error": f"{field} is required"})
                    return
            decision = GATE.record_outcome(body["agent_id"], body["action_id"],
                                           bool(body.get("verified")))
            self._respond(200, decision)
            return
        if path == "/api/v1/ratify":
            if not isinstance(body.get("agent_id"), str):
                self._respond(400, {"error": "agent_id is required"})
                return
            decision = GATE.ratify(body["agent_id"], body.get("token", ""))
            self._respond(200 if decision.get("ratified") else 409, decision)
            return
        self._respond(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        return


class Server(ThreadingHTTPServer):
    request_queue_size = 128


def load_config(path=None):
    with open(path or CONFIG_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def main():
    global GATE  # noqa: PLW0603 - process-wide gate, set once
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s",
                        stream=sys.stdout)
    GATE = Gate(load_config())
    listen = os.environ.get("AUTHORITY_LISTEN", "0.0.0.0:8080")
    host, _, port = listen.rpartition(":")
    log.info("authority gate on %s, mode=%s, tiers=%s",
             listen, GATE.mode, ",".join(GATE.order))
    Server((host or "0.0.0.0", int(port)), Handler).serve_forever()


if __name__ == "__main__":
    main()
