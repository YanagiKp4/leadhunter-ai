begin;

-- Security hardening for the initial schema. Apply after 0001_initial_schema.sql.
-- This migration is intentionally not a client-side or application-run SQL script.

do $$
declare
    marker_count bigint;
    locked_count bigint;
begin
    if pg_catalog.to_regclass('public.brain_schema_state') is null then
        raise exception 'security marker public.brain_schema_state is missing; apply 0001 first';
    end if;
    execute 'select count(*), count(*) filter (where security_state = ''bootstrap_locked'') '
        || 'from public.brain_schema_state'
        into marker_count, locked_count;
    if marker_count <> 1 or locked_count <> 1 then
        raise exception 'security marker must contain exactly one bootstrap_locked row (found %, locked %)',
            marker_count, locked_count;
    end if;
end;
$$;

do $$
begin
    if exists (select 1 from pg_catalog.pg_roles where rolname = 'leadhunter_fn_owner') then
        raise exception 'leadhunter_fn_owner already exists; audit it before applying this migration';
    end if;
    create role leadhunter_fn_owner
        nologin noinherit nosuperuser nocreatedb nocreaterole noreplication bypassrls;
    -- On Supabase the migration role is not a superuser: it needs SET on the new role
    -- to transfer function ownership below. The SET option is revoked before commit.
    execute pg_catalog.format(
        'grant leadhunter_fn_owner to %I with set true, inherit false', current_user
    );
end;
$$;

-- ALTER ROLE with these attributes needs a superuser on Supabase; verify them instead.
do $$
begin
    if not exists (
        select 1 from pg_catalog.pg_roles
        where rolname = 'leadhunter_fn_owner'
          and not rolcanlogin and not rolinherit and not rolsuper and not rolcreatedb
          and not rolcreaterole and not rolreplication and rolbypassrls
    ) then
        raise exception 'leadhunter_fn_owner does not have the expected attributes';
    end if;
end;
$$;
revoke leadhunter_fn_owner from anon, authenticated, service_role;

create schema if not exists private authorization postgres;
alter schema private owner to postgres;
revoke all on schema private from public, anon, authenticated, service_role;
grant usage on schema private to authenticated, leadhunter_fn_owner;
grant create on schema private to leadhunter_fn_owner;

-- The definer role is non-login and is not granted to application roles.
-- BYPASSRLS is needed for narrowly scoped transactional functions and RLS helpers;
-- table and column privileges below remain the role's data-access boundary.
grant usage on schema public, auth to leadhunter_fn_owner;
grant execute on function auth.uid() to leadhunter_fn_owner;
grant select on public.tenants to leadhunter_fn_owner;
grant insert (name, slug) on public.tenants to leadhunter_fn_owner;
grant select, delete on public.tenant_memberships to leadhunter_fn_owner;
grant insert (tenant_id, user_id, role) on public.tenant_memberships to leadhunter_fn_owner;
grant update (role) on public.tenant_memberships to leadhunter_fn_owner;
grant select (id, email, email_confirmed_at) on auth.users to leadhunter_fn_owner;
grant select (tenant_id, id, approval_status) on public.outreach_drafts to leadhunter_fn_owner;
grant update (approval_status, approved_by, approved_at, updated_at)
    on public.outreach_drafts to leadhunter_fn_owner;

alter table public.outreach_drafts
    add constraint outreach_drafts_tenant_id_id_key unique (tenant_id, id);

alter table public.outreach_drafts
    drop constraint outreach_drafts_approved_by_fkey;
alter table public.outreach_drafts
    add constraint outreach_drafts_approved_by_fkey
    foreign key (approved_by) references auth.users(id) on delete restrict;

alter table public.outreach_drafts
    add constraint outreach_drafts_approval_actor_check check (
        (approval_status in ('pending', 'not_required')
            and approved_by is null and approved_at is null)
        or
        (approval_status in ('approved', 'rejected')
            and approved_by is not null and approved_at is not null)
    );

create table public.tenant_invitations (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references public.tenants(id) on delete cascade,
    email_normalized text not null
        check (email_normalized = lower(btrim(email_normalized)))
        check (position('@' in email_normalized) > 1),
    role text not null check (role in ('admin', 'member', 'viewer')),
    status text not null default 'pending'
        check (status in ('pending', 'accepted', 'revoked', 'expired')),
    invited_by uuid not null references auth.users(id) on delete restrict,
    accepted_by uuid references auth.users(id) on delete restrict,
    accepted_at timestamptz,
    revoked_by uuid references auth.users(id) on delete restrict,
    revoked_at timestamptz,
    revocation_reason text,
    expired_at timestamptz,
    expires_at timestamptz not null,
    created_at timestamptz not null default now(),
    constraint tenant_invitations_lifecycle_check check (
        (status = 'pending'
            and accepted_by is null and accepted_at is null
            and revoked_by is null and revoked_at is null
            and revocation_reason is null and expired_at is null)
        or
        (status = 'accepted'
            and accepted_by is not null and accepted_at is not null
            and revoked_by is null and revoked_at is null
            and revocation_reason is null and expired_at is null)
        or
        (status = 'revoked'
            and accepted_by is null and accepted_at is null
            and revoked_at is not null
            and revocation_reason in ('manager_action', 'inviter_authority_lost')
            and (revoked_by is not null or revocation_reason = 'inviter_authority_lost')
            and expired_at is null)
        or
        (status = 'expired'
            and accepted_by is null and accepted_at is null
            and revoked_by is null and revoked_at is null
            and revocation_reason is null and expired_at is not null)
    )
);

