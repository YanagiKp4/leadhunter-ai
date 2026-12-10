# Disposable PostgreSQL migration tests

## Scope and version

The repository contains no Supabase project configuration or PostgreSQL version
pin, so the target project's major version cannot be determined from available
files. The proposed local image `postgres:16` is provisional and is not claimed
to match Supabase. Before any real comparison, pin the target project's actual
PostgreSQL major/minor version and use an equivalent image. The official
PostgreSQL image supports versioned tags; a major-only tag can move to a later
minor release.

This harness uses standard PostgreSQL plus a minimal test shim. It can exercise
SQL behavior, RLS, grants, functions, constraints, and concurrency in an
isolated database. It does not make standard PostgreSQL equivalent to Supabase.

## Files

- `00_supabase_shim.sql` creates the three application roles, the test-only
  `auth` schema and `auth.users`, `auth.uid()`, and `pgcrypto`. Run it as
  `postgres` in a fresh disposable database before the migrations.
- `10_migration_assertions.sql` is a read-only assertion script. It detects
  whether the marker is `bootstrap_locked` or `ready` and checks the relevant
  phase, RLS/FORCE RLS, policies, schema/function ownership, grants, effective
  privileges, role attributes/membership/SET ROLE, and SECURITY DEFINER execution.
  In the `ready` phase it requires the exact expected policy set on protected
  tables and checks each policy's command, role, tenant helper, and applicable
  USING/WITH CHECK expression.
- `20_fixtures_and_behavior.sql` inserts only fixed synthetic tenants, Auth
  users, memberships, invitations, prospects, and pending outreach drafts. Run
  once in a fresh database after both migrations. It then installs optional
  test-only mutation triggers in `test_support`; these are inert unless a test
  session explicitly sets `brain_test.pause_lock_key` to 1 or 2. Recreate the
  database between scenarios that mutate shared fixture rows.
- `run_concurrency.ps1` defines `Invoke-BrainPgConcurrencyPair`. It starts two
  independent target `psql` processes plus two advisory-lock gate sessions.
  It waits for PostgreSQL catalog signals that both targets reached a lock wait,
  captures each target PID with its unique `application_name`, elapsed time,
  exit status, SQLSTATE, and only then runs the final-state query. It requires
  A's exact wait on fixture barrier 1 and B's exact wait on pre-operation
  barrier 2 before releasing either. It then requires B to reach fixture barrier
  2 or be blocked specifically by A's PID. Signal and process timeouts are
  bounded; started processes are closed or terminated in cleanup, including
  partial startup failures. The runner wraps each SQL body in a transaction;
  pass transaction statements without `BEGIN`/`COMMIT`. Bodies must mutate
  rows that fire the optional fixture barriers. Dot-sourcing does not run
  anything; call the function only after an isolated container and fixtures are
  approved. Requires PowerShell 7.

## Provisional isolated container

The repository's existing `docker-compose.yml` starts only the API and loads
`.env`; do not use it for this harness. The following commands are proposals
only and have not been run. `--network none`, no published port, no volume, and
`--rm` keep the database disposable and disconnected from Supabase and other
services. The password is a throwaway local test value, not a project secret.

```powershell
docker run --detach --rm `
  --name brain-pgtest `
  --network none `
  --env POSTGRES_PASSWORD=brain_test_only `
  --env POSTGRES_DB=brain_test `
  postgres:16
