import json
from collections import defaultdict
from typing import Any

from psycopg import Connection, sql

from backend.data_loaders.models import FusionPair, FusionRuleset, Persona, TriangleRuleset
from backend.database import Database, GameUnavailable
from backend.engines.fusion import FusionCatalog, FusionEngine, SkillRecord, SpecialRecipe
from backend.engines.models import (
    AffinityResult,
    AffinitySubject,
    GameScope,
    GuideEntry,
    GuideResult,
    ItemLocation,
    ItemResult,
    LoreResult,
)

DbConnection = Connection[dict[str, Any]]


class GameRepository:
    def __init__(self, db: Database):
        self.db = db

    def catalog(self) -> list[dict[str, Any]]:
        with self.db.transaction() as db:
            return db.execute("select * from velvet.list_games()").fetchall()

    def require_active(self, scope: GameScope) -> None:
        with self.db.transaction(scope) as db:
            self._require_game(db, scope)

    @staticmethod
    def _require_game(db: DbConnection, scope: GameScope) -> None:
        if (
            db.execute("select 1 from velvet.games where game_id = %s", (scope.game_id,)).fetchone()
            is None
        ):
            raise GameUnavailable(scope.game_id)

    def fusion_engine(self, scope: GameScope) -> FusionEngine:
        # The calculation includes hidden candidates. FusionEngine filters the typed result.
        with self.db.transaction(scope, full_mechanics=True) as db:
            self._require_game(db, scope)
            game_id = scope.game_id

            def rows(table: str) -> list[dict[str, Any]]:
                result = db.execute(
                    sql.SQL("select * from velvet.{} where game_id = %s").format(
                        sql.Identifier(table)
                    ),
                    (game_id,),
                ).fetchall()
                for row in result:
                    row.pop("game_id")
                return result

            rules = rows("fusion_rulesets")
            triangle = rows("triangle_rulesets")
            arcanas = rows("arcanas")
            skill_rows = db.execute(
                "select ps.persona_id, ps.learn_level, s.id, s.name, s.element_id, "
                "s.inheritable, s.spoiler_level, s.in_game_month from velvet.persona_skills ps "
                "join velvet.skills s on (s.game_id, s.id) = (ps.game_id, ps.skill_id) "
                "where ps.game_id = %s",
                (game_id,),
            ).fetchall()
            skills = defaultdict(list)
            for row in skill_rows:
                skills[row.pop("persona_id")].append(SkillRecord(**row))
            specials = db.execute(
                "select array_agg(i.persona_id::text order by i.persona_id) as ingredient_ids, "
                "f.result_persona_id as result_id, f.spoiler_level, f.in_game_month "
                "from velvet.special_fusions f join velvet.special_fusion_ingredients i "
                "on (i.game_id, i.recipe_id) = (f.game_id, f.id) "
                "where f.game_id = %s group by f.game_id, f.id "
                "having count(*) = f.ingredient_count order by f.id",
                (game_id,),
            ).fetchall()
            catalog = FusionCatalog(
                game_id=game_id,
                personas=[Persona.model_validate(row) for row in rows("personas")],
                arcanas={row["id"]: row["name"] for row in arcanas},
                rules=FusionRuleset.model_validate(rules[0]) if rules else None,
                normal_chart=[FusionPair.model_validate(row) for row in rows("fusion_chart")],
                triangle_rules=TriangleRuleset.model_validate(triangle[0]) if triangle else None,
                triangle_chart=[FusionPair.model_validate(row) for row in rows("triangle_chart")],
                rank_modifiers={
                    (row["modifier_persona_id"], row["target_arcana_id"]): row["rank_offset"]
                    for row in rows("fusion_rank_modifiers")
                },
                special=[
                    SpecialRecipe(**(row | {"ingredient_ids": tuple(row["ingredient_ids"])}))
                    for row in specials
                ],
                skills=dict(skills),
                weights={
                    (row["inheritance_type_id"], row["element_id"]): row["weight"]
                    for row in rows("inheritance_weights")
                },
                arcana_order={row["id"]: row["sort_order"] for row in arcanas},
            )
        return FusionEngine(catalog, scope)

    def affinities(
        self, scope: GameScope, query: str, subject_type: AffinitySubject = "persona"
    ) -> AffinityResult:
        catalogs = {
            "persona": ("personas", "persona_affinities", "persona_id"),
            "enemy": ("enemies", "enemy_affinities", "enemy_id"),
        }
        candidates = catalogs.values() if subject_type == "auto" else (catalogs[subject_type],)
        with self.db.transaction(scope) as db:
            self._require_game(db, scope)
            for subjects, affinities, column in candidates:
                subject = self._named(db, subjects, scope.game_id, query)
                if subject is None:
                    continue
                results = db.execute(
                    sql.SQL(
                        "select e.name, a.affinity from velvet.{} a join velvet.elements e "
                        "on (e.game_id, e.id) = (a.game_id, a.element_id) "
                        "where a.game_id = %s and a.{} = %s order by e.name"
                    ).format(sql.Identifier(affinities), sql.Identifier(column)),
                    (scope.game_id, subject["id"]),
                ).fetchall()
                return AffinityResult(
                    subject=subject["name"],
                    affinities={row["name"]: row["affinity"] for row in results},
                )
        return AffinityResult()

    def item(self, scope: GameScope, query: str) -> ItemResult | None:
        with self.db.transaction(scope) as db:
            self._require_game(db, scope)
            subject = self._named(db, "items", scope.game_id, query)
            if subject is None:
                return None
            results = db.execute(
                "select location, method, details from velvet.item_sources "
                "where game_id = %s and item_id = %s order by location, id",
                (scope.game_id, subject["id"]),
            ).fetchall()
        return ItemResult(
            name=subject["name"],
            kind=subject["kind"],
            locations=[ItemLocation.model_validate(row) for row in results],
        )

    def guide(self, scope: GameScope, query: str) -> GuideResult | None:
        with self.db.transaction(scope) as db:
            self._require_game(db, scope)
            subject = self._named(db, "social_links", scope.game_id, query)
            if subject is None:
                return None
            arcana = db.execute(
                "select name from velvet.arcanas where game_id = %s and id = %s",
                (scope.game_id, subject["arcana_id"]),
            ).fetchone()
            rows = db.execute(
                "select rank, content from velvet.social_link_entries "
                "where game_id = %s and social_link_id = %s order by rank, id",
                (scope.game_id, subject["id"]),
            ).fetchall()
        return GuideResult(
            name=subject["name"],
            arcana=arcana["name"] if arcana else "",
            entries=[GuideEntry.model_validate(row) for row in rows],
        )

    def lore(
        self, scope: GameScope, model: str, embedding: list[float], limit: int = 4
    ) -> list[LoreResult]:
        with self.db.transaction(scope) as db:
            self._require_game(db, scope)
            rows = db.execute(
                "select source, content from velvet.search_lore("
                "%s, %s::velvet.spoiler_level, %s::velvet.story_month, %s, "
                "%s::extensions.vector, %s) where distance < 1 order by distance, id",
                (
                    scope.game_id,
                    scope.spoiler_level,
                    scope.in_game_month,
                    model,
                    json.dumps(embedding, allow_nan=False),
                    limit,
                ),
            ).fetchall()
        return [LoreResult.model_validate(row) for row in rows]

    @staticmethod
    def _named(db: DbConnection, table: str, game_id: str, query: str) -> dict[str, Any] | None:
        rows = db.execute(
            sql.SQL(
                "select * from velvet.{} where game_id = %s and (id = lower(%s) or "
                "lower(name) = lower(%s)) order by (id = lower(%s)) desc, id limit 2"
            ).format(sql.Identifier(table)),
            (game_id, query, query, query),
        ).fetchall()
        if rows and (len(rows) == 1 or rows[0]["id"] == query.lower()):
            return rows[0]
        return None
