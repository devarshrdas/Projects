from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal
from uuid import UUID

import psycopg
from psycopg import Connection, sql
from psycopg.rows import dict_row

from backend.engines.models import GameScope

Role = Literal["velvet_runtime", "velvet_accounts"]


class DatabaseUnavailable(RuntimeError):
    pass


class GameUnavailable(LookupError):
    pass


class Database:
    def __init__(self, dsn: str | None):
        self.dsn = dsn

    @contextmanager
    def transaction(
        self,
        scope: GameScope | None = None,
        *,
        role: Role = "velvet_runtime",
        user_id: UUID | None = None,
        full_mechanics: bool = False,
    ) -> Iterator[Connection[dict[str, Any]]]:
        if self.dsn is None:
            raise DatabaseUnavailable("The catalog database is not configured.")
        with (
            psycopg.connect(
                self.dsn,
                autocommit=True,
                connect_timeout=5,
                row_factory=dict_row,
                prepare_threshold=None,
            ) as db,
            db.transaction(),
        ):
            if role == "velvet_runtime":
                db.execute("set transaction isolation level repeatable read read only")
            db.execute(sql.SQL("set local role {}").format(sql.Identifier(role)))
            db.execute("set local statement_timeout = '8s'")
            if scope is not None:
                db.execute(
                    "select set_config('velvet.game_id', %s, true), "
                    "set_config('velvet.spoiler_level', %s, true), "
                    "set_config('velvet.in_game_month', %s, true)",
                    (
                        scope.game_id,
                        "3" if full_mechanics else str(scope.spoiler_level),
                        "32767" if full_mechanics else str(scope.in_game_month),
                    ),
                )
            if user_id is not None:
                db.execute("select set_config('velvet.user_id', %s, true)", (str(user_id),))
            yield db
