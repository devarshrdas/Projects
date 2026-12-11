from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from backend.database import Database, GameUnavailable
from backend.engines.models import EngineModel, GameScope
from backend.settings import Settings


class Allowance(EngineModel):
    tier: Literal["free", "pro"]
    remaining: int
    allowed: bool


@dataclass(frozen=True)
class Subscription:
    status: str
    access_until: datetime | None


class Accounts:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    def allowance(self, scope: GameScope, user_id: UUID, *, reserve: bool = False) -> Allowance:
        with self.db.transaction(scope, role="velvet_accounts", user_id=user_id) as db:
            row = db.execute(
                "select * from velvet.chat_allowance(%s, %s, %s, %s, %s)",
                (
                    scope.game_id,
                    user_id,
                    self.settings.free_daily_limit,
                    self.settings.pro_daily_limit,
                    reserve,
                ),
            ).fetchone()
            if row is None:
                raise GameUnavailable(scope.game_id)
            return Allowance.model_validate(row)

    def sync_subscription(
        self,
        scope: GameScope,
        user_id: UUID,
        event_id: str,
        subscription_id: str,
        fetch_current: Callable[[], Subscription],
    ) -> None:
        with self.db.transaction(scope, role="velvet_accounts", user_id=user_id) as db:
            db.execute(
                "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"velvet.stripe.{scope.game_id}.{subscription_id}",),
            )
            if db.execute(
                "select 1 from velvet.stripe_events where game_id = %s and event_id = %s",
                (scope.game_id, event_id),
            ).fetchone():
                return
            current = fetch_current()
            db.execute(
                "insert into velvet.stripe_subscriptions "
                "(game_id, user_id, subscription_id, status, access_until) "
                "values (%s, %s, %s, %s, %s) on conflict (game_id, subscription_id) do update "
                "set status = excluded.status, access_until = excluded.access_until",
                (scope.game_id, user_id, subscription_id, current.status, current.access_until),
            )
            db.execute(
                "insert into velvet.stripe_events (game_id, user_id, event_id) values (%s, %s, %s)",
                (scope.game_id, user_id, event_id),
            )
