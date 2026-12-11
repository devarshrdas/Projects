import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

VECTOR = [1.0, *([0.0] * 767)]
EARLY = {"spoiler_level": 0, "in_game_month": 0}
LATE = {"spoiler_level": 2, "in_game_month": 10}


def write_json(root: Path, filename: str, data: object) -> None:
    (root / filename).write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def make_pack(tmp_path: Path) -> Callable[..., Path]:
    def make(
        game_id: str = "p4g",
        revision: int = 1,
        *,
        game: dict[str, Any] | None = None,
        arcana_id: str = "star",
        extra_arcana: str = "extra",
    ) -> Path:
        root = tmp_path / f"{game_id}_{revision}"
        root.mkdir()
        write_json(
            root,
            "manifest.json",
            {
                "game_id": game_id,
                "revision": revision,
                "format_version": 1,
                "game": game,
                "fusion_ruleset": {
                    "level_offset": 1,
                    "level_divisor": 2,
                    "rounding": "floor",
                    "rank_selection": "at_or_above",
                    "exclude_ingredients": True,
                    "inheritance_mode": "weighted",
                    "default_inheritance_weight": 0,
                },
            },
        )
        (root / "arcanas.csv").write_text(
            f"id,name\nstar,Star\nmoon,Moon\n{extra_arcana},Extra\n", encoding="utf-8"
        )
        write_json(root, "elements.json", [{"id": "ice", "name": "Ice"}])
        write_json(root, "inheritance_types.json", [{"id": "frost", "name": "Frost"}])
        write_json(
            root,
            "inheritance_weights.json",
            [
                {"inheritance_type_id": "frost", "element_id": "ice", "weight": 5},
            ],
        )
        write_json(
            root,
            "personas.json",
            [
                {
                    "id": "alpha",
                    "name": f"{game_id} Alpha",
                    "arcana_id": arcana_id,
                    "base_level": 7,
                    "inheritance_type_id": "frost",
                    **EARLY,
                },
                {
                    "id": "beta",
                    "name": f"{game_id} Beta",
                    "arcana_id": "moon",
                    "base_level": 17,
                    "normal_fusion_eligible": False,
                    **LATE,
                },
            ],
        )
        write_json(
            root,
            "skills.json",
            [
                {"id": "ice_test", "name": "Ice Test", "element_id": "ice", **LATE},
            ],
        )
        write_json(root, "persona_skills.json", [{"persona_id": "alpha", "skill_id": "ice_test"}])
        write_json(
            root,
            "persona_affinities.json",
            [
                {"persona_id": "alpha", "element_id": "ice", "affinity": "weak"},
            ],
        )
        (root / "fusion_chart.csv").write_text(
            "arcana_a,arcana_b,result_arcana_id\nstar,moon,star\n", encoding="utf-8"
        )
        write_json(
            root,
            "fusion_rank_modifiers.json",
            [
                {"modifier_persona_id": "beta", "target_arcana_id": "star", "rank_offset": -1},
            ],
        )
        write_json(
            root,
            "special_fusions.json",
            [
                {
                    "id": "recipe",
                    "result_persona_id": "beta",
                    "ingredient_ids": ["beta", "alpha"],
                    **LATE,
                },
            ],
        )
        write_json(
            root,
            "social_links.json",
            [
                {"id": "late_link", "name": "Late Test Link", "arcana_id": "moon", **LATE},
                {"id": "early_link", "name": "Early Test Link", "arcana_id": "star", **EARLY},
            ],
        )
        write_json(
            root,
            "social_link_entries.json",
            [
                {
                    "id": "early_entry",
                    "social_link_id": "early_link",
                    "rank": 1,
                    "content": "Early rank test",
                    **EARLY,
                },
                {
                    "id": "parent_hidden",
                    "social_link_id": "late_link",
                    "rank": 1,
                    "content": "Hidden through link test",
                    **EARLY,
                },
                {
                    "id": "month_hidden",
                    "social_link_id": "early_link",
                    "rank": 2,
                    "content": "Hidden through month test",
                    **(EARLY | {"in_game_month": 10}),
                },
            ],
        )
        write_json(
            root,
            "items.json",
            [
                {"id": "late_item", "name": "Late Test Item", "kind": "material", **LATE},
            ],
        )
        write_json(
            root,
            "item_sources.json",
            [
                {
                    "id": "shop",
                    "item_id": "late_item",
                    "location": "Test Shop",
                    "method": "purchase",
                    **EARLY,
                },
            ],
        )
        write_json(
            root,
            "lore_chunks.json",
            [
                {
                    "id": chunk_id,
                    "source": "Synthetic fixture",
                    "content": f"{game_id} {chunk_id}",
                    "embedding_model": model,
                    "embedding": VECTOR,
                    "social_link_id": link,
                    **visibility,
                }
                for chunk_id, model, link, visibility in [
                    ("early", "test_model", None, EARLY),
                    ("late", "test_model", None, LATE),
                    ("linked", "test_model", "late_link", EARLY),
                    ("other_model", "other_model", None, EARLY),
                    ("later_month", "test_model", None, EARLY | {"in_game_month": 10}),
                ]
            ],
        )
        return root

    return make
