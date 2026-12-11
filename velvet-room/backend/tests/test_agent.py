import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend.agent.local import local_call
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


@pytest.mark.parametrize(
    ("model", "reasoning_effort"),
    [("gemini/gemini-3.8-flash", "low"), ("gemini/gemini-flash-lite-latest", None)],
)
def test_gemini_collects_tool_stream(monkeypatch, model, reasoning_effort) -> None:
    closed = False
    chunk = object()

    class Stream:
        async def __aiter__(self):
            yield chunk

        async def aclose(self):
            nonlocal closed
            closed = True

    async def planner(**options):
        assert options["stream"] is True
        assert options.get("reasoning_effort") == reasoning_effort
        return Stream()

    def assemble(chunks, *, messages):
        assert chunks == [chunk]
        assert messages[-1]["content"] == "Which ingredients make Apsaras?"
        call = SimpleNamespace(
            function=SimpleNamespace(name="reverse", arguments='{"query":"Apsaras"}')
        )
        message = SimpleNamespace(tool_calls=[call])
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(
        "backend.agent.service._litellm", lambda: SimpleNamespace(stream_chunk_builder=assemble)
    )
    companion = Companion(Settings(llm_models=(model,)), SimpleNamespace(), planner)
    calls, received = asyncio.run(companion._plan("Which ingredients make Apsaras?"))
    assert closed and received
    assert calls == [ToolRequest(tool="reverse", arguments={"query": "Apsaras"})]


@pytest.mark.parametrize(
    ("question", "tool", "arguments"),
    [
        (
            "What do Izanagi and Pixie fuse into?",
            "fuse",
            {"ingredients": [{"persona": "Izanagi"}, {"persona": "Pixie"}]},
        ),
        (
            "What can I make with Pixie, Angel, and Jack Frost?",
            "fuse",
            {"ingredients": [{"persona": name} for name in ("Pixie", "Angel", "Jack Frost")]},
        ),
        ("How do I fuse Jack Frost?", "reverse", {"query": "Jack Frost"}),
        (
            "What is Jack Frost weak to?",
            "affinities",
            {"query": "Jack Frost", "subject_type": "auto"},
        ),
        (
            "What are the Shadow Dancing Hand’s weaknesses?",
            "affinities",
            {"query": "Dancing Hand", "subject_type": "enemy"},
        ),
        ("Where can I find Shogun’s Horn?", "item", {"query": "Shogun's Horn"}),
        (
            "How do I unlock Kenji Tomochika’s Social Link?",
            "social_link",
            {"query": "Kenji Tomochika"},
        ),
        ("Tell me everything.", None, None),
    ],
)
def test_routes_common_questions(question, tool, arguments) -> None:
    call = local_call(question)
    if tool is None:
        assert call is None
    else:
        assert call is not None and (call.tool, call.arguments) == (tool, arguments)


def test_local_chat_uses_database_and_keeps_request_scope() -> None:
    scope = GameScope(game_id="sample", spoiler_level=1, in_game_month=4)

    class Repo:
        def affinities(self, request_scope, query, subject_type):
            assert (request_scope, query, subject_type) == (scope, "Alpha", "auto")
            return AffinityResult(subject="Alpha", affinities={"Ice": "weak"})

    async def unavailable(**_):
        raise RuntimeError("offline")

    for models in ((), ("unavailable",)):
        companion = Companion(Settings(llm_models=models), Repo(), unavailable)
        response = asyncio.run(companion.answer(scope, "What is Alpha weak to?"))
        assert response.results[0].data == {"subject": "Alpha", "affinities": {"Ice": "weak"}}
