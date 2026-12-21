# Database migrations

## Order and lifecycle

Apply `0001_initial_schema.sql`, then `0002_tenant_security_hardening.sql`, then
`0003_lead_pipeline.sql`. 0003 requires the marker in `ready`, is idempotent,
and adds `lead_status`, `lead_notes` and a trigger-maintained
`lead_status_updated_at` to `public.prospects`; existing grants and RLS
policies on that table already cover the new columns.
Then apply `0004_supabase_auth_access.sql` (adds `private.auth_uid()` and the
Auth helpers for Supabase) and `0005_interesados.sql`.

0005 creates `public.interesados`: people who ask for a service on the agency's
website, kept apart from prospects. It is a new table and changes no existing
one. `anon` has no access; members read, owner/admin/member may update only
`estado`, owner/admin delete; `service_role` (the form's Worker) may only insert
and cannot read, so PostgREST inserts must use `Prefer: return=minimal`. A row
without consent is rejected and its date is set by the database.

These are separate transactions: 0001 commits the initial schema in a locked
state, and 0002 performs the security hardening and commits the transition to
`ready`. They are not atomic as a pair. The migrations expect the Supabase Auth
schema (`auth.users`, `auth.uid()`) and application roles (`anon`,
`authenticated`, and `service_role`) to exist.

0001 creates the nine application tables, enables and forces RLS, seeds the
single `public.brain_schema_state` row as `bootstrap_locked`, and grants no
table or marker access to application roles or PUBLIC. The marker's singleton
key permits at most one row; the migration seeds it on a clean installation
and leaves an existing state unchanged on conflict. Do not rerun 0001 after
0002 completes: it is not idempotent. If 0001 detects an existing marker in
`ready`, it aborts before changing schema or permissions.

At the start of 0002, a guard requires exactly one marker row in
`bootstrap_locked`. A missing, duplicated, or differently-stated marker aborts
the migration with an explanatory error. At the end, after all schema,
function, policy, and grant changes succeed, 0002 updates exactly one locked
row to `ready`. If any operation in 0002 fails, its transaction rolls back,
including that transition, so the marker remains `bootstrap_locked`. A failure
in 0002 does not roll back the already committed 0001 transaction.

FastAPI still needs to check that the marker is `ready` before serving
database-backed requests. After 0002, FastAPI can read it using a private
backend credential for `service_role`; that role receives only `SELECT` on the
marker. Keep the `service_role` credential exclusively in the backend and never
expose it to a frontend. The marker does not replace RLS policies or SQL
privileges.

## Permissions by phase

After 0001, the application tables and marker have no privileges for PUBLIC,
`anon`, `authenticated`, or `service_role`. PUBLIC execution of
`public.set_updated_at()` is explicitly revoked. This is a default-deny
bootstrap; do not grant application access in 0001. After 0002, `service_role`
has only `SELECT` on `public.brain_schema_state` (plus column-level `INSERT` on
`public.interesados` after 0005); it receives no marker
INSERT/UPDATE/DELETE grant from these migrations. `anon` and `authenticated`
remain without marker access.

After 0002, `authenticated` receives the documented table privileges and
policies, while `anon` and `service_role` receive no table privileges from these
migrations. The `private` schema is usable by authenticated callers for the
approved helper entrypoints but must remain excluded from Supabase Data API
exposed schemas. `leadhunter_fn_owner` is `NOLOGIN`, is not granted to
application roles, and owns narrowly scoped `SECURITY DEFINER` functions. It
has `BYPASSRLS` because those functions need controlled access under `FORCE
ROW LEVEL SECURITY`; explicit table/column grants constrain its data access.
Its temporary `CREATE` privilege on `private` is revoked before 0002 commits.
It retains SELECT on `public.tenants` for authorization and lifecycle functions;
it receives no SELECT on `public.outreach_approval_events`, which is only
written by the approval function. Reassess the `BYPASSRLS` design if the
function set or privilege model changes.

Public RPC entrypoints are `SECURITY INVOKER` wrappers with fixed operations.
Internal implementations are not intended as Data API endpoints. Do not expose
the `private` schema through PostgREST.

Invitation operations use this lock order: lock the relevant tenant membership
row first, then lock the invitation row. Creation and revocation lock the
acting manager's membership before invitation rows; acceptance locks the
inviter's membership before the invitation; authority-loss triggers run after
the affected membership row is locked and then update that member's pending
invitations. Role changes and member removal therefore retain the membership
lock while the trigger processes invitations. Acceptance and revocation use an
unlocked invitation lookup only to locate the tenant/membership; they re-read
and validate the invitation after acquiring locks. PostgreSQL concurrency
tests are still required to check this ordering for deadlocks and races.

Invitations are seven-day, email-bound records. Acceptance requires an
authenticated user with a confirmed email matching the normalized invitation
email. The recipient is checked before any status is returned, and checked
again after locking; missing and non-recipient invitations use the same generic
response. The same recipient can retry an accepted invitation idempotently.
Pending duplicate invitations return the existing invitation ID; delivery or
resend is left to a future backend integration. Only the tenant owner may
invite an admin. An inviter who loses owner/admin authority has only their own
pending invitations for that tenant revoked, atomically with the membership
change. Ownership transfer changes the former owner to admin; the former owner
can then leave through the member-removal operation. A tenant must have exactly
one owner at transaction commit.

Approval history is append-only for application roles, linked to the tenant,
draft, and approving Auth user. A database/project administrator can still
alter the schema or disable triggers; this is not a tamper-proof external audit
log. Retention and deletion must follow the company's legal retention policy.

## PostgreSQL validation still required

Static review and `git diff --check` do not prove that Supabase grants,
PostgREST exposure, PL/pgSQL trigger timing, or RLS behavior are correct. Before
applying these migrations to a real project, validate in an isolated PostgreSQL
environment:

- Apply both migrations in order and confirm a second run is intentionally
  rejected or handled by the migration runner's version tracking.
- Inspect effective function/table/schema privileges for `anon`,
  `authenticated`, `service_role`, and `leadhunter_fn_owner`.
- Verify `private` is absent from exposed Data API schemas and internal
  functions cannot be invoked with `/rest/v1/rpc/...`.
- Test tenant bootstrap rollback, one-owner deferred constraints, transfer,
  last owner protection, and concurrent transfers.
- Test invitations: duplicate, expired, revoked, mismatched/unconfirmed email,
  already-member, inviter demotion/removal, repeated acceptance, and concurrent
  acceptance.
- Test every role's SELECT/INSERT/UPDATE/DELETE behavior, cross-tenant reads
  and writes, immutable `tenant_id`, and composite-FK failures.
- Test owner/admin approval, member/viewer denial, duplicate approval, actor
  preservation, atomic rollback, and inability to update/delete approval events.
- Confirm the `auth.users` grants and `email_confirmed_at` behavior against the
  target Supabase Auth schema and deployment role.

No SQL has been executed as part of preparing these migrations.