```

Do not auto-mount migrations under `/docker-entrypoint-initdb.d`: that would
execute them during container initialization. After separate approval, copy
files into the running container and invoke each script only through
`docker exec <container> psql ...` against the named disposable container. Do
not supply host, remote, or production connection strings or change the runner's
container target to a real database. Stop the container to discard its
database:

```powershell
docker stop brain-pgtest
```

No container is started by these files.

## Supabase shim details and differences

The migrations call `auth.uid()` but do not define its body. Supabase documents
that it obtains the user ID from request JWT settings. This shim reads
`request.jwt.claim.sub` first and falls back to `request.jwt.claims` JSON `sub`.
Tests set one of these session values to a synthetic UUID; this does not verify
JWT signatures, claim roles, expiration, or PostgREST role switching.

The shim gives `service_role` `BYPASSRLS`, matching the relevant Supabase role
property. It does not create Supabase's `authenticator`, `supabase_auth_admin`,
or other internal roles. Its `auth.users` table contains only the columns and
key needed by these migrations; it does not emulate Supabase Auth ownership,
grants, triggers, email uniqueness/confirmation workflows, or user deletion
behavior. PostgreSQL alone also cannot test Data API schema exposure, RPC
routing, or Supabase's JWT-to-database-role transition.

## Test plan

Run the phases manually and only inside the disposable database:

1. **Migration lifecycle:** run the shim; apply 0001; run assertions and confirm
   `bootstrap_locked`; apply 0002; rerun assertions and confirm `ready`. Verify
   0001 denies app-role marker access and 0002 gives `service_role` SELECT only.
2. **Rollback:** in a fresh disposable database, prepare a test-only trigger
   that deliberately raises when 0002 updates the marker to `ready`; apply 0002
   and verify the transaction leaves the marker `bootstrap_locked` and rolls
  back the migration's DDL/grants. The following test-only setup is one way to
  force that late failure; run and remove it only in that disposable database:

   ```sql
   CREATE SCHEMA test_support AUTHORIZATION postgres;
   REVOKE ALL ON SCHEMA test_support FROM PUBLIC;
   CREATE FUNCTION test_support.fail_ready_transition()
   RETURNS trigger LANGUAGE plpgsql AS $$
   BEGIN
       IF NEW.security_state = 'ready' THEN
           RAISE EXCEPTION 'intentional rollback test' USING ERRCODE = 'P0001';
       END IF;
       RETURN NEW;
   END;
   $$;
   CREATE TRIGGER test_fail_ready_transition
   BEFORE UPDATE OF security_state ON public.brain_schema_state
   FOR EACH ROW EXECUTE FUNCTION test_support.fail_ready_transition();
   ```

   After confirming rollback, remove the test trigger and helper schema with
   `DROP SCHEMA test_support CASCADE` in the same disposable database.
3. **RLS:** use the synthetic owner, admin, member, viewer, outsider, and two
   tenant fixtures. Check reads/writes within and across tenants, including
   `SET ROLE authenticated` plus the shimmed identity setting.
4. **Invitations:** test valid acceptance, wrong recipient, unverified email,
   expired/revoked invitations, repeated acceptance, and unauthorized
   revocation. Compare message and SQLSTATE for nonexistent versus
   non-destination invitation IDs.
5. **Concurrency:** invoke the PowerShell pair runner with separate SQL bodies
   for the eight reviewed pairs: accept/revoke same invitation; accept/inviter
   authority loss; revoke/actor authority loss; two distinct same-tenant
   accepts; role change/accept; member removal/revoke; invitation creation/
    authority loss; ownership transfer/revocation. Session A is held by fixture
   barrier 1 after its triggering row mutation; session B first waits on its
   distinct pre-operation barrier 2. Only after both PID/application-name
   signals match does the runner release B to execute. For same-row races such
   as accept/revoke on one invitation, B may then wait on A's row before reaching
   the fixture trigger; the runner accepts this only when PostgreSQL reports
   A's PID as B's blocker. With different rows, B should reach fixture barrier
   2. The runner checks that second-stage signal before releasing A and the
   fixture gate. If a scenario's intended ordering does not fit this sequence,
   give it a scenario-specific runner instead of treating a generic lock wait as
   success. Record waits, `40P01`, `23505`, other SQLSTATEs,
   and whether each transaction committed or rolled back. Rebuild fixtures
   between cases so one scenario does not contaminate another.
6. **Approval history:** approve and reject separate pending drafts as owner
   and admin; verify member/viewer denial, actor fields, append-only behavior,
   duplicate approval failure, and full rollback when the event insert fails.
7. **Deferred ownership invariant:** attempt commits with zero or multiple
   owners and verify the deferred constraint rejects them; verify valid
   transfer commits with exactly one owner.

The test-only barriers create controlled lock waits, but do not prove every
desired transaction ordering by themselves. Review each scenario's SQL body and
PostgreSQL session/lock evidence during the approved run. No deadlock conclusion
follows from static setup alone. The catalog assertion checks policy shape and
tenant-helper references; cross-tenant enforcement still requires behavioral
RLS tests against PostgreSQL.

## Current status

These files only prepare the harness. No Docker container has been started, no
SQL or migrations have been executed, and no tests have run. PostgreSQL version
matching, Supabase-specific behavior, and all migration/concurrency assertions
remain unvalidated until an approved disposable run.

Update: the GitHub Actions workflow (`.github/workflows/ci.yml`) now runs the
migration lifecycle in a disposable `postgres:16` service container on every
push: shim, 0001, assertions, 0002, assertions, fixtures. The rollback,
behavioral RLS, invitation, concurrency, approval and ownership scenarios
(steps 2 to 7) are still manual.
