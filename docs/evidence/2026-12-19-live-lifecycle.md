# Live authority-lifecycle validation, 2026-12-19

The agent authority gate was deployed into `qs-factory` on `rhgaudi3s2`
(`sha256:339235cb…` after the fix below) and its full lifecycle was
exercised live, over HTTP, from an in-cluster client.

## The lifecycle, live

| Step | Result |
|---|---|
| T0 probation: authorize cost 5 | `403`, ceiling 0, reason journaled |
| 3 verified outcomes | promoted to T1, ceiling 25 |
| authorize cost 25 / cost 26 | `200` / `403` — the earned ceiling is the policy |
| one unverified outcome | immediate demotion to T0, record reset; cost-25 now `403` |
| 25 verified outcomes under `HITL_HIGH_TIER` | tier holds at T2, `pending_promotion: T3` |
| T3 action while pending | `403` — no authority without the human |
| human ratifies | `{"ratified": true, "tier": "T3"}` |
| T3 action (cost 100) after ratification | `200` |

Every claim in the registry's verified set held live: refusal arithmetic,
threshold promotion, the ceiling unlocking and relocking, immediate
revocation with record reset, and the HITL gate — authority never advances
past T2 to T3 without a human token.

## Found live, fixed, pinned

The run caught a real API bug no bench test had: the handler's shared field
validation demanded `action_id` on `/api/v1/ratify`, an endpoint that takes
only `agent_id` and a token. The live ratification call failed with
`{"error": "action_id is required"`. Fixed (per-path validation), rebuilt,
re-verified live, and pinned as the regression test
`test_ratify_does_not_require_action_id`.

## Noted gap (sibling parity, not a defect)

Unlike the passport, broker, and meter, the authority gate does not expose
its journal over HTTP — consistent with its own contract, but the audit
parity is worth adding when the component is next touched.

## What this establishes

- All lifecycle claims verified against a live deployment, not just the
  in-process suite: 25 tests (was 24; +1 regression).

## What this does not establish

- Business value of tiered authority: still unverified, still unquoted —
  the registry's note citing the source kit's AMBER roadmap stands.
- Overhead baseline: not measured for the gate (same paired method
  available when it matters).
- Multi-replica state: agent state is process-local, as designed for a
  quickstart.
