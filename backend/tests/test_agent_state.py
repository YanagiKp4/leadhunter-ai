from datetime import UTC, datetime

import pytest

from app.agents.graph import prospect_graph
from app.agents.state import AgentState, create_initial_state, validate_state
from app.domain.prospects.normalization import normalize_discovery_record


def source_record() -> dict:
    return {
        "external_id": "fake:state:1",
        "name": "Negocio State",
        "category": "shop",
        "address": "Av. State 1",
        "latitude": -12.05,
        "longitude": -77.04,
        "phone": "+51000000000",
        "email": None,
        "website": None,
        "source_url": "https://example.test/state/1",
    }


def test_initial_state_has_empty_future_stages_and_no_tenant_assignment():
    state = create_initial_state(
        "run-001",
        input_requirements={"district": "Los Olivos", "category": "shop", "limit": 10},
    )

    assert state["run_id"] == "run-001"
    assert state["tenant_id"] is None
    assert state["raw_sources"] == []
    assert state["normalized_prospect"] is None
    assert state["research_observations"] == []
    assert state["quote"] is None
    assert state["outreach_draft"] is None
    assert state["approval_status"] == "pending"
    assert state["status"] == "pending"
    validate_state(state)


def test_state_validates_run_and_workflow_values():
    with pytest.raises(ValueError, match="run_id"):
        create_initial_state(" ")

    state: AgentState = create_initial_state("run-002", tenant_id=None)
    state["status"] = "waiting_approval"
    state["approval_status"] = "pending"
    state["errors"] = [{
        "agent": "pricing",
        "code": "missing_requirements",
        "message": "Requirements pending",
        "retryable": False,
    }]
    validate_state(state)

    state["status"] = "unknown"  # type: ignore[typeddict-item]
    with pytest.raises(ValueError, match="workflow status"):
        validate_state(state)


def test_state_supports_partial_updates_without_global_mutable_state():
    first = create_initial_state("run-003")
    second = create_initial_state("run-004")
    first["pending_questions"].append("Confirm website ownership")
    first["status"] = "running"

    assert first["pending_questions"] == ["Confirm website ownership"]
    assert second["pending_questions"] == []
    assert second["status"] == "pending"


def test_graph_accepts_shared_state_and_preserves_deterministic_scoring():
    observed_at = datetime(2026, 1, 1, tzinfo=UTC)
    normalized = normalize_discovery_record(source_record(), "Los Olivos", observed_at=observed_at)
    state = create_initial_state("run-005")
    state["raw_prospects"] = [source_record()]
    state["prospects"] = [normalized]
    state["status"] = "running"

    result = prospect_graph.invoke(state)

    assert result["status"] == "scored"
    assert result["prospects"][0].evaluation.potential_score == 85
    assert result["prospects"][0].evaluation.data_confidence_score == 100
