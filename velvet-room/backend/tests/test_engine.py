from dataclasses import replace

from backend.data_loaders.models import FusionPair, FusionRuleset, Persona, TriangleRuleset
from backend.engines.fusion import FusionCatalog, FusionEngine, SkillRecord, SpecialRecipe
from backend.engines.models import GameScope, Ingredient


def catalog() -> FusionCatalog:
    def persona(id_: str, arcana: str, level: int, *, spoilers: int = 0, eligible: bool = True):
        return Persona(
            id=id_,
            name=id_.title(),
            arcana_id=arcana,
            base_level=level,
            inheritance_type_id="base",
            normal_fusion_eligible=eligible,
            spoiler_level=spoilers,
            in_game_month=0,
        )

    return FusionCatalog(
        game_id="test_game",
        personas=[
            persona("first", "fool", 4),
            persona("second", "moon", 6),
            persona("third", "moon", 10),
            persona("low", "star", 5),
            persona("right", "star", 6),
            persona("high", "star", 18),
            persona("hidden", "star", 10, spoilers=3),
            persona("rare", "fool", 4, eligible=False),
            persona("special", "star", 20, eligible=False),
        ],
        arcanas={"fool": "Fool", "moon": "Moon", "star": "Star"},
        rules=FusionRuleset(
            level_offset=1,
            level_divisor=2,
            rounding="floor",
            rank_selection="at_or_above",
            exclude_ingredients=True,
            inheritance_mode="weighted",
            default_inheritance_weight=0,
        ),
        normal_chart=[
            FusionPair(arcana_a="moon", arcana_b="fool", result_arcana_id="star"),
            FusionPair(
                arcana_a="star",
                arcana_b="star",
                result_arcana_id="star",
                level_offset=0,
                rank_selection="at_or_below",
            ),
        ],
        triangle_rules=TriangleRuleset(
            level_offset=5,
            level_divisor=3,
            rounding="floor",
            rank_selection="at_or_above",
            exclude_ingredients=True,
            order_by_current_level=True,
            use_current_levels_in_formula=False,
        ),
        triangle_chart=[FusionPair(arcana_a="moon", arcana_b="star", result_arcana_id="star")],
        rank_modifiers={("rare", "star"): 1},
        special=[SpecialRecipe(("first", "second", "third"), "special", 1, 2)],
        skills={
            "first": [
                SkillRecord("agi", "Agi", "fire", True, None, 0, 0),
                SkillRecord("agilao", "Agilao", "fire", True, 5, 0, 0),
                SkillRecord("fixed", "Fixed", "fire", False, None, 0, 0),
                SkillRecord("ice", "Ice", "ice", True, None, 0, 0),
            ]
        },
        weights={("base", "fire"): 2},
    )


def ingredients(*names: str) -> list[Ingredient]:
    return [Ingredient(persona=name) for name in names]


def test_threshold_reverse_and_inheritance() -> None:
    engine = FusionEngine(catalog(), GameScope(game_id="test_game"))
    result = engine.fuse(ingredients("Second", "FIRST"))
    assert result is not None and result.result.id == "right"
    assert [(skill.name, skill.weight) for skill in result.inheritable_skills] == [("Agi", 2)]
    reverse = engine.reverse("right", limit=1)
    assert reverse.recipes and {p.id for p in reverse.recipes[0].ingredients} == {"first", "second"}
    assert engine.fuse([Ingredient(persona="first", level=1), Ingredient(persona="second")]) is None


def test_hidden_result_never_falls_through_to_another_persona() -> None:
    data = catalog()
    early = FusionEngine(data, GameScope(game_id="test_game"))
    late = FusionEngine(data, GameScope(game_id="test_game", spoiler_level=3))
    assert early.fuse(ingredients("first", "third")) is None
    result = late.fuse(ingredients("first", "third"))
    assert result is not None and result.result.id == "hidden"
    assert not any(
        {p.id for p in recipe.ingredients} == {"first", "third"}
        for recipe in early.reverse("high").recipes
    )


def test_rank_shift_uses_current_level_and_special_gate_takes_precedence() -> None:
    data = catalog()
    scope = GameScope(game_id="test_game", spoiler_level=3, in_game_month=2)
    engine = FusionEngine(data, scope)
    result = engine.fuse([Ingredient(persona="rare"), Ingredient(persona="low", level=6)])
    assert result is not None and (result.kind, result.result.id) == ("rank_shift", "hidden")
    recipe = ingredients("first", "second", "third")
    special = engine.fuse(recipe)
    assert special is not None and special.kind == "special"
    gated = FusionEngine(data, scope.model_copy(update={"in_game_month": 1}))
    assert gated.fuse(recipe) is None
    no_override = FusionEngine(replace(data, special=[]), scope)
    triangle = no_override.fuse(recipe)
    assert triangle is not None and (triangle.kind, triangle.result.id) == ("triangle", "high")
