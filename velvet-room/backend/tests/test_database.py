import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors, sql

from backend.accounts.service import Accounts, Subscription
from backend.data_loaders.database import install_pack
from backend.data_loaders.pack import PackError, read_pack
from backend.engines.models import GameScope
from backend.settings import Settings
from backend.tests.conftest import VECTOR


@pytest.fixture
def connection():
    dsn = os.environ.get("VELVET_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip(
            "VELVET_TEST_DATABASE_URL requires a local database with the migrations applied"
        )
    with psycopg.connect(dsn, autocommit=True, connect_timeout=10) as db:
        with db.transaction(force_rollback=True):
            yield db


def test_retry_replacement_and_cross_game_foreign_key(connection, make_pack) -> None:
    p4g = read_pack(make_pack())
    p5r = read_pack(make_pack("p5r", extra_arcana="p5r_only"))
    assert install_pack(connection, p4g) == "installed"
    assert install_pack(connection, p5r) == "installed"
    assert install_pack(connection, p4g) == "unchanged"
    modified = p4g.manifest.model_copy(deep=True)
    modified.fusion_ruleset.level_offset = 5
    with pytest.raises(PackError, match="already exists with different content"):
        install_pack(connection, type(p4g)(modified, p4g.rows))

    invalid = read_pack(make_pack(revision=2, arcana_id="p5r_only"))
    with pytest.raises(errors.ForeignKeyViolation):
        install_pack(connection, invalid)
    assert connection.execute(
        "select game_id, revision from velvet.data_packs order by game_id"
    ).fetchall() == [("p4g", 1), ("p5r", 1)]
    assert connection.execute(
        "select game_id, name from velvet.personas where id = 'alpha' order by game_id"
    ).fetchall() == [("p4g", "p4g Alpha"), ("p5r", "p5r Alpha")]

    newer = read_pack(make_pack(revision=3, extra_arcana="replacement"))
    assert install_pack(connection, newer) == "installed"
    with pytest.raises(PackError, match="older than installed"):
        install_pack(connection, p4g)
    assert connection.execute(
        "select game_id, id from velvet.arcanas where id not in ('star', 'moon') order by game_id"
    ).fetchall() == [("p4g", "replacement"), ("p5r", "p5r_only")]


def test_runtime_scope_gates_vector_results_and_guides(connection, make_pack) -> None:
    for game_id in ("p4g", "p5r", "p4_revival"):
        install_pack(connection, read_pack(make_pack(game_id)))
    connection.execute("set local role velvet_runtime")

    def ids(table: str) -> list[str]:
        return [
            row[0]
            for row in connection.execute(
                sql.SQL("select id from velvet.{} order by id").format(sql.Identifier(table))
            ).fetchall()
        ]

    def search(game_id: str, spoiler: int = 3, month: int = 10) -> list[tuple[str, str]]:
        return connection.execute(
            "select game_id, id from velvet.search_lore("
            "%s, %s::velvet.spoiler_level, %s::velvet.story_month, 'test_model', "
            "%s::extensions.vector) order by id",
            (game_id, spoiler, month, json.dumps(VECTOR)),
        ).fetchall()

    assert ids("personas") == []
    connection.execute("set local velvet.game_id = 'p4g'")
    assert ids("personas") == ["alpha"]
    assert connection.execute("select distinct game_id from velvet.fusion_chart").fetchall() == [
        ("p4g",),
    ]
    assert ids("social_link_entries") == ["early_entry"]
    assert ids("item_sources") == []
    assert search("p5r") == []
    assert search("p4g") == [("p4g", "early")]
    connection.execute("set local velvet.spoiler_level = '2'")
    connection.execute("set local velvet.in_game_month = 'invalid'")
    assert search("p4g") == [("p4g", "early")]
    connection.execute("set local velvet.in_game_month = '10'")
    assert ids("social_link_entries") == ["early_entry", "month_hidden", "parent_hidden"]
    assert search("p4g", spoiler=2, month=9) == [("p4g", "early")]
    assert search("p4g", spoiler=0) == [("p4g", "early"), ("p4g", "later_month")]
    assert search("p4g") == [
        ("p4g", "early"),
        ("p4g", "late"),
        ("p4g", "later_month"),
        ("p4g", "linked"),
    ]
    connection.execute("set local velvet.game_id = 'p4_revival'")
    assert ids("personas") == []
    connection.execute("reset role")
    connection.execute("update velvet.games set is_active = true where game_id = 'p4_revival'")
    connection.execute("set local role velvet_runtime")
    assert ids("personas") == ["alpha", "beta"]
    assert all(game_id == "p4_revival" for game_id, _ in search("p4_revival"))


