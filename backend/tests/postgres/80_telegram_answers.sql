-- Behavior checks for 0008_telegram_answers.sql. Run after 70 in the same database.
-- The block rolls back its own changes. All data is synthetic.

BEGIN;
INSERT INTO public.prospects (tenant_id, external_id, name, district, lead_status, lead_notes)
VALUES
    ('a0000000-0000-4000-8000-000000000001', 'answer:1', 'Uno', 'Comas', 'new', 'Nota'),
    ('a0000000-0000-4000-8000-000000000001', 'answer:2', 'Dos', 'Comas', 'won', null);
SET LOCAL ROLE service_role;
-- The same change PostgREST runs for the Worker: a business that is further along is left alone.
WITH changed AS (
    UPDATE public.prospects SET lead_status = 'no_response'
    WHERE tenant_id = 'a0000000-0000-4000-8000-000000000001' AND external_id LIKE 'answer:%'
      AND lead_status IN ('new', 'contacted', 'no_response', 'interested', 'discarded')
    RETURNING name
)
SELECT name FROM changed;
RESET ROLE;
DO $$
BEGIN
    IF (SELECT array_agg(lead_status ORDER BY external_id) FROM public.prospects WHERE external_id LIKE 'answer:%')
       IS DISTINCT FROM ARRAY['no_response', 'won'] THEN
        RAISE EXCEPTION 'the answer was not saved as expected';
    END IF;
    IF pg_catalog.has_column_privilege('service_role', 'public.prospects', 'lead_notes', 'SELECT')
       OR pg_catalog.has_column_privilege('service_role', 'public.prospects', 'lead_notes', 'UPDATE')
       OR pg_catalog.has_table_privilege('service_role', 'public.prospects', 'DELETE')
       OR pg_catalog.has_any_column_privilege('anon', 'public.prospects', 'SELECT, UPDATE') THEN
        RAISE EXCEPTION 'grants are wider than intended';
    END IF;
    BEGIN
        UPDATE public.prospects SET lead_status = 'otro' WHERE external_id = 'answer:1';
        RAISE EXCEPTION 'an unknown status must be rejected';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    RAISE NOTICE 'PASS: telegram answers';
END;
$$;
ROLLBACK;
