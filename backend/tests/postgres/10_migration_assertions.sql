\set ON_ERROR_STOP on

-- Run after 0001 or 0002. The marker selects the assertion phase.
DO $assertions$
DECLARE
    marker_count bigint;
    marker_state text;
    table_name text;
    role_name text;
    privilege_name text;
    signature text;
    relation_oid oid;
    table_owner_oid oid;
    function_oid regprocedure;
    owner_oid oid;
    rls_enabled boolean;
    rls_forced boolean;
    has_public_acl boolean;
    expected_tables text[];
    expected_policies text[];
    private_functions text[];
    definer_functions text[];
    granted_helpers text[];
    public_rpcs text[];
    protected_tables text[];
    expected_policy_count integer;
    actual_policy_count integer;
    policy_record record;
    expected_command text;
    expected_table text;
    expected_using text;
    expected_check text;
    helper_definition text;
    -- After 0004 the definer role reaches auth.users only through private helpers.
    auth_isolated boolean := pg_catalog.to_regprocedure('private.auth_uid()') IS NOT NULL;
BEGIN
    SELECT count(*), min(security_state)
    INTO marker_count, marker_state
    FROM public.brain_schema_state;

    IF marker_count <> 1 THEN
        RAISE EXCEPTION 'expected one brain_schema_state row; found %', marker_count;
    END IF;

    IF marker_state = 'bootstrap_locked' THEN
        expected_tables := ARRAY[
            'tenants', 'tenant_memberships', 'prospects', 'prospect_sources',
            'research_observations', 'digital_audits', 'prospect_scores',
            'workflow_runs', 'outreach_drafts'
        ];

        FOREACH table_name IN ARRAY expected_tables LOOP
            SELECT c.oid, c.relowner, c.relrowsecurity, c.relforcerowsecurity
            INTO relation_oid, table_owner_oid, rls_enabled, rls_forced
            FROM pg_catalog.pg_class c
            WHERE c.oid = pg_catalog.to_regclass(pg_catalog.format('public.%I', table_name));
            IF relation_oid IS NULL OR NOT rls_enabled OR NOT rls_forced
               OR table_owner_oid IS DISTINCT FROM 'postgres'::regrole::oid THEN
                RAISE EXCEPTION 'bootstrap table public.% must be postgres-owned with RLS and FORCE RLS', table_name;
            END IF;

            FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                FOREACH privilege_name IN ARRAY ARRAY[
                    'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'
                ] LOOP
                    IF pg_catalog.has_table_privilege(
                        role_name::name, relation_oid, privilege_name
                    ) THEN
                        RAISE EXCEPTION 'bootstrap role % unexpectedly has % on public.%',
                            role_name, privilege_name, table_name;
                    END IF;
                END LOOP;
            END LOOP;
        END LOOP;

        FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
            FOREACH privilege_name IN ARRAY ARRAY[
                'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'
            ] LOOP
                IF pg_catalog.has_table_privilege(
                    role_name::name, 'public.brain_schema_state', privilege_name
                ) THEN
                    RAISE EXCEPTION 'bootstrap role % unexpectedly has % on marker',
                        role_name, privilege_name;
                END IF;
            END LOOP;
        END LOOP;

        IF pg_catalog.has_function_privilege('anon', 'public.set_updated_at()', 'EXECUTE')
           OR pg_catalog.has_function_privilege(
               'authenticated', 'public.set_updated_at()', 'EXECUTE'
           )
           OR pg_catalog.has_function_privilege(
               'service_role', 'public.set_updated_at()', 'EXECUTE'
           ) THEN
            RAISE EXCEPTION 'application role unexpectedly has EXECUTE on set_updated_at';
        END IF;

        RAISE NOTICE 'PASS: 0001 bootstrap_locked and default-deny checks';
    ELSIF marker_state = 'ready' THEN
        expected_tables := ARRAY[
            'tenants', 'tenant_memberships', 'prospects', 'prospect_sources',
            'research_observations', 'digital_audits', 'prospect_scores',
            'workflow_runs', 'outreach_drafts', 'tenant_invitations',
            'outreach_approval_events'
        ];

        FOREACH table_name IN ARRAY expected_tables LOOP
            SELECT c.oid, c.relowner, c.relrowsecurity, c.relforcerowsecurity
            INTO relation_oid, table_owner_oid, rls_enabled, rls_forced
            FROM pg_catalog.pg_class c
            WHERE c.oid = pg_catalog.to_regclass(pg_catalog.format('public.%I', table_name));
            IF relation_oid IS NULL OR NOT rls_enabled OR NOT rls_forced
               OR table_owner_oid IS DISTINCT FROM 'postgres'::regrole::oid THEN
                RAISE EXCEPTION 'ready table public.% must be postgres-owned with RLS and FORCE RLS', table_name;
            END IF;

            IF NOT pg_catalog.has_table_privilege('authenticated', relation_oid, 'SELECT') THEN
                RAISE EXCEPTION 'authenticated lacks SELECT on public.%', table_name;
            END IF;
            FOREACH role_name IN ARRAY ARRAY['anon', 'service_role'] LOOP
                FOREACH privilege_name IN ARRAY ARRAY[
                    'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'
                ] LOOP
                    IF pg_catalog.has_table_privilege(
                        role_name::name, relation_oid, privilege_name
                    ) THEN
                        RAISE EXCEPTION 'role % unexpectedly has % on public.%',
                            role_name, privilege_name, table_name;
                    END IF;
                END LOOP;
            END LOOP;

            SELECT EXISTS (
                SELECT 1
                FROM pg_catalog.pg_class c
                CROSS JOIN LATERAL pg_catalog.aclexplode(
                    COALESCE(c.relacl, pg_catalog.acldefault('r', c.relowner))
                ) AS acl_entry
                WHERE c.oid = relation_oid
                  AND acl_entry.grantee = 0
                  AND acl_entry.privilege_type IN
                      ('SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER')
            ) INTO has_public_acl;
            IF has_public_acl THEN
                RAISE EXCEPTION 'PUBLIC has a table privilege on public.%', table_name;
            END IF;
        END LOOP;

        FOREACH table_name IN ARRAY ARRAY[
            'prospects', 'prospect_sources', 'research_observations',
            'digital_audits', 'prospect_scores', 'workflow_runs'
        ] LOOP
            FOREACH privilege_name IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE'] LOOP
                IF NOT pg_catalog.has_table_privilege(
                    'authenticated', pg_catalog.format('public.%I', table_name), privilege_name
                ) THEN
                    RAISE EXCEPTION 'authenticated lacks % on public.%', privilege_name, table_name;
                END IF;
            END LOOP;
        END LOOP;

        IF NOT pg_catalog.has_table_privilege(
               'service_role', 'public.brain_schema_state', 'SELECT'
           )
           OR pg_catalog.has_table_privilege(
               'service_role', 'public.brain_schema_state', 'INSERT'
           )
           OR pg_catalog.has_table_privilege(
               'service_role', 'public.brain_schema_state', 'UPDATE'
           )
           OR pg_catalog.has_table_privilege(
               'service_role', 'public.brain_schema_state', 'DELETE'
           )
           OR pg_catalog.has_table_privilege(
               'service_role', 'public.brain_schema_state', 'TRUNCATE'
           )
           OR pg_catalog.has_table_privilege(
               'service_role', 'public.brain_schema_state', 'REFERENCES'
           )
           OR pg_catalog.has_table_privilege(
               'service_role', 'public.brain_schema_state', 'TRIGGER'
           ) THEN
            RAISE EXCEPTION 'service_role marker privileges must be SELECT only';
        END IF;
        FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            FOREACH privilege_name IN ARRAY ARRAY[
                'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'
            ] LOOP
                IF pg_catalog.has_table_privilege(
                    role_name::name, 'public.brain_schema_state', privilege_name
                ) THEN
                    RAISE EXCEPTION 'role % unexpectedly has % on marker', role_name, privilege_name;
                END IF;
            END LOOP;
        END LOOP;

        IF NOT pg_catalog.has_column_privilege(
               'authenticated', 'public.outreach_drafts', 'subject', 'INSERT'
           )
           OR NOT pg_catalog.has_column_privilege(
               'authenticated', 'public.outreach_drafts', 'channel', 'UPDATE'
           )
           OR pg_catalog.has_column_privilege(
               'authenticated', 'public.outreach_drafts', 'approval_status', 'UPDATE'
           ) THEN
            RAISE EXCEPTION 'outreach_drafts column grants do not match the intended boundary';
        END IF;

        IF pg_catalog.has_function_privilege('anon', 'public.set_updated_at()', 'EXECUTE')
           OR pg_catalog.has_function_privilege(
               'authenticated', 'public.set_updated_at()', 'EXECUTE'
           )
           OR pg_catalog.has_function_privilege(
               'service_role', 'public.set_updated_at()', 'EXECUTE'
           ) THEN
            RAISE EXCEPTION 'application role unexpectedly has EXECUTE on set_updated_at';
        END IF;

        -- 0002 uses CREATE during setup, then revokes it from the function owner.
        IF NOT pg_catalog.has_schema_privilege('authenticated', 'private', 'USAGE')
           OR pg_catalog.has_schema_privilege('authenticated', 'private', 'CREATE')
           OR NOT pg_catalog.has_schema_privilege('leadhunter_fn_owner', 'private', 'USAGE')
           OR pg_catalog.has_schema_privilege('leadhunter_fn_owner', 'private', 'CREATE')
           OR pg_catalog.has_schema_privilege('anon', 'private', 'USAGE')
           OR pg_catalog.has_schema_privilege('service_role', 'private', 'USAGE') THEN
            RAISE EXCEPTION 'private schema privileges do not match the intended boundary';
        END IF;

        SELECT nspowner INTO owner_oid
        FROM pg_catalog.pg_namespace WHERE nspname = 'private';
        IF owner_oid IS DISTINCT FROM 'postgres'::regrole::oid THEN
            RAISE EXCEPTION 'private schema owner is not postgres';
        END IF;

        IF NOT EXISTS (
            SELECT 1 FROM pg_catalog.pg_roles
            WHERE rolname = 'service_role' AND rolbypassrls AND NOT rolcanlogin
        ) OR NOT EXISTS (
            SELECT 1 FROM pg_catalog.pg_roles
            WHERE rolname = 'leadhunter_fn_owner' AND rolbypassrls AND NOT rolcanlogin
        ) THEN
            RAISE EXCEPTION 'service_role and leadhunter_fn_owner must be NOLOGIN BYPASSRLS';
        END IF;
        IF EXISTS (
            SELECT 1 FROM pg_catalog.pg_roles
            WHERE rolname IN ('anon', 'authenticated') AND (rolbypassrls OR rolcanlogin)
        ) THEN
            RAISE EXCEPTION 'anon/authenticated must be NOLOGIN without BYPASSRLS';
        END IF;
        IF pg_catalog.pg_has_role('anon', 'leadhunter_fn_owner', 'MEMBER')
           OR pg_catalog.pg_has_role('authenticated', 'leadhunter_fn_owner', 'MEMBER')
           OR pg_catalog.pg_has_role('service_role', 'leadhunter_fn_owner', 'MEMBER') THEN
            RAISE EXCEPTION 'an application role is a member of leadhunter_fn_owner';
        END IF;
        IF pg_catalog.pg_has_role('anon', 'leadhunter_fn_owner', 'SET')
           OR pg_catalog.pg_has_role('authenticated', 'leadhunter_fn_owner', 'SET')
           OR pg_catalog.pg_has_role('service_role', 'leadhunter_fn_owner', 'SET') THEN
            RAISE EXCEPTION 'an application role can SET ROLE leadhunter_fn_owner';
        END IF;

        IF NOT pg_catalog.has_table_privilege(
               'leadhunter_fn_owner', 'public.tenants', 'SELECT'
           )
           OR NOT pg_catalog.has_table_privilege(
               'leadhunter_fn_owner', 'public.tenant_memberships', 'SELECT'
           )
           OR NOT pg_catalog.has_table_privilege(
               'leadhunter_fn_owner', 'public.tenant_memberships', 'DELETE'
           )
           OR NOT pg_catalog.has_table_privilege(
               'leadhunter_fn_owner', 'public.tenant_invitations', 'SELECT'
           )
           OR pg_catalog.has_table_privilege(
               'leadhunter_fn_owner', 'public.outreach_approval_events', 'SELECT'
           )
           OR NOT pg_catalog.has_column_privilege(
               'leadhunter_fn_owner', 'public.outreach_approval_events', 'action', 'INSERT'
           )
           OR auth_isolated = pg_catalog.has_column_privilege(
               'leadhunter_fn_owner', 'auth.users', 'email_confirmed_at', 'SELECT'
           )
           OR auth_isolated = pg_catalog.has_column_privilege(
               'leadhunter_fn_owner', 'auth.users', 'id', 'SELECT'
           )
           OR auth_isolated = pg_catalog.has_column_privilege(
               'leadhunter_fn_owner', 'auth.users', 'email', 'SELECT'
           )
           OR (auth_isolated AND pg_catalog.has_schema_privilege('leadhunter_fn_owner', 'auth', 'USAGE')) THEN
            RAISE EXCEPTION 'leadhunter_fn_owner effective data grants differ from migration grants';
        END IF;

        expected_policies := ARRAY[
            'tenants_member_select', 'memberships_member_select',
            'prospects_member_select', 'prospects_member_insert', 'prospects_member_update',
            'prospects_manager_delete', 'prospect_sources_member_select',
            'prospect_sources_member_insert', 'prospect_sources_member_update',
            'prospect_sources_manager_delete', 'research_observations_member_select',
            'research_observations_member_insert', 'research_observations_member_update',
            'research_observations_manager_delete', 'digital_audits_member_select',
            'digital_audits_member_insert', 'digital_audits_member_update',
            'digital_audits_manager_delete', 'prospect_scores_member_select',
            'prospect_scores_member_insert', 'prospect_scores_member_update',
            'prospect_scores_manager_delete', 'workflow_runs_member_select',
            'workflow_runs_member_insert', 'workflow_runs_member_update',
            'workflow_runs_manager_delete', 'outreach_drafts_member_select',
            'outreach_drafts_member_insert', 'outreach_drafts_member_update_pending',
            'tenant_invitations_manager_select', 'outreach_approval_events_member_select'
        ];
        protected_tables := ARRAY[
            'tenants', 'tenant_memberships', 'prospects', 'prospect_sources',
            'research_observations', 'digital_audits', 'prospect_scores',
            'workflow_runs', 'outreach_drafts', 'tenant_invitations',
            'outreach_approval_events'
        ];
        SELECT count(*) INTO expected_policy_count FROM pg_catalog.unnest(expected_policies);
        SELECT count(*) INTO actual_policy_count FROM pg_catalog.pg_policies
        WHERE schemaname = 'public' AND tablename = ANY(protected_tables);
        IF actual_policy_count <> expected_policy_count THEN
            RAISE EXCEPTION 'protected tables have % policies; expected exactly %',
                actual_policy_count, expected_policy_count;
        END IF;

        FOR policy_record IN
            SELECT p.* FROM pg_catalog.pg_policies p
            WHERE p.schemaname = 'public' AND p.tablename = ANY(protected_tables)
        LOOP
            IF NOT policy_record.policyname = ANY(expected_policies) THEN
                RAISE EXCEPTION 'unexpected policy on protected table: public.%.%',
                    policy_record.tablename, policy_record.policyname;
            END IF;
            expected_command := CASE
                WHEN policy_record.policyname = 'memberships_member_select'
                     OR policy_record.policyname IN ('tenants_member_select',
                         'tenant_invitations_manager_select','outreach_approval_events_member_select')
                     OR policy_record.policyname LIKE '%_member_select' THEN 'SELECT'
                WHEN policy_record.policyname LIKE '%_member_insert' THEN 'INSERT'
                WHEN policy_record.policyname LIKE '%_member_update%' THEN 'UPDATE'
                WHEN policy_record.policyname LIKE '%_manager_delete' THEN 'DELETE'
                ELSE NULL END;
            expected_table := CASE
                WHEN policy_record.policyname = 'memberships_member_select' THEN 'tenant_memberships'
                WHEN policy_record.policyname = 'tenant_invitations_manager_select' THEN 'tenant_invitations'
                ELSE pg_catalog.regexp_replace(
                    policy_record.policyname,
                    '_(member_select|member_insert|member_update_pending|member_update|manager_delete|manager_select)$',
                    ''
                )
            END;
            IF expected_command IS NULL OR policy_record.cmd <> expected_command
               OR policy_record.permissive <> 'PERMISSIVE'
               OR policy_record.roles <> ARRAY['authenticated']::name[]
               OR policy_record.tablename <> expected_table THEN
                RAISE EXCEPTION 'policy % has unexpected table, command, mode, or roles',
                    policy_record.policyname;
            END IF;
            expected_using := NULL;
            expected_check := NULL;
            IF policy_record.policyname = 'tenants_member_select' THEN
                expected_using := 'private.is_tenant_member(id)';
            ELSIF policy_record.policyname = 'memberships_member_select' THEN
                -- pg_get_expr exposes the scalar subquery target alias added by the parser.
                expected_using := '((user_id = ( SELECT auth.uid() AS uid)) OR private.is_tenant_manager(tenant_id))';
            ELSIF policy_record.policyname IN ('tenant_invitations_manager_select') THEN
                expected_using := 'private.is_tenant_manager(tenant_id)';
            ELSIF policy_record.policyname = 'outreach_drafts_member_insert' THEN
                expected_check := '(private.can_write_tenant(tenant_id) AND (approval_status = ''pending''::text) AND (approved_by IS NULL) AND (approved_at IS NULL))';
            ELSIF policy_record.policyname = 'outreach_drafts_member_update_pending' THEN
                expected_using := '(private.can_write_tenant(tenant_id) AND (approval_status = ''pending''::text))';
                expected_check := expected_using;
            ELSIF policy_record.policyname LIKE '%_member_select'
               OR policy_record.policyname = 'outreach_approval_events_member_select' THEN
                expected_using := 'private.is_tenant_member(tenant_id)';
            ELSIF policy_record.policyname LIKE '%_member_insert' THEN
                expected_check := 'private.can_write_tenant(tenant_id)';
            ELSIF policy_record.policyname LIKE '%_member_update' THEN
                expected_using := 'private.can_write_tenant(tenant_id)';
                expected_check := expected_using;
            ELSIF policy_record.policyname LIKE '%_manager_delete' THEN
                expected_using := 'private.can_delete_tenant_data(tenant_id)';
            END IF;

            IF (expected_using IS NULL) <> (policy_record.qual IS NULL)
               OR (expected_check IS NULL) <> (policy_record.with_check IS NULL) THEN
                RAISE EXCEPTION 'policy % has an unexpected USING/WITH CHECK clause',
                    policy_record.policyname;
            END IF;
            IF expected_using IS NOT NULL THEN
                -- Compare the full catalog expression verbatim: no removal of
                -- parentheses, casts, literal contents, or other tokens.
                IF policy_record.qual <> expected_using THEN
                    RAISE EXCEPTION 'policy % USING differs from the migration expression; got %',
                        policy_record.policyname, policy_record.qual;
                END IF;
            END IF;
            IF expected_check IS NOT NULL THEN
                IF policy_record.with_check <> expected_check THEN
                    RAISE EXCEPTION 'policy % WITH CHECK differs from the migration expression; got %',
                        policy_record.policyname, policy_record.with_check;
                END IF;
            END IF;
        END LOOP;

        private_functions := ARRAY[
            'private.prevent_tenant_id_change()',
            'private.prevent_approval_event_mutation()',
            'private.assert_exactly_one_tenant_owner()',
            'private.revoke_invitations_after_authority_loss()',
            'private.has_tenant_role(uuid,text[])',
            'private.is_tenant_member(uuid)',
            'private.can_write_tenant(uuid)',
            'private.can_delete_tenant_data(uuid)',
            'private.is_tenant_manager(uuid)',
            'private.is_tenant_owner(uuid)',
            'private.bootstrap_tenant(text,text)',
            'private.create_tenant_invitation(uuid,text,text)',
            'private.accept_tenant_invitation(uuid)',
            'private.revoke_tenant_invitation(uuid)',
            'private.remove_tenant_member(uuid,uuid)',
            'private.transfer_tenant_ownership(uuid,uuid)',
            'private.change_tenant_member_role(uuid,uuid,text)',
            'private.approve_outreach_draft(uuid,uuid,text,text)'
        ];
        FOREACH signature IN ARRAY private_functions LOOP
            function_oid := pg_catalog.to_regprocedure(signature);
            IF function_oid IS NULL THEN
                RAISE EXCEPTION 'missing private function %', signature;
            END IF;
            SELECT proowner INTO owner_oid FROM pg_catalog.pg_proc WHERE oid = function_oid;
            IF owner_oid IS DISTINCT FROM 'leadhunter_fn_owner'::regrole::oid THEN
                RAISE EXCEPTION 'unexpected owner for %', signature;
            END IF;
        END LOOP;

        definer_functions := ARRAY[
            'private.assert_exactly_one_tenant_owner()',
            'private.revoke_invitations_after_authority_loss()',
            'private.has_tenant_role(uuid,text[])',
            'private.is_tenant_member(uuid)', 'private.can_write_tenant(uuid)',
            'private.can_delete_tenant_data(uuid)', 'private.is_tenant_manager(uuid)',
            'private.is_tenant_owner(uuid)', 'private.bootstrap_tenant(text,text)',
            'private.create_tenant_invitation(uuid,text,text)',
            'private.accept_tenant_invitation(uuid)', 'private.revoke_tenant_invitation(uuid)',
            'private.remove_tenant_member(uuid,uuid)', 'private.transfer_tenant_ownership(uuid,uuid)',
            'private.change_tenant_member_role(uuid,uuid,text)',
            'private.approve_outreach_draft(uuid,uuid,text,text)'
        ];
        FOREACH signature IN ARRAY definer_functions LOOP
            function_oid := pg_catalog.to_regprocedure(signature);
            IF NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_proc
                WHERE oid = function_oid AND prosecdef
            ) THEN
                RAISE EXCEPTION 'expected SECURITY DEFINER on %', signature;
            END IF;
        END LOOP;

        SELECT pg_catalog.pg_get_functiondef(
            pg_catalog.to_regprocedure('private.has_tenant_role(uuid,text[])')
        ) INTO helper_definition;
        IF helper_definition IS NULL
           OR position('m.tenant_id = target_tenant_id' IN pg_catalog.lower(helper_definition)) = 0
           OR position(
               CASE WHEN auth_isolated THEN 'm.user_id = private.auth_uid()' ELSE 'm.user_id = auth.uid()' END
               IN pg_catalog.lower(helper_definition)
           ) = 0
           OR position('m.role = any' IN pg_catalog.lower(helper_definition)) = 0 THEN
            RAISE EXCEPTION 'tenant authorization helper no longer binds membership, tenant, user, and allowed role';
        END IF;

        granted_helpers := ARRAY[
            'private.is_tenant_member(uuid)', 'private.can_write_tenant(uuid)',
            'private.can_delete_tenant_data(uuid)', 'private.is_tenant_manager(uuid)',
            'private.is_tenant_owner(uuid)', 'private.bootstrap_tenant(text,text)',
            'private.create_tenant_invitation(uuid,text,text)',
            'private.accept_tenant_invitation(uuid)', 'private.revoke_tenant_invitation(uuid)',
            'private.remove_tenant_member(uuid,uuid)', 'private.transfer_tenant_ownership(uuid,uuid)',
            'private.change_tenant_member_role(uuid,uuid,text)',
            'private.approve_outreach_draft(uuid,uuid,text,text)'
        ];
        FOREACH signature IN ARRAY granted_helpers LOOP
            function_oid := pg_catalog.to_regprocedure(signature);
            IF NOT pg_catalog.has_function_privilege(
                   'authenticated', function_oid, 'EXECUTE'
               )
               OR pg_catalog.has_function_privilege('anon', function_oid, 'EXECUTE')
               OR pg_catalog.has_function_privilege('service_role', function_oid, 'EXECUTE') THEN
                RAISE EXCEPTION 'unexpected effective private function EXECUTE grants for %', signature;
            END IF;
        END LOOP;
        IF pg_catalog.has_function_privilege(
            'authenticated', 'private.has_tenant_role(uuid,text[])', 'EXECUTE'
        ) THEN
            RAISE EXCEPTION 'authenticated must not execute the generic has_tenant_role helper';
        END IF;

        public_rpcs := ARRAY[
            'public.create_tenant(text,text)', 'public.invite_tenant_member(uuid,text,text)',
            'public.accept_tenant_invitation(uuid)', 'public.revoke_tenant_invitation(uuid)',
            'public.remove_tenant_member(uuid,uuid)', 'public.transfer_tenant_ownership(uuid,uuid)',
            'public.change_tenant_member_role(uuid,uuid,text)',
            'public.approve_outreach_draft(uuid,uuid,text,text)'
        ];
        FOREACH signature IN ARRAY public_rpcs LOOP
            function_oid := pg_catalog.to_regprocedure(signature);
            IF function_oid IS NULL OR EXISTS (
                SELECT 1 FROM pg_catalog.pg_proc
                WHERE oid = function_oid AND prosecdef
            ) THEN
                RAISE EXCEPTION 'public RPC % must exist and remain SECURITY INVOKER', signature;
            END IF;
            IF NOT pg_catalog.has_function_privilege('authenticated', function_oid, 'EXECUTE')
               OR pg_catalog.has_function_privilege('anon', function_oid, 'EXECUTE')
               OR pg_catalog.has_function_privilege('service_role', function_oid, 'EXECUTE') THEN
                RAISE EXCEPTION 'unexpected effective RPC EXECUTE grants for %', signature;
            END IF;
        END LOOP;

        FOREACH signature IN ARRAY ARRAY[
            'private.prevent_tenant_id_change()',
            'private.prevent_approval_event_mutation()',
            'private.assert_exactly_one_tenant_owner()',
            'private.revoke_invitations_after_authority_loss()'
        ] LOOP
            function_oid := pg_catalog.to_regprocedure(signature);
            IF pg_catalog.has_function_privilege('authenticated', function_oid, 'EXECUTE')
               OR pg_catalog.has_function_privilege('anon', function_oid, 'EXECUTE')
               OR pg_catalog.has_function_privilege('service_role', function_oid, 'EXECUTE') THEN
                RAISE EXCEPTION 'trigger function % is executable by an application role', signature;
            END IF;
        END LOOP;

        RAISE NOTICE 'PASS: 0002 ready, RLS, policies, ownership, and privilege checks';
    ELSE
        RAISE EXCEPTION 'unexpected brain_schema_state value: %', marker_state;
    END IF;
END;
$assertions$;
