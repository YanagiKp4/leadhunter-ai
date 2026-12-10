"""Lead storage (mini CRM): saved prospects, their latest score and their sales status."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar, Protocol, runtime_checkable

from app.integrations.supabase_rest import SupabaseRest
from app.repositories.errors import RepositoryNotFoundError
from app.schemas.audit import WebAuditResult
from app.schemas.enrichment import LeadEnrichment, SalesBrief
from app.schemas.lead import LEAD_STATUS_LABELS, Lead, LeadUpdate
from app.schemas.prospect import Prospect

PROSPECT_COLUMNS = (
    "external_id", "name", "category", "address", "district",
    "latitude", "longitude", "phone", "email", "website",
)


SCORING_VERSION = "rules-v1"
ENRICHMENT_SOURCE = "lead_enrichment"
SALES_BRIEF_SOURCE = "ai_sales_brief"


@dataclass(frozen=True, slots=True)
class AccessContext:
    tenant_id: str
    access_token: str | None = None


@runtime_checkable
class LeadRepository(Protocol):
    storage: str

    async def save(self, ctx: AccessContext, prospects: list[Prospect]) -> int:
        ...

    async def list(
        self,
        ctx: AccessContext,
        *,
        status: str | None = None,
        district: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Lead]:
        ...

    async def update(self, ctx: AccessContext, external_id: str, changes: LeadUpdate) -> Lead:
        ...

    async def get(self, ctx: AccessContext, external_id: str) -> Lead | None:
        ...

    async def save_audit(self, ctx: AccessContext, external_id: str, audit: WebAuditResult) -> Lead:
        ...

    async def save_enrichment(self, ctx: AccessContext, external_id: str, enrichment: LeadEnrichment) -> Lead:
        ...

    async def save_sales_brief(self, ctx: AccessContext, external_id: str, brief: SalesBrief) -> Lead:
        ...


def _lead_from_prospect(prospect: Prospect) -> Lead:
    return Lead(
        **{column: getattr(prospect, column) for column in PROSPECT_COLUMNS},
        potential_score=prospect.potential_score,
        data_confidence_score=prospect.data_confidence_score,
        recommended_services=list(prospect.recommended_services),
        opportunity_summary=prospect.opportunity_summary,
        lead_status_updated_at=datetime.now(UTC),
    )


def _with_label(lead: Lead) -> Lead:
    return lead.model_copy(update={"lead_status_label": LEAD_STATUS_LABELS[lead.lead_status]})


class InMemoryLeadRepository:
    """Development fallback when Supabase is not configured. Data is lost on restart."""

    storage = "memory"

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Lead] = {}

    async def save(self, ctx: AccessContext, prospects: list[Prospect]) -> int:
        for prospect in prospects:
            key = (ctx.tenant_id, prospect.external_id)
            fresh = _lead_from_prospect(prospect)
            existing = self._items.get(key)
            if existing is not None:
                fresh = fresh.model_copy(update={
                    "lead_status": existing.lead_status,
                    "lead_notes": existing.lead_notes,
                    "lead_status_updated_at": existing.lead_status_updated_at,
                    "last_audit": existing.last_audit,
                    "enrichment": existing.enrichment,
                    "sales_brief": existing.sales_brief,
                })
            self._items[key] = _with_label(fresh)
        return len(prospects)

    async def list(self, ctx, *, status=None, district=None, limit=50, offset=0) -> list[Lead]:
        leads = [
            lead for (tenant, _), lead in self._items.items()
            if tenant == ctx.tenant_id
            and (status is None or lead.lead_status == status)
            and (district is None or lead.district == district)
        ]
        leads.sort(key=lambda lead: lead.lead_status_updated_at or datetime.min.replace(tzinfo=UTC), reverse=True)
        return leads[offset:offset + limit]

    async def update(self, ctx: AccessContext, external_id: str, changes: LeadUpdate) -> Lead:
        key = (ctx.tenant_id, external_id)
        lead = self._items.get(key)
        if lead is None:
            raise RepositoryNotFoundError("lead not found")
        update: dict = {}
        if changes.lead_status is not None and changes.lead_status != lead.lead_status:
            update["lead_status"] = changes.lead_status
            update["lead_status_updated_at"] = datetime.now(UTC)
        if "lead_notes" in changes.model_fields_set:
            update["lead_notes"] = changes.lead_notes
        self._items[key] = _with_label(lead.model_copy(update=update))
        return self._items[key]


    async def get(self, ctx: AccessContext, external_id: str) -> Lead | None:
        return self._items.get((ctx.tenant_id, external_id))

    async def save_audit(self, ctx: AccessContext, external_id: str, audit: WebAuditResult) -> Lead:
        key = (ctx.tenant_id, external_id)
        if key not in self._items:
            raise RepositoryNotFoundError("lead not found")
        self._items[key] = self._items[key].model_copy(update={"last_audit": audit})
        return self._items[key]

    async def save_enrichment(self, ctx: AccessContext, external_id: str, enrichment: LeadEnrichment) -> Lead:
        return self._set(ctx, external_id, enrichment=enrichment)

    async def save_sales_brief(self, ctx: AccessContext, external_id: str, brief: SalesBrief) -> Lead:
        return self._set(ctx, external_id, sales_brief=brief)

    def _set(self, ctx: AccessContext, external_id: str, **update) -> Lead:
        key = (ctx.tenant_id, external_id)
        if key not in self._items:
            raise RepositoryNotFoundError("lead not found")
        self._items[key] = self._items[key].model_copy(update=update)
        return self._items[key]


class SupabaseLeadRepository:
    """Stores leads in Supabase through PostgREST with the user's own token (RLS enforced)."""

    storage = "supabase"
    _SELECT = (
        ",".join((*PROSPECT_COLUMNS, "lead_status", "lead_notes", "lead_status_updated_at"))
        + ",prospect_scores(potential_score,data_confidence_score,recommended_services,"
        "opportunity_summary,evaluated_at),digital_audits(findings,checked_at),"
        "prospect_sources(metadata,observed_at),research_observations(metadata,observed_at)"
    )
    _EMBED_ORDER: ClassVar[dict[str, str]] = {
        "prospect_scores.order": "evaluated_at.desc",
        "prospect_scores.limit": "1",
        "digital_audits.order": "checked_at.desc",
        "digital_audits.limit": "1",
        "prospect_sources.source_name": f"eq.{ENRICHMENT_SOURCE}",
        "prospect_sources.order": "observed_at.desc",
        "prospect_sources.limit": "1",
        "research_observations.source_name": f"eq.{SALES_BRIEF_SOURCE}",
        "research_observations.order": "observed_at.desc",
        "research_observations.limit": "1",
    }

    def __init__(self, client: SupabaseRest) -> None:
        self._client = client

    async def save(self, ctx: AccessContext, prospects: list[Prospect]) -> int:
        rows = [
            {"tenant_id": ctx.tenant_id, **{column: getattr(prospect, column) for column in PROSPECT_COLUMNS}}
            for prospect in prospects
        ]
        stored = await self._client.rest(
            "POST", "prospects",
            access_token=ctx.access_token,
            params={"on_conflict": "tenant_id,external_id", "select": "id,external_id"},
            json=rows,
            prefer="resolution=merge-duplicates,return=representation",
        ) or []
        ids = {row["external_id"]: row["id"] for row in stored}
        scores = [
            {
                "tenant_id": ctx.tenant_id,
                "prospect_id": ids[prospect.external_id],
                "potential_score": prospect.potential_score,
                "data_confidence_score": prospect.data_confidence_score,
                "recommended_services": list(prospect.recommended_services),
                "opportunity_summary": prospect.opportunity_summary,
                "scoring_version": SCORING_VERSION,
            }
            for prospect in prospects
            if prospect.external_id in ids
        ]
        if scores:
            await self._client.rest(
                "POST", "prospect_scores",
                access_token=ctx.access_token, json=scores, prefer="return=minimal",
            )
        return len(ids)

    async def list(self, ctx, *, status=None, district=None, limit=50, offset=0) -> list[Lead]:
        params = {
            "select": self._SELECT,
            "tenant_id": f"eq.{ctx.tenant_id}",
            "order": "lead_status_updated_at.desc",
            **self._EMBED_ORDER,
            "limit": str(limit),
            "offset": str(offset),
        }
        if status:
            params["lead_status"] = f"eq.{status}"
        if district:
            params["district"] = f"eq.{district}"
        rows = await self._client.rest("GET", "prospects", access_token=ctx.access_token, params=params) or []
        return [self._to_lead(row) for row in rows]

    async def update(self, ctx: AccessContext, external_id: str, changes: LeadUpdate) -> Lead:
        body = changes.model_dump(exclude_unset=True)
        body = {key: value for key, value in body.items() if key != "lead_status" or value is not None}
        rows = await self._client.rest(
            "PATCH", "prospects",
            access_token=ctx.access_token,
            params={
                "tenant_id": f"eq.{ctx.tenant_id}",
                "external_id": f"eq.{external_id}",
                "select": self._SELECT,
                **self._EMBED_ORDER,
            },
            json=body,
            prefer="return=representation",
        ) or []
        if not rows:
            raise RepositoryNotFoundError("lead not found or not writable")
        return self._to_lead(rows[0])

    async def get(self, ctx: AccessContext, external_id: str) -> Lead | None:
        rows = await self._client.rest(
            "GET", "prospects",
            access_token=ctx.access_token,
            params={
                "select": self._SELECT,
                "tenant_id": f"eq.{ctx.tenant_id}",
                "external_id": f"eq.{external_id}",
                **self._EMBED_ORDER,
            },
        ) or []
        return self._to_lead(rows[0]) if rows else None

    async def _prospect_id(self, ctx: AccessContext, external_id: str) -> str:
        rows = await self._client.rest(
            "GET", "prospects",
            access_token=ctx.access_token,
            params={"select": "id", "tenant_id": f"eq.{ctx.tenant_id}", "external_id": f"eq.{external_id}"},
        ) or []
        if not rows:
            raise RepositoryNotFoundError("lead not found")
        return rows[0]["id"]

    async def _reload(self, ctx: AccessContext, external_id: str) -> Lead:
        lead = await self.get(ctx, external_id)
        if lead is None:
            raise RepositoryNotFoundError("lead not found")
        return lead

    async def save_enrichment(self, ctx: AccessContext, external_id: str, enrichment: LeadEnrichment) -> Lead:
        prospect_id = await self._prospect_id(ctx, external_id)
        place = enrichment.place
        await self._client.rest(
            "POST", "prospect_sources",
            access_token=ctx.access_token,
            json={
                "tenant_id": ctx.tenant_id,
                "prospect_id": prospect_id,
                "source_name": ENRICHMENT_SOURCE,
                "source_url": (place.google_maps_url if place else None) or enrichment.website,
                "external_source_id": place.place_id if place else None,
                "observed_at": enrichment.enriched_at.isoformat(),
                "metadata": enrichment.model_dump(mode="json"),
            },
            prefer="return=minimal",
        )
        return await self._reload(ctx, external_id)

    async def save_sales_brief(self, ctx: AccessContext, external_id: str, brief: SalesBrief) -> Lead:
        prospect_id = await self._prospect_id(ctx, external_id)
        await self._client.rest(
            "POST", "research_observations",
            access_token=ctx.access_token,
            json={
                "tenant_id": ctx.tenant_id,
                "prospect_id": prospect_id,
                "source_name": SALES_BRIEF_SOURCE,
                "finding": brief.business_summary,
                "observed_at": brief.created_at.isoformat(),
                "metadata": brief.model_dump(mode="json"),
            },
            prefer="return=minimal",
        )
        return await self._reload(ctx, external_id)

    async def save_audit(self, ctx: AccessContext, external_id: str, audit: WebAuditResult) -> Lead:
        prospect_id = await self._prospect_id(ctx, external_id)
        await self._client.rest(
            "POST", "digital_audits",
            access_token=ctx.access_token,
            json={
                "tenant_id": ctx.tenant_id,
                "prospect_id": prospect_id,
                "website": audit.website,
                "findings": audit.model_dump(mode="json"),
                "checked_at": audit.checked_at.isoformat(),
                "auditor_version": audit.auditor_version,
            },
            prefer="return=minimal",
        )
        return await self._reload(ctx, external_id)

    @staticmethod
    def _to_lead(row: dict) -> Lead:
        scores = row.pop("prospect_scores", None) or []
        audits = row.pop("digital_audits", None) or []
        enrichment = _latest_model(row.pop("prospect_sources", None), LeadEnrichment)
        brief = _latest_model(row.pop("research_observations", None), SalesBrief)
        latest = scores[0] if scores else {}
        last_audit = None
        if audits and isinstance(audits[0].get("findings"), dict):
            try:
                last_audit = WebAuditResult(**audits[0]["findings"])
            except ValueError:
                last_audit = None
        lead = Lead(
            **{key: value for key, value in row.items() if key in Lead.model_fields},
            potential_score=latest.get("potential_score"),
            data_confidence_score=latest.get("data_confidence_score"),
            recommended_services=latest.get("recommended_services") or [],
            opportunity_summary=latest.get("opportunity_summary"),
            last_audit=last_audit,
            enrichment=enrichment,
            sales_brief=brief,
        )
        return _with_label(lead)


def _latest_model(rows: list | None, model):
    """Parse the newest embedded row's metadata; stored data that no longer parses is ignored."""
    if not rows or not isinstance(rows[0].get("metadata"), dict):
        return None
    try:
        return model(**rows[0]["metadata"])
    except ValueError:
        return None
