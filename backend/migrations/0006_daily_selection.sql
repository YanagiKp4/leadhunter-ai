begin;

-- The daily task (app/daily.py, backend key) saves its businesses in "Mis leads" and skips the ones
-- the owner already moved to another status. It adds no table and changes no row.
-- It cannot read notes, change a status or notes, or delete anything.
-- Updating an existing lead also needs SELECT on every column it refreshes.
grant
    select (id, lead_status,
        tenant_id, external_id, name, category, address, district, latitude, longitude, phone, email, website),
    insert (tenant_id, external_id, name, category, address, district, latitude, longitude, phone, email, website),
    update (tenant_id, external_id, name, category, address, district, latitude, longitude, phone, email, website)
    on public.prospects to service_role;
grant insert (tenant_id, prospect_id, potential_score, data_confidence_score, recommended_services,
    opportunity_summary, scoring_version) on public.prospect_scores to service_role;

commit;
