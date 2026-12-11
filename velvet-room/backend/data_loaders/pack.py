import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from backend.data_loaders.models import (
    Arcana,
    Enemy,
    EnemyAffinity,
    FusionPair,
    FusionRankModifier,
    InheritanceWeight,
    Item,
    ItemSource,
    LoreChunk,
    Manifest,
    NamedRow,
    PackModel,
    Persona,
    PersonaAffinity,
    PersonaSkill,
    Skill,
    SocialLink,
    SocialLinkEntry,
    SpecialFusion,
)


class PackError(ValueError):
    """A data pack is invalid or conflicts with the installed revision."""


@dataclass(frozen=True)
class Section:
    name: str
    model: type[PackModel]
    key: tuple[str, ...] = ("id",)
    required: bool = False
    csv_json_fields: tuple[str, ...] = ()


# The sequence also defines the insert order for foreign keys.
SECTIONS = (
    Section("arcanas", Arcana, required=True),
    Section("elements", NamedRow, required=True),
    Section("inheritance_types", NamedRow),
    Section("inheritance_weights", InheritanceWeight, ("inheritance_type_id", "element_id")),
    Section("personas", Persona, required=True),
    Section("skills", Skill, required=True),
    Section("persona_skills", PersonaSkill, ("persona_id", "skill_id")),
    Section("persona_affinities", PersonaAffinity, ("persona_id", "element_id")),
    Section("fusion_chart", FusionPair, ("arcana_a", "arcana_b"), required=True),
    Section(
        "fusion_rank_modifiers", FusionRankModifier, ("modifier_persona_id", "target_arcana_id")
    ),
    Section("special_fusions", SpecialFusion, csv_json_fields=("ingredient_ids",)),
    Section("social_links", SocialLink, required=True),
    Section("social_link_entries", SocialLinkEntry),
    Section("items", Item, required=True),
    Section("item_sources", ItemSource),
    Section("lore_chunks", LoreChunk, required=True, csv_json_fields=("embedding",)),
    Section("triangle_chart", FusionPair, ("arcana_a", "arcana_b")),
    Section("enemies", Enemy),
    Section("enemy_affinities", EnemyAffinity, ("enemy_id", "element_id")),
)
V1_OPTIONAL_EXTENSIONS = {"triangle_chart", "enemies", "enemy_affinities"}


