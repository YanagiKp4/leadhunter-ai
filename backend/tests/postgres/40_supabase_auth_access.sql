-- Behavior checks for 0004_supabase_auth_access.sql. Run after 30 in the same database.
-- They prove the definer functions work while leadhunter_fn_owner has no access to schema auth,
-- which is how Supabase behaves. Each block rolls back its own changes.

DO $$
BEGIN
    IF pg_catalog.has_schema_privilege('leadhunter_fn_owner', 'auth', 'USAGE') THEN
        RAISE EXCEPTION 'leadhunter_fn_owner must not have USAGE on schema auth';
    END IF;
    IF pg_catalog.has_function_privilege('anon', 'private.auth_user_identity(uuid)', 'EXECUTE')
       OR pg_catalog.has_function_privilege('authenticated', 'private.auth_user_identity(uuid)', 'EXECUTE')
       OR pg_catalog.has_function_privilege('authenticated', 'private.auth_user_id_by_email(text)', 'EXECUTE') THEN
        RAISE EXCEPTION 'auth.users helpers must not be callable by API roles';
    END IF;
    IF pg_catalog.pg_has_role(current_user, 'leadhunter_fn_owner', 'USAGE') AND NOT (
        SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user
    ) THEN
        RAISE EXCEPTION 'migration role kept inherited privileges of leadhunter_fn_owner';
    END IF;
    RAISE NOTICE 'PASS: definer role isolated from schema auth';
END;
$$;

-- A brand-new user creates a tenant, invites a member, and the member accepts.
BEGIN;
SET LOCAL ROLE authenticated;
SELECT pg_catalog.set_config('request.jwt.claims', '{"sub":"10000000-0000-4000-8000-000000000007","role":"authenticated"}', true);
DO $$
DECLARE
    new_tenant uuid;
    invitation uuid;
    outcome text;
BEGIN
    new_tenant := public.create_tenant('Agencia Nueva', 'agencia-nueva-40');
    IF NOT EXISTS (SELECT 1 FROM public.tenants WHERE id = new_tenant) THEN
        RAISE EXCEPTION 'creator must see the new tenant through RLS';
    END IF;
    invitation := public.invite_tenant_member(new_tenant, ' Invitee-05@Example.invalid ', 'member');
    PERFORM pg_catalog.set_config('request.jwt.claims',
        '{"sub":"10000000-0000-4000-8000-000000000012","role":"authenticated"}', true);
    outcome := public.accept_tenant_invitation(invitation);
    IF outcome <> 'accepted' THEN
        RAISE EXCEPTION 'invitation should be accepted, got %', outcome;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.tenants WHERE id = new_tenant) THEN
        RAISE EXCEPTION 'new member must see the tenant';
    END IF;
    RAISE NOTICE 'PASS: create_tenant, invite and accept without schema auth access';
END;
$$;
ROLLBACK;

-- Inviting an e-mail that already belongs to a member is still detected through the helper.
BEGIN;
SET LOCAL ROLE authenticated;
SELECT pg_catalog.set_config('request.jwt.claim.sub', '10000000-0000-4000-8000-000000000001', true);
DO $$
BEGIN
    PERFORM public.invite_tenant_member('a0000000-0000-4000-8000-000000000001', 'member-a@example.invalid', 'viewer');
    RAISE EXCEPTION 'inviting an existing member must fail';
EXCEPTION WHEN unique_violation THEN
    RAISE NOTICE 'PASS: existing member detected via auth helper';
END;
$$;
ROLLBACK;
