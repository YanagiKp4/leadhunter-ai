from copy import deepcopy

from app.domain.prospects.entities import Prospect
from app.repositories.contracts import (
    OutreachDraftRecord,
    WorkflowRunRecord,
)
from app.repositories.errors import (
    RepositoryConflictError,
    RepositoryNotFoundError,
    RepositoryValidationError,
)


def _require_identifier(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RepositoryValidationError(f"{field} cannot be empty")
    return value


def _validate_page(limit: int, offset: int) -> None:
    if limit < 0 or offset < 0:
        raise RepositoryValidationError("limit and offset cannot be negative")


class InMemoryProspectRepository:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Prospect] = {}

    async def create(self, tenant_id: str, prospect: Prospect) -> Prospect:
        tenant_id = _require_identifier(tenant_id, "tenant_id")
        key = (tenant_id, prospect.external_id)
        if key in self._items:
            raise RepositoryConflictError("prospect already exists")
        self._items[key] = prospect
        return prospect

    async def get_by_id(self, tenant_id: str, external_id: str) -> Prospect | None:
        key = (_require_identifier(tenant_id, "tenant_id"), _require_identifier(external_id, "external_id"))
        return self._items.get(key)

    async def update(self, tenant_id: str, prospect: Prospect) -> Prospect:
        key = (_require_identifier(tenant_id, "tenant_id"), prospect.external_id)
        if key not in self._items:
            raise RepositoryNotFoundError("prospect not found")
        self._items[key] = prospect
        return prospect

    async def list(self, tenant_id: str, *, limit: int = 100, offset: int = 0) -> list[Prospect]:
        tenant_id = _require_identifier(tenant_id, "tenant_id")
        _validate_page(limit, offset)
        items = [prospect for (item_tenant, _), prospect in self._items.items() if item_tenant == tenant_id]
        return items[offset:offset + limit]

    async def exists(self, tenant_id: str, external_id: str) -> bool:
        return await self.get_by_id(tenant_id, external_id) is not None


class InMemoryWorkflowRunRepository:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], WorkflowRunRecord] = {}

    async def create(self, record: WorkflowRunRecord) -> WorkflowRunRecord:
        key = self._key(record.tenant_id, record.run_id)
        self._validate_state(record)
        if key in self._items:
            raise RepositoryConflictError("workflow run already exists")
        stored = self._copy(record)
        self._items[key] = stored
        return self._copy(stored)

    async def get_by_id(self, tenant_id: str, run_id: str) -> WorkflowRunRecord | None:
        record = self._items.get(self._key(tenant_id, run_id))
        return self._copy(record) if record else None

    async def update(self, record: WorkflowRunRecord) -> WorkflowRunRecord:
        key = self._key(record.tenant_id, record.run_id)
        self._validate_state(record)
        if key not in self._items:
            raise RepositoryNotFoundError("workflow run not found")
        stored = self._copy(record)
        self._items[key] = stored
        return self._copy(stored)

    async def list(self, tenant_id: str, *, limit: int = 100, offset: int = 0) -> list[WorkflowRunRecord]:
        tenant_id = _require_identifier(tenant_id, "tenant_id")
        _validate_page(limit, offset)
        items = [record for (item_tenant, _), record in self._items.items() if item_tenant == tenant_id]
        return [self._copy(record) for record in items[offset:offset + limit]]

    async def exists(self, tenant_id: str, run_id: str) -> bool:
        return await self.get_by_id(tenant_id, run_id) is not None

    @staticmethod
    def _key(tenant_id: str, run_id: str) -> tuple[str, str]:
        return (_require_identifier(tenant_id, "tenant_id"), _require_identifier(run_id, "run_id"))

    @staticmethod
    def _validate_state(record: WorkflowRunRecord) -> None:
        state_run_id = record.state.get("run_id")
        if state_run_id is not None and state_run_id != record.run_id:
            raise RepositoryValidationError("workflow state run_id does not match record")
        state_tenant_id = record.state.get("tenant_id")
        if state_tenant_id is not None and state_tenant_id != record.tenant_id:
            raise RepositoryValidationError("workflow state tenant_id does not match record")

    @staticmethod
    def _copy(record: WorkflowRunRecord | None) -> WorkflowRunRecord | None:
        return deepcopy(record) if record else None


class InMemoryOutreachDraftRepository:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], OutreachDraftRecord] = {}

    async def create(self, record: OutreachDraftRecord) -> OutreachDraftRecord:
        key = self._key(record.tenant_id, record.draft_id)
        if key in self._items:
            raise RepositoryConflictError("outreach draft already exists")
        self._items[key] = record
        return record

    async def get_by_id(self, tenant_id: str, draft_id: str) -> OutreachDraftRecord | None:
        return self._items.get(self._key(tenant_id, draft_id))

    async def update(self, record: OutreachDraftRecord) -> OutreachDraftRecord:
        key = self._key(record.tenant_id, record.draft_id)
        if key not in self._items:
            raise RepositoryNotFoundError("outreach draft not found")
        self._items[key] = record
        return record

    async def list(self, tenant_id: str, *, limit: int = 100, offset: int = 0) -> list[OutreachDraftRecord]:
        tenant_id = _require_identifier(tenant_id, "tenant_id")
        _validate_page(limit, offset)
        items = [draft for (item_tenant, _), draft in self._items.items() if item_tenant == tenant_id]
        return items[offset:offset + limit]

    async def exists(self, tenant_id: str, draft_id: str) -> bool:
        return await self.get_by_id(tenant_id, draft_id) is not None

    @staticmethod
    def _key(tenant_id: str, draft_id: str) -> tuple[str, str]:
        return (_require_identifier(tenant_id, "tenant_id"), _require_identifier(draft_id, "draft_id"))
