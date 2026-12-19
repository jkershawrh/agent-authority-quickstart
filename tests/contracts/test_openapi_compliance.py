"""Contract test stub — implement against contracts/openapi/agent-authority-quickstart.yaml."""

from pathlib import Path

import yaml

CONTRACT = (
    Path(__file__).resolve().parents[2]
    / "contracts" / "openapi" / "agent-authority-quickstart.yaml"
)


def test_openapi_loads():
    with open(CONTRACT) as handle:
        contract = yaml.safe_load(handle)
    assert contract["openapi"].startswith("3.")


def test_contract_declares_refusal_shape():
    with open(CONTRACT) as handle:
        contract = yaml.safe_load(handle)
    responses = contract["paths"]["/api/v1/actions"]["post"]["responses"]
    assert "403" in responses, "the contract must declare the refusal shape"
    assert "ceiling" in responses["403"]["description"].lower()
