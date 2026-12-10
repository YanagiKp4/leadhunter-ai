import asyncio
import inspect
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.agents.state import create_initial_state
from app.domain.prospects.normalization import normalize_discovery_record
from app.repositories.contracts import (
    OutreachDraftRecord,
    OutreachDraftRepository,
    ProspectRepository,
    WorkflowRunRecord,
    WorkflowRunRepository,
)
from app.repositories.errors import (
    RepositoryConflictError,
    RepositoryNotFoundError,
    RepositoryValidationError,
)
from app.repositories.in_memory import (
    InMemoryOutreachDraftRepository,
    InMemoryProspectRepository,
    InMemoryWorkflowRunRepository,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def prospect(name: str = "Negocio Repo"):
    return normalize_discovery_record({
        "external_id": "repo:1",
        "name": name,
        "category": "shop",
        "address": "Av. Repo 1",
        "latitude": -12.05,
        "longitude": -77.04,
        "phone": "+51000000000",
        "email": None,
        "website": None,
        "source_url": "https://example.test/repo/1",
    }, "Los Olivos", observed_at=NOW)


def run(coroutine):
    return asyncio.run(coroutine)


def test_repository_implementations_satisfy_async_protocols():
    assert isinstance(InMemoryProspectRepository(), ProspectRepository)
    assert isinstance(InMemoryWorkflowRunRepository(), WorkflowRunRepository)
    assert isinstance(InMemoryOutreachDraftRepository(), OutreachDraftRepository)
    assert inspect.iscoroutinefunction(InMemoryProspectRepository.create)
    assert inspect.iscoroutinefunction(InMemoryWorkflowRunRepository.get_by_id)
    assert inspect.iscoroutinefunction(InMemoryOutreachDraftRepository.update)


def test_prospect_repository_create_get_update_exists_and_list():
    repository = InMemoryProspectRepository()
    original = prospect()

    assert run(repository.create("tenant-a", original)) == original
    assert run(repository.exists("tenant-a", "repo:1")) is True
    assert run(repository.get_by_id("tenant-a", "repo:1")) == original

    updated = replace(original, name="Negocio Actualizado")
    assert run(repository.update("tenant-a", updated)) == updated
    assert run(repository.list("tenant-a")) == [updated]


def test_prospect_repository_isolates_tenants_and_instances():
    first = InMemoryProspectRepository()
    second = InMemoryProspectRepository()
    item = prospect()

    run(first.create("tenant-a", item))
    run(first.create("tenant-b", item))

    assert run(first.get_by_id("tenant-a", "repo:1")) == item
    assert run(first.list("tenant-b")) == [item]
    assert run(first.list("tenant-c")) == []
    assert run(second.get_by_id("tenant-a", "repo:1")) is None


def test_prospect_repository_reports_conflicts_missing_items_and_invalid_tenant():
    repository = InMemoryProspectRepository()
    item = prospect()

    run(repository.create("tenant-a", item))
    with pytest.raises(RepositoryConflictError):
        run(repository.create("tenant-a", item))
    with pytest.raises(RepositoryNotFoundError):
        run(repository.update("tenant-a", replace(item, external_id="not-stored")))
    with pytest.raises(RepositoryValidationError):
        run(repository.list(""))


def workflow(tenant_id: str = "tenant-a", run_id: str = "run-1") -> WorkflowRunRecord:
    return WorkflowRunRecord(
        run_id=run_id,
        tenant_id=tenant_id,
        state=create_initial_state(run_id, tenant_id=tenant_id),
        status="pending",
        created_at=NOW,
        updated_at=NOW,
    )


def test_workflow_repository_persists_state_and_returns_copies():
    repository = InMemoryWorkflowRunRepository()
    record = workflow()

    run(repository.create(record))
    loaded = run(repository.get_by_id("tenant-a", "run-1"))
    assert loaded == record
    assert loaded is not record

    loaded.state["pending_questions"].append("Confirm scope")
    reread = run(repository.get_by_id("tenant-a", "run-1"))
    assert reread.state["pending_questions"] == []

    updated = replace(record, status="running", updated_at=datetime(2026, 1, 2, tzinfo=UTC))
    assert run(repository.update(updated)).status == "running"
    assert run(repository.exists("tenant-a", "run-1")) is True
    assert run(repository.list("tenant-b")) == []


def test_workflow_repository_requires_matching_tenant_and_run_state():
    repository = InMemoryWorkflowRunRepository()
    mismatched_state = create_initial_state("different-run", tenant_id="tenant-a")
    record = WorkflowRunRecord("run-1", "tenant-a", mismatched_state, "pending", NOW, NOW)

    with pytest.raises(RepositoryValidationError):
        run(repository.create(record))
    with pytest.raises(RepositoryValidationError):
        run(repository.create(WorkflowRunRecord(
            "run-2", "tenant-b", create_initial_state("run-2", tenant_id="tenant-a"), "pending", NOW, NOW
        )))


def test_outreach_repository_supports_human_approval_lifecycle():
    repository = InMemoryOutreachDraftRepository()
    draft = OutreachDraftRecord(
        draft_id="draft-1",
        tenant_id="tenant-a",
        prospect_id="repo:1",
        subject="Propuesta",
        body="Borrador sujeto a aprobación",
        channel="telegram",
        approval_status="pending",
        created_at=NOW,
        updated_at=NOW,
    )

    assert run(repository.create(draft)) == draft
    approved = replace(draft, approval_status="approved", updated_at=datetime(2026, 1, 2, tzinfo=UTC))
    assert run(repository.update(approved)).approval_status == "approved"
    assert run(repository.get_by_id("tenant-b", "draft-1")) is None
    with pytest.raises(RepositoryNotFoundError):
        run(repository.update(replace(draft, draft_id="missing")))
