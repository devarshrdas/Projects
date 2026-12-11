create schema if not exists extensions;
create extension if not exists vector with schema extensions;
create schema velvet;

create role velvet_runtime nologin noinherit nobypassrls;
revoke all on schema velvet from public, anon, authenticated, service_role;
grant usage on schema velvet, extensions to velvet_runtime;

create domain velvet.identifier as text
    check (value ~ '^[a-z][a-z0-9_]{0,62}$');

create domain velvet.spoiler_level as smallint
    check (value between 0 and 3);

create domain velvet.story_month as smallint
    check (value >= 0);

create table velvet.games (
    game_id velvet.identifier primary key,
    display_name text not null check (btrim(display_name) <> ''),
    sort_order integer not null check (sort_order >= 0),
    theme jsonb not null check (
        jsonb_typeof(theme) = 'object'
        and (theme ->> 'accent' ~ '^#[0-9a-fA-F]{6}$') is true
    ),
    is_active boolean not null default false
);

create table velvet.data_packs (
    game_id velvet.identifier primary key references velvet.games,
    format_version integer not null check (format_version > 0),
    revision integer not null check (revision > 0),
    content_sha256 text not null check (content_sha256 ~ '^[a-f0-9]{64}$')
);

create table velvet.arcanas (
    game_id velvet.identifier not null references velvet.games,
    id velvet.identifier not null,
    name text not null check (btrim(name) <> ''),
    primary key (game_id, id)
);

create table velvet.elements (
    game_id velvet.identifier not null references velvet.games,
    id velvet.identifier not null,
    name text not null check (btrim(name) <> ''),
    primary key (game_id, id)
);

create table velvet.inheritance_types (
    game_id velvet.identifier not null references velvet.games,
    id velvet.identifier not null,
    name text not null check (btrim(name) <> ''),
    primary key (game_id, id)
);

create table velvet.inheritance_weights (
    game_id velvet.identifier not null references velvet.games,
    inheritance_type_id velvet.identifier not null,
    element_id velvet.identifier not null,
    weight smallint not null check (weight >= 0),
    primary key (game_id, inheritance_type_id, element_id),
    foreign key (game_id, inheritance_type_id) references velvet.inheritance_types,
    foreign key (game_id, element_id) references velvet.elements
);

create table velvet.personas (
    game_id velvet.identifier not null references velvet.games,
    id velvet.identifier not null,
    name text not null check (btrim(name) <> ''),
    arcana_id velvet.identifier not null,
    base_level smallint not null check (base_level > 0),
    inheritance_type_id velvet.identifier,
    fusion_ingredient_eligible boolean not null default true,
    normal_fusion_eligible boolean not null default true,
    spoiler_level velvet.spoiler_level not null,
    in_game_month velvet.story_month not null,
    primary key (game_id, id),
    foreign key (game_id, arcana_id) references velvet.arcanas,
    foreign key (game_id, inheritance_type_id) references velvet.inheritance_types
);

create table velvet.skills (
    game_id velvet.identifier not null references velvet.games,
    id velvet.identifier not null,
    name text not null check (btrim(name) <> ''),
    element_id velvet.identifier not null,
    inheritable boolean not null default true,
    spoiler_level velvet.spoiler_level not null,
    in_game_month velvet.story_month not null,
    primary key (game_id, id),
    foreign key (game_id, element_id) references velvet.elements
);

create table velvet.persona_skills (
    game_id velvet.identifier not null references velvet.games,
    persona_id velvet.identifier not null,
    skill_id velvet.identifier not null,
    learn_level smallint check (learn_level > 0),
    primary key (game_id, persona_id, skill_id),
    foreign key (game_id, persona_id) references velvet.personas,
    foreign key (game_id, skill_id) references velvet.skills
);

create table velvet.persona_affinities (
    game_id velvet.identifier not null references velvet.games,
    persona_id velvet.identifier not null,
    element_id velvet.identifier not null,
    affinity text not null check (affinity in ('weak', 'normal', 'resist', 'null', 'repel', 'drain')),
    primary key (game_id, persona_id, element_id),
    foreign key (game_id, persona_id) references velvet.personas,
    foreign key (game_id, element_id) references velvet.elements
);

