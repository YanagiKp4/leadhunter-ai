begin;

-- Buttons under each business in Telegram: "Aceptó" (interested), "No hay respuesta" (no_response)
-- and "Rechazó" (discarded). It adds one status and changes no row.
do $$
begin
    if pg_catalog.to_regclass('public.interesados') is null then
        raise exception '0008_telegram_answers.sql requires 0005_interesados.sql';
    end if;
end;
$$;

-- The same list plus 'no_response': every stored value is still valid.
alter table public.prospects
    drop constraint prospects_lead_status_check,
    add constraint prospects_lead_status_check check (lead_status in (
        'new', 'contacted', 'no_response', 'interested', 'proposal_sent', 'won', 'lost', 'discarded'
    ));
alter table public.interesados
    drop constraint interesados_estado_check,
    add constraint interesados_estado_check check (estado in (
        'new', 'contacted', 'no_response', 'interested', 'proposal_sent', 'won', 'lost', 'discarded'
    ));

-- The website's Worker receives the button and saves the answer with the backend key.
-- That key still cannot read or write notes, nor delete anything.
grant update (lead_status) on public.prospects to service_role;

commit;
