create role velvet_accounts nologin noinherit nobypassrls;
grant usage on schema velvet to velvet_accounts;

create table velvet.chat_usage (
    game_id velvet.identifier not null references velvet.games,
    user_id uuid not null,
    day date not null,
    used integer not null check (used > 0),
    primary key (game_id, user_id, day)
);
create index chat_usage_account_idx on velvet.chat_usage (user_id, day);

create table velvet.stripe_subscriptions (
    game_id velvet.identifier not null references velvet.games,
    user_id uuid not null,
    subscription_id text not null check (subscription_id ~ '^sub_[A-Za-z0-9_]+$'),
    status text not null,
    access_until timestamptz,
    primary key (game_id, subscription_id)
);
create index stripe_subscription_account_idx on velvet.stripe_subscriptions (user_id, access_until)
    where status in ('active', 'trialing');

create table velvet.stripe_events (
    game_id velvet.identifier not null references velvet.games,
    user_id uuid not null,
    event_id text not null check (event_id ~ '^evt_[A-Za-z0-9_]+$'),
    primary key (game_id, event_id)
);

alter table velvet.chat_usage enable row level security;
alter table velvet.stripe_subscriptions enable row level security;
alter table velvet.stripe_events enable row level security;
revoke all on velvet.chat_usage, velvet.stripe_subscriptions, velvet.stripe_events
    from public, anon, authenticated, service_role;
grant select, insert, update on velvet.stripe_subscriptions to velvet_accounts;
grant select, insert on velvet.stripe_events to velvet_accounts;

create policy own_subscription on velvet.stripe_subscriptions for all to velvet_accounts
    using (game_id = pg_catalog.current_setting('velvet.game_id', true)
           and user_id::text = pg_catalog.current_setting('velvet.user_id', true));
create policy own_events on velvet.stripe_events for all to velvet_accounts
    using (game_id = pg_catalog.current_setting('velvet.game_id', true)
           and user_id::text = pg_catalog.current_setting('velvet.user_id', true));

-- Quota is shared across games by one verified account. Writes still identify the target game.
create function velvet.chat_allowance(
    p_game_id velvet.identifier, p_user_id uuid, p_free integer, p_pro integer, p_reserve boolean
)
returns table (tier text, remaining bigint, allowed boolean)
language plpgsql security definer set search_path = ''
as $$
declare
    utc_day date := pg_catalog.timezone('UTC', pg_catalog.statement_timestamp())::date;
    tier_limit integer;
    used_total bigint;
begin
    if p_game_id is distinct from pg_catalog.current_setting('velvet.game_id', true)
       or p_user_id::text is distinct from pg_catalog.current_setting('velvet.user_id', true)
       or p_user_id is null or p_free is null or p_pro is null or p_reserve is null
       or p_free < 1 or p_pro < 1
       or not exists (select 1 from velvet.games g where g.game_id = p_game_id and g.is_active) then
        return;
    end if;

    if p_reserve then
        perform pg_catalog.pg_advisory_xact_lock(
            pg_catalog.hashtextextended('velvet.quota.' || p_user_id::text, 0)
        );
    end if;

    tier := 'free';
    tier_limit := p_free;
    if exists (
        select 1 from velvet.stripe_subscriptions s
        where s.user_id = p_user_id and s.status in ('active', 'trialing')
          and s.access_until > pg_catalog.statement_timestamp()
    ) then
        tier := 'pro';
        tier_limit := p_pro;
    end if;

    select coalesce(sum(u.used), 0) into used_total from velvet.chat_usage u
        where u.user_id = p_user_id and u.day = utc_day;
    allowed := used_total < tier_limit;
    if p_reserve and allowed then
        insert into velvet.chat_usage as usage (game_id, user_id, day, used)
        values (p_game_id, p_user_id, utc_day, 1)
        on conflict (game_id, user_id, day) do update set used = usage.used + 1;
        used_total := used_total + 1;
    end if;
    remaining := greatest(0, tier_limit - used_total);
    return next;
end;
$$;

revoke all on function velvet.chat_allowance(velvet.identifier, uuid, integer, integer, boolean)
    from public, anon, authenticated, service_role;
grant execute on function velvet.chat_allowance(velvet.identifier, uuid, integer, integer, boolean)
    to velvet_accounts;
