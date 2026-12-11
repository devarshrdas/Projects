-- The trusted backend sets these transaction-local values. Browser roles have no access.
create function velvet.visible_content(level velvet.spoiler_level, month velvet.story_month)
returns boolean
language sql stable set search_path = ''
as $$
    select level <= case
        when pg_catalog.current_setting('velvet.spoiler_level', true) ~ '^[0-3]$'
        then pg_catalog.current_setting('velvet.spoiler_level', true)::integer
        else 0
    end and month <= case
        when pg_catalog.current_setting('velvet.in_game_month', true) ~ '^[0-9]{1,5}$' then
            case
                when pg_catalog.current_setting('velvet.in_game_month', true)::integer <= 32767
                then pg_catalog.current_setting('velvet.in_game_month', true)::integer
                else 0
            end
        else 0
    end;
$$;

alter table velvet.games enable row level security;
alter table velvet.data_packs enable row level security;

grant select on velvet.games to velvet_runtime;
create policy game_scope on velvet.games for select to velvet_runtime
    using (is_active and game_id = pg_catalog.current_setting('velvet.game_id', true));

do $$
declare
    relation text;
begin
    foreach relation in array array[
        'arcanas', 'elements', 'inheritance_types', 'inheritance_weights',
        'personas', 'skills', 'persona_skills', 'persona_affinities',
        'fusion_rulesets', 'fusion_chart', 'fusion_rank_modifiers',
        'special_fusions', 'special_fusion_ingredients',
        'social_links', 'social_link_entries', 'items', 'item_sources', 'lore_chunks'
    ] loop
        execute format('alter table velvet.%I enable row level security', relation);
        execute format('grant select on velvet.%I to velvet_runtime', relation);
        execute format(
            'create policy game_scope on velvet.%1$I for select to velvet_runtime
             using (exists (select 1 from velvet.games where games.game_id = %1$I.game_id))',
            relation
        );
    end loop;

    foreach relation in array array[
        'personas', 'skills', 'special_fusions', 'social_links',
        'social_link_entries', 'items', 'item_sources', 'lore_chunks'
    ] loop
        execute format(
            'create policy spoiler_scope on velvet.%I as restrictive for select to velvet_runtime
             using (velvet.visible_content(spoiler_level, in_game_month))',
            relation
        );
    end loop;
end;
$$;

create policy visible_parents on velvet.persona_skills as restrictive for select to velvet_runtime
    using (
        exists (select 1 from velvet.personas p
                where (p.game_id, p.id) = (persona_skills.game_id, persona_skills.persona_id))
        and exists (select 1 from velvet.skills s
                    where (s.game_id, s.id) = (persona_skills.game_id, persona_skills.skill_id))
    );

create policy visible_parent on velvet.persona_affinities as restrictive
    for select to velvet_runtime using (
        exists (select 1 from velvet.personas p
                where (p.game_id, p.id) = (persona_affinities.game_id, persona_affinities.persona_id))
    );

create policy visible_modifier on velvet.fusion_rank_modifiers as restrictive
    for select to velvet_runtime using (
        exists (select 1 from velvet.personas p
                where (p.game_id, p.id) = (fusion_rank_modifiers.game_id, modifier_persona_id))
    );

create policy visible_result on velvet.special_fusions as restrictive for select to velvet_runtime
    using (
        exists (select 1 from velvet.personas p
                where (p.game_id, p.id) = (special_fusions.game_id, special_fusions.result_persona_id))
    );

create policy visible_parents on velvet.special_fusion_ingredients as restrictive
    for select to velvet_runtime using (
        exists (select 1 from velvet.special_fusions f where
                (f.game_id, f.id) = (special_fusion_ingredients.game_id, recipe_id))
        and exists (select 1 from velvet.personas p where
                    (p.game_id, p.id) = (special_fusion_ingredients.game_id, persona_id))
    );

create policy visible_parent on velvet.social_link_entries as restrictive
    for select to velvet_runtime using (
        exists (select 1 from velvet.social_links s where
                (s.game_id, s.id) = (social_link_entries.game_id, social_link_id))
    );

create policy visible_parent on velvet.lore_chunks as restrictive for select to velvet_runtime
    using (
        social_link_id is null or exists (select 1 from velvet.social_links s where
                                        (s.game_id, s.id) = (lore_chunks.game_id, social_link_id))
    );

create policy visible_parent on velvet.item_sources as restrictive for select to velvet_runtime
    using (
        exists (select 1 from velvet.items i where (i.game_id, i.id) = (item_sources.game_id, item_id))
    );

create function velvet.search_lore(
    p_game_id velvet.identifier,
    p_spoiler_level velvet.spoiler_level,
    p_in_game_month velvet.story_month,
    p_embedding_model text,
    p_embedding extensions.vector,
    p_limit integer default 8
)
returns table (game_id velvet.identifier, id velvet.identifier, source text, content text,
               spoiler_level velvet.spoiler_level, in_game_month velvet.story_month,
               distance double precision)
language plpgsql stable security invoker set search_path = ''
as $$
begin
    if p_embedding is null or extensions.vector_dims(p_embedding) <> 768
        or extensions.vector_norm(p_embedding) = 0
        or p_limit is null or p_limit not between 1 and 100 then
        return;
    end if;

    return query
        select c.game_id, c.id, c.source, c.content, c.spoiler_level, c.in_game_month,
               c.embedding operator(extensions.<=>) p_embedding
        from velvet.lore_chunks c
        left join velvet.social_links s
            on (s.game_id, s.id) = (c.game_id, c.social_link_id)
        where c.game_id = p_game_id
          and c.embedding_model = p_embedding_model
          and c.spoiler_level <= p_spoiler_level
          and c.in_game_month <= p_in_game_month
          and (c.social_link_id is null or
               (s.spoiler_level <= p_spoiler_level and s.in_game_month <= p_in_game_month))
        order by 7, c.id
        limit p_limit;
end;
$$;

-- Revoke explicitly, including on Supabase projects with custom default grants.
revoke all on all tables in schema velvet from public, anon, authenticated, service_role;
revoke all on all functions in schema velvet from public, anon, authenticated, service_role;
grant execute on function velvet.visible_content(velvet.spoiler_level, velvet.story_month),
    velvet.search_lore(velvet.identifier, velvet.spoiler_level, velvet.story_month,
                      text, extensions.vector, integer)
    to velvet_runtime;
