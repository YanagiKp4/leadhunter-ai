-- Behavior checks for 0005_interesados.sql. Run after 40 in the same database.
-- Every block rolls back its own changes. All data is synthetic.

DO $$
DECLARE
    privilege_name text;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_class
        WHERE oid = 'public.interesados'::regclass AND relrowsecurity AND relforcerowsecurity
    ) THEN
        RAISE EXCEPTION 'interesados must have RLS and FORCE RLS';
    END IF;
    FOREACH privilege_name IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'REFERENCES'] LOOP
        IF pg_catalog.has_any_column_privilege('anon', 'public.interesados', privilege_name) THEN
            RAISE EXCEPTION 'anon unexpectedly has % on interesados', privilege_name;
        END IF;
    END LOOP;
    FOREACH privilege_name IN ARRAY ARRAY['SELECT', 'UPDATE', 'REFERENCES'] LOOP
        IF pg_catalog.has_any_column_privilege('service_role', 'public.interesados', privilege_name) THEN
            RAISE EXCEPTION 'service_role unexpectedly has % on interesados', privilege_name;
        END IF;
    END LOOP;
    FOREACH privilege_name IN ARRAY ARRAY['DELETE', 'TRUNCATE', 'TRIGGER'] LOOP
        IF pg_catalog.has_table_privilege('anon', 'public.interesados', privilege_name)
           OR pg_catalog.has_table_privilege('service_role', 'public.interesados', privilege_name) THEN
            RAISE EXCEPTION 'anon or service_role unexpectedly has % on interesados', privilege_name;
        END IF;
    END LOOP;
    IF pg_catalog.has_any_column_privilege('authenticated', 'public.interesados', 'INSERT')
       OR pg_catalog.has_column_privilege('authenticated', 'public.interesados', 'whatsapp', 'UPDATE')
       OR pg_catalog.has_column_privilege('service_role', 'public.interesados', 'consentimiento_fecha', 'INSERT') THEN
        RAISE EXCEPTION 'interesados column grants are wider than intended';
    END IF;
    RAISE NOTICE 'PASS: interesados privileges';
END;
$$;

BEGIN;
-- The Worker adds one row per tenant, and bad data is refused.
SET LOCAL ROLE service_role;
INSERT INTO public.interesados (tenant_id, nombre, negocio, whatsapp, distrito, servicio, consentimiento, origen)
VALUES
    ('a0000000-0000-4000-8000-000000000001', 'Persona A', 'Negocio A', '51900000001', 'Comas', 'One page', true, 'web'),
    ('b0000000-0000-4000-8000-000000000002', 'Persona B', 'Negocio B', '51900000002', 'Comas', 'One page', true, 'web');
DO $$
BEGIN
    BEGIN
        INSERT INTO public.interesados (tenant_id, nombre, negocio, whatsapp, distrito, servicio, consentimiento)
        VALUES ('a0000000-0000-4000-8000-000000000001', 'Persona', 'Negocio', '51900000003', 'Comas', 'One page', false);
        RAISE EXCEPTION 'a row without consent was accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO public.interesados (tenant_id, nombre, negocio, whatsapp, distrito, servicio, consentimiento)
        VALUES ('a0000000-0000-4000-8000-000000000001', 'Persona', 'Negocio', '12345', 'Comas', 'One page', true);
        RAISE EXCEPTION 'an invalid WhatsApp number was accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        PERFORM 1 FROM public.interesados;
        RAISE EXCEPTION 'the Worker role must not read interesados';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
END;
$$;

SET LOCAL ROLE anon;
DO $$
BEGIN
    PERFORM 1 FROM public.interesados;
    RAISE EXCEPTION 'the public must not read interesados';
EXCEPTION WHEN insufficient_privilege THEN NULL;
END;
$$;

SET LOCAL ROLE authenticated;
-- Someone with an account but no company sees nothing.
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000007', true);
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.interesados) THEN
        RAISE EXCEPTION 'an outsider must not see interesados';
    END IF;
END;
$$;
-- A viewer reads only its own company and changes nothing.
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000004', true);
DO $$
DECLARE
    changed integer;
BEGIN
    IF (SELECT array_agg(negocio) FROM public.interesados) IS DISTINCT FROM ARRAY['Negocio A'] THEN
        RAISE EXCEPTION 'a member must see only the rows of its company';
    END IF;
    UPDATE public.interesados SET estado = 'won';
    GET DIAGNOSTICS changed = ROW_COUNT;
    IF changed <> 0 THEN RAISE EXCEPTION 'a viewer must not update'; END IF;
END;
$$;
-- A member changes the status, but cannot delete.
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000003', true);
DO $$
DECLARE
    changed integer;
BEGIN
    UPDATE public.interesados SET estado = 'contacted';
    GET DIAGNOSTICS changed = ROW_COUNT;
    IF changed <> 1 THEN RAISE EXCEPTION 'a member should update one row, got %', changed; END IF;
    DELETE FROM public.interesados;
    GET DIAGNOSTICS changed = ROW_COUNT;
    IF changed <> 0 THEN RAISE EXCEPTION 'a member must not delete'; END IF;
END;
$$;
-- The owner deletes only its own rows.
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000001', true);
DO $$
DECLARE
    changed integer;
BEGIN
    DELETE FROM public.interesados;
    GET DIAGNOSTICS changed = ROW_COUNT;
    IF changed <> 1 THEN RAISE EXCEPTION 'the owner should delete one row, got %', changed; END IF;
    RAISE NOTICE 'PASS: interesados insert, isolation and roles';
END;
$$;
ROLLBACK;