@dataclass(frozen=True)
class DataPack:
    manifest: Manifest
    rows: dict[str, list[PackModel]]

    def content_sha256(self) -> str:
        manifest = self.manifest.model_dump(mode="json")
        if self.manifest.triangle_ruleset is None:
            manifest.pop("triangle_ruleset")
        if not self.manifest.fusion_ruleset.clamp_upper:
            manifest["fusion_ruleset"].pop("clamp_upper")
        if not self.manifest.fusion_ruleset.fuse_two_modifiers:
            manifest["fusion_ruleset"].pop("fuse_two_modifiers")
        content = {
            "manifest": manifest,
            "rows": {
                name: [
                    row.model_dump(
                        mode="json",
                        exclude={"sort_order"}
                        if isinstance(row, Arcana) and not row.sort_order
                        else set(),
                    )
                    for row in rows
                ]
                for name, rows in self.rows.items()
                if rows or name not in V1_OPTIONAL_EXTENSIONS
            },
        }
        normalized = json.dumps(content, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _reject_duplicate_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields: dict[str, object] = {}
    for key, value in pairs:
        if key in fields:
            raise PackError(f"duplicate JSON field {key!r}")
        fields[key] = value
    return fields


def _reject_json_constant(value: str) -> None:
    raise PackError(f"invalid JSON constant {value}")


def _decode_json(content: str) -> object:
    return json.loads(
        content, object_pairs_hook=_reject_duplicate_fields, parse_constant=_reject_json_constant
    )


def _csv_rows(path: Path, section: Section) -> list[PackModel]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        model_fields = section.model.model_fields
        required = {key for key, field in model_fields.items() if field.is_required()}
        if len(header) != len(set(header)) or not required <= set(header) <= model_fields.keys():
            raise PackError("CSV header must include every required field and no unknown fields")

        rows = []
        for cells in reader:
            if not cells:
                continue
            if len(cells) != len(header):
                raise PackError(f"CSV line {reader.line_num} has the wrong number of fields")
            values: dict[str, object] = {
                key: _decode_json(value) if key in section.csv_json_fields else value
                for key, value in zip(header, cells, strict=True)
                if value != ""
            }
            try:
                rows.append(section.model.model_validate(values, strict=False))
            except ValidationError as exc:
                raise PackError(f"CSV line {reader.line_num}: {exc}") from exc
        return rows


def _json_rows(path: Path, section: Section) -> list[PackModel]:
    values = _decode_json(path.read_text(encoding="utf-8-sig"))
    if not isinstance(values, list):
        raise PackError("expected a JSON array")
    rows = []
    for index, value in enumerate(values, start=1):
        try:
            rows.append(section.model.model_validate(value))
        except ValidationError as exc:
            raise PackError(f"entry {index}: {exc}") from exc
    return rows


def _read_section(path: Path, section: Section) -> list[PackModel]:
    choices = [path / f"{section.name}{suffix}" for suffix in (".json", ".csv")]
    files = [choice for choice in choices if choice.is_file()]
    if len(files) != 1:
        if files or section.required:
            raise PackError(f"{section.name}: provide exactly one JSON or CSV file")
        return []

    source = files[0]
    try:
        rows = (
            _csv_rows(source, section) if source.suffix == ".csv" else _json_rows(source, section)
        )
        by_key: dict[tuple[str, ...], PackModel] = {}
        for row in rows:
            key = tuple(getattr(row, field) for field in section.key)
            if key in by_key:
                raise PackError(f"duplicate key {key}")
            by_key[key] = row
        return [by_key[key] for key in sorted(by_key)]
    except (OSError, ValueError, csv.Error) as exc:
        raise PackError(f"{source.name}: {exc}") from exc


def _validate_special_fusions(rows: dict[str, list[PackModel]]) -> None:
    personas = {row.id: row for row in rows["personas"] if isinstance(row, Persona)}
    recipes: set[tuple[str, ...]] = set()
    for recipe in rows["special_fusions"]:
        assert isinstance(recipe, SpecialFusion)
        ingredients = tuple(recipe.ingredient_ids)
        if ingredients in recipes:
            raise PackError(f"special_fusions: duplicate ingredients for recipe {recipe.id!r}")
        recipes.add(ingredients)
        for persona_id in (*ingredients, recipe.result_persona_id):
            persona = personas.get(persona_id)
            if persona is None:
                raise PackError(f"special_fusions: unknown persona {persona_id!r}")
            if (
                recipe.spoiler_level < persona.spoiler_level
                or recipe.in_game_month < persona.in_game_month
            ):
                raise PackError(f"special_fusions: recipe {recipe.id!r} exposes {persona_id!r}")


def read_pack(path: Path) -> DataPack:
    known_files = {"manifest.json"} | {
        f"{section.name}{suffix}" for section in SECTIONS for suffix in (".json", ".csv")
    }
    unknown = sorted(
        entry.name
        for entry in path.iterdir()
        if entry.suffix in {".json", ".csv"} and entry.name not in known_files
    )
    if unknown:
        raise PackError(f"unknown data-pack files: {', '.join(unknown)}")
    try:
        manifest_path = path / "manifest.json"
        manifest = Manifest.model_validate(
            _decode_json(manifest_path.read_text(encoding="utf-8-sig"))
        )
    except (OSError, ValueError) as exc:
        raise PackError(f"manifest.json: {exc}") from exc
    rows = {section.name: _read_section(path, section) for section in SECTIONS}
    if rows["triangle_chart"] and manifest.triangle_ruleset is None:
        raise PackError("triangle_chart requires a triangle_ruleset in manifest.json")
    _validate_special_fusions(rows)
    return DataPack(manifest, rows)
