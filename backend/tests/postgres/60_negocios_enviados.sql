-- Behavior checks for 0006_negocios_enviados.sql. Run after 50 in the same database.
-- The block rolls back its own changes. All data is synthetic.

DO $$
DECLARE
    role_name text;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_class
        WHERE oid = 'public.negocios_enviados'::regclass AND relrowsecurity AND relforcerowsecurity
    ) THEN
        RAISE EXCEPTION 'negocios_enviados must have RLS and FORCE RLS';
    END IF;
    FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF pg_catalog.has_any_column_privilege(role_name, 'public.negocios_enviados', 'SELECT, INSERT, UPDATE')
           OR pg_catalog.has_table_privilege(role_name, 'public.negocios_enviados', 'DELETE, TRUNCATE') THEN
            RAISE EXCEPTION '% unexpectedly has access to negocios_enviados', role_name;
        END IF;
    END LOOP;
    IF pg_catalog.has_any_column_privilege('service_role', 'public.negocios_enviados', 'UPDATE')
       OR pg_catalog.has_table_privilege('service_role', 'public.negocios_enviados', 'DELETE, TRUNCATE')
       OR pg_catalog.has_any_column_privilege('service_role', 'public.prospects', 'INSERT, UPDATE')
       OR pg_catalog.has_table_privilege('service_role', 'public.prospects', 'DELETE, TRUNCATE')
       OR pg_catalog.has_column_privilege('service_role', 'public.prospects', 'lead_notes', 'SELECT') THEN
        RAISE EXCEPTION 'service_role grants are wider than intended';
    END IF;
    RAISE NOTICE 'PASS: negocios_enviados privileges';
END;
$$;

BEGIN;
SET LOCAL ROLE service_role;
INSERT INTO public.negocios_enviados (tenant_id, external_id, telefono)
VALUES ('a0000000-0000-4000-8000-000000000001', 'overture:1', '+51 900 000 001');
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT external_id, telefono FROM public.negocios_enviados
        WHERE tenant_id = 'a0000000-0000-4000-8000-000000000001' ORDER BY external_id
    ) THEN
        RAISE EXCEPTION 'the daily task must read what it sent';
    END IF;
    PERFORM external_id, phone FROM public.prospects
    WHERE tenant_id = 'a0000000-0000-4000-8000-000000000001' ORDER BY external_id;
    BEGIN
        INSERT INTO public.negocios_enviados (tenant_id, external_id)
        VALUES ('a0000000-0000-4000-8000-000000000001', 'overture:1');
        RAISE EXCEPTION 'the same business was stored twice';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    RAISE NOTICE 'PASS: negocios_enviados insert, read and no repeats';
END;
$$;
ROLLBACK;