create table velvet.fusion_rulesets (
    game_id velvet.identifier primary key references velvet.games,
    level_offset smallint not null,
    level_divisor smallint not null check (level_divisor > 0),
    rounding text not null check (rounding in ('floor', 'ceil')),
    rank_selection text not null
        check (rank_selection in ('at_or_above', 'above', 'at_or_below', 'below')),
    exclude_ingredients boolean not null,
    inheritance_mode text not null check (inheritance_mode in ('eligible_skills', 'weighted')),
    default_inheritance_weight smallint not null check (default_inheritance_weight >= 0)
);

create table velvet.fusion_chart (
    game_id velvet.identifier not null references velvet.fusion_rulesets,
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

create table velvet.fusion_rank_modifiers (
    game_id velvet.identifier not null references velvet.fusion_rulesets,
    modifier_persona_id velvet.identifier not null,
    target_arcana_id velvet.identifier not null,
    rank_offset smallint not null check (rank_offset <> 0),
    primary key (game_id, modifier_persona_id, target_arcana_id),
    foreign key (game_id, modifier_persona_id) references velvet.personas,
    foreign key (game_id, target_arcana_id) references velvet.arcanas
);

create table velvet.special_fusions (
    game_id velvet.identifier not null references velvet.fusion_rulesets,
    id velvet.identifier not null,
    result_persona_id velvet.identifier not null,
    ingredient_count smallint not null check (ingredient_count >= 2),
    spoiler_level velvet.spoiler_level not null,
    in_game_month velvet.story_month not null,
    primary key (game_id, id),
    foreign key (game_id, result_persona_id) references velvet.personas
);

create table velvet.special_fusion_ingredients (
    game_id velvet.identifier not null,
    recipe_id velvet.identifier not null,
    position smallint not null check (position >= 1),
    persona_id velvet.identifier not null,
    primary key (game_id, recipe_id, position),
    foreign key (game_id, recipe_id) references velvet.special_fusions,
    foreign key (game_id, persona_id) references velvet.personas
);

create table velvet.social_links (
    game_id velvet.identifier not null references velvet.games,
    id velvet.identifier not null,
    name text not null check (btrim(name) <> ''),
    arcana_id velvet.identifier not null,
    spoiler_level velvet.spoiler_level not null,
    in_game_month velvet.story_month not null,
    primary key (game_id, id),
    foreign key (game_id, arcana_id) references velvet.arcanas
);

create table velvet.social_link_entries (
    game_id velvet.identifier not null,
    id velvet.identifier not null,
    social_link_id velvet.identifier not null,
    rank smallint not null check (rank > 0),
    content text not null check (btrim(content) <> ''),
    spoiler_level velvet.spoiler_level not null,
    in_game_month velvet.story_month not null,
    primary key (game_id, id),
    foreign key (game_id, social_link_id) references velvet.social_links
);

create table velvet.items (
    game_id velvet.identifier not null references velvet.games,
    id velvet.identifier not null,
    name text not null check (btrim(name) <> ''),
    kind velvet.identifier not null,
    spoiler_level velvet.spoiler_level not null,
    in_game_month velvet.story_month not null,
    primary key (game_id, id)
);

create table velvet.item_sources (
    game_id velvet.identifier not null,
    id velvet.identifier not null,
    item_id velvet.identifier not null,
    location text not null check (btrim(location) <> ''),
    method velvet.identifier not null,
    details text,
    spoiler_level velvet.spoiler_level not null,
    in_game_month velvet.story_month not null,
    primary key (game_id, id),
    foreign key (game_id, item_id) references velvet.items
);

create table velvet.lore_chunks (
    game_id velvet.identifier not null references velvet.games,
    id velvet.identifier not null,
    source text not null check (btrim(source) <> ''),
    content text not null check (btrim(content) <> ''),
    social_link_id velvet.identifier,
    embedding_model text not null check (btrim(embedding_model) <> ''),
    embedding extensions.vector(768) not null check (extensions.vector_norm(embedding) > 0),
    spoiler_level velvet.spoiler_level not null,
    in_game_month velvet.story_month not null,
    primary key (game_id, id),
    foreign key (game_id, social_link_id) references velvet.social_links
);

create index personas_fusion_idx on velvet.personas (game_id, arcana_id, base_level, id)
    where normal_fusion_eligible;
create index social_link_entries_rank_idx
    on velvet.social_link_entries (game_id, social_link_id, rank, id);
create index item_sources_item_idx on velvet.item_sources (game_id, item_id);
create index lore_chunks_scope_idx
    on velvet.lore_chunks (game_id, embedding_model, spoiler_level, in_game_month);
