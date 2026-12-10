begin;

-- Refuse to rerun the bootstrap migration after hardening has completed.
do $$
declare
    marker_ready boolean;
begin
    if pg_catalog.to_regclass('public.brain_schema_state') is not null then
        execute 'select exists (select 1 from public.brain_schema_state '
            || 'where security_state = ''ready'')'
            into marker_ready;
        if marker_ready then
            raise exception '0001_initial_schema.sql cannot run: brain_schema_state is ready; use migration history';
        end if;
    end if;
end;
$$;

create extension if not exists pgcrypto;

create table if not exists public.tenants (
    id uuid primary key default gen_random_uuid(),
    name text not null check (length(btrim(name)) > 0),
    slug text not null unique check (length(btrim(slug)) > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists public.tenant_memberships (
    tenant_id uuid not null references public.tenants(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    role text not null default 'member'
        check (role in ('owner', 'admin', 'member', 'viewer')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (tenant_id, user_id)
);

create table if not exists public.prospects (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references public.tenants(id) on delete cascade,
    external_id text not null check (length(btrim(external_id)) > 0),
    name text not null check (length(btrim(name)) > 0),
    category text,
    address text,
    district text not null check (length(btrim(district)) > 0),
    latitude numeric(9, 6) check (latitude between -90 and 90),
    longitude numeric(9, 6) check (longitude between -180 and 180),
    phone text,
    email text,
    website text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (tenant_id, external_id),
    unique (tenant_id, id)
);

create table if not exists public.prospect_sources (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null,
    prospect_id uuid not null,
    source_name text not null check (length(btrim(source_name)) > 0),
    source_url text,
    external_source_id text,
    observed_at timestamptz not null default now(),
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (tenant_id, id),
    foreign key (tenant_id, prospect_id)
        references public.prospects(tenant_id, id) on delete cascade
);

create table if not exists public.research_observations (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null,
    prospect_id uuid not null,
    prospect_source_id uuid,
    source_name text not null check (length(btrim(source_name)) > 0),
    source_url text,
    finding text not null check (length(btrim(finding)) > 0),
    observed_at timestamptz not null default now(),
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    foreign key (tenant_id, prospect_id)
        references public.prospects(tenant_id, id) on delete cascade,
    foreign key (tenant_id, prospect_source_id)
        references public.prospect_sources(tenant_id, id) on delete restrict
);

create table if not exists public.digital_audits (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null,
    prospect_id uuid not null,
    website text,
    findings jsonb not null default '[]'::jsonb,
    checked_at timestamptz not null default now(),
    auditor_version text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    foreign key (tenant_id, prospect_id)
        references public.prospects(tenant_id, id) on delete cascade
);

create table if not exists public.prospect_scores (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null,
    prospect_id uuid not null,
    potential_score integer not null check (potential_score between 0 and 100),
    data_confidence_score integer not null check (data_confidence_score between 0 and 100),
    recommended_services jsonb not null default '[]'::jsonb,
    opportunity_summary text not null,
    confidence_evidence jsonb not null default '[]'::jsonb,
    confidence_reasons jsonb not null default '[]'::jsonb,
    missing_information jsonb not null default '[]'::jsonb,
    scoring_version text not null,
    evaluated_at timestamptz not null default now(),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    foreign key (tenant_id, prospect_id)
        references public.prospects(tenant_id, id) on delete cascade
);

create table if not exists public.workflow_runs (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null,
    run_id text not null check (length(btrim(run_id)) > 0),
    prospect_id uuid,
    status text not null default 'pending'
        check (status in ('pending', 'running', 'waiting_approval', 'completed', 'failed')),
    input_requirements jsonb not null default '{}'::jsonb,
    state jsonb not null default '{}'::jsonb,
    error_details jsonb not null default '[]'::jsonb,
    started_at timestamptz,
    completed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (tenant_id, run_id),
    unique (tenant_id, id),
    foreign key (tenant_id, prospect_id)
        references public.prospects(tenant_id, id) on delete restrict
);

create table if not exists public.outreach_drafts (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null,
    prospect_id uuid not null,
    workflow_run_id uuid,
    subject text not null,
    body text not null,
    channel text not null check (channel in ('telegram', 'email', 'whatsapp', 'other')),
    approval_status text not null default 'pending'
        check (approval_status in ('pending', 'approved', 'rejected', 'not_required')),
    approved_by uuid references auth.users(id) on delete set null,
    approved_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    foreign key (tenant_id, prospect_id)
        references public.prospects(tenant_id, id) on delete cascade,
    foreign key (tenant_id, workflow_run_id)
        references public.workflow_runs(tenant_id, id) on delete restrict
);

create index if not exists idx_tenant_memberships_user
    on public.tenant_memberships(user_id);
create index if not exists idx_prospects_tenant_district
    on public.prospects(tenant_id, district);
create index if not exists idx_prospects_tenant_category
    on public.prospects(tenant_id, category);
create index if not exists idx_prospect_sources_tenant_prospect
    on public.prospect_sources(tenant_id, prospect_id);
create index if not exists idx_research_observations_tenant_prospect
    on public.research_observations(tenant_id, prospect_id, observed_at desc);
create index if not exists idx_digital_audits_tenant_prospect
    on public.digital_audits(tenant_id, prospect_id, checked_at desc);
create index if not exists idx_prospect_scores_tenant_prospect
    on public.prospect_scores(tenant_id, prospect_id, evaluated_at desc);
create index if not exists idx_workflow_runs_tenant_status
    on public.workflow_runs(tenant_id, status, created_at desc);
create index if not exists idx_workflow_runs_tenant_prospect
    on public.workflow_runs(tenant_id, prospect_id);
create index if not exists idx_outreach_drafts_tenant_prospect
    on public.outreach_drafts(tenant_id, prospect_id, created_at desc);
create index if not exists idx_outreach_drafts_tenant_approval
    on public.outreach_drafts(tenant_id, approval_status);

create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at = pg_catalog.now();
    return new;
end;
$$;

drop trigger if exists set_tenants_updated_at on public.tenants;
create trigger set_tenants_updated_at
before update on public.tenants
for each row execute function public.set_updated_at();

drop trigger if exists set_tenant_memberships_updated_at on public.tenant_memberships;
create trigger set_tenant_memberships_updated_at
before update on public.tenant_memberships
for each row execute function public.set_updated_at();

drop trigger if exists set_prospects_updated_at on public.prospects;
create trigger set_prospects_updated_at
before update on public.prospects
for each row execute function public.set_updated_at();

drop trigger if exists set_prospect_sources_updated_at on public.prospect_sources;
create trigger set_prospect_sources_updated_at
before update on public.prospect_sources
for each row execute function public.set_updated_at();

drop trigger if exists set_research_observations_updated_at on public.research_observations;
create trigger set_research_observations_updated_at
before update on public.research_observations
for each row execute function public.set_updated_at();

drop trigger if exists set_digital_audits_updated_at on public.digital_audits;
create trigger set_digital_audits_updated_at
before update on public.digital_audits
for each row execute function public.set_updated_at();

drop trigger if exists set_prospect_scores_updated_at on public.prospect_scores;
create trigger set_prospect_scores_updated_at
before update on public.prospect_scores
for each row execute function public.set_updated_at();

drop trigger if exists set_workflow_runs_updated_at on public.workflow_runs;
create trigger set_workflow_runs_updated_at
before update on public.workflow_runs
for each row execute function public.set_updated_at();

drop trigger if exists set_outreach_drafts_updated_at on public.outreach_drafts;
create trigger set_outreach_drafts_updated_at
before update on public.outreach_drafts
for each row execute function public.set_updated_at();

alter table public.tenants enable row level security;
alter table public.tenant_memberships enable row level security;
alter table public.prospects enable row level security;
alter table public.prospect_sources enable row level security;
alter table public.research_observations enable row level security;
alter table public.digital_audits enable row level security;
alter table public.prospect_scores enable row level security;
alter table public.workflow_runs enable row level security;
alter table public.outreach_drafts enable row level security;

alter table public.tenants force row level security;
alter table public.tenant_memberships force row level security;
alter table public.prospects force row level security;
alter table public.prospect_sources force row level security;
alter table public.research_observations force row level security;
alter table public.digital_audits force row level security;
alter table public.prospect_scores force row level security;
alter table public.workflow_runs force row level security;
alter table public.outreach_drafts force row level security;

-- 0001 is a schema-only, default-deny bootstrap. Do not grant app access here.
-- The hardening migration installs the only application policies and grants.
create table if not exists public.brain_schema_state (
    singleton boolean primary key default true check (singleton),
    security_state text not null check (security_state in ('bootstrap_locked', 'ready')),
    updated_at timestamptz not null default pg_catalog.now()
);
insert into public.brain_schema_state (singleton, security_state)
values (true, 'bootstrap_locked')
on conflict (singleton) do nothing;

revoke all on public.tenants, public.tenant_memberships, public.prospects,
    public.prospect_sources, public.research_observations, public.digital_audits,
    public.prospect_scores, public.workflow_runs, public.outreach_drafts,
    public.brain_schema_state from public, anon, authenticated, service_role;
revoke all on function public.set_updated_at() from public, anon, authenticated, service_role;

commit;
