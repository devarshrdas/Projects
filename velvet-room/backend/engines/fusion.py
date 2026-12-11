from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from backend.data_loaders.models import (
    FusionPair,
    FusionRuleset,
    LevelRules,
    Persona,
    TriangleRuleset,
)
from backend.engines.models import (
    FusionResult,
    GameScope,
    Ingredient,
    InheritedSkill,
    PersonaRef,
    RecipeKind,
    ReverseResult,
    Visibility,
    exact_match,
)


@dataclass(frozen=True)
class SpecialRecipe:
    ingredient_ids: tuple[str, ...]
    result_id: str
    spoiler_level: int
    in_game_month: int


@dataclass(frozen=True)
class SkillRecord:
    id: str
    name: str
    element_id: str
    inheritable: bool
    learn_level: int | None
    spoiler_level: int
    in_game_month: int


@dataclass(frozen=True)
class FusionCatalog:
    game_id: str
    personas: list[Persona]
    arcanas: dict[str, str]
    rules: FusionRuleset | None
    normal_chart: list[FusionPair]
    triangle_rules: TriangleRuleset | None
    triangle_chart: list[FusionPair]
    rank_modifiers: dict[tuple[str, str], int]
    special: list[SpecialRecipe]
    skills: dict[str, list[SkillRecord]]
    weights: dict[tuple[str, str], int]
    arcana_order: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Match:
    result: Persona
    kind: RecipeKind
    visibility: Visibility


