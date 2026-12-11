import asyncio
import json
import logging
import math
import os
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from pydantic import Field, StringConstraints, ValidationError

from backend.agent.local import local_call
from backend.agent.tools import ToolRequest, ToolResult, provider_tools, run_tool, validate_call
from backend.data_loaders.models import EMBEDDING_DIMENSIONS
from backend.engines.models import EngineModel, GameScope, Progress
from backend.engines.repository import GameRepository
from backend.settings import Settings

logger = logging.getLogger(__name__)
Planner = Callable[..., Awaitable[Any]]
INSTRUCTIONS = (
    "You are Velvet Room's request router. Choose one or two supplied tools based on the latest "
    "user question. Pass real entity names or IDs mentioned by the player. Never answer the "
    "question directly, make up facts, or include game IDs or spoiler settings in tool arguments. "
    "Choose fuse only when ingredients are supplied; choose reverse when a result is requested. "
    "Game mechanics must use the corresponding deterministic tool. Choose lore only for "
    "questions about story or lore, never as a substitute for fusion, affinity, or item data."
)


class ChatRequest(Progress):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ChatResponse(EngineModel):
    message: str
    results: list[ToolResult] = Field(default_factory=list)


def _litellm():
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    os.environ.setdefault("LITELLM_TELEMETRY", "False")
    import litellm

    litellm.telemetry = False
    return litellm


def _command(message: str) -> ToolRequest | None:
    verb, _, argument = message.partition(" ")
    if verb == "/fuse":
        ingredients = [{"persona": name.strip()} for name in argument.split("|") if name.strip()]
        fields = {"ingredients": ingredients}
    else:
        if verb not in {
            "/reverse",
            "/personas",
            "/affinities",
            "/enemy",
            "/item",
            "/social_link",
            "/lore",
        }:
            return None
        fields = {"query": argument}
        if verb == "/enemy":
            verb = "/affinities"
            fields["subject_type"] = "enemy"
    try:
        call = ToolRequest(tool=verb[1:], arguments=fields)
        validate_call(call)
    except ValidationError:
        return None
    return call


class Companion:
    def __init__(self, settings: Settings, repo: GameRepository, planner: Planner | None = None):
        self.settings = settings
        self.repo = repo
        self.planner = planner

    def _provider_options(self, model: str) -> dict[str, Any]:
        options = {"model": model, "timeout": 8, "num_retries": 0}
        if model.startswith(("ollama/", "ollama_chat/")) and self.settings.ollama_url:
            options["api_base"] = self.settings.ollama_url
        return options

    def _embed(self, query: str) -> tuple[str, list[float]] | None:
        model, index = self.settings.embedding_model, self.settings.embedding_index
        if not model or not index:
            return None
        try:
            response = _litellm().embedding(
                input=[query], dimensions=EMBEDDING_DIMENSIONS, **self._provider_options(model)
            )
            vector = response.data[0]["embedding"]
            if (
                isinstance(vector, list)
                and len(vector) == EMBEDDING_DIMENSIONS
                and all(type(value) in (int, float) and math.isfinite(value) for value in vector)
                and math.hypot(*vector) > 0
            ):
                return index, vector
        except Exception as exc:
            logger.info("Embedding provider unavailable (%s)", type(exc).__name__)
        return None

    async def _complete(self, message: str, options: dict[str, Any]) -> Any:
        messages = [
            {"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": message},
        ]
        complete = self.planner or _litellm().acompletion
        response = await complete(
            messages=messages, tools=provider_tools(), tool_choice="auto", **options
        )
        if not options.get("stream"):
            return response

        try:
            chunks = [chunk async for chunk in response]
        finally:
            await response.aclose()
        return _litellm().stream_chunk_builder(chunks, messages=messages)

    async def _plan(self, message: str) -> tuple[list[ToolRequest], bool]:
        received_response = False
        for model in self.settings.llm_models:
            try:
                options = self._provider_options(model)
                is_gemini = model.startswith("gemini/")
                if is_gemini:
                    options.update(stream=True, timeout=12, max_tokens=1024)
                if model.startswith("gemini/gemini-3"):
                    options["reasoning_effort"] = "low"
                response = await asyncio.wait_for(
                    self._complete(message, options), timeout=16 if is_gemini else 10
                )
                output = response.choices[0].message
                received_response = True
                calls = []
                for call in (output.tool_calls or [])[:2]:
                    try:
                        args = json.loads(call.function.arguments)
                        request = ToolRequest(tool=call.function.name, arguments=args)
                        validate_call(request)
                    except (ValueError, TypeError):
                        continue
                    calls.append(request)
                if calls:
                    return calls, True
            except Exception as exc:
                # Responses may contain provider keys or prompts. Log only the error class.
                logger.info("Tool routing provider unavailable (%s)", type(exc).__name__)
        return [], received_response

    async def answer(self, scope: GameScope, message: str) -> ChatResponse:
        command = _command(message)
        calls = [command] if command is not None else []
        received_response = True
        if not calls and not message.startswith("/") and self.settings.llm_models:
            calls, received_response = await self._plan(message)
        if (
            not calls
            and not message.startswith("/")
            and (lookup := local_call(message)) is not None
        ):
            calls = [lookup]
        if not calls:
            if not received_response:
                return ChatResponse(
                    message="Chat is temporarily unavailable. Try asking for a fusion or weakness."
                )
            return ChatResponse(
                message="Try a specific lookup, such as “How do I fuse [Persona]?” or "
                "“What is [enemy] weak to?”"
            )
        results = [
            await asyncio.to_thread(run_tool, self.repo, scope, call, self._embed) for call in calls
        ]
        return ChatResponse(
            message="Results for your selected game and spoiler limits.", results=results
        )
