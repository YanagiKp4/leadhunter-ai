from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from app.agents.state import AgentState, ApprovalStatus, WorkflowStatus
from app.domain.prospects.entities import Prospect


@dataclass(frozen=True, slots=True)
class WorkflowRunRecord:
    run_id: str
    tenant_id: str
    state: AgentState
    status: WorkflowStatus
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class OutreachDraftRecord:
    draft_id: str
    tenant_id: str
    prospect_id: str
    subject: str
    body: str
    channel: Literal["telegram", "email", "whatsapp", "other"]
    approval_status: ApprovalStatus
    created_at: datetime
    updated_at: datetime


@runtime_checkable
class ProspectRepository(Protocol):
    async def create(self, tenant_id: str, prospect: Prospect) -> Prospect:
        ...

    async def get_by_id(self, tenant_id: str, external_id: str) -> Prospect | None:
        ...

    async def update(self, tenant_id: str, prospect: Prospect) -> Prospect:
        ...

    async def list(self, tenant_id: str, *, limit: int = 100, offset: int = 0) -> list[Prospect]:
        ...

    async def exists(self, tenant_id: str, external_id: str) -> bool:
        ...


@runtime_checkable
class WorkflowRunRepository(Protocol):
    async def create(self, record: WorkflowRunRecord) -> WorkflowRunRecord:
        ...

    async def get_by_id(self, tenant_id: str, run_id: str) -> WorkflowRunRecord | None:
        ...

    async def update(self, record: WorkflowRunRecord) -> WorkflowRunRecord:
        ...

    async def list(self, tenant_id: str, *, limit: int = 100, offset: int = 0) -> list[WorkflowRunRecord]:
        ...

    async def exists(self, tenant_id: str, run_id: str) -> bool:
        ...


@runtime_checkable
class OutreachDraftRepository(Protocol):
    async def create(self, record: OutreachDraftRecord) -> OutreachDraftRecord:
        ...

    async def get_by_id(self, tenant_id: str, draft_id: str) -> OutreachDraftRecord | None:
        ...

    async def update(self, record: OutreachDraftRecord) -> OutreachDraftRecord:
        ...

    async def list(self, tenant_id: str, *, limit: int = 100, offset: int = 0) -> list[OutreachDraftRecord]:
        ...

    async def exists(self, tenant_id: str, draft_id: str) -> bool:
        ...
