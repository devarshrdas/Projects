"""Convert a pinned public compendium checkout into standard Velvet Room packs."""

import argparse
import hashlib
import json
import re
import subprocess
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from backend.data_loaders.pack import read_pack
from backend.engines.embedding import LOCAL_EMBEDDING_MODEL, lexical_embedding

ELEMENT_NAMES = {
    "phy": "Physical",
    "sla": "Slash",
    "str": "Strike",
    "pie": "Pierce",
    "gun": "Gun",
    "fir": "Fire",
    "ice": "Ice",
    "ele": "Electric",
    "win": "Wind",
    "psy": "Psy",
    "nuk": "Nuclear",
    "ble": "Bless",
    "cur": "Curse",
    "lig": "Light",
    "dar": "Dark",
    "alm": "Almighty",
    "ail": "Ailment",
    "rec": "Recovery",
    "sup": "Support",
    "spe": "Special",
    "pas": "Passive",
    "tra": "Trait",
}
AFFINITIES = {1: "drain", 2: "repel", 3: "null", 4: "resist", 5: "normal", 6: "weak"}


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _id(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    value = re.sub(r"[^a-z0-9]+", "_", ascii_name).strip("_")
    return (value if value and value[0].isalpha() else f"entry_{value}")[:54].rstrip("_")


def _ids(names: Iterable[str]) -> dict[str, str]:
    result = {}
    used: set[str] = set()
    for name in sorted(set(names)):
        key = _id(name)
        if key in used:
            key = f"{key}_{hashlib.sha256(name.encode()).hexdigest()[:8]}"
        if key in used:
            raise ValueError(f"ID collision for {name!r}")
        used.add(key)
        result[name] = key
    return result


def _write(directory: Path, name: str, rows: list[dict[str, Any]] | dict[str, Any]) -> None:
    if isinstance(rows, list):
        records = ",\n".join(
            json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows
        )
        contents = f"[\n{records}\n]\n" if records else "[]\n"
    else:
        contents = json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
    (directory / f"{name}.json").write_text(contents, encoding="utf-8", newline="\n")


def _levels(divisor: int, offset: int, clamp: bool) -> dict[str, Any]:
    return {
        "level_offset": offset,
        "level_divisor": divisor,
        "rounding": "floor",
        "rank_selection": "at_or_above",
        "exclude_ingredients": True,
        "clamp_upper": clamp,
    }


def _fusion_rows(chart: dict, aliases: dict[str, str], *, triangle: bool) -> list[dict[str, Any]]:
    races = chart["races"]
    matrix = chart["table"]
    triangular = len(matrix[0]) == 1
    result = []
    for i, race in enumerate(races):
        for j in range(i + 1):
            other = races[j]
            if i == j and not triangle:
                result.append(
                    {
                        "arcana_a": _id(race),
                        "arcana_b": _id(race),
                        "result_arcana_id": _id(race),
                        "rank_selection": "at_or_below",
                    }
                )
                continue
            output = matrix[i][j] if triangle or triangular else matrix[j][i]
            if output != "-":
                output = aliases.get(output, output)
                if output not in races:
                    raise ValueError(f"Unknown result Arcana {output!r} for {race!r} and {other!r}")
                result.append(
                    {"arcana_a": _id(race), "arcana_b": _id(other), "result_arcana_id": _id(output)}
                )
    return result


def _inheritance(path: Path, config: dict) -> tuple[list, list, set]:
    manual = path / "inheritance-types.json"
    if "inheritTypes" in config:
        groups = config["inheritElems"]
        rates = config["inheritTypes"]
    else:
        mapping = _json(manual)
        groups = mapping["elems"]
        rates = dict(zip(mapping["inherits"], mapping["ratios"], strict=True))
    types = [{"id": _id(name), "name": name} for name in rates]
    weights = [
        {"inheritance_type_id": _id(name), "element_id": _id(group), "weight": int(rate)}
        for name, rates_for_type in rates.items()
        for group, rate in zip(groups, rates_for_type, strict=True)
    ]
    return types, weights, set(rates)


def _affinities(
    records: dict,
    names: dict[str, str],
    key: str,
    config: dict,
) -> list[dict[str, Any]]:
    modifiers = config["resistCodes"]
    return [
        {
            key: names[name],
            "element_id": _id(element),
            "affinity": AFFINITIES[modifiers[code] // 10000],
        }
        for name, record in records.items()
        for element, code in zip(config["resistElems"], record.get("resists", ""), strict=False)
        if code in modifiers and modifiers[code] // 10000 in AFFINITIES
    ]


def _items(
    personas: dict,
    enemies: dict,
    persona_spoilers: dict[str, int],
    enemy_spoilers: dict[str, int],
) -> tuple[list, list]:
    sightings: list[tuple[str, str, str, str, str | None, int, int]] = []
    for name, entry in personas.items():
        for field, method in (
            ("heart", "heart_item"),
            ("item", "itemization"),
            ("itemr", "fusion_alarm_itemization"),
        ):
            item = entry.get(field)
            if not isinstance(item, str) or item == "-":
                continue
            level = entry.get("heartlvl") if field == "heart" else None
            detail = f"Heart item at Persona level {level}." if level else None
            sightings.append(
                (
                    item,
                    "equipment" if field != "heart" else "material",
                    name,
                    method,
                    detail,
                    max(1, persona_spoilers[name]),
                    0,
                )
            )
    for name, entry in enemies.items():
        locations = entry.get("area") or entry.get("areas")
        if isinstance(locations, list):
            locations = ", ".join(locations)
        if not isinstance(locations, str) or locations.strip() in {"", "-"}:
            continue
        drops = entry.get("drops") or entry.get("dodds") or {}
        for name_key in ("material", "armor", "card"):
            item = entry.get(name_key)
            if isinstance(item, str) and item != "-" and item not in drops:
                tier = enemy_spoilers[name]
                sightings.append(
                    (item, "loot", locations, "enemy_reward", name, tier, int(tier == 0))
                )
        if isinstance(drops, dict):
            for item in drops:
                if item != "-":
                    tier = enemy_spoilers[name]
                    sightings.append((item, "loot", locations, "drop", name, tier, int(tier == 0)))

    names = _ids(row[0] for row in sightings)
    best_sighting: dict[str, tuple[int, int, str]] = {}
    sources = []
    for number, (item, kind, location, method, detail, tier, month) in enumerate(
        sorted(set(sightings), key=lambda row: tuple("" if x is None else str(x) for x in row)), 1
    ):
        score = (tier, month, kind)
        if item not in best_sighting or score < best_sighting[item]:
            best_sighting[item] = score
        sources.append(
            {
                "id": f"source_{number}",
                "item_id": names[item],
                "location": location,
                "method": method,
                "details": detail,
                "spoiler_level": tier,
                "in_game_month": month,
            }
        )
    return (
        [
            {
                "id": names[item],
                "name": item,
                "kind": kind,
                "spoiler_level": tier,
                "in_game_month": month,
            }
            for item, (tier, month, kind) in best_sighting.items()
        ],
        sources,
    )


def convert(repo: Path, directory: Path, options: dict) -> None:
    game = options["game_id"]
    prefix = options["edition_prefix"]
    path = repo / "src" / "app" / options["source_dir"] / "data"

    def edition(name: str) -> Any:
        return _json(path / f"{prefix}{name}.json")

    config = _json(path / "comp-config.json")
    chart = edition("fusion-chart")
    aliases = options.get("arcana_aliases", {})
    personas = edition("demon-data")
    special_path = path / f"{prefix}special-recipes.json"
    specials = _json(special_path if special_path.is_file() else path / "special-recipes.json")
    unlocks = {
        name.strip()
        for category in edition("demon-unlocks")
        if "dlc" not in category["category"].lower()
        for group in category["conditions"]
        for name in group.split(",")
    }
    types, weights, type_names = _inheritance(path, config)
    base_skills = _json(path / "skill-data.json")
    raw_skills = base_skills | edition("skill-data")
    raw_enemies = edition("enemy-data")
    if options.get("inherit_base_enemies"):
        raw_enemies = _json(path / "enemy-data.json") | raw_enemies
    modifier_chart = edition("element-chart") if options.get("rank_modifiers") else {"elems": []}
    modifiers = set(modifier_chart["elems"])
    persona_ids = _ids(personas)
    skill_rows = {row["a"][0]: row for row in raw_skills.values()}
    skill_ids = _ids(skill_rows)
    enemy_ids = _ids(raw_enemies)
    persona_spoilers = {
        name: 3 if name in unlocks else min(3, row["lvl"] // 25) for name, row in personas.items()
    }
    enemy_spoilers = {
        name: 0
        if not row.get("boss")
        and any(
            str(row.get("area") or row.get("areas")).startswith(area)
            for area in options["early_areas"]
        )
        else 3
        for name, row in raw_enemies.items()
    }
    items, sources = _items(personas, raw_enemies, persona_spoilers, enemy_spoilers)
    manifest = {
        "format_version": 1,
        "revision": 1,
        "game_id": game,
        "fusion_ruleset": _levels(2, 1, True)
        | {
            "inheritance_mode": "weighted",
            "default_inheritance_weight": 1,
            "fuse_two_modifiers": bool(options.get("rank_modifiers")),
        },
    }
    sections = {
        "arcanas": [
            {"id": _id(arcana), "name": arcana, "sort_order": index}
            for index, arcana in enumerate(config["races"])
        ],
        "elements": [
            {"id": _id(element), "name": ELEMENT_NAMES.get(element, element.title())}
            for element in sorted(
                set(config["resistElems"])
                | set(config["skillElems"])
                | {row["a"][1] for row in raw_skills.values()}
            )
        ],
        "inheritance_types": types,
        "inheritance_weights": weights,
        "fusion_chart": _fusion_rows(chart, aliases, triangle=False),
        "personas": [
            {
                "id": persona_ids[name],
                "name": name,
                "arcana_id": _id(row["race"]),
                "base_level": row["lvl"],
                "inheritance_type_id": _id(row["inherits"])
                if row.get("inherits") in type_names
                else None,
                "fusion_ingredient_eligible": True,
                "normal_fusion_eligible": name not in specials and name not in modifiers,
                "spoiler_level": persona_spoilers[name],
                "in_game_month": 0,
            }
            for name, row in personas.items()
        ],
        "skills": [
            {
                "id": skill_ids[name],
                "name": name,
                "element_id": _id(row["a"][1]),
                "inheritable": row["a"][1] != "tra" and (row["b"][0] or 99) <= 89,
                "spoiler_level": 0,
                "in_game_month": 0,
            }
            for name, row in skill_rows.items()
        ],
        "persona_skills": [
            {
                "persona_id": persona_ids[name],
                "skill_id": skill_ids[skill],
                "learn_level": int(level)
                if isinstance(level, (int, float)) and level > row["lvl"]
                else None,
            }
            for name, row in personas.items()
            for skill, level in row["skills"].items()
            if skill in skill_ids
        ],
        "persona_affinities": _affinities(personas, persona_ids, "persona_id", config),
        "special_fusions": [
            {
                "id": f"recipe_{persona_ids[name]}"[:63],
                "result_persona_id": persona_ids[name],
                "ingredient_ids": [persona_ids[material] for material in materials],
                "spoiler_level": max(persona_spoilers[key] for key in [name, *materials]),
                "in_game_month": 0,
            }
            for name, materials in specials.items()
            if name in persona_ids
            and len(materials) > 1
            and all(key in persona_ids for key in materials)
        ],
        "enemies": [
            {
                "id": enemy_ids[name],
                "name": name,
                "spoiler_level": tier,
                "in_game_month": int(tier == 0),
            }
            for name, tier in enemy_spoilers.items()
        ],
        "enemy_affinities": _affinities(raw_enemies, enemy_ids, "enemy_id", config),
        "items": items,
        "item_sources": sources,
    }
    if options["triangle"]:
        manifest["triangle_ruleset"] = _levels(3, 5, False) | {
            "order_by_current_level": True,
            "use_current_levels_in_formula": False,
        }
        sections["triangle_chart"] = _fusion_rows(chart, aliases, triangle=True)
    if modifiers:
        sections["fusion_rank_modifiers"] = [
            {
                "modifier_persona_id": persona_ids[modifier],
                "target_arcana_id": _id(arcana),
                "rank_offset": offset,
            }
            for arcana, row in zip(modifier_chart["races"], modifier_chart["table"], strict=True)
            for modifier, offset in zip(modifier_chart["elems"], row, strict=True)
            if offset
        ]

    social = options["social"]
    link_id = _id(social["name"])
    visibility = {"spoiler_level": 0, "in_game_month": 1}
    sections["social_links"] = [
        {"id": link_id, "name": social["name"], "arcana_id": _id(social["arcana"]), **visibility}
    ]
    sections["social_link_entries"] = [
        {
            "id": f"{link_id}_rank_1",
            "social_link_id": link_id,
            "rank": 1,
            "content": social["entry"],
            **visibility,
        }
    ]
    sections["lore_chunks"] = [
        {
            "id": f"{link_id}_introduction",
            "social_link_id": link_id,
            "source": social["source"],
            "content": social["entry"],
            "embedding_model": LOCAL_EMBEDDING_MODEL,
            "embedding": lexical_embedding(
                f"{social['name']} {social['arcana']} {social['entry']}"
            ),
            **visibility,
        }
    ]
    target = directory / game
    target.mkdir(parents=True, exist_ok=True)
    _write(target, "manifest", manifest)
    for name, rows in sections.items():
        _write(target, name, rows)
    read_pack(target)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--sources", type=Path, default=Path("data/launch_sources.json"))
    parser.add_argument("--output", type=Path, default=Path("data/packs"))
    args = parser.parse_args()
    sources = _json(args.sources)
    revision = subprocess.check_output(
        ["git", "-C", str(args.checkout), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != sources["revision"]:
        parser.error(f"expected community source revision {sources['revision']}")
    for game in sources["games"]:
        convert(args.checkout, args.output, game)
        print(f"Wrote {game['game_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
