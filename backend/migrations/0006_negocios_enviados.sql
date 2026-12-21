begin;

-- Businesses already sent to the owner's Telegram, so app/daily.py never repeats one.
create table public.negocios_enviados (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references public.tenants(id) on delete cascade,
    external_id text not null check (length(btrim(external_id)) between 1 and 200),
    telefono text check (length(telefono) <= 40),
    enviado_en timestamptz not null default now(),
    unique (tenant_id, external_id)
);

alter table public.negocios_enviados enable row level security;
alter table public.negocios_enviados force row level security;

-- Supabase may grant new public tables to the API roles by default: start from nothing.
revoke all on public.negocios_enviados from public, anon, authenticated, service_role;

-- Only the daily task (backend key) uses it: it reads and adds, never changes or deletes.
grant select (tenant_id, external_id, telefono), insert (tenant_id, external_id, telefono)
    on public.negocios_enviados to service_role;

-- It also skips what is already in "Mis leads": just the id and the phone, read only.
grant select (tenant_id, external_id, phone) on public.prospects to service_role;

commit;
