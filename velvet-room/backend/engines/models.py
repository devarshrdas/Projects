from typing import Annotated, Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.data_loaders.models import Identifier, NamedRow

SearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
RecipeKind = Literal["normal", "triangle", "rank_shift", "special"]
AffinitySubject = Literal["persona", "enemy", "auto"]
Named = TypeVar("Named", bound=NamedRow)


class Visibility(Protocol):
    spoiler_level: int
    in_game_month: int


class EngineModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Progress(EngineModel):
    spoiler_level: Annotated[int, Field(ge=0, le=3, strict=True)] = 0
    in_game_month: Annotated[int, Field(ge=0, le=32767, strict=True)] = 0

    def permits(self, row: Visibility) -> bool:
        return row.spoiler_level <= self.spoiler_level and row.in_game_month <= self.in_game_month


class GameScope(Progress):
    game_id: Identifier


class Ingredient(EngineModel):
    persona: SearchText
    level: Annotated[int, Field(ge=1, le=32767, strict=True)] | None = None


class PersonaRef(EngineModel):
    id: Identifier
    name: str
    arcana: str
    base_level: int


class InheritedSkill(EngineModel):
    id: Identifier
    name: str
    weight: int


class FusionResult(EngineModel):
    kind: RecipeKind
    result: PersonaRef
    ingredients: list[PersonaRef]
    inheritable_skills: list[InheritedSkill]


class ReverseResult(EngineModel):
    persona: PersonaRef | None = None
    recipes: list[FusionResult] = Field(default_factory=list)
    truncated: bool = False


class PersonaMatches(EngineModel):
    personas: list[PersonaRef]


class AffinityResult(EngineModel):
    subject: str | None = None
    affinities: dict[str, str] = Field(default_factory=dict)


class ItemLocation(EngineModel):
    location: str
    method: str
    details: str | None = None


class ItemResult(EngineModel):
    name: str
    kind: str
    locations: list[ItemLocation]


class GuideEntry(EngineModel):
    rank: int
    content: str


class GuideResult(EngineModel):
    name: str
    arcana: str
    entries: list[GuideEntry]


class LoreResult(EngineModel):
    source: str
    content: str


def exact_match(entries: list[Named], value: str) -> Named | None:
    value = value.strip().casefold()
    by_id = next((row for row in entries if row.id == value), None)
    if by_id is not None:
        return by_id
    matches = [row for row in entries if row.name.casefold() == value]
    return matches[0] if len(matches) == 1 else None
