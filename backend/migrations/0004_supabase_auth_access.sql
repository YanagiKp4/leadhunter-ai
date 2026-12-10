begin;

-- Supabase compatibility: on Supabase the migration role (postgres) has USAGE on schema auth
-- without GRANT OPTION, so 0002's "grant usage on schema auth to leadhunter_fn_owner" was
-- silently ignored and every definer function failed with "permission denied for schema auth".
-- The definer role now reads the caller id from the request JWT settings directly and reaches
-- auth.users only through two narrow helpers owned by the migration role.
do $$
begin
    if not exists (select 1 from public.brain_schema_state where security_state = 'ready') then
        raise exception '0004 requires brain_schema_state = ready (apply 0001-0003 first)';
    end if;
end;
$$;

-- Same logic as Supabase's auth.uid(), without touching schema auth.
create or replace function private.auth_uid()
returns uuid
language sql
stable
set search_path = ''
as $$
    select coalesce(
        nullif(pg_catalog.current_setting('request.jwt.claim.sub', true), '')::uuid,
        (nullif(pg_catalog.current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')::uuid
    );
$$;

create or replace function private.auth_user_identity(target_user_id uuid)
returns table (email text, email_confirmed_at timestamptz)
language sql
stable
security definer
set search_path = ''
as $$
    select u.email::text, u.email_confirmed_at from auth.users u where u.id = target_user_id;
$$;

create or replace function private.auth_user_id_by_email(normalized_email text)
returns uuid
language sql
stable
security definer
set search_path = ''
as $$
    select u.id from auth.users u where lower(u.email) = normalized_email limit 1;
$$;

revoke all on function private.auth_uid(), private.auth_user_identity(uuid),
    private.auth_user_id_by_email(text) from public, anon, authenticated, service_role;
grant execute on function private.auth_uid(), private.auth_user_identity(uuid),
    private.auth_user_id_by_email(text) to leadhunter_fn_owner;

-- Replacing functions owned by leadhunter_fn_owner needs the owner's privileges for a moment.
do $$
begin
    execute pg_catalog.format(
        'grant leadhunter_fn_owner to %I with inherit true, set false', current_user
    );
end;
$$;

create or replace function private.revoke_invitations_after_authority_loss()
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
            revoked_by = private.auth_uid(),
            revoked_at = pg_catalog.clock_timestamp(),
            revocation_reason = 'inviter_authority_lost'
        where i.tenant_id = old.tenant_id
          and i.invited_by = old.user_id
          and i.status = 'pending';
    end if;
    return null;
end;
$$;

create or replace function private.has_tenant_role(target_tenant_id uuid, allowed_roles text[])
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select private.auth_uid() is not null and exists (
        select 1
        from public.tenant_memberships m
        where m.tenant_id = target_tenant_id
          and m.user_id = private.auth_uid()
          and m.role = any (allowed_roles)
    );
$$;

create or replace function private.is_tenant_member(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner','admin','member','viewer']::text[]); $$;
create or replace function private.can_write_tenant(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner','admin','member']::text[]); $$;
create or replace function private.can_delete_tenant_data(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner','admin']::text[]); $$;
create or replace function private.is_tenant_manager(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner','admin']::text[]); $$;
create or replace function private.is_tenant_owner(target_tenant_id uuid)
returns boolean language sql stable security definer set search_path = ''
as $$ select private.has_tenant_role(target_tenant_id, array['owner']::text[]); $$;

create or replace function private.bootstrap_tenant(tenant_name text, tenant_slug text)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := private.auth_uid();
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

create or replace function private.create_tenant_invitation(
    target_tenant_id uuid, invite_email text, invited_role text
) returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := private.auth_uid();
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

    existing_user_id := private.auth_user_id_by_email(normalized_email);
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

create or replace function private.accept_tenant_invitation(target_invitation_id uuid)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := private.auth_uid();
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
    from private.auth_user_identity(actor_id) u;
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
    from private.auth_user_identity(actor_id) u;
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

create or replace function private.revoke_tenant_invitation(target_invitation_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := private.auth_uid();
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

create or replace function private.remove_tenant_member(target_tenant_id uuid, target_user_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := private.auth_uid();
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

create or replace function private.transfer_tenant_ownership(target_tenant_id uuid, new_owner_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := private.auth_uid();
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

create or replace function private.change_tenant_member_role(
    target_tenant_id uuid, target_user_id uuid, new_role text
) returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := private.auth_uid();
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

create or replace function private.approve_outreach_draft(
    target_tenant_id uuid, target_draft_id uuid, decision text, observation text
) returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    actor_id uuid := private.auth_uid();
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

do $$
begin
    execute pg_catalog.format('revoke inherit option for leadhunter_fn_owner from %I', current_user);
end;
$$;

-- The definer role no longer needs (and on Supabase never had) direct access to schema auth.
revoke execute on function auth.uid() from leadhunter_fn_owner;
revoke select (id, email, email_confirmed_at) on auth.users from leadhunter_fn_owner;
revoke usage on schema auth from leadhunter_fn_owner;

do $$
begin
    if exists (
        select 1 from pg_catalog.pg_proc p
        join pg_catalog.pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'private'
          and pg_catalog.pg_get_userbyid(p.proowner) = 'leadhunter_fn_owner'
          and p.prosrc like '%auth.%'
    ) then
        raise exception 'a leadhunter_fn_owner function still references schema auth';
    end if;
end;
$$;

commit;