create unique index tenant_invitations_one_pending_per_email
    on public.tenant_invitations (tenant_id, email_normalized)
    where status = 'pending';
create index tenant_invitations_tenant_status
    on public.tenant_invitations (tenant_id, status, created_at desc);

grant select on public.tenant_invitations to leadhunter_fn_owner;
grant insert (tenant_id, email_normalized, role, invited_by, expires_at)
    on public.tenant_invitations to leadhunter_fn_owner;
grant update (status, accepted_by, accepted_at, revoked_by, revoked_at,
    revocation_reason, expired_at) on public.tenant_invitations to leadhunter_fn_owner;

create unique index tenant_memberships_one_owner_per_tenant
    on public.tenant_memberships (tenant_id) where role = 'owner';

do $$
begin
    if exists (
        select t.id
        from public.tenants t
        left join public.tenant_memberships m on m.tenant_id = t.id
        group by t.id
        having count(*) filter (where m.role = 'owner') <> 1
    ) then
        raise exception 'every existing tenant must have exactly one owner before hardening';
    end if;
end;
$$;

create table public.outreach_approval_events (
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references public.tenants(id) on delete restrict,
    outreach_draft_id uuid not null,
    actor_id uuid not null references auth.users(id) on delete restrict,
    action text not null check (action in ('approved', 'rejected')),
    occurred_at timestamptz not null default clock_timestamp(),
    previous_state text not null check (previous_state = 'pending'),
    new_state text not null check (new_state in ('approved', 'rejected')),
    observations text check (observations is null or length(observations) <= 4000),
    constraint outreach_approval_action_matches_state check (action = new_state),
    constraint outreach_approval_draft_tenant_fk
        foreign key (tenant_id, outreach_draft_id)
        references public.outreach_drafts(tenant_id, id) on delete restrict
);
create index outreach_approval_events_tenant_draft_time
    on public.outreach_approval_events (tenant_id, outreach_draft_id, occurred_at desc);
create index outreach_approval_events_tenant_time
    on public.outreach_approval_events (tenant_id, occurred_at desc);
grant insert (tenant_id, outreach_draft_id, actor_id, action,
    previous_state, new_state, observations)
    on public.outreach_approval_events to leadhunter_fn_owner;
grant select (id)
    on public.outreach_approval_events to leadhunter_fn_owner;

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
revoke all on function public.set_updated_at() from public, anon, authenticated, service_role;

create function private.prevent_tenant_id_change()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    if new.tenant_id is distinct from old.tenant_id then
        raise exception 'tenant_id is immutable' using errcode = '23514';
    end if;
    return new;
end;
$$;

create function private.prevent_approval_event_mutation()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    raise exception 'approval events are append-only' using errcode = '42501';
end;
$$;

create function private.assert_exactly_one_tenant_owner()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
    target_tenant_id uuid;
    owner_count bigint;
begin
    if tg_table_name = 'tenants' then
        if tg_op = 'DELETE' then
            target_tenant_id := old.id;
        else
            target_tenant_id := new.id;
        end if;
    elsif tg_op = 'DELETE' then
        target_tenant_id := old.tenant_id;
    else
        target_tenant_id := new.tenant_id;
    end if;

    if exists (select 1 from public.tenants t where t.id = target_tenant_id) then
        select count(*) into owner_count
        from public.tenant_memberships m
        where m.tenant_id = target_tenant_id and m.role = 'owner';
        if owner_count <> 1 then
            raise exception 'tenant must have exactly one owner' using errcode = '23514';
        end if;
    end if;
    return null;
end;
$$;

create function private.revoke_invitations_after_authority_loss()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
    authority_lost boolean := false;
begin
    if tg_op = 'DELETE' then
        authority_lost := old.role in ('owner', 'admin');
    else
        authority_lost := old.role in ('owner', 'admin')
            and new.role not in ('owner', 'admin');
    end if;

    if authority_lost then
        update public.tenant_invitations i
        set status = 'revoked',
            revoked_by = auth.uid(),
            revoked_at = pg_catalog.clock_timestamp(),
            revocation_reason = 'inviter_authority_lost'
        where i.tenant_id = old.tenant_id
          and i.invited_by = old.user_id
          and i.status = 'pending';
    end if;
    return null;
end;
$$;

