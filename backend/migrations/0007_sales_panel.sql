begin;

-- Sales panel of the agency (bjk-digital, /panel): what was agreed with each contact, the next step and
-- the payments. One contact is either a business found by Brain (prospects) or a person from the
-- website form (interesados); their status stays where it was, so Brain and the panel share it.
do $$
begin
    if pg_catalog.to_regclass('public.interesados') is null then
        raise exception '0007_sales_panel.sql requires 0005_interesados.sql';
    end if;
end;
$$;

alter table public.interesados
    add constraint interesados_tenant_id_id_key unique (tenant_id, id);

create table public.seguimientos (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references public.tenants(id) on delete cascade,
    prospect_id uuid,
    interesado_id uuid,
    servicio text check (length(servicio) <= 80),
    -- Soles. monto: price of the project. mensual: maintenance per month.
    monto numeric(10, 2) check (monto >= 0),
    mensual numeric(10, 2) check (mensual >= 0),
    proximo_paso text check (length(proximo_paso) <= 200),
    proxima_fecha date,
    -- Only for people from the website: the notes of a prospect are prospects.lead_notes.
    notas text check (length(notas) <= 2000),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint seguimientos_one_contact check (num_nonnulls(prospect_id, interesado_id) = 1),
    unique (tenant_id, id),
    unique (tenant_id, prospect_id),
    unique (tenant_id, interesado_id),
    foreign key (tenant_id, prospect_id)
        references public.prospects(tenant_id, id) on delete cascade,
    foreign key (tenant_id, interesado_id)
        references public.interesados(tenant_id, id) on delete cascade
);

create table public.cobros (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references public.tenants(id) on delete cascade,
    -- Becomes null when the person asks to be deleted: the income stays, without their data.
    seguimiento_id uuid,
    monto numeric(10, 2) not null check (monto > 0),
    fecha date not null,
    concepto text not null check (concepto in ('adelanto', 'saldo', 'mantenimiento', 'otro')),
    created_at timestamptz not null default now(),
    foreign key (tenant_id, seguimiento_id)
        references public.seguimientos(tenant_id, id) on delete set null (seguimiento_id)
);

create index idx_cobros_tenant_fecha on public.cobros (tenant_id, fecha desc);
create index idx_cobros_tenant_seguimiento on public.cobros (tenant_id, seguimiento_id);

create trigger set_seguimientos_updated_at
before update on public.seguimientos
for each row execute function public.set_updated_at();
create trigger seguimientos_tenant_id_immutable
before update of tenant_id on public.seguimientos
for each row execute function private.prevent_tenant_id_change();

alter table public.seguimientos enable row level security;
alter table public.seguimientos force row level security;
alter table public.cobros enable row level security;
alter table public.cobros force row level security;

-- Supabase may grant new public tables to the API roles by default: start from nothing.
revoke all on public.seguimientos, public.cobros from public, anon, authenticated, service_role;

-- Only people who signed in, and only inside their company. The daily task and the form get nothing.
grant select, insert, update, delete on public.seguimientos to authenticated;
grant select, insert, delete on public.cobros to authenticated;

create policy seguimientos_member_select on public.seguimientos
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy seguimientos_member_insert on public.seguimientos
for insert to authenticated with check (private.can_write_tenant(tenant_id));
create policy seguimientos_member_update on public.seguimientos
for update to authenticated using (private.can_write_tenant(tenant_id))
with check (private.can_write_tenant(tenant_id));
create policy seguimientos_manager_delete on public.seguimientos
for delete to authenticated using (private.can_delete_tenant_data(tenant_id));

create policy cobros_member_select on public.cobros
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy cobros_member_insert on public.cobros
for insert to authenticated with check (private.can_write_tenant(tenant_id));
create policy cobros_manager_delete on public.cobros
for delete to authenticated using (private.can_delete_tenant_data(tenant_id));

commit;
