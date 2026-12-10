begin;

-- Requires 0002 to have completed (marker in 'ready').
do $$
begin
    if not exists (select 1 from public.brain_schema_state where security_state = 'ready') then
        raise exception '0003_lead_pipeline.sql requires brain_schema_state = ready (apply 0001 and 0002 first)';
    end if;
end;
$$;

-- Lightweight sales pipeline (mini CRM) on each tenant's prospects.
alter table public.prospects
    add column if not exists lead_status text not null default 'new',
    add column if not exists lead_notes text,
    add column if not exists lead_status_updated_at timestamptz not null default now();

alter table public.prospects
    drop constraint if exists prospects_lead_status_check;
alter table public.prospects
    add constraint prospects_lead_status_check check (lead_status in (
        'new', 'contacted', 'interested', 'proposal_sent', 'won', 'lost', 'discarded'
    ));
alter table public.prospects
    drop constraint if exists prospects_lead_notes_length;
alter table public.prospects
    add constraint prospects_lead_notes_length check (lead_notes is null or length(lead_notes) <= 2000);

create index if not exists idx_prospects_tenant_lead_status
    on public.prospects(tenant_id, lead_status, lead_status_updated_at desc);

-- Keep lead_status_updated_at accurate without trusting the client.
create or replace function private.touch_lead_status()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    if new.lead_status is distinct from old.lead_status then
        new.lead_status_updated_at = pg_catalog.now();
    else
        new.lead_status_updated_at = old.lead_status_updated_at;
    end if;
    return new;
end;
$$;
revoke all on function private.touch_lead_status() from public, anon, authenticated, service_role;

drop trigger if exists prospects_touch_lead_status on public.prospects;
create trigger prospects_touch_lead_status
before update on public.prospects
for each row execute function private.touch_lead_status();

-- Existing table-level grants and RLS policies on public.prospects already cover these columns.

commit;