def test_new_game_defaults_to_inactive_and_browser_roles_cannot_read(connection, make_pack) -> None:
    registry = {"display_name": "Future Entry", "sort_order": 50, "theme": {"accent": "#6543BD"}}
    pack = read_pack(make_pack("future_entry", game=registry))
    assert install_pack(connection, pack) == "installed"
    assert connection.execute(
        "select is_active, theme from velvet.games where game_id = 'future_entry'"
    ).fetchone() == (False, {"accent": "#6543BD"})
    for role in ("anon", "authenticated", "service_role"):
        with pytest.raises(errors.InsufficientPrivilege), connection.transaction():
            connection.execute(sql.SQL("set local role {}").format(sql.Identifier(role)))
            connection.execute("set local velvet.game_id = 'future_entry'")
            connection.execute("select content from velvet.lore_chunks")


def test_quota_is_account_wide_and_stripe_controls_entitlement(connection) -> None:
    user_id = uuid4()
    connection.execute("set local role velvet_accounts")
    connection.execute("select set_config('velvet.user_id', %s, true)", (str(user_id),))

    def allowance(game: str, reserve: bool = False):
        connection.execute("select set_config('velvet.game_id', %s, true)", (game,))
        return connection.execute(
            "select * from velvet.chat_allowance(%s, %s, 2, 10, %s)",
            (game, user_id, reserve),
        ).fetchone()

    assert allowance("p4g", True) == ("free", 1, True)
    assert allowance("p5r", True) == ("free", 0, True)
    assert allowance("p4g", True) == ("free", 0, False)
    assert allowance("p4_revival", True) is None
    assert allowance("p4g") == ("free", 0, False)
    assert (
        connection.execute(
            "select * from velvet.chat_allowance('p4g', %s, 2, 10, true)", (uuid4(),)
        ).fetchone()
        is None
    )
    connection.execute(
        "insert into velvet.stripe_subscriptions "
        "(game_id, user_id, subscription_id, status, access_until) "
        "values ('p4g', %s, 'sub_quota_test', 'active', now() + interval '1 day')",
        (user_id,),
    )
    assert allowance("p5r") == ("pro", 8, True)
    assert (
        connection.execute("select subscription_id from velvet.stripe_subscriptions").fetchall()
        == []
    )
    assert allowance("p4g") == ("pro", 8, True)
    connection.execute(
        "update velvet.stripe_subscriptions set status = 'canceled' "
        "where game_id = 'p4g' and subscription_id = 'sub_quota_test'"
    )
    assert allowance("p5r", True) == ("free", 0, False)


def test_webhook_retry_does_not_double_process_or_restore_stale_access(connection) -> None:
    class SharedTestDatabase:
        @contextmanager
        def transaction(self, scope, *, role, user_id):
            with connection.transaction():
                connection.execute(sql.SQL("set local role {}").format(sql.Identifier(role)))
                connection.execute(
                    "select set_config('velvet.game_id', %s, true), "
                    "set_config('velvet.user_id', %s, true)",
                    (scope.game_id, str(user_id)),
                )
                yield connection

    user = uuid4()
    scope = GameScope(game_id="p3r")
    accounts = Accounts(SharedTestDatabase(), Settings())
    current = Subscription("active", datetime.now(UTC) + timedelta(days=1))
    fetch_count = 0

    def load_current():
        nonlocal fetch_count
        fetch_count += 1
        return current

    def temporary_failure():
        raise TimeoutError("Stripe unavailable")

    with pytest.raises(TimeoutError):
        accounts.sync_subscription(scope, user, "evt_first", "sub_retry", temporary_failure)
    accounts.sync_subscription(scope, user, "evt_first", "sub_retry", load_current)
    accounts.sync_subscription(scope, user, "evt_first", "sub_retry", temporary_failure)
    current = Subscription("canceled", None)
    accounts.sync_subscription(scope, user, "evt_cancel", "sub_retry", load_current)
    accounts.sync_subscription(scope, user, "evt_older", "sub_retry", load_current)
    assert fetch_count == 3
    assert connection.execute(
        "select status, access_until from velvet.stripe_subscriptions"
    ).fetchone() == ("canceled", None)
    assert connection.execute("select count(*) from velvet.stripe_events").fetchone() == (3,)
