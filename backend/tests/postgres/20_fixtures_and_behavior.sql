\set ON_ERROR_STOP on

-- Synthetic fixtures only. Run once in a fresh disposable database after 0002.
BEGIN;

INSERT INTO auth.users (id, email, email_confirmed_at) VALUES
    ('10000000-0000-4000-8000-000000000001', 'owner-a@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000002', 'admin-a@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000003', 'member-a@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000004', 'viewer-a@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000005', 'owner-b@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000006', 'member-b@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000007', 'outsider@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000008', 'invitee-01@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000009', 'invitee-02@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000010', 'invitee-03@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000011', 'unverified@example.invalid', NULL),
    ('10000000-0000-4000-8000-000000000012', 'invitee-05@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000013', 'invitee-06@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000014', 'invitee-accepted@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000015', 'invitee-role-change@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000016', 'invitee-remove@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000017', 'invitee-create-race@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000018', 'invitee-transfer@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000019', 'invitee-accept-a@example.invalid', '2025-01-01 00:00:00+00'),
    ('10000000-0000-4000-8000-000000000020', 'invitee-accept-b@example.invalid', '2025-01-01 00:00:00+00');

INSERT INTO public.tenants (id, name, slug) VALUES
    ('a0000000-0000-4000-8000-000000000001', 'Synthetic Tenant A', 'synthetic-tenant-a'),
    ('b0000000-0000-4000-8000-000000000002', 'Synthetic Tenant B', 'synthetic-tenant-b');

INSERT INTO public.tenant_memberships (tenant_id, user_id, role) VALUES
    ('a0000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001', 'owner'),
    ('a0000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000002', 'admin'),
    ('a0000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000003', 'member'),
    ('a0000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000004', 'viewer'),
    ('a0000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000014', 'member'),
    ('b0000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000005', 'owner'),
    ('b0000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000006', 'member');

INSERT INTO public.prospects (id, tenant_id, external_id, name, district) VALUES
    ('20000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000001', 'fixture-a', 'Synthetic Prospect A', 'Test District A'),
    ('20000000-0000-4000-8000-000000000002', 'b0000000-0000-4000-8000-000000000002', 'fixture-b', 'Synthetic Prospect B', 'Test District B');

INSERT INTO public.outreach_drafts
    (id, tenant_id, prospect_id, subject, body, channel, approval_status)
VALUES
    ('30000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000001', '20000000-0000-4000-8000-000000000001', 'Synthetic approval draft', 'No real customer information.', 'email', 'pending'),
    ('30000000-0000-4000-8000-000000000002', 'a0000000-0000-4000-8000-000000000001', '20000000-0000-4000-8000-000000000001', 'Synthetic rejection draft', 'No real customer information.', 'email', 'pending'),
    ('30000000-0000-4000-8000-000000000003', 'b0000000-0000-4000-8000-000000000002', '20000000-0000-4000-8000-000000000002', 'Synthetic tenant B draft', 'No real customer information.', 'email', 'pending');

INSERT INTO public.tenant_invitations
    (id, tenant_id, email_normalized, role, status, invited_by, expires_at,
     accepted_by, accepted_at, revoked_by, revoked_at, revocation_reason, expired_at)
