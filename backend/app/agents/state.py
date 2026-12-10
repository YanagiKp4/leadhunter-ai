from datetime import datetime
from typing import Literal, Protocol, TypedDict

from app.domain.prospects.entities import Prospect
from app.domain.prospects.value_objects import ConfidenceEvaluation
from app.services.discovery import DiscoveryRecord

WorkflowStatus = Literal[
    "pending",
    "running",
    "waiting_approval",
    "completed",
    "failed",
]
ApprovalStatus = Literal["pending", "approved", "rejected", "not_required"]


class InputRequirements(TypedDict, total=False):
    district: str
    category: str
    limit: int


class ResearchObservation(TypedDict, total=False):
    source_name: str
    source_url: str | None
    finding: str
    observed_at: datetime


class DigitalAudit(TypedDict, total=False):
    website: str | None
    findings: list[str]
    checked_at: datetime


class Strategy(TypedDict, total=False):
    recommended_services: list[str]
    rationale: str
    pending_questions: list[str]


class Quote(TypedDict, total=False):
    currency: Literal["PEN"]
    minimum_price: float
    recommended_price: float
    premium_price: float
    assumptions: list[str]


class OutreachDraft(TypedDict, total=False):
    subject: str
    body: str
    channel: Literal["telegram", "email", "whatsapp", "other"]


class AgentError(TypedDict, total=False):
    agent: str
    code: str
    message: str
    retryable: bool


class ScoredProspect(TypedDict, total=False):
    external_id: str
    name: str
    category: str | None
    address: str | None
    district: str
    latitude: float | None
    longitude: float | None
    phone: str | None
    email: str | None
    website: str | None
    potential_score: int
    data_confidence_score: int
    recommended_services: list[str]
    opportunity_summary: str
    source_url: str | None


class AgentState(TypedDict, total=False):
    """Shared LangGraph state and its intentionally empty future stages."""

    run_id: str
    tenant_id: str | None
    prospect_id: str | None
    input_requirements: InputRequirements
    raw_sources: list[DiscoveryRecord]
    normalized_prospect: Prospect | None
    research_observations: list[ResearchObservation]
    digital_audit: DigitalAudit | None
    score: int | None
    confidence: ConfidenceEvaluation | None
    strategy: Strategy | None
    quote: Quote | None
    outreach_draft: OutreachDraft | None
    pending_questions: list[str]
    approval_status: ApprovalStatus
    errors: list[AgentError]
    status: WorkflowStatus
    ai_enriched_count: int

    # Transitional keys kept for the current batch scoring invocation.
    raw_prospects: list[DiscoveryRecord]
    prospects: list[Prospect] | list[ScoredProspect]


class AgentNode(Protocol):
    """Contract for future nodes: return only the state fields they update."""

    def __call__(self, state: AgentState) -> AgentState:
        ...


def create_initial_state(
    run_id: str,
    *,
    tenant_id: str | None = None,
    input_requirements: InputRequirements | None = None,
) -> AgentState:
    if not run_id.strip():
        raise ValueError("run_id cannot be empty")
    if tenant_id is not None and not tenant_id.strip():
        raise ValueError("tenant_id cannot be empty")

    return {
        "run_id": run_id,
        "tenant_id": tenant_id,
        "prospect_id": None,
        "input_requirements": input_requirements or {},
        "raw_sources": [],
        "normalized_prospect": None,
        "research_observations": [],
        "digital_audit": None,
        "score": None,
        "confidence": None,
        "strategy": None,
        "quote": None,
        "outreach_draft": None,
        "pending_questions": [],
        "approval_status": "pending",
        "errors": [],
        "status": "pending",
        "raw_prospects": [],
        "prospects": [],
    }


def validate_state(state: AgentState) -> None:
    run_id = state.get("run_id")
    if run_id is not None and not run_id.strip():
        raise ValueError("run_id cannot be empty")
    tenant_id = state.get("tenant_id")
    if tenant_id is not None and not tenant_id.strip():
        raise ValueError("tenant_id cannot be empty")
    if state.get("status") not in {None, "pending", "running", "waiting_approval", "completed", "failed"}:
        raise ValueError("invalid workflow status")
    if state.get("approval_status") not in {None, "pending", "approved", "rejected", "not_required"}:
        raise ValueError("invalid approval status")
