begin;

-- People who ask for a service on the agency's website (not prospects found by Brain).
-- Requires 0004: the policies use the private helpers it repaired for Supabase.
do $$
begin
    if pg_catalog.to_regprocedure('private.auth_uid()') is null then
        raise exception '0005_interesados.sql requires 0004_supabase_auth_access.sql';
    end if;
end;
$$;

create table public.interesados (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references public.tenants(id) on delete cascade,
    nombre text not null check (length(btrim(nombre)) between 2 and 80),
    negocio text not null check (length(btrim(negocio)) between 2 and 120),
    -- Peruvian mobile ready for wa.me: 51 + 9 digits.
    whatsapp text not null check (whatsapp ~ '^519[0-9]{8}$'),
    distrito text not null check (length(btrim(distrito)) between 2 and 80),
    servicio text not null check (length(btrim(servicio)) between 2 and 80),
    mensaje text check (length(mensaje) <= 1000),
    -- Same values as prospects.lead_status, so the panel reuses its labels.
    estado text not null default 'new' check (estado in (
        'new', 'contacted', 'interested', 'proposal_sent', 'won', 'lost', 'discarded'
    )),
    -- Nothing is stored without consent. The date is set by the database, not by the form.
    consentimiento boolean not null check (consentimiento),
    consentimiento_fecha timestamptz not null default now(),
    origen text not null default 'web' check (length(btrim(origen)) between 1 and 60),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index idx_interesados_tenant_created
    on public.interesados (tenant_id, created_at desc);

create trigger set_interesados_updated_at
before update on public.interesados
for each row execute function public.set_updated_at();
create trigger interesados_tenant_id_immutable
before update of tenant_id on public.interesados
for each row execute function private.prevent_tenant_id_change();

alter table public.interesados enable row level security;
alter table public.interesados force row level security;

-- Supabase may grant new public tables to the API roles by default: start from nothing.
revoke all on public.interesados from public, anon, authenticated, service_role;

-- Members read; owner, admin and member change the status; owner and admin delete.
grant select, delete on public.interesados to authenticated;
grant update (estado) on public.interesados to authenticated;

-- The form's Worker can only add rows: it cannot read, change or delete them.
grant insert (tenant_id, nombre, negocio, whatsapp, distrito, servicio, mensaje, consentimiento, origen)
    on public.interesados to service_role;

create policy interesados_member_select on public.interesados
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy interesados_member_update on public.interesados
for update to authenticated using (private.can_write_tenant(tenant_id))
with check (private.can_write_tenant(tenant_id));
create policy interesados_manager_delete on public.interesados
for delete to authenticated using (private.can_delete_tenant_data(tenant_id));

commit;