VALUES
    ('40000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000001', 'invitee-01@example.invalid', 'member', 'pending', '10000000-0000-4000-8000-000000000001', pg_catalog.now() + interval '7 days', NULL, NULL, NULL, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000002', 'a0000000-0000-4000-8000-000000000001', 'invitee-02@example.invalid', 'member', 'pending', '10000000-0000-4000-8000-000000000002', pg_catalog.now() + interval '7 days', NULL, NULL, NULL, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000003', 'a0000000-0000-4000-8000-000000000001', 'invitee-03@example.invalid', 'member', 'pending', '10000000-0000-4000-8000-000000000001', pg_catalog.now() + interval '7 days', NULL, NULL, NULL, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000004', 'a0000000-0000-4000-8000-000000000001', 'unverified@example.invalid', 'member', 'pending', '10000000-0000-4000-8000-000000000001', pg_catalog.now() + interval '7 days', NULL, NULL, NULL, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000005', 'a0000000-0000-4000-8000-000000000001', 'invitee-05@example.invalid', 'viewer', 'expired', '10000000-0000-4000-8000-000000000001', pg_catalog.now() - interval '2 days', NULL, NULL, NULL, NULL, NULL, pg_catalog.now() - interval '1 day'),
    ('40000000-0000-4000-8000-000000000006', 'a0000000-0000-4000-8000-000000000001', 'invitee-06@example.invalid', 'member', 'revoked', '10000000-0000-4000-8000-000000000001', pg_catalog.now() + interval '7 days', NULL, NULL, '10000000-0000-4000-8000-000000000001', pg_catalog.now(), 'manager_action', NULL),
    ('40000000-0000-4000-8000-000000000007', 'a0000000-0000-4000-8000-000000000001', 'invitee-accepted@example.invalid', 'member', 'accepted', '10000000-0000-4000-8000-000000000001', pg_catalog.now() + interval '7 days', '10000000-0000-4000-8000-000000000014', pg_catalog.now(), NULL, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000008', 'a0000000-0000-4000-8000-000000000001', 'invitee-role-change@example.invalid', 'member', 'pending', '10000000-0000-4000-8000-000000000002', pg_catalog.now() + interval '7 days', NULL, NULL, NULL, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000009', 'a0000000-0000-4000-8000-000000000001', 'invitee-remove@example.invalid', 'member', 'pending', '10000000-0000-4000-8000-000000000002', pg_catalog.now() + interval '7 days', NULL, NULL, NULL, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000010', 'a0000000-0000-4000-8000-000000000001', 'invitee-transfer@example.invalid', 'admin', 'pending', '10000000-0000-4000-8000-000000000001', pg_catalog.now() + interval '7 days', NULL, NULL, NULL, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000011', 'a0000000-0000-4000-8000-000000000001', 'invitee-accept-a@example.invalid', 'member', 'pending', '10000000-0000-4000-8000-000000000001', pg_catalog.now() + interval '7 days', NULL, NULL, NULL, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000012', 'a0000000-0000-4000-8000-000000000001', 'invitee-accept-b@example.invalid', 'member', 'pending', '10000000-0000-4000-8000-000000000002', pg_catalog.now() + interval '7 days', NULL, NULL, NULL, NULL, NULL, NULL);

COMMIT;

-- Optional concurrency barrier hooks. Inert unless a test session sets
-- brain_test.pause_lock_key to 1 or 2. The coordinator holds matching advisory
-- locks and releases them only after PostgreSQL reports both sessions waiting.
CREATE SCHEMA test_support AUTHORIZATION postgres;
REVOKE ALL ON SCHEMA test_support FROM PUBLIC, anon, authenticated, service_role;
CREATE FUNCTION test_support.pause_at_mutation_barrier()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $barrier$
DECLARE
    gate_key integer;
BEGIN
    gate_key := NULLIF(pg_catalog.current_setting('brain_test.pause_lock_key', true), '')::integer;
    IF gate_key IN (1, 2) THEN
        PERFORM pg_catalog.pg_advisory_xact_lock(87321, gate_key);
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$barrier$;
REVOKE ALL ON FUNCTION test_support.pause_at_mutation_barrier() FROM PUBLIC, anon, authenticated, service_role;
CREATE TRIGGER test_barrier_memberships_mutation
BEFORE INSERT OR UPDATE OR DELETE ON public.tenant_memberships
FOR EACH ROW EXECUTE FUNCTION test_support.pause_at_mutation_barrier();
CREATE TRIGGER test_barrier_invitations_mutation
BEFORE INSERT OR UPDATE ON public.tenant_invitations
FOR EACH ROW EXECUTE FUNCTION test_support.pause_at_mutation_barrier();
