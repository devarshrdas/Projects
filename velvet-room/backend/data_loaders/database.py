from typing import Literal

from psycopg import Connection, sql
from psycopg.types.json import Jsonb

from backend.data_loaders.models import SpecialFusion
from backend.data_loaders.pack import SECTIONS, DataPack, PackError


def _table(name: str) -> sql.Identifier:
    return sql.Identifier("velvet", name)


def _write_rows(
    connection: Connection,
    table: str,
    game_id: str,
    rows: list[dict[str, object]],
) -> None:
    if not rows:
        return

    target = _table(table)
    columns = sql.SQL(", ").join(map(sql.Identifier, ("game_id", *rows[0])))
    query = sql.SQL(
        "insert into {} ({}) select {} from pg_catalog.jsonb_populate_recordset(null::{}, %s)"
    ).format(target, columns, columns, target)
    batch_size = 100
    for start in range(0, len(rows), batch_size):
        batch = [row | {"game_id": game_id} for row in rows[start : start + batch_size]]
        connection.execute(query, (Jsonb(batch),))


def install_pack(connection: Connection, pack: DataPack) -> Literal["installed", "unchanged"]:
    manifest = pack.manifest
    game_id = manifest.game_id
    digest = pack.content_sha256()
    with connection.transaction():
        if manifest.game is not None:
            connection.execute(
                "insert into velvet.games (game_id, display_name, sort_order, theme) "
                "values (%s, %s, %s, %s) on conflict (game_id) do nothing",
                (
                    game_id,
                    manifest.game.display_name,
                    manifest.game.sort_order,
                    Jsonb(manifest.game.theme.model_dump()),
                ),
            )
        game = connection.execute(
            "select game_id from velvet.games where game_id = %s for update", (game_id,)
        ).fetchone()
        if game is None:
            raise PackError(
                f"unregistered game {game_id!r} requires game metadata in manifest.json"
            )

        installed = connection.execute(
            "select revision, content_sha256 from velvet.data_packs where game_id = %s", (game_id,)
        ).fetchone()
        if installed:
            revision, old_digest = installed
            if manifest.revision < revision:
                raise PackError(
                    f"revision {manifest.revision} is older than installed revision {revision}"
                )
            if manifest.revision == revision:
                if digest == old_digest:
                    return "unchanged"
                raise PackError(f"revision {revision} already exists with different content")

        if manifest.game is not None:
            connection.execute(
                "update velvet.games set display_name = %s, sort_order = %s, theme = %s "
                "where game_id = %s",
                (
                    manifest.game.display_name,
                    manifest.game.sort_order,
                    Jsonb(manifest.game.theme.model_dump()),
                    game_id,
                ),
            )

        delete = sql.SQL("delete from {} where game_id = %s")
        connection.execute(delete.format(_table("special_fusion_ingredients")), (game_id,))
        for section in reversed(SECTIONS):
            connection.execute(delete.format(_table(section.name)), (game_id,))
        connection.execute(delete.format(_table("triangle_rulesets")), (game_id,))
        connection.execute(delete.format(_table("fusion_rulesets")), (game_id,))
        _write_rows(connection, "fusion_rulesets", game_id, [manifest.fusion_ruleset.model_dump()])
        if manifest.triangle_ruleset is not None:
            _write_rows(
                connection, "triangle_rulesets", game_id, [manifest.triangle_ruleset.model_dump()]
            )

        for section in SECTIONS:
            if section.name != "special_fusions":
                _write_rows(
                    connection,
                    section.name,
                    game_id,
                    [row.model_dump() for row in pack.rows[section.name]],
                )
                continue

            recipes = [row for row in pack.rows[section.name] if isinstance(row, SpecialFusion)]
            _write_rows(
                connection,
                section.name,
                game_id,
                [
                    {
                        **recipe.model_dump(exclude={"ingredient_ids"}),
                        "ingredient_count": len(recipe.ingredient_ids),
                    }
                    for recipe in recipes
                ],
            )
            _write_rows(
                connection,
                "special_fusion_ingredients",
                game_id,
                [
                    {"recipe_id": recipe.id, "position": position, "persona_id": persona_id}
                    for recipe in recipes
                    for position, persona_id in enumerate(recipe.ingredient_ids, start=1)
                ],
            )

        connection.execute(
            "insert into velvet.data_packs (game_id, format_version, revision, content_sha256) "
            "values (%s, %s, %s, %s) on conflict (game_id) do update set "
            "format_version = excluded.format_version, revision = excluded.revision, "
            "content_sha256 = excluded.content_sha256",
            (game_id, manifest.format_version, manifest.revision, digest),
        )
    return "installed"
