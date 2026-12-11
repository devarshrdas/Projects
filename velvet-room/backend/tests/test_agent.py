import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend.agent.service import Companion
from backend.agent.tools import ToolRequest, validate_call
from backend.engines.models import AffinityResult, GameScope
from backend.settings import Settings


def test_provider_failover_and_strict_arguments() -> None:
    models: list[str] = []

    async def fake_planner(**options):
        models.append(options["model"])
        if options["model"] == "first":
            raise RuntimeError("rate limit")
        calls = [
            SimpleNamespace(
                function=SimpleNamespace(
                    name="affinities", arguments='{"query":"Alpha","game_id":"other_game"}'
                )
            ),
            SimpleNamespace(
                function=SimpleNamespace(name="affinities", arguments='{"query":"Alpha"}')
            ),
        ]
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(tool_calls=calls, content="made-up mechanics")
                )
            ]
        )

    class Repo:
        def affinities(self, scope, query, subject_type):
            assert (scope.game_id, scope.spoiler_level, query, subject_type) == (
                "sample",
                0,
                "Alpha",
                "persona",
            )
            return AffinityResult(subject="Alpha", affinities={"Ice": "weak"})

    companion = Companion(Settings(llm_models=("first", "fallback")), Repo(), fake_planner)
    response = asyncio.run(companion.answer(GameScope(game_id="sample"), "Weakness of Alpha?"))
    assert models == ["first", "fallback"]
    assert response.results[0].data == {"subject": "Alpha", "affinities": {"Ice": "weak"}}
    assert "made-up" not in response.model_dump_json()


def test_provider_text_and_unknown_tools_never_become_answers() -> None:
    async def fake_planner(**options):
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=[], content="UNVERIFIED"))]
        )

    companion = Companion(Settings(llm_models=("test",)), SimpleNamespace(), fake_planner)
    response = asyncio.run(companion.answer(GameScope(game_id="sample"), "Unknown creature?"))
    assert response.results == []
    assert "UNVERIFIED" not in response.model_dump_json()
    with pytest.raises(ValidationError):
        ToolRequest(tool="arbitrary_function", arguments={})
    with pytest.raises(ValidationError):
        validate_call(
            ToolRequest(tool="fuse", arguments={"ingredients": [{"persona": "only_one"}]})
        )
