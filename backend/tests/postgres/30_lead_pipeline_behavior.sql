-- Behavior checks for 0003_lead_pipeline.sql. Run after 20_fixtures_and_behavior.sql
-- in the same disposable database. Each block rolls back its own changes.

-- Member of tenant A can upsert a prospect and move it through the pipeline.
BEGIN;
SET LOCAL ROLE authenticated;
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000003', true);
INSERT INTO public.prospects (tenant_id, external_id, name, district)
VALUES ('a0000000-0000-4000-8000-000000000001', 'osm:node:lead-1', 'Bodega Lead', 'Los Olivos')
ON CONFLICT (tenant_id, external_id) DO UPDATE SET name = excluded.name;
INSERT INTO public.prospects (tenant_id, external_id, name, district)
VALUES ('a0000000-0000-4000-8000-000000000001', 'osm:node:lead-1', 'Bodega Lead 2', 'Los Olivos')
ON CONFLICT (tenant_id, external_id) DO UPDATE SET name = excluded.name;
DO $$
DECLARE
    row_count integer;
    initial_status text;
    before_ts timestamptz;
    after_ts timestamptz;
BEGIN
    SELECT count(*), min(lead_status), min(lead_status_updated_at)
      INTO row_count, initial_status, before_ts
      FROM public.prospects WHERE external_id = 'osm:node:lead-1';
    IF row_count <> 1 OR initial_status <> 'new' THEN
        RAISE EXCEPTION 'upsert should keep one row with lead_status new, got % / %', row_count, initial_status;
    END IF;

    UPDATE public.prospects
       SET lead_status = 'contacted', lead_notes = 'Llamado el lunes',
           lead_status_updated_at = '2000-01-01'
     WHERE external_id = 'osm:node:lead-1';
    SELECT lead_status_updated_at INTO after_ts FROM public.prospects WHERE external_id = 'osm:node:lead-1';
    IF after_ts < before_ts THEN
        RAISE EXCEPTION 'lead_status_updated_at must be set by the trigger, not the client';
    END IF;

    UPDATE public.prospects SET lead_notes = 'Solo nota', lead_status_updated_at = '2000-01-01'
     WHERE external_id = 'osm:node:lead-1';
    IF (SELECT lead_status_updated_at FROM public.prospects WHERE external_id = 'osm:node:lead-1') <> after_ts THEN
        RAISE EXCEPTION 'lead_status_updated_at must not change when status is unchanged';
    END IF;

    BEGIN
        UPDATE public.prospects SET lead_status = 'maybe' WHERE external_id = 'osm:node:lead-1';
        RAISE EXCEPTION 'invalid lead_status was accepted';
    EXCEPTION WHEN check_violation THEN
        NULL;
    END;
    RAISE NOTICE 'PASS: member upsert and lead status lifecycle';
END;
$$;
ROLLBACK;

-- Viewer can read but not change tenant A leads; tenant B cannot see them.
BEGIN;
INSERT INTO public.prospects (tenant_id, external_id, name, district)
VALUES ('a0000000-0000-4000-8000-000000000001', 'osm:node:lead-2', 'Taller Lead', 'Comas');
SET LOCAL ROLE authenticated;
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000004', true);
DO $$
DECLARE
    changed integer;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.prospects WHERE external_id = 'osm:node:lead-2') THEN
        RAISE EXCEPTION 'viewer should read tenant leads';
    END IF;
    UPDATE public.prospects SET lead_status = 'won' WHERE external_id = 'osm:node:lead-2';
    GET DIAGNOSTICS changed = ROW_COUNT;
    IF changed <> 0 THEN
        RAISE EXCEPTION 'viewer must not update lead status';
    END IF;
END;
$$;
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000005', true);
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.prospects WHERE external_id = 'osm:node:lead-2') THEN
        RAISE EXCEPTION 'tenant B must not see tenant A leads';
    END IF;
    RAISE NOTICE 'PASS: viewer read-only and cross-tenant isolation for leads';
END;
$$;
ROLLBACK;
