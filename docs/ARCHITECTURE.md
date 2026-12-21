# Agent Authority — Architecture

Agent traffic enters an authority gate. The gate checks the agent's earned ceiling, refuses anything above it, and journals every decision with the authority snapshot that produced it. Verified outcomes raise the tier; unverified outcomes demote immediately. High-tier promotion waits for a human.

```mermaid
flowchart LR
    Agent --> Gate
    Agent --> Outcomes

    subgraph Gate["Authority Gate"]
        Policy["authority.yaml<br/>5 tiers, ceilings,<br/>thresholds, HITL mode"]
        Check["Ceiling check<br/>cost vs ceiling<br/>200 allowed / 403 refused"]
        Journal["Journal<br/>authorize, promote,<br/>demote, ratify + snapshot"]
    end

    Gate --> Action["Downstream platform<br/>action or refusal"]

    Outcomes --> Gate
    Check --> Journal

    classDef agent fill:#EEF2FF,stroke:#4F46E5;
    classDef gate fill:#1E1B4B,stroke:#1E2761,color:#fff;
    class Agent agent;
    class Gate gate
```

Re-export the image committed at `docs/images/architecture.svg`:

```bash
npx --yes @mermaid-js/mermaid-cli -i docs/ARCHITECTURE.md -o docs/images/architecture.svg
# or extract the block above to /tmp/mermaid.mmd and render:
# npx @mermaid-js/mermaid-cli -i /tmp/mermaid.mmd -o docs/images/architecture.svg
```

No secret store is required to render — `mermaid-cli` is sufficient. See `docs/images/README.md` for re-export hygiene.

## Honesty rules (the contract this diagram encodes)

Every rule is tested:

* **Refuse** — cost > ceiling → `403 refused` with the tier snapshot that blocked it — `tests/unit/test_authority.py`
* **Earn** — verified outcomes accumulate; reaching a tier's threshold promotes (to T3+ only after human ratification in `HITL_HIGH_TIER`) — `tests/unit/test_authority.py`
* **Revoke** — one unverified outcome → immediate demotion + record reset, in every mode, no human required (safety asymmetry) — `tests/unit/test_authority.py`
* **Journal** — every authorize, promotion, demotion, and ratification is append-only with its authority snapshot; tampering with live state does not rewrite journaled refusals — `tests/unit/test_authority.py`
* **Five ordered tiers** — T0 probation (ceiling 0) → T4 principal (ceiling 1000), contiguous thresholds — `tests/unit/test_authority.py`