create function private.has_tenant_role(target_tenant_id uuid, allowed_roles text[])
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select auth.uid() is not null and exists (
        select 1
        from public.tenant_memberships m
        where m.tenant_id = target_tenant_id
          and m.user_id = auth.uid()
          and m.role = any (allowed_roles)
    );
$$;

-- Fixed-capability helpers: policies do not accept a caller-selected permission set.
create function private.is_tenant_member(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner','admin','member','viewer']::text[]); $$;
create function private.can_write_tenant(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner','admin','member']::text[]); $$;
create function private.can_delete_tenant_data(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner','admin']::text[]); $$;
create function private.is_tenant_manager(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner','admin']::text[]); $$;
create function private.is_tenant_owner(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner']::text[]); $$;

create function private.bootstrap_tenant(tenant_name text, tenant_slug text)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := auth.uid();
    created_tenant_id uuid;
begin
    if actor_id is null then
        raise exception 'authentication required' using errcode = '28000';
    end if;
    if tenant_name is null or length(btrim(tenant_name)) = 0
       or tenant_slug is null or length(btrim(tenant_slug)) = 0 then
        raise exception 'tenant name and slug are required' using errcode = '22023';
    end if;

    insert into public.tenants (name, slug)
    values (btrim(tenant_name), lower(btrim(tenant_slug)))
    returning id into created_tenant_id;

    insert into public.tenant_memberships (tenant_id, user_id, role)
    values (created_tenant_id, actor_id, 'owner');
    return created_tenant_id;
end;
$$;

create function private.create_tenant_invitation(
    target_tenant_id uuid, invite_email text, invited_role text
) returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := auth.uid();
    normalized_email text := lower(btrim(invite_email));
    actor_role text;
    existing_invitation_id uuid;
    existing_user_id uuid;
begin
    if actor_id is null then
        raise exception 'authentication required' using errcode = '28000';
    end if;
    select m.role into actor_role from public.tenant_memberships m
    where m.tenant_id = target_tenant_id and m.user_id = actor_id
    for share;
    if actor_role is null or actor_role not in ('owner', 'admin') then
        raise exception 'tenant manager required' using errcode = '42501';
    end if;
    if invited_role is null or invited_role not in ('admin', 'member', 'viewer') then
        raise exception 'invalid invitation role' using errcode = '22023';
    end if;
    if invited_role = 'admin' and actor_role <> 'owner' then
        raise exception 'only the owner may invite an admin' using errcode = '42501';
    end if;
    if normalized_email is null or position('@' in normalized_email) <= 1 then
        raise exception 'valid invitation email required' using errcode = '22023';
    end if;

    update public.tenant_invitations i
    set status = 'expired', expired_at = pg_catalog.clock_timestamp()
    where i.tenant_id = target_tenant_id
      and i.email_normalized = normalized_email
      and i.status = 'pending'
      and i.expires_at <= pg_catalog.now();

    select u.id into existing_user_id from auth.users u
    where lower(u.email) = normalized_email
    limit 1;
    if existing_user_id is not null and exists (
        select 1 from public.tenant_memberships m
        where m.tenant_id = target_tenant_id and m.user_id = existing_user_id
    ) then
        raise exception 'user already belongs to tenant' using errcode = '23505';
    end if;

    select i.id into existing_invitation_id from public.tenant_invitations i
    where i.tenant_id = target_tenant_id
      and i.email_normalized = normalized_email
      and i.status = 'pending'
    for update;
    if existing_invitation_id is not null then
        return existing_invitation_id;
    end if;

    begin
        insert into public.tenant_invitations (
            tenant_id, email_normalized, role, invited_by, expires_at
        ) values (
            target_tenant_id, normalized_email, invited_role, actor_id,
            pg_catalog.now() + interval '7 days'
        ) returning id into existing_invitation_id;
    exception when unique_violation then
        select i.id into existing_invitation_id from public.tenant_invitations i
        where i.tenant_id = target_tenant_id
          and i.email_normalized = normalized_email
          and i.status = 'pending';
    end;
    return existing_invitation_id;
end;
$$;

create function private.accept_tenant_invitation(target_invitation_id uuid)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := auth.uid();
    actor_email text;
    confirmed_at timestamptz;
    current_actor_email text;
    current_confirmed_at timestamptz;
    target_tenant_id uuid;
    target_inviter_id uuid;
    target_email text;
    invitation public.tenant_invitations%rowtype;
    inviter_role text;
begin
    if actor_id is null then
        raise exception 'authentication required' using errcode = '28000';
    end if;

    select lower(btrim(u.email)), u.email_confirmed_at into actor_email, confirmed_at
    from auth.users u where u.id = actor_id;
    if actor_email is null or actor_email = '' or confirmed_at is null then
        raise exception 'invitation unavailable for this account' using errcode = '42501';
    end if;

    -- This unlocked lookup is only a locator. Do not inspect or return status here.
    select i.tenant_id, i.invited_by, i.email_normalized
    into target_tenant_id, target_inviter_id, target_email
    from public.tenant_invitations i
    where i.id = target_invitation_id;
    if not found or target_email is distinct from actor_email then
        raise exception 'invitation unavailable for this account' using errcode = '42501';
    end if;

    -- Global lock order: inviter membership, then invitation.
    select m.role into inviter_role from public.tenant_memberships m
    where m.tenant_id = target_tenant_id and m.user_id = target_inviter_id
    for share;

    select i.* into invitation from public.tenant_invitations i
    where i.id = target_invitation_id
    for update;
    if not found then
        raise exception 'invitation unavailable for this account' using errcode = '42501';
    end if;

    -- Revalidate the verified identity and recipient after both locks are held.
    select lower(btrim(u.email)), u.email_confirmed_at
    into current_actor_email, current_confirmed_at
    from auth.users u where u.id = actor_id;
    if current_actor_email is null or current_actor_email = ''
       or current_confirmed_at is null
       or invitation.tenant_id is distinct from target_tenant_id
       or invitation.invited_by is distinct from target_inviter_id
       or invitation.email_normalized is distinct from target_email
       or invitation.email_normalized is distinct from current_actor_email then
        raise exception 'invitation unavailable for this account' using errcode = '42501';
    end if;

    if invitation.status = 'accepted' and invitation.accepted_by = actor_id then
        return 'already_accepted';
    end if;
    if invitation.status <> 'pending' then
        return invitation.status;
    end if;
    if invitation.expires_at <= pg_catalog.now() then
        update public.tenant_invitations
        set status = 'expired', expired_at = pg_catalog.clock_timestamp()
        where id = invitation.id;
        return 'expired';
    end if;

    -- The locked membership row keeps this authority check current through commit.
    if inviter_role is null or inviter_role not in ('owner', 'admin')
       or (invitation.role = 'admin' and inviter_role <> 'owner') then
        update public.tenant_invitations
        set status = 'revoked', revoked_at = pg_catalog.clock_timestamp(),
            revocation_reason = 'inviter_authority_lost'
        where id = invitation.id;
        return 'revoked';
    end if;

    if exists (
        select 1 from public.tenant_memberships m
        where m.tenant_id = invitation.tenant_id and m.user_id = actor_id
    ) then
        update public.tenant_invitations
        set status = 'accepted', accepted_by = actor_id, accepted_at = pg_catalog.clock_timestamp()
        where id = invitation.id;
        return 'already_member';
    end if;

    insert into public.tenant_memberships (tenant_id, user_id, role)
    values (invitation.tenant_id, actor_id, invitation.role);
    update public.tenant_invitations
    set status = 'accepted', accepted_by = actor_id, accepted_at = pg_catalog.clock_timestamp()
    where id = invitation.id;
    return 'accepted';
end;
$$;

create function private.revoke_tenant_invitation(target_invitation_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := auth.uid();
    target_tenant_id uuid;
    invitation public.tenant_invitations%rowtype;
    actor_role text;
begin
    if actor_id is null then
        raise exception 'authentication required' using errcode = '28000';
    end if;
    -- Unlocked locator only; acquire membership before the invitation row.
    select i.tenant_id into target_tenant_id
    from public.tenant_invitations i
    where i.id = target_invitation_id;
    if not found then
        raise exception 'invitation unavailable or not authorized' using errcode = '42501';
    end if;
    select m.role into actor_role from public.tenant_memberships m
    where m.tenant_id = target_tenant_id and m.user_id = actor_id
    for share;
    if actor_role is null or actor_role not in ('owner', 'admin') then
        raise exception 'invitation unavailable or not authorized' using errcode = '42501';
    end if;

    select i.* into invitation from public.tenant_invitations i
    where i.id = target_invitation_id
    for update;
    if not found or invitation.tenant_id is distinct from target_tenant_id then
        raise exception 'invitation unavailable or not authorized' using errcode = '42501';
    end if;
    -- actor_role remains protected by FOR SHARE while invitation state is re-read.
    if actor_role not in ('owner', 'admin')
       or (invitation.role = 'admin' and actor_role <> 'owner') then
        raise exception 'invitation unavailable or not authorized' using errcode = '42501';
    end if;
    if invitation.status = 'pending' then
        update public.tenant_invitations
        set status = 'revoked', revoked_by = actor_id,
            revoked_at = pg_catalog.clock_timestamp(), revocation_reason = 'manager_action'
        where id = invitation.id;
    end if;
end;
$$;

create function private.remove_tenant_member(target_tenant_id uuid, target_user_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := auth.uid();
    actor_role text;
    target_role text;
begin
    if actor_id is null then
        raise exception 'authentication required' using errcode = '28000';
    end if;
    select m.role into actor_role from public.tenant_memberships m
    where m.tenant_id = target_tenant_id and m.user_id = actor_id
    for share;
    select m.role into target_role from public.tenant_memberships m
    where m.tenant_id = target_tenant_id and m.user_id = target_user_id
    for update;
    if target_role is null then
        raise exception 'membership not found' using errcode = 'P0002';
    end if;
    if target_role = 'owner' then
        raise exception 'transfer ownership before removing the owner' using errcode = '42501';
    end if;
    if actor_id <> target_user_id then
        if actor_role = 'owner' then
            null;
        elsif actor_role = 'admin' and target_role in ('member', 'viewer') then
            null;
        else
            raise exception 'not authorized to remove member' using errcode = '42501';
        end if;
    elsif actor_role is null then
        raise exception 'membership not found' using errcode = 'P0002';
    end if;

    delete from public.tenant_memberships
    where tenant_id = target_tenant_id and user_id = target_user_id;
end;
$$;

create function private.transfer_tenant_ownership(target_tenant_id uuid, new_owner_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := auth.uid();
    current_owner_id uuid;
begin
    if actor_id is null then
        raise exception 'authentication required' using errcode = '28000';
    end if;
    select m.user_id into current_owner_id from public.tenant_memberships m
    where m.tenant_id = target_tenant_id and m.role = 'owner'
    for update;
    if current_owner_id is distinct from actor_id then
        raise exception 'only the current owner may transfer ownership' using errcode = '42501';
    end if;
    if new_owner_id = actor_id or not exists (
        select 1 from public.tenant_memberships m
        where m.tenant_id = target_tenant_id and m.user_id = new_owner_id
    ) then
        raise exception 'new owner must be another tenant member' using errcode = '22023';
    end if;

    update public.tenant_memberships set role = 'admin'
    where tenant_id = target_tenant_id and user_id = actor_id;
    update public.tenant_memberships set role = 'owner'
    where tenant_id = target_tenant_id and user_id = new_owner_id;
end;
$$;

create function private.change_tenant_member_role(
    target_tenant_id uuid, target_user_id uuid, new_role text
) returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := auth.uid();
    actor_role text;
    target_role text;
begin
    if actor_id is null then
        raise exception 'authentication required' using errcode = '28000';
    end if;
    if new_role is null or new_role not in ('admin', 'member', 'viewer') then
        raise exception 'role must be admin, member, or viewer' using errcode = '22023';
    end if;
    select m.role into actor_role from public.tenant_memberships m
    where m.tenant_id = target_tenant_id and m.user_id = actor_id
    for share;
    if actor_role is distinct from 'owner' then
        raise exception 'only the owner may change member roles' using errcode = '42501';
    end if;
    select m.role into target_role from public.tenant_memberships m
    where m.tenant_id = target_tenant_id and m.user_id = target_user_id
    for update;
    if target_role is null then
        raise exception 'membership not found' using errcode = 'P0002';
    end if;
    if target_role = 'owner' or target_user_id = actor_id then
        raise exception 'use ownership transfer for the owner' using errcode = '42501';
    end if;
    update public.tenant_memberships set role = new_role
    where tenant_id = target_tenant_id and user_id = target_user_id;
end;
$$;

create function private.approve_outreach_draft(
    target_tenant_id uuid, target_draft_id uuid, decision text, observation text
) returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := auth.uid();
    actor_role text;
    event_id uuid;
    updated_draft_id uuid;
begin
    if actor_id is null then
        raise exception 'authentication required' using errcode = '28000';
    end if;
    if decision is null or decision not in ('approved', 'rejected') then
        raise exception 'invalid approval decision' using errcode = '22023';
    end if;
    select m.role into actor_role from public.tenant_memberships m
    where m.tenant_id = target_tenant_id and m.user_id = actor_id
    for share;
    if actor_role is null or actor_role not in ('owner', 'admin') then
        raise exception 'owner or admin required' using errcode = '42501';
    end if;

    update public.outreach_drafts d
    set approval_status = decision,
        approved_by = actor_id,
        approved_at = pg_catalog.clock_timestamp(),
        updated_at = pg_catalog.clock_timestamp()
    where d.tenant_id = target_tenant_id
      and d.id = target_draft_id
      and d.approval_status = 'pending'
    returning d.id into updated_draft_id;
    if not found then
        raise exception 'pending draft not found' using errcode = 'P0002';
    end if;

    insert into public.outreach_approval_events (
        tenant_id, outreach_draft_id, actor_id, action,
        previous_state, new_state, observations
    ) values (
        target_tenant_id, target_draft_id, actor_id, decision,
        'pending', decision, nullif(btrim(observation), '')
    ) returning id into event_id;
    return event_id;
end;
$$;

-- Public entry points are SECURITY INVOKER only. They carry no actor or role parameter.
create function public.create_tenant(tenant_name text, tenant_slug text)
returns uuid language sql security invoker set search_path = ''
as $$ select private.bootstrap_tenant(tenant_name, tenant_slug); $$;
create function public.invite_tenant_member(target_tenant_id uuid, invite_email text, invited_role text)
returns uuid language sql security invoker set search_path = ''
as $$ select private.create_tenant_invitation(target_tenant_id, invite_email, invited_role); $$;
create function public.accept_tenant_invitation(target_invitation_id uuid)
returns text language sql security invoker set search_path = ''
as $$ select private.accept_tenant_invitation(target_invitation_id); $$;
create function public.revoke_tenant_invitation(target_invitation_id uuid)
returns void language sql security invoker set search_path = ''
as $$ select private.revoke_tenant_invitation(target_invitation_id); $$;
create function public.remove_tenant_member(target_tenant_id uuid, target_user_id uuid)
returns void language sql security invoker set search_path = ''
as $$ select private.remove_tenant_member(target_tenant_id, target_user_id); $$;
create function public.transfer_tenant_ownership(target_tenant_id uuid, new_owner_id uuid)
returns void language sql security invoker set search_path = ''
as $$ select private.transfer_tenant_ownership(target_tenant_id, new_owner_id); $$;
create function public.change_tenant_member_role(
    target_tenant_id uuid, target_user_id uuid, new_role text
) returns void language sql security invoker set search_path = ''
as $$ select private.change_tenant_member_role(target_tenant_id, target_user_id, new_role); $$;
create function public.approve_outreach_draft(
    target_tenant_id uuid, target_draft_id uuid, decision text, observation text default null
) returns uuid language sql security invoker set search_path = ''
as $$ select private.approve_outreach_draft(target_tenant_id, target_draft_id, decision, observation); $$;

-- Transfer ownership of all internal functions to the dedicated non-login role.
alter function private.prevent_tenant_id_change() owner to leadhunter_fn_owner;
alter function private.prevent_approval_event_mutation() owner to leadhunter_fn_owner;
alter function private.assert_exactly_one_tenant_owner() owner to leadhunter_fn_owner;
alter function private.revoke_invitations_after_authority_loss() owner to leadhunter_fn_owner;
alter function private.has_tenant_role(uuid, text[]) owner to leadhunter_fn_owner;
alter function private.is_tenant_member(uuid) owner to leadhunter_fn_owner;
alter function private.can_write_tenant(uuid) owner to leadhunter_fn_owner;
alter function private.can_delete_tenant_data(uuid) owner to leadhunter_fn_owner;
alter function private.is_tenant_manager(uuid) owner to leadhunter_fn_owner;
alter function private.is_tenant_owner(uuid) owner to leadhunter_fn_owner;
alter function private.bootstrap_tenant(text, text) owner to leadhunter_fn_owner;
alter function private.create_tenant_invitation(uuid, text, text) owner to leadhunter_fn_owner;
alter function private.accept_tenant_invitation(uuid) owner to leadhunter_fn_owner;
alter function private.revoke_tenant_invitation(uuid) owner to leadhunter_fn_owner;
alter function private.remove_tenant_member(uuid, uuid) owner to leadhunter_fn_owner;
alter function private.transfer_tenant_ownership(uuid, uuid) owner to leadhunter_fn_owner;
alter function private.change_tenant_member_role(uuid, uuid, text) owner to leadhunter_fn_owner;
alter function private.approve_outreach_draft(uuid, uuid, text, text) owner to leadhunter_fn_owner;

-- Remove any legacy policies before installing the hardened rules.
drop policy if exists tenants_member_select on public.tenants;
drop policy if exists memberships_self_select on public.tenant_memberships;
drop policy if exists prospects_tenant_access on public.prospects;
drop policy if exists prospect_sources_tenant_access on public.prospect_sources;
drop policy if exists research_observations_tenant_access on public.research_observations;
drop policy if exists digital_audits_tenant_access on public.digital_audits;
drop policy if exists prospect_scores_tenant_access on public.prospect_scores;
drop policy if exists workflow_runs_tenant_access on public.workflow_runs;
drop policy if exists outreach_drafts_tenant_access on public.outreach_drafts;
alter table public.tenants enable row level security;
alter table public.tenant_memberships enable row level security;
alter table public.prospects enable row level security;
alter table public.prospect_sources enable row level security;
alter table public.research_observations enable row level security;
alter table public.digital_audits enable row level security;
alter table public.prospect_scores enable row level security;
alter table public.workflow_runs enable row level security;
alter table public.outreach_drafts enable row level security;
alter table public.tenant_invitations enable row level security;
alter table public.outreach_approval_events enable row level security;

alter table public.tenants force row level security;
alter table public.tenant_memberships force row level security;
alter table public.prospects force row level security;
alter table public.prospect_sources force row level security;
alter table public.research_observations force row level security;
alter table public.digital_audits force row level security;
alter table public.prospect_scores force row level security;
alter table public.workflow_runs force row level security;
alter table public.outreach_drafts force row level security;
alter table public.tenant_invitations force row level security;
alter table public.outreach_approval_events force row level security;

-- Explicit table grants: RLS remains the row-level authorization boundary.
revoke all on public.tenants, public.tenant_memberships,
    public.prospects, public.prospect_sources, public.research_observations,
    public.digital_audits, public.prospect_scores, public.workflow_runs,
    public.outreach_drafts, public.tenant_invitations,
    public.outreach_approval_events from public, anon, authenticated, service_role;

-- Backend-only readiness access; this role must never be exposed to a frontend.
grant select on public.brain_schema_state to service_role;

grant select on public.tenants, public.tenant_memberships,
    public.prospects, public.prospect_sources, public.research_observations,
    public.digital_audits, public.prospect_scores, public.workflow_runs,
    public.outreach_drafts, public.tenant_invitations,
    public.outreach_approval_events to authenticated;
grant insert, update, delete on public.prospects, public.prospect_sources,
    public.research_observations, public.digital_audits, public.prospect_scores,
    public.workflow_runs to authenticated;
grant insert (tenant_id, prospect_id, workflow_run_id, subject, body, channel)
    on public.outreach_drafts to authenticated;
grant update (subject, body, channel) on public.outreach_drafts to authenticated;

-- Tenant identity is immutable on every tenant-scoped relation.
create trigger tenant_memberships_tenant_id_immutable
before update of tenant_id on public.tenant_memberships
for each row execute function private.prevent_tenant_id_change();
create trigger prospects_tenant_id_immutable
before update of tenant_id on public.prospects
for each row execute function private.prevent_tenant_id_change();
create trigger prospect_sources_tenant_id_immutable
before update of tenant_id on public.prospect_sources
for each row execute function private.prevent_tenant_id_change();
create trigger research_observations_tenant_id_immutable
before update of tenant_id on public.research_observations
for each row execute function private.prevent_tenant_id_change();
create trigger digital_audits_tenant_id_immutable
before update of tenant_id on public.digital_audits
for each row execute function private.prevent_tenant_id_change();
create trigger prospect_scores_tenant_id_immutable
before update of tenant_id on public.prospect_scores
for each row execute function private.prevent_tenant_id_change();
create trigger workflow_runs_tenant_id_immutable
before update of tenant_id on public.workflow_runs
for each row execute function private.prevent_tenant_id_change();
create trigger outreach_drafts_tenant_id_immutable
before update of tenant_id on public.outreach_drafts
for each row execute function private.prevent_tenant_id_change();
create trigger tenant_invitations_tenant_id_immutable
before update of tenant_id on public.tenant_invitations
for each row execute function private.prevent_tenant_id_change();
create trigger outreach_approval_events_append_only
before update or delete on public.outreach_approval_events
for each row execute function private.prevent_approval_event_mutation();

create constraint trigger tenant_memberships_exactly_one_owner
after insert or update or delete on public.tenant_memberships
deferrable initially deferred
for each row execute function private.assert_exactly_one_tenant_owner();
create constraint trigger tenants_exactly_one_owner
after insert or update on public.tenants
deferrable initially deferred
for each row execute function private.assert_exactly_one_tenant_owner();
create trigger tenant_memberships_revoke_lost_authority_invites
after update of role or delete on public.tenant_memberships
for each row execute function private.revoke_invitations_after_authority_loss();

create policy tenants_member_select on public.tenants
for select to authenticated using (private.is_tenant_member(id));
create policy memberships_member_select on public.tenant_memberships
for select to authenticated using (
    user_id = (select auth.uid()) or private.is_tenant_manager(tenant_id)
);
create policy prospects_member_select on public.prospects
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy prospects_member_insert on public.prospects
for insert to authenticated with check (private.can_write_tenant(tenant_id));
create policy prospects_member_update on public.prospects
for update to authenticated using (private.can_write_tenant(tenant_id))
with check (private.can_write_tenant(tenant_id));
create policy prospects_manager_delete on public.prospects
for delete to authenticated using (private.can_delete_tenant_data(tenant_id));

create policy prospect_sources_member_select on public.prospect_sources
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy prospect_sources_member_insert on public.prospect_sources
for insert to authenticated with check (private.can_write_tenant(tenant_id));
create policy prospect_sources_member_update on public.prospect_sources
for update to authenticated using (private.can_write_tenant(tenant_id))
with check (private.can_write_tenant(tenant_id));
create policy prospect_sources_manager_delete on public.prospect_sources
for delete to authenticated using (private.can_delete_tenant_data(tenant_id));

create policy research_observations_member_select on public.research_observations
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy research_observations_member_insert on public.research_observations
for insert to authenticated with check (private.can_write_tenant(tenant_id));
create policy research_observations_member_update on public.research_observations
for update to authenticated using (private.can_write_tenant(tenant_id))
with check (private.can_write_tenant(tenant_id));
create policy research_observations_manager_delete on public.research_observations
for delete to authenticated using (private.can_delete_tenant_data(tenant_id));

create policy digital_audits_member_select on public.digital_audits
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy digital_audits_member_insert on public.digital_audits
for insert to authenticated with check (private.can_write_tenant(tenant_id));
create policy digital_audits_member_update on public.digital_audits
for update to authenticated using (private.can_write_tenant(tenant_id))
with check (private.can_write_tenant(tenant_id));
create policy digital_audits_manager_delete on public.digital_audits
for delete to authenticated using (private.can_delete_tenant_data(tenant_id));

create policy prospect_scores_member_select on public.prospect_scores
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy prospect_scores_member_insert on public.prospect_scores
for insert to authenticated with check (private.can_write_tenant(tenant_id));
create policy prospect_scores_member_update on public.prospect_scores
for update to authenticated using (private.can_write_tenant(tenant_id))
with check (private.can_write_tenant(tenant_id));
create policy prospect_scores_manager_delete on public.prospect_scores
for delete to authenticated using (private.can_delete_tenant_data(tenant_id));

create policy workflow_runs_member_select on public.workflow_runs
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy workflow_runs_member_insert on public.workflow_runs
for insert to authenticated with check (private.can_write_tenant(tenant_id));
create policy workflow_runs_member_update on public.workflow_runs
for update to authenticated using (private.can_write_tenant(tenant_id))
with check (private.can_write_tenant(tenant_id));
create policy workflow_runs_manager_delete on public.workflow_runs
for delete to authenticated using (private.can_delete_tenant_data(tenant_id));

create policy outreach_drafts_member_select on public.outreach_drafts
for select to authenticated using (private.is_tenant_member(tenant_id));
create policy outreach_drafts_member_insert on public.outreach_drafts
for insert to authenticated with check (
    private.can_write_tenant(tenant_id)
    and approval_status = 'pending'
    and approved_by is null and approved_at is null
);
create policy outreach_drafts_member_update_pending on public.outreach_drafts
for update to authenticated using (
    private.can_write_tenant(tenant_id) and approval_status = 'pending'
) with check (
    private.can_write_tenant(tenant_id) and approval_status = 'pending'
);

create policy tenant_invitations_manager_select on public.tenant_invitations
for select to authenticated using (private.is_tenant_manager(tenant_id));
create policy outreach_approval_events_member_select on public.outreach_approval_events
for select to authenticated using (private.is_tenant_member(tenant_id));

-- No direct write grants or RLS write policies for tenant bootstrap, membership,
-- invitations, approvals, or approval history. Those writes use fixed RPC entrypoints.

-- The internal functions are not exposed by PostgREST. Only the public invoker
-- wrappers below are intended API entrypoints.
revoke all on all functions in schema private from public, anon, authenticated, service_role;
grant execute on function private.is_tenant_member(uuid),
    private.can_write_tenant(uuid), private.can_delete_tenant_data(uuid),
    private.is_tenant_manager(uuid), private.is_tenant_owner(uuid)
    to authenticated;
grant execute on function private.bootstrap_tenant(text, text),
    private.create_tenant_invitation(uuid, text, text),
    private.accept_tenant_invitation(uuid), private.revoke_tenant_invitation(uuid),
    private.remove_tenant_member(uuid, uuid),
    private.transfer_tenant_ownership(uuid, uuid),
    private.change_tenant_member_role(uuid, uuid, text),
    private.approve_outreach_draft(uuid, uuid, text, text)
    to authenticated;

revoke all on function public.create_tenant(text, text),
    public.invite_tenant_member(uuid, text, text),
    public.accept_tenant_invitation(uuid), public.revoke_tenant_invitation(uuid),
    public.remove_tenant_member(uuid, uuid),
    public.transfer_tenant_ownership(uuid, uuid),
    public.change_tenant_member_role(uuid, uuid, text),
    public.approve_outreach_draft(uuid, uuid, text, text)
    from public, anon, authenticated, service_role;
grant execute on function public.create_tenant(text, text),
    public.invite_tenant_member(uuid, text, text),
    public.accept_tenant_invitation(uuid), public.revoke_tenant_invitation(uuid),
    public.remove_tenant_member(uuid, uuid),
    public.transfer_tenant_ownership(uuid, uuid),
    public.change_tenant_member_role(uuid, uuid, text),
    public.approve_outreach_draft(uuid, uuid, text, text)
    to authenticated;

revoke all on function public.set_updated_at() from public, anon, authenticated, service_role;
revoke all on function private.prevent_tenant_id_change(),
    private.prevent_approval_event_mutation(),
    private.assert_exactly_one_tenant_owner(),
    private.revoke_invitations_after_authority_loss()
    from public, anon, authenticated, service_role;

-- CREATE is needed only while this migration creates and transfers the functions.
revoke create on schema private from leadhunter_fn_owner;
-- The migration role keeps no ability to act as the definer role.
do $$
begin
    execute pg_catalog.format('revoke set option for leadhunter_fn_owner from %I', current_user);
end;
$$;

do $$
declare
    affected_rows bigint;
begin
    update public.brain_schema_state
    set security_state = 'ready', updated_at = pg_catalog.now()
    where singleton is true and security_state = 'bootstrap_locked';
    get diagnostics affected_rows = row_count;
    if affected_rows <> 1 then
        raise exception 'security marker transition to ready updated % rows; expected exactly one',
            affected_rows;
    end if;
end;
$$;

commit;
