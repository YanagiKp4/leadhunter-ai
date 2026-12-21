-- Behavior checks for 0006_daily_selection.sql. Run after 50 in the same database.
-- The block rolls back its own changes. All data is synthetic.

DO $$
DECLARE
    private_column text;
BEGIN
    FOREACH private_column IN ARRAY ARRAY['lead_status', 'lead_notes', 'lead_status_updated_at'] LOOP
        IF pg_catalog.has_column_privilege('service_role', 'public.prospects', private_column, 'INSERT, UPDATE') THEN
            RAISE EXCEPTION 'service_role must not write prospects.%', private_column;
        END IF;
    END LOOP;
    IF pg_catalog.has_column_privilege('service_role', 'public.prospects', 'lead_notes', 'SELECT')
       OR pg_catalog.has_table_privilege('service_role', 'public.prospects', 'DELETE, TRUNCATE')
       OR pg_catalog.has_any_column_privilege('service_role', 'public.prospect_scores', 'SELECT, UPDATE')
       OR pg_catalog.has_table_privilege('service_role', 'public.prospect_scores', 'DELETE, TRUNCATE')
       OR pg_catalog.has_any_column_privilege('anon', 'public.prospects', 'SELECT, INSERT, UPDATE') THEN
        RAISE EXCEPTION 'grants are wider than intended';
    END IF;
    RAISE NOTICE 'PASS: daily selection privileges';
END;
$$;

BEGIN;
INSERT INTO public.prospects (tenant_id, external_id, name, district, lead_status, lead_notes)
VALUES ('a0000000-0000-4000-8000-000000000001', 'daily:1', 'Antes', 'Comas', 'discarded', 'No quiso');
SET LOCAL ROLE service_role;
-- The same upsert PostgREST runs for SupabaseLeadRepository.save.
WITH saved AS (
    INSERT INTO public.prospects (tenant_id, external_id, name, district, phone)
    VALUES
        ('a0000000-0000-4000-8000-000000000001', 'daily:1', 'Después', 'Comas', '900000001'),
        ('a0000000-0000-4000-8000-000000000001', 'daily:2', 'Nuevo', 'Comas', '900000002')
    ON CONFLICT (tenant_id, external_id) DO UPDATE SET
        tenant_id = excluded.tenant_id, external_id = excluded.external_id,
        name = excluded.name, district = excluded.district, phone = excluded.phone
    RETURNING id, external_id
)
INSERT INTO public.prospect_scores (
    tenant_id, prospect_id, potential_score, data_confidence_score, recommended_services,
    opportunity_summary, scoring_version
) SELECT 'a0000000-0000-4000-8000-000000000001', id, 80, 80, '[]', 'x', 'rules-v1' FROM saved;
DO $$
BEGIN
    IF (SELECT array_agg(lead_status ORDER BY external_id) FROM public.prospects WHERE external_id LIKE 'daily:%')
       IS DISTINCT FROM ARRAY['discarded', 'new'] THEN
        RAISE EXCEPTION 'the daily task must keep the status the owner chose';
    END IF;
END;
$$;
RESET ROLE;
DO $$
BEGIN
    IF (SELECT lead_notes FROM public.prospects WHERE external_id = 'daily:1') IS DISTINCT FROM 'No quiso' THEN
        RAISE EXCEPTION 'the daily task must keep the notes';
    END IF;
    RAISE NOTICE 'PASS: daily selection saves without touching status or notes';
END;
$$;
ROLLBACK;
