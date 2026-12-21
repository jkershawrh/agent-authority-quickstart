# Let Agents Earn Authority
> ✅ Published on [docs.redhat.com/learn/ai-quickstarts](https://www.docs.redhat.com/learn/ai-quickstarts) — part of the **Red Hat AI Quickstart** catalog. Source: `rhpds/showroom` via `ai-quickstart-pub`.

Deploy a tiered gate on Red Hat OpenShift that lets agents earn higher-cost actions via verified outcomes — with HITL for high tiers.

## Table of Contents

- [Overview](#overview)
- [Detailed description](#detailed-description)
  - [See it in action](#see-it-in-action)
  - [Architecture diagrams](#architecture-diagrams)
- [Requirements](#requirements)
  - [Minimum hardware requirements](#minimum-hardware-requirements)
  - [Minimum software requirements](#minimum-software-requirements)
  - [Required user permissions](#required-user-permissions)
- [Deploy](#deploy)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
  - [Validating the deployment](#validating-the-deployment)
  - [Delete](#delete)
- [Repository structure](#repository-structure)
- [References](#references)
- [Technical details](#technical-details)
- [Tags](#tags)

## Overview

Platform teams need a safe way to give autonomous agents operational authority without static allowlists. This quickstart deploys an **authority gate** in front of any agent loop: one endpoint answers "may this agent take this action?" against an earned ceiling, refuses anything above it, and journals every decision with the authority snapshot that produced it. Five tiers from T0 probation (ceiling 0) to T3 autonomous (ceiling 100, HITL-gated) make authority a function of verified outcomes — not assignment.

## Detailed description

Unscoped agent permissions are a production risk: an agent that can restart a pod today can failover a region tomorrow if its credential carries that scope from day one. Static RBAC does not distinguish an agent that has failed three times this week from one with a clean record, and human review does not scale to every low-risk action.

This quickstart deploys an authority gate on Red Hat OpenShift. The gate is governed by a single YAML policy (`src/authority.yaml`) declaring five tiers, per-tier ceilings, promotion thresholds, and operating mode (`FULL_AUTO` or `HITL_HIGH_TIER`). Agents call `POST /api/v1/actions {action_id, cost}` — if `cost` exceeds the agent's current ceiling, the gate returns `403` with the tier snapshot; otherwise `200`. Verified outcomes (`POST /api/v1/outcomes {verified: true}`) accumulate toward the next tier's threshold; an unverified outcome demotes immediately and resets the record — in every mode, with no human required. Promotions to T3 and above wait for `POST /api/v1/ratify` when `HITL_HIGH_TIER` is configured.

Typical deployment: platform teams own the gate and the tier policy; agent frameworks adopt it by adding one pre-action check and one post-action outcome report. In a workshop, the full lifecycle — probation refusal, earning a ceiling, revocation relocking it, HITL gating T3 — is visible in a handful of `curl` calls.

### See it in action

Live validation on `rhgaudi3s2` exercised the full lifecycle on a real cluster (`docs/evidence/2026-12-19-live-lifecycle.md`):

* **API demo (3 min):** deploy the gate, send a T0 action (`403`), journal 3 verified outcomes to earn T1, observe the ceiling unlock (cost 25 now `200`, cost 26 still `403`), trigger one unverified outcome to relock it, and ratify through the HITL gate to T3. See [Validating the deployment](#validating-the-deployment).
* **Walkthrough:** [Architecture & workflow](docs/ARCHITECTURE.md) describes the gate internals and honesty rules.

### Architecture diagrams

![Agent traffic flows through the authority gate which checks the tier policy ceiling and journals every decision](docs/images/architecture.svg)

*Architecture: agent → authority gate (tier policy) → downstream platform action or 403 refusal. Verified outcomes raise the tier (HITL from T3); unverified outcomes demote immediately. Every decision is journaled with its authority snapshot.*

Diagram source: `docs/ARCHITECTURE.md`'s `flowchart LR` (Agent → Gate → Action, policy → check → journal). Re-export with `npx @mermaid-js/mermaid-cli -i docs/ARCHITECTURE.md -o docs/images/architecture.svg`.

## Requirements

### Minimum hardware requirements

**Application (authority gate):**

* CPU: 100m request / 1000m limit
* Memory: 128Mi request / 256Mi limit
* No GPU required
* Minimal persistent storage (optional journal file, < 100 MiB for typical workloads)

### Minimum software requirements

* Red Hat OpenShift 4.14 or later (tested: 4.16+)
* `oc` CLI 4.14+ (authenticated to your cluster)
* `helm` CLI 3.12+
* Python 3.11+ on the workstation for local validation (`make test-all`)

### Required user permissions

This quickstart is deployable by **regular project users with standard permissions** — no cluster-admin access required.

Sufficient permissions:

* Create a project/namespace on the target cluster
* Create Deployments, Services, Routes, Secrets, and ConfigMaps inside that namespace
* Deploy Helm charts to that namespace

No `ClusterRole` or cluster-scoped creation is needed by the chart.

## Deploy

### Prerequisites

Before deploying, ensure you have:

* Access to a Red Hat OpenShift cluster (meet [Minimum software requirements](#minimum-software-requirements))
* `oc` and `helm` CLIs installed and `oc` logged in (`oc whoami` succeeds)
* The `authority.yaml` tier policy reviewed for your risk posture

### Installation

1. Clone the repository:

   ```bash
   git clone https://github.com/jkershawrh/agent-authority-quickstart.git
   cd agent-authority-quickstart
   ```

2. Create a new project:

   ```bash
   PROJECT="agent-authority-demo"
   oc new-project ${PROJECT}
   ```

3. Install with Helm:

   ```bash
   helm install authority ./chart --namespace ${PROJECT}
   ```

   To customize tiers, ceilings, thresholds, or mode, edit `src/authority.yaml` and pass it:

   ```bash
   helm install authority ./chart --namespace ${PROJECT} \
     --set-file authority.config="$(pwd)/src/authority.yaml"
   ```

   The policy is the whole gate: five tiers T0→T4, per-tier `ceiling` and `threshold`, `mode` (`HITL_HIGH_TIER` or `FULL_AUTO`) and `hitl_from_tier`. Actions and their integer costs are yours to define.

4. Wait for rollout:

   ```bash
   oc rollout status deploy/authority-gate -n ${PROJECT} --timeout=120s
   ```

   #### Testing model access (before deploying)

   No external model is required — the gate is self-contained. Verify local parity:

   ```bash
   python3 -m pip install pyyaml pytest
   make test-all
   ```

### Validating the deployment

1. Check pods:

   ```bash
   oc get pods -n ${PROJECT}
   # expect: authority-gate-... 1/1 Running
   ```

2. Get the gate URL (OpenShift Route, edge TLS):

   ```bash
   GATE_URL="https://$(oc get route authority-gate -n ${PROJECT} -o jsonpath='{.spec.host}')"
   echo "${GATE_URL}"
   ```

3. Exercise the lifecycle:

   ```bash
   # T0 probation — every action is refused
   curl -sf -H 'Content-Type: application/json' \
     -d '{"agent_id":"a1","action_id":"restart-pod","cost":5}' \
     "${GATE_URL}/api/v1/actions" | jq .

   # earn T1: 3 verified outcomes
   for i in 1 2 3; do
     curl -sf -H 'Content-Type: application/json' \
       -d '{"agent_id":"a1","verified":true}' \
       "${GATE_URL}/api/v1/outcomes" | jq .
   done

   # ceiling now 25: cost 25 allowed, cost 26 refused
   curl -sf -H 'Content-Type: application/json' \
     -d '{"agent_id":"a1","action_id":"scale-service","cost":25}' \
     "${GATE_URL}/api/v1/actions" | jq .

   # one unverified outcome → immediate demotion, record reset
   curl -sf -H 'Content-Type: application/json' \
     -d '{"agent_id":"a1","verified":false}' \
     "${GATE_URL}/api/v1/outcomes" | jq .
   ```

   Expected: `403` at T0, `200` at T1 for cost ≤ ceiling, `403` after demotion relocks the ceiling. See `docs/ARCHITECTURE.md` for the three behaviors (REFUSE/EARN/REVOKE) and the safety asymmetry.

4. (Optional) Run the included Helm test:

   ```bash
   helm test authority --namespace ${PROJECT}
   ```

### Delete

Remove the deployment and, optionally, its project:

```bash
helm uninstall authority --namespace ${PROJECT}
oc delete project ${PROJECT}  # if you created it for this demo
```

No cluster-scoped resources remain (the chart creates none).

## Repository structure

```
.
├── chart/                    # Helm chart
│   ├── Chart.yaml            # Chart metadata + appVersion
│   ├── values.yaml           # Authority policy, resource defaults
│   └── templates/            # Deployment, Service, Route, ConfigMap, helpers, tests
├── contracts/                # OpenAPI contract(s) for the gate's public surface
│   └── openapi/
├── docs/
│   ├── images/               # Architecture diagrams & screenshots (keep < 200 KiB each)
│   │   └── architecture.svg  # Re-export via mermaid-cli when diagram changes
│   ├── ARCHITECTURE.md       # Gate internals (three behaviors, honesty rules)
│   ├── ATTRIBUTION.md        # Provenance for earned-authority-kit
│   ├── MAINTAINERS.md        # Ownership and release hygiene
│   └── evidence/             # Live-validation bundles
├── src/
│   ├── authority.py          # The gate — ceiling check + promotion/demotion + journal
│   ├── authority.yaml        # Tier policy (ceilings, thresholds, HITL mode)
│   └── requirements.txt
└── tests/                    # Five-stage validation matrix (CDD→publication, red/green)
```

## References

* [Red Hat OpenShift — Getting started](https://docs.redhat.com/en/documentation/openshift_container_platform/latest/html/getting_started/index)
* [earned-authority-kit](https://github.com/jkershawrh/earned-authority-kit) — lifecycle discipline and safety asymmetry this gate implements
* [agent-promotion](https://github.com/jkershawrh/agent-promotion) — five-tier model this policy follows
* [Praxis AI Gateway](https://github.com/rh-ai-quickstart/ai-gateway-for-model-access) — related governed-routing work in this org

## Technical details

The gate's behavior is the contract in `src/authority.yaml` plus three rules (tested):

* **Refuse** — an action whose `cost` exceeds the agent's earned `ceiling` is blocked (`403`) with the tier snapshot that decided it.
* **Earn** — verified outcomes accumulate; reaching a tier's threshold promotes (to T3+ in `HITL_HIGH_TIER` only after `POST /api/v1/ratify`).
* **Revoke** — one unverified outcome demotes immediately, resets the verified-outcome record, in every mode; granting waits, revoking never does.

Honesty rules (tested and part of the grade): tiered authority's business value is *unverified* and not quoted as a benefit; the five-tier policy is pure arithmetic — action costs are yours to define; journal entries are append-only and carry the authority snapshot, so tampering with live state does not rewrite journaled refusals.

Evidence-driven quality model: `tests/validation_matrix.yaml` → `tests/claim_registry.yaml` → BDD scenarios → `tests/benchmark_rubric.yaml`, exercised as red/green per `docs/ARCHITECTURE.md`.

## What this does not claim

The validation follows the same honesty rules the gate enforces. Each rule is tested and part of the factory's grade:

* The gate **does not** verify outcomes for you — `verified: true|false` is supplied by your outcome checker; the gate's integrity ends at the arithmetic. How outcomes are verified is the hard part you own.
* Tiered authority **does not** guarantee better agent outcomes — the five-tier model follows the earned-authority-kit pattern but its business value remains an unmeasured, deliberately unverified claim (the source kit records its roadmap as AMBER for exactly this reason).
* This **does not** claim production readiness — no persistence beyond the journal file, no multi-replica consistency, no authentication on the API. It is a quickstart pattern, not a control plane.
* Consequence costs **do not** map to real operations automatically — the integer scale is yours to define; validating a mapping from incident severities to costs needs a domain exercise.

See `tests/claim_registry.yaml` for the full honesty matrix.

## The contract

The gate's environment is its contract with its operator. Every expected key must be set either in the Helm `values.yaml` or as an environment variable:

| Env var | Meaning |
|---|---|
| `AUTHORITY_CONFIG` | Path to the tier policy YAML (five tiers, ceilings, thresholds, mode) |
| `AUTHORITY_LISTEN` | Listen address, default `0.0.0.0:8080` |
| `AUTHORITY_JOURNAL` | Path for the decision journal file (empty = in-memory only) |

Values are never baked into the image; see [Validating the deployment](#validating-the-deployment) for the wiring.

## Tags

* **Title:** Let Agents Earn Authority
* **Description:** Deploy a tiered authority gate on Red Hat OpenShift that lets agents earn higher-cost actions through verified outcomes with HITL for high-tier promotion
* **Industry:** IT Operations
* **Product:** Red Hat OpenShift
* **Use case:** Governed AI agent operations — tiered authority with HITL and safety asymmetry
* **Partner:** N/A

---

### Attribution & maintenance plan

* **Attribution:** This implementation adapts the authority lifecycle and safety asymmetry from **earned-authority-kit** (`jkershawrh/earned-authority-kit`) and the five-tier model from **agent-promotion** (`jkershawrh/agent-promotion`), both Apache-2.0. See `docs/ATTRIBUTION.md` for full provenance; `docs/ARCHITECTURE.md` encodes the honesty rules.
* **Maintenance plan:** Owned by the praxis-lab factory contributors under `jkershawrh/praxis-lab`'s maintainers. The chart's `appVersion` tracks the gate image; policy compatibility is validated per `docs/ARCHITECTURE.md`. Issues and PRs welcome; releases follow `CHANGELOG.md` when present.

> **Status:** `work-in-progress` — not yet submitted to the AI Quickstart Catalog. See `docs/ATTRIBUTION.md` for contributor attributions; `docs/images/architecture.svg` is mermaid-rendered from `docs/ARCHITECTURE.md`.
