# Let Agents Earn Authority

Autonomous agents get authority the way people earn trust — by verified
outcomes, not by assignment. This quickstart deploys an **authority gate** in
front of any agent loop: one endpoint that answers "may this agent take this
action?", and refuses anything above what the agent has earned.

```
agent ──POST /api/v1/actions {action_id, cost}──▶ authority gate ──▶ 200 allowed / 403 refused
                                                     │
                       POST /api/v1/outcomes {verified}──▶ EARN: verified outcomes raise the tier
                                                     │        REVOKE: unverified demotes immediately
                                                     └─ every decision journaled with its authority snapshot
```

Three behaviors, one policy file, pure arithmetic:

| Behavior | Rule |
|---|---|
| **REFUSE** | an action whose consequence `cost` exceeds the agent's tier ceiling is blocked — agents cannot exceed the authority they earned |
| **EARN** | verified outcomes accumulate; reaching a tier's threshold promotes (to T3+ in `HITL_HIGH_TIER` mode, after a human ratifies) |
| **REVOKE** | an unverified outcome demotes immediately, in every mode. Granting authority can wait; pulling it never does |

## The tiers

| Tier | Ceiling | Scope | Threshold |
|---|---|---|---|
| T0 PROBATION | 0 | advisory only | — |
| T1 VERIFIED | 25 | restart a pod, clear a log backlog | 3 verified outcomes |
| T2 TRUSTED | 50 | scale a service, rotate a certificate | 10 |
| T3 AUTONOMOUS | 100 | failover a region, deploy to production | 25 |
| T4 PRINCIPAL | 1000 | critical ops, always human-ratified | 50 |

The tiers, ceilings, thresholds, and mode are one YAML file — the whole
policy. Actions and their costs are *yours* to define: the gate holds no
opinions about what your actions mean.

## Run it

```sh
python3 -m pip install pyyaml pytest
make test-all                 # the five-stage validation matrix
AUTHORITY_CONFIG=src/authority.yaml python3 src/authority.py
curl -s localhost:8080/api/v1/actions -H 'Content-Type: application/json' \
  -d '{"agent_id":"a1","action_id":"restart-pod","cost":5}'
# 403 — a T0 agent has a ceiling of zero. It has earned nothing yet.
```

## The contract

| Env var | Meaning |
|---|---|
| `AUTHORITY_LISTEN` | listen address, default `0.0.0.0:8080` |
| `AUTHORITY_CONFIG` | path to the tier policy YAML |
| `AUTHORITY_JOURNAL` | append the decision journal to this file (empty = memory only) |

State is process-local by design: this is a quickstart, not a control plane.
The journal is the durable artifact — every authorize, promotion, demotion,
and ratification is an append-only entry carrying the authority snapshot
that produced it, so an audit can replay exactly why any action happened.
Tampering with live state does not rewrite journaled refusals (tested).

## What this does not claim

- **The gate does not verify outcomes for you.** `verified: true|false` is
  supplied by your outcome checker; the gate's integrity ends at the
  arithmetic. How outcomes are verified is the hard part you own.
- **Tiered authority has not been shown to improve agent outcomes.** The
  five-tier model is a pattern from the agent-promotion and
  earned-authority-kit projects; its *business value* remains an unmeasured,
  deliberately unverified claim (the source kit itself records its roadmap
  as AMBER for exactly this reason).
- **This is not a production control plane**: no persistence beyond the
  journal file, no multi-replica consistency, no authentication on the API.

## Evidence

- [validation matrix](tests/validation_matrix.yaml)
- [claim registry](tests/claim_registry.yaml)
- [benchmark rubric](tests/benchmark_rubric.yaml)

Provenance: the tier model is from
[agent-promotion](https://github.com/jkershawrh/agent-promotion); the
lifecycle discipline (qualification → bounded grant → withdrawal →
requalification, journaled receipts, tamper-evident snapshots) follows
[earned-authority-kit](https://github.com/jkershawrh/earned-authority-kit).
Both are Apache-2.0 licensed, as is this quickstart.
