from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, JsonValue

from backend.engines.embedding import LOCAL_EMBEDDING_MODEL, lexical_embedding
from backend.engines.models import (
    AffinitySubject,
    EngineModel,
    GameScope,
    Ingredient,
    PersonaMatches,
    SearchText,
)
from backend.engines.repository import GameRepository

ToolName = Literal["fuse", "reverse", "personas", "affinities", "item", "social_link", "lore"]


class QueryArgs(EngineModel):
    query: SearchText


class AffinityArgs(QueryArgs):
    subject_type: AffinitySubject = "persona"


class FusionArgs(EngineModel):
    ingredients: Annotated[list[Ingredient], Field(min_length=2, max_length=12)]


class ToolResult(EngineModel):
    kind: ToolName
    data: JsonValue


class ToolRequest(EngineModel):
    tool: ToolName
    arguments: dict[str, Any]


TOOLS: dict[ToolName, tuple[type[EngineModel], str]] = {
    "fuse": (FusionArgs, "Calculate an exact fusion from two or more named ingredients."),
    "reverse": (QueryArgs, "Find exact fusion recipes for a specified result Persona."),
    "personas": (QueryArgs, "Search for the name or ID of a Persona."),
    "affinities": (AffinityArgs, "Find a Persona or enemy's elemental affinities and weaknesses."),
    "item": (QueryArgs, "Find documented acquisition locations for an exact item name."),
    "social_link": (QueryArgs, "Find spoiler-filtered ranks for a Social Link or Confidant."),
    "lore": (QueryArgs, "Find sourced lore excerpts. Use only for lore or story questions."),
}


def provider_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": args.model_json_schema(),
            },
        }
        for name, (args, description) in TOOLS.items()
    ]


def validate_call(call: ToolRequest) -> EngineModel:
    return TOOLS[call.tool][0].model_validate(call.arguments, strict=True)


def run_tool(
    repo: GameRepository,
    scope: GameScope,
    call: ToolRequest,
    embed: Callable[[str], tuple[str, list[float]] | None] | None = None,
) -> ToolResult:
    args = validate_call(call)
    if isinstance(args, FusionArgs):
        result = repo.fusion_engine(scope).fuse(args.ingredients)
    else:
        assert isinstance(args, QueryArgs)
        query = args.query
        match call.tool:
            case "reverse":
                result = repo.fusion_engine(scope).reverse(query)
            case "personas":
                result = PersonaMatches(personas=repo.fusion_engine(scope).find(query))
            case "affinities":
                assert isinstance(args, AffinityArgs)
                result = repo.affinities(scope, query, args.subject_type)
            case "item":
                result = repo.item(scope, query)
            case "social_link":
                result = repo.guide(scope, query)
            case "lore":
                vector = embed(query) if embed else None
                if vector is None and (local := lexical_embedding(query)) is not None:
                    vector = (LOCAL_EMBEDDING_MODEL, local)
                if vector is None:
                    repo.require_active(scope)
                    result = []
                else:
                    result = repo.lore(scope, *vector)
            case _:
                raise ValueError("Unsupported tool")
    if isinstance(result, BaseModel):
        result = result.model_dump(mode="json")
    elif isinstance(result, list):
        result = [item.model_dump(mode="json") for item in result]
    return ToolResult(kind=call.tool, data=result)
