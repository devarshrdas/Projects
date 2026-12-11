from struct import pack, unpack
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PositiveInt = Annotated[int, Field(ge=1, le=2_147_483_647)]
SmallPositive = Annotated[int, Field(ge=1, le=32_767)]
SmallNatural = Annotated[int, Field(ge=0, le=32_767)]
SmallInt = Annotated[int, Field(ge=-32_768, le=32_767)]
RankSelection = Literal["at_or_above", "above", "at_or_below", "below"]
EMBEDDING_DIMENSIONS = 768


class PackModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Theme(PackModel):
    accent: Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


class GameMetadata(PackModel):
    display_name: Text
    sort_order: Annotated[int, Field(ge=0, le=2_147_483_647)]
    theme: Theme


class LevelRules(PackModel):
    level_offset: SmallInt
    level_divisor: SmallPositive
    rounding: Literal["floor", "ceil"]
    rank_selection: RankSelection
    exclude_ingredients: bool
    clamp_upper: bool = False


class FusionRuleset(LevelRules):
    inheritance_mode: Literal["eligible_skills", "weighted"]
    default_inheritance_weight: SmallNatural
    fuse_two_modifiers: bool = False


class TriangleRuleset(LevelRules):
    order_by_current_level: bool
    use_current_levels_in_formula: bool


class Manifest(PackModel):
    format_version: Annotated[int, Field(ge=1, le=1)]
    revision: PositiveInt
    game_id: Identifier
    game: GameMetadata | None = None
    fusion_ruleset: FusionRuleset
    triangle_ruleset: TriangleRuleset | None = None


class NamedRow(PackModel):
    id: Identifier
    name: Text


class Arcana(NamedRow):
    sort_order: SmallNatural = 0


class VisibleRow(PackModel):
    spoiler_level: Annotated[int, Field(ge=0, le=3)]
    in_game_month: SmallNatural


class Persona(NamedRow, VisibleRow):
    arcana_id: Identifier
    base_level: SmallPositive
    inheritance_type_id: Identifier | None = None
    fusion_ingredient_eligible: bool = True
    normal_fusion_eligible: bool = True


class Skill(NamedRow, VisibleRow):
    element_id: Identifier
    inheritable: bool = True


class InheritanceWeight(PackModel):
    inheritance_type_id: Identifier
    element_id: Identifier
    weight: SmallNatural


class PersonaSkill(PackModel):
    persona_id: Identifier
    skill_id: Identifier
    learn_level: SmallPositive | None = None


class PersonaAffinity(PackModel):
    persona_id: Identifier
    element_id: Identifier
    affinity: Literal["weak", "normal", "resist", "null", "repel", "drain"]


class Enemy(NamedRow, VisibleRow):
    pass


class EnemyAffinity(PackModel):
    enemy_id: Identifier
    element_id: Identifier
    affinity: Literal["weak", "normal", "resist", "null", "repel", "drain"]


class FusionPair(PackModel):
    arcana_a: Identifier
    arcana_b: Identifier
    result_arcana_id: Identifier
    level_offset: SmallInt | None = None
    rounding: Literal["floor", "ceil"] | None = None
    rank_selection: RankSelection | None = None
    exclude_ingredients: bool | None = None

    @model_validator(mode="after")
    def order_arcana_pair(self) -> Self:
        self.arcana_a, self.arcana_b = sorted((self.arcana_a, self.arcana_b))
        return self


class FusionRankModifier(PackModel):
    modifier_persona_id: Identifier
    target_arcana_id: Identifier
    rank_offset: SmallInt

    @field_validator("rank_offset")
    @classmethod
    def nonzero_offset(cls, rank_offset: int) -> int:
        if rank_offset == 0:
            raise ValueError("rank_offset must be nonzero")
        return rank_offset


class SpecialFusion(VisibleRow):
    id: Identifier
    result_persona_id: Identifier
    ingredient_ids: Annotated[list[Identifier], Field(min_length=2, max_length=32_767)]

    @field_validator("ingredient_ids", mode="after")
    @classmethod
    def order_ingredients(cls, ingredient_ids: list[str]) -> list[str]:
        return sorted(ingredient_ids)


class SocialLink(NamedRow, VisibleRow):
    arcana_id: Identifier


class SocialLinkEntry(VisibleRow):
    id: Identifier
    social_link_id: Identifier
    rank: SmallPositive
    content: Text


class Item(NamedRow, VisibleRow):
    kind: Identifier


class ItemSource(VisibleRow):
    id: Identifier
    item_id: Identifier
    location: Text
    method: Identifier
    details: Text | None = None


class LoreChunk(VisibleRow):
    id: Identifier
    source: Text
    content: Text
    social_link_id: Identifier | None = None
    embedding_model: Text
    embedding: Annotated[
        list[Annotated[float, Field(allow_inf_nan=False)]],
        Field(min_length=EMBEDDING_DIMENSIONS, max_length=EMBEDDING_DIMENSIONS),
    ]

    @field_validator("embedding", mode="before")
    @classmethod
    def numeric_components_only(cls, value: object) -> object:
        if not isinstance(value, list) or any(
            type(component) not in (int, float) for component in value
        ):
            raise ValueError("embedding must be an array of numbers")
        return value

    @field_validator("embedding", mode="after")
    @classmethod
    def validate_vector(cls, embedding: list[float]) -> list[float]:
        vector_format = f"<{EMBEDDING_DIMENSIONS}f"
        try:
            stored = unpack(vector_format, pack(vector_format, *embedding))
        except OverflowError as exc:
            raise ValueError("embedding values must fit pgvector's float32 range") from exc
        if not any(stored):
            raise ValueError("embedding must have nonzero length at float32 precision")
        return embedding
