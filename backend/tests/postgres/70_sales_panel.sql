-- Behavior checks for 0007_sales_panel.sql. Run after 60 in the same database.
-- Every block rolls back its own changes. All data is synthetic.

DO $$
DECLARE
    tabla text;
    rol text;
    permiso text;
BEGIN
    FOREACH tabla IN ARRAY ARRAY['public.seguimientos', 'public.cobros'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_class
                       WHERE oid = tabla::regclass AND relrowsecurity AND relforcerowsecurity) THEN
            RAISE EXCEPTION '% must have RLS and FORCE RLS', tabla;
        END IF;
        FOREACH rol IN ARRAY ARRAY['anon', 'service_role'] LOOP
            FOREACH permiso IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'REFERENCES'] LOOP
                IF pg_catalog.has_any_column_privilege(rol::name, tabla, permiso) THEN
                    RAISE EXCEPTION '% unexpectedly has % on %', rol, permiso, tabla;
                END IF;
            END LOOP;
            IF pg_catalog.has_table_privilege(rol::name, tabla, 'DELETE') THEN
                RAISE EXCEPTION '% unexpectedly has DELETE on %', rol, tabla;
            END IF;
        END LOOP;
    END LOOP;
    RAISE NOTICE 'PASS: sales panel privileges';
END;
$$;

BEGIN;
SET LOCAL ROLE service_role;
INSERT INTO public.interesados (tenant_id, nombre, negocio, whatsapp, distrito, servicio, consentimiento, origen)
VALUES
    ('a0000000-0000-4000-8000-000000000001', 'Persona A', 'Negocio A', '51900000001', 'Comas', 'One page', true, 'web'),
    ('b0000000-0000-4000-8000-000000000002', 'Persona B', 'Negocio B', '51900000002', 'Comas', 'One page', true, 'web');
RESET ROLE;
CREATE TEMP TABLE ajeno AS SELECT id FROM public.interesados WHERE negocio = 'Negocio B';
GRANT SELECT ON ajeno TO authenticated;

SET LOCAL ROLE authenticated;
-- A member writes in its company, not in another one nor about another one's contact.
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000003', true);
INSERT INTO public.seguimientos (tenant_id, interesado_id, monto, proximo_paso, proxima_fecha)
SELECT tenant_id, id, 550, 'Enviar propuesta', '2026-12-30' FROM public.interesados;
INSERT INTO public.cobros (tenant_id, seguimiento_id, monto, fecha, concepto)
SELECT tenant_id, id, 275, '2026-12-30', 'adelanto' FROM public.seguimientos;
DO $$
BEGIN
    BEGIN
        INSERT INTO public.seguimientos (tenant_id, interesado_id)
        SELECT 'b0000000-0000-4000-8000-000000000002', id FROM ajeno;
        RAISE EXCEPTION 'wrote in another company';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        INSERT INTO public.seguimientos (tenant_id, interesado_id)
        SELECT 'a0000000-0000-4000-8000-000000000001', id FROM ajeno;
        RAISE EXCEPTION 'linked a contact of another company';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO public.seguimientos (tenant_id) VALUES ('a0000000-0000-4000-8000-000000000001');
        RAISE EXCEPTION 'accepted a follow-up without a contact';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO public.cobros (tenant_id, monto, fecha, concepto)
        VALUES ('a0000000-0000-4000-8000-000000000001', 0, '2026-12-30', 'saldo');
        RAISE EXCEPTION 'accepted an empty payment';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END;
$$;
-- A viewer reads and writes nothing; an outsider sees nothing.
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000004', true);
DO $$
DECLARE
    changed integer;
BEGIN
    IF (SELECT count(*) FROM public.cobros) <> 1 THEN RAISE EXCEPTION 'a viewer should read the payment'; END IF;
    UPDATE public.seguimientos SET monto = 1;
    GET DIAGNOSTICS changed = ROW_COUNT;
    IF changed <> 0 THEN RAISE EXCEPTION 'a viewer must not update'; END IF;
END;
$$;
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000007', true);
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.seguimientos) OR EXISTS (SELECT 1 FROM public.cobros) THEN
        RAISE EXCEPTION 'an outsider must not see the sales';
    END IF;
END;
$$;
-- Deleting a person deletes the follow-up and keeps the income.
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000001', true);
DELETE FROM public.interesados;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.seguimientos) THEN RAISE EXCEPTION 'the follow-up survived'; END IF;
    IF (SELECT count(*) FROM public.cobros WHERE seguimiento_id IS NULL AND monto = 275) <> 1 THEN
        RAISE EXCEPTION 'the payment should stay without its contact';
    END IF;
    RAISE NOTICE 'PASS: sales panel writes, isolation and deletion';
END;
$$;
ROLLBACK;