class FusionEngine:
    def __init__(self, catalog: FusionCatalog, scope: GameScope):
        if catalog.game_id != scope.game_id:
            raise ValueError("fusion catalog and request game must match")
        self.catalog = catalog
        self.scope = scope
        self.personas = {persona.id: persona for persona in catalog.personas}
        self.ladders: dict[str, list[Persona]] = defaultdict(list)
        for persona in sorted(catalog.personas, key=lambda row: (row.base_level, row.id)):
            if persona.normal_fusion_eligible:
                self.ladders[persona.arcana_id].append(persona)
        self.normal = {(row.arcana_a, row.arcana_b): row for row in catalog.normal_chart}
        self.triangle = {(row.arcana_a, row.arcana_b): row for row in catalog.triangle_chart}
        self.special = {row.ingredient_ids: row for row in catalog.special}
        self.modifier_ids = {persona_id for persona_id, _ in catalog.rank_modifiers}

    def ref(self, persona: Persona) -> PersonaRef:
        return PersonaRef(
            id=persona.id,
            name=persona.name,
            arcana=self.catalog.arcanas[persona.arcana_id],
            base_level=persona.base_level,
        )

    def find(self, query: str, limit: int = 12) -> list[PersonaRef]:
        value = query.casefold()
        visible = (
            persona
            for persona in self.catalog.personas
            if self.scope.permits(persona)
            and (value in persona.id.casefold() or value in persona.name.casefold())
        )
        return [
            self.ref(row)
            for row in sorted(visible, key=lambda row: (row.name.casefold(), row.id))[:limit]
        ]

    def fuse(self, ingredients: list[Ingredient]) -> FusionResult | None:
        visible = [row for row in self.catalog.personas if self.scope.permits(row)]
        resolved: list[tuple[Persona, int]] = []
        for ingredient in ingredients:
            persona = exact_match(visible, ingredient.persona)
            if persona is None or (
                ingredient.level is not None and ingredient.level < persona.base_level
            ):
                return None
            resolved.append((persona, ingredient.level or persona.base_level))
        return self._public_match(resolved)

    def reverse(self, query: str, limit: int = 15) -> ReverseResult:
        visible = [row for row in self.catalog.personas if self.scope.permits(row)]
        target = exact_match(visible, query)
        if target is None:
            return ReverseResult()
        materials = sorted(
            (row for row in visible if row.fusion_ingredient_eligible),
            key=lambda row: (row.base_level, row.id),
        )
        options: list[tuple[Persona, ...]] = [
            tuple(self.personas[key] for key in recipe.ingredient_ids)
            for recipe in self.special.values()
            if recipe.result_id == target.id and self.scope.permits(recipe)
        ]
        recipes = []
        seen: set[tuple[str, ...]] = set()

        def add(ingredients: tuple[Persona, ...]) -> bool:
            key = tuple(sorted(row.id for row in ingredients))
            if key in seen:
                return False
            result = self._public_match(
                [(row, row.base_level) for row in ingredients], expected_id=target.id
            )
            if result is None:
                return False
            seen.add(key)
            recipes.append(result)
            return len(recipes) > limit

        for ingredients in options:
            if add(ingredients):
                break
        for count in [2, 3] if self.catalog.triangle_rules is not None else [2]:
            if (
                self.catalog.rules is None
                or len(recipes) > limit
                or not target.normal_fusion_eligible
            ):
                break
            for ingredients in combinations(materials, count):
                if add(ingredients):
                    break
        return ReverseResult(
            persona=self.ref(target), recipes=recipes[:limit], truncated=len(recipes) > limit
        )

    def _public_match(
        self, ingredients: list[tuple[Persona, int]], expected_id: str | None = None
    ) -> FusionResult | None:
        if any(
            not row.fusion_ingredient_eligible or not self.scope.permits(row)
            for row, _ in ingredients
        ):
            return None
        match = self._calculate(ingredients)
        if match is None or (expected_id is not None and match.result.id != expected_id):
            return None
        if not self.scope.permits(match.result) or not self.scope.permits(match.visibility):
            return None
        return FusionResult(
            kind=match.kind,
            result=self.ref(match.result),
            ingredients=[self.ref(row) for row, _ in ingredients],
            inheritable_skills=self._inheritance(match.result, ingredients),
        )

    def _calculate(self, ingredients: list[tuple[Persona, int]]) -> Match | None:
        key = tuple(sorted(row.id for row, _ in ingredients))
        if (special := self.special.get(key)) is not None:
            return Match(self.personas[special.result_id], "special", special)
        rules = self.catalog.rules
        if rules is None or len(set(key)) != len(key):
            return None
        if len(ingredients) == 2:
            (first, first_level), (second, second_level) = ingredients
            modifier_count = sum(row.id in self.modifier_ids for row, _ in ingredients)
            if modifier_count and not (modifier_count == 2 and rules.fuse_two_modifiers):
                return self._shift_rank(first, first_level, second, second_level)
            return self._select_level(
                self.normal,
                first.arcana_id,
                second.arcana_id,
                rules,
                first.base_level + second.base_level,
                set(key),
                "normal",
            )
        triangle = self.catalog.triangle_rules
        if (
            len(ingredients) != 3
            or triangle is None
            or any(persona_id in self.modifier_ids for persona_id in key)
        ):
            return None
        ranked = sorted(
            ingredients,
            key=lambda item: (
                item[1] if triangle.order_by_current_level else item[0].base_level,
                -self.catalog.arcana_order.get(item[0].arcana_id, 0),
                item[0].id,
            ),
        )
        (first, _), (second, _), (last, _) = ranked
        interim = self.normal.get(_pair(first.arcana_id, second.arcana_id))
        if interim is None:
            return None
        levels = sum(
            current if triangle.use_current_levels_in_formula else row.base_level
            for row, current in ingredients
        )
        return self._select_level(
            self.triangle,
            interim.result_arcana_id,
            last.arcana_id,
            triangle,
            levels,
            set(key),
            "triangle",
        )

    def _select_level(
        self,
        chart: dict[tuple[str, str], FusionPair],
        first_arcana: str,
        second_arcana: str,
        rules: LevelRules,
        level_sum: int,
        ingredient_ids: set[str],
        kind: RecipeKind,
    ) -> Match | None:
        row = chart.get(_pair(first_arcana, second_arcana))
        if row is None:
            return None
        rounding = row.rounding or rules.rounding
        offset = row.level_offset if row.level_offset is not None else rules.level_offset
        exclude = row.exclude_ingredients
        if exclude is None:
            exclude = rules.exclude_ingredients
        selection = row.rank_selection or rules.rank_selection
        threshold = (
            (level_sum + rules.level_divisor - 1) // rules.level_divisor
            if rounding == "ceil"
            else level_sum // rules.level_divisor
        ) + offset
        candidates = self.ladders.get(row.result_arcana_id, [])
        if selection in {"at_or_below", "below"}:
            candidates = candidates[::-1]
        for candidate in candidates:
            if exclude and candidate.id in ingredient_ids:
                continue
            level = candidate.base_level
            selected = (
                (selection == "at_or_above" and level >= threshold)
                or (selection == "above" and level > threshold)
                or (selection == "at_or_below" and level <= threshold)
                or (selection == "below" and level < threshold)
            )
            if selected:
                return Match(candidate, kind, candidate)
        if rules.clamp_upper and selection in {"at_or_above", "above"}:
            candidate = next(
                (
                    row
                    for row in reversed(candidates)
                    if not exclude or row.id not in ingredient_ids
                ),
                None,
            )
            if candidate is not None:
                return Match(candidate, kind, candidate)
        return None

    def _shift_rank(
        self, first: Persona, first_level: int, second: Persona, second_level: int
    ) -> Match | None:
        if first.id not in self.modifier_ids:
            first, second, second_level = second, first, first_level
        if second.id in self.modifier_ids:
            return None
        offset = self.catalog.rank_modifiers.get((first.id, second.arcana_id))
        if offset is None:
            return None
        ladder = self.ladders.get(second.arcana_id, [])
        levels = [row.base_level for row in ladder]
        index = (
            bisect_right(levels, second_level) - 1 + offset
            if offset > 0
            else bisect_left(levels, second_level) + offset
        )
        if not 0 <= index < len(ladder):
            return None
        return Match(ladder[index], "rank_shift", ladder[index])

    def _inheritance(
        self, result: Persona, ingredients: list[tuple[Persona, int]]
    ) -> list[InheritedSkill]:
        rules = self.catalog.rules
        if rules is None:
            return []
        skills = {}
        for persona, level in ingredients:
            for skill in self.catalog.skills.get(persona.id, []):
                if (
                    not skill.inheritable
                    or not self.scope.permits(skill)
                    or (skill.learn_level is not None and skill.learn_level > level)
                ):
                    continue
                weight = 1
                if rules.inheritance_mode == "weighted":
                    weight = self.catalog.weights.get(
                        (result.inheritance_type_id or "", skill.element_id),
                        rules.default_inheritance_weight,
                    )
                if weight > 0:
                    skills[skill.id] = InheritedSkill(id=skill.id, name=skill.name, weight=weight)
        return sorted(skills.values(), key=lambda row: (-row.weight, row.name.casefold(), row.id))


def _pair(first: str, second: str) -> tuple[str, str]:
    return (first, second) if first <= second else (second, first)
