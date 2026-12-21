from datetime import UTC, datetime, timedelta
from hashlib import sha256

from app.agents.graph import build_graph, prospect_graph
from app.core.config import settings
from app.domain.prospects.chains import (
    CHAIN_SCORE_PENALTY,
    classify,
    name_counts,
    possible_branches,
)
from app.domain.prospects.entities import Prospect as DomainProspect
from app.domain.prospects.normalization import (
    deduplicate_records,
    normalize_discovery_record,
)
from app.domain.prospects.scoring import score_prospect
from app.schemas.prospect import Prospect, SearchResponse, SourceEvidence
from app.services.discovery import DiscoveryProvider
from app.services.llm import LLMProvider


def _daily_order(external_id: str, now: datetime) -> str:
    """Order among equal scores that changes every day (Lima time) and is stable within the day."""
    day = (now - timedelta(hours=5)).date()
    return sha256(f"{day}:{external_id}".encode()).hexdigest()


async def run_prospect_pipeline(
    district: str,
    category: str,
    limit: int,
    provider: DiscoveryProvider,
    llm: LLMProvider | None = None,
    *,
    independent_only: bool = True,
) -> SearchResponse:
    # Read the whole district: chains are hidden and the best ones are chosen afterwards.
    raw = await provider.search(district=district, category=category, limit=settings.discovery_max_records)
    now = datetime.now(UTC)
    unique = deduplicate_records(raw)
    counts = name_counts(unique)
    verdicts = {item["external_id"]: classify(item, counts) for item in unique}
    branches = {item["external_id"]: possible_branches(item, counts) for item in unique}
    excluded = 0
    if independent_only:
        kept = [item for item in unique if not verdicts[item["external_id"]].is_chain]
        excluded = len(unique) - len(kept)
        unique = kept
    penalties = {
        external_id: CHAIN_SCORE_PENALTY if verdict.is_chain
        else CHAIN_SCORE_PENALTY // 2 if branches[external_id] else 0
        for external_id, verdict in verdicts.items()
    }

    def rank(item: DomainProspect) -> tuple[int, str]:
        score = score_prospect(item).evaluation.potential_score
        return -max(0, score - penalties[item.external_id]), _daily_order(item.external_id, now)

    normalized = sorted(
        (normalize_discovery_record(item, district, observed_at=now) for item in unique), key=rank,
    )[:limit]
    graph = prospect_graph if llm is None else build_graph(
        llm, max_ai_prospects=min(settings.llm_max_prospects, limit),
    )
    result = await graph.ainvoke({"prospects": normalized})
    prospects = []
    for item in result.get("prospects", [])[:limit]:
        if not isinstance(item, DomainProspect) or item.evaluation is None:
            raise ValueError("Scored domain prospect is required")
        verdict = verdicts.get(item.external_id)
        is_chain = bool(verdict and verdict.is_chain)
        score = item.evaluation.potential_score
        reasons = list(item.evaluation.potential_reasons)
        if is_chain:
            score = max(0, score - CHAIN_SCORE_PENALTY)
            reasons.insert(0, f"−{CHAIN_SCORE_PENALTY}: {verdict.reason} Ya suele tener equipo y web propios.")
        elif branches.get(item.external_id):
            score = max(0, score - CHAIN_SCORE_PENALTY // 2)
            reasons.insert(0, f"−{CHAIN_SCORE_PENALTY // 2}: el mismo nombre aparece en "
                              f"{branches[item.external_id]} locales; podría tener sucursales.")
        prospects.append(Prospect(
            external_id=item.external_id,
            name=item.name,
            category=item.category,
            address=item.location.address,
            district=item.location.district,
            latitude=item.location.latitude,
            longitude=item.location.longitude,
            phone=item.contact.phone,
            email=item.contact.email,
            website=item.digital_presence.website,
            potential_score=score,
            data_confidence_score=item.evaluation.data_confidence_score,
            recommended_services=list(item.evaluation.recommended_services),
            opportunity_summary=item.evaluation.opportunity_summary,
            score_reasons=reasons,
            is_chain=is_chain,
            chain_reason=verdict.reason if is_chain else None,
            missing_data=list(item.evaluation.confidence.missing_information),
            evidence=[
                SourceEvidence(
                    source_name=evidence.source_name,
                    source_url=evidence.source_url,
                    observed_at=evidence.observed_at,
                )
                for evidence in item.evidence
            ],
        ))
    response = SearchResponse(
        district=district, category=category, total_found=len(prospects), prospects=prospects,
        excluded_chains=excluded,
    )
    if prospects:
        response.source = prospects[0].evidence[0].source_name
    if excluded:
        response.notice += (
            f" Se ocultaron {excluded} cadenas, franquicias o empresas grandes (bancos, grifos,"
            " supermercados…); desactiva «Solo independientes» para verlas."
        )
    ai_count = result.get("ai_enriched_count", 0)
    if ai_count:
        response.notice += (
            f" Resumen y servicios de los {ai_count} prospectos con más potencial redactados con IA;"
            " verifícalos antes de usarlos."
        )
    return response
