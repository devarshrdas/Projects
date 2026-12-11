alter table velvet.arcanas add column sort_order smallint not null default 0 check (sort_order >= 0);
alter table velvet.fusion_rulesets add column clamp_upper boolean not null default false;
alter table velvet.fusion_rulesets add column fuse_two_modifiers boolean not null default false;

create table velvet.triangle_rulesets (
    game_id velvet.identifier primary key references velvet.fusion_rulesets,
    level_offset smallint not null,
    level_divisor smallint not null check (level_divisor > 0),
    rounding text not null check (rounding in ('floor', 'ceil')),
    rank_selection text not null
        check (rank_selection in ('at_or_above', 'above', 'at_or_below', 'below')),
    exclude_ingredients boolean not null,
    clamp_upper boolean not null default false,
    order_by_current_level boolean not null,
    use_current_levels_in_formula boolean not null
);

create table velvet.triangle_chart (
    game_id velvet.identifier not null references velvet.triangle_rulesets,
    arcana_a velvet.identifier not null,
    arcana_b velvet.identifier not null,
    result_arcana_id velvet.identifier not null,
    level_offset smallint,
    rounding text check (rounding in ('floor', 'ceil')),
    rank_selection text check (rank_selection in ('at_or_above', 'above', 'at_or_below', 'below')),
    exclude_ingredients boolean,
    primary key (game_id, arcana_a, arcana_b),
    check (arcana_a collate "C" <= arcana_b collate "C"),
    foreign key (game_id, arcana_a) references velvet.arcanas,
    foreign key (game_id, arcana_b) references velvet.arcanas,
    foreign key (game_id, result_arcana_id) references velvet.arcanas
);

create table velvet.enemies (
    game_id velvet.identifier not null references velvet.games,
    id velvet.identifier not null,
    name text not null check (btrim(name) <> ''),
    spoiler_level velvet.spoiler_level not null,
    in_game_month velvet.story_month not null,
    primary key (game_id, id)
);

create table velvet.enemy_affinities (
    game_id velvet.identifier not null,
    enemy_id velvet.identifier not null,
    element_id velvet.identifier not null,
    affinity text not null check (affinity in ('weak', 'normal', 'resist', 'null', 'repel', 'drain')),
    primary key (game_id, enemy_id, element_id),
    foreign key (game_id, enemy_id) references velvet.enemies,
    foreign key (game_id, element_id) references velvet.elements
);

do $$
declare
    relation text;
begin
    foreach relation in array array[
        'triangle_rulesets', 'triangle_chart', 'enemies', 'enemy_affinities'
    ] loop
        execute format('alter table velvet.%I enable row level security', relation);
        execute format(
            'revoke all on velvet.%I from public, anon, authenticated, service_role', relation
        );
        execute format('grant select on velvet.%I to velvet_runtime', relation);
        execute format(
            'create policy game_scope on velvet.%1$I for select to velvet_runtime
             using (exists (select 1 from velvet.games where games.game_id = %1$I.game_id))',
            relation
        );
    end loop;
end;
$$;

create policy spoiler_scope on velvet.enemies as restrictive for select to velvet_runtime
    using (velvet.visible_content(spoiler_level, in_game_month));
create policy visible_parent on velvet.enemy_affinities as restrictive for select to velvet_runtime
    using (
        exists (select 1 from velvet.enemies e
                where (e.game_id, e.id) = (enemy_affinities.game_id, enemy_id))
    );

-- Discovery exposes only registry display metadata, including inactive titles.
create function velvet.list_games()
returns table (
    game_id velvet.identifier, display_name text, theme jsonb, is_active boolean, has_pack boolean
)
language sql stable security definer set search_path = ''
as $$
    select g.game_id, g.display_name, g.theme, g.is_active, p.game_id is not null
    from velvet.games g left join velvet.data_packs p on p.game_id = g.game_id
    order by g.sort_order, g.game_id;
$$;
revoke all on function velvet.list_games() from public, anon, authenticated, service_role;
grant execute on function velvet.list_games() to velvet_runtime;
