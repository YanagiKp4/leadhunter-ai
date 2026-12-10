-- Test-only Supabase compatibility shim for an isolated PostgreSQL database.
-- Run as postgres in a newly created disposable database, before either migration.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE ROLE anon NOLOGIN NOINHERIT;
CREATE ROLE authenticated NOLOGIN NOINHERIT;
CREATE ROLE service_role NOLOGIN NOINHERIT BYPASSRLS;

CREATE SCHEMA auth AUTHORIZATION postgres;
CREATE TABLE auth.users (
    id uuid PRIMARY KEY,
    email text UNIQUE,
    email_confirmed_at timestamptz
);

-- Supabase supplies request.jwt.claim.sub from the request JWT. Keep support for
-- request.jwt.claims as well so tests can model either session setting.
CREATE FUNCTION auth.uid()
RETURNS uuid
LANGUAGE sql
STABLE
SET search_path = ''
AS $$
    SELECT COALESCE(
        NULLIF(pg_catalog.current_setting('request.jwt.claim.sub', true), '')::uuid,
        (
            NULLIF(pg_catalog.current_setting('request.jwt.claims', true), '')::jsonb
            ->> 'sub'
        )::uuid
    );
$$;

-- Supabase grants these schema/function capabilities for API roles. The shim
-- does not implement PostgREST, JWT verification, or Supabase Auth behavior.
GRANT USAGE ON SCHEMA public, auth TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION auth.uid() TO anon, authenticated, service_role;

COMMENT ON SCHEMA auth IS 'Synthetic test shim; not a Supabase Auth schema';
COMMENT ON FUNCTION auth.uid() IS
    'Test shim reading request.jwt.claim.sub or request.jwt.claims.sub';
