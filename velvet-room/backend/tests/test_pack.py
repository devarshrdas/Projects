import asyncio
import csv
import json
from pathlib import Path

import httpx
import pytest

from backend.data_loaders.cli import main
from backend.data_loaders.pack import PackError, read_pack
from backend.main import app
from backend.tests.conftest import EARLY, VECTOR, write_json


def test_health() -> None:
    async def request() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return await client.get("/healthz")

    response = asyncio.run(request())
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_accepts_mixed_formats_and_normalizes_order(make_pack) -> None:
    path = make_pack("future_entry")
    pack = read_pack(path)
    assert pack.manifest.game_id == "future_entry"
    assert pack.rows["fusion_chart"][0].model_dump()["arcana_a"] == "moon"
    assert pack.rows["special_fusions"][0].model_dump()["ingredient_ids"] == ["alpha", "beta"]

    source = path / "lore_chunks.json"
    rows = json.loads(source.read_text(encoding="utf-8"))
    source.unlink()
    with (path / "lore_chunks.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        for row in reversed(rows):
            writer.writerow({**row, "embedding": json.dumps(row["embedding"])})
    assert read_pack(path).content_sha256() == pack.content_sha256()


@pytest.mark.parametrize("vector", [[0] * 768, [1] * 767, [5e38, *VECTOR[1:]], [True, *VECTOR[1:]]])
def test_rejects_invalid_vectors(make_pack, vector) -> None:
    path = make_pack()
    write_json(
        path,
        "lore_chunks.json",
        [
            {
                "id": "test",
                "source": "fixture",
                "content": "fixture",
                "embedding_model": "test_model",
                "embedding": vector,
                **EARLY,
            }
        ],
    )
    with pytest.raises(PackError, match="embedding"):
        read_pack(path)


def test_rejects_row_level_game_override(make_pack) -> None:
    path = make_pack()
    source = path / "personas.json"
    personas = json.loads(source.read_text(encoding="utf-8"))
    personas[0]["game_id"] = "p5r"
    write_json(path, source.name, personas)
    with pytest.raises(PackError, match="game_id"):
        read_pack(path)


def test_rejects_mirrored_arcana_pairs(make_pack) -> None:
    path = make_pack()
    with (path / "fusion_chart.csv").open("a", encoding="utf-8") as stream:
        stream.write("moon,star,moon\n")
    with pytest.raises(PackError, match="duplicate key"):
        read_pack(path)


def test_rejects_recipe_that_reveals_hidden_persona(make_pack) -> None:
    path = make_pack()
    write_json(
        path,
        "special_fusions.json",
        [
            {
                "id": "recipe",
                "result_persona_id": "alpha",
                "ingredient_ids": ["alpha", "beta"],
                **EARLY,
            }
        ],
    )
    with pytest.raises(PackError, match="exposes 'beta'"):
        read_pack(path)


def test_rejects_duplicate_json_keys(make_pack) -> None:
    path = make_pack()
    (path / "items.json").write_text('[{"id":"one","id":"two"}]', encoding="utf-8")
    with pytest.raises(PackError, match="duplicate JSON field"):
        read_pack(path)


@pytest.mark.parametrize("version", [2, True])
def test_requires_supported_manifest_version(make_pack, version) -> None:
    path = make_pack()
    source = path / "manifest.json"
    manifest = json.loads(source.read_text(encoding="utf-8"))
    manifest["format_version"] = version
    write_json(path, source.name, manifest)
    with pytest.raises(PackError, match="format_version"):
        read_pack(path)


def test_cli_validates_without_credentials(make_pack, monkeypatch, capsys) -> None:
    path: Path = make_pack()
    monkeypatch.delenv("VELVET_INGEST_DATABASE_URL", raising=False)
    monkeypatch.setattr("sys.argv", ["velvet-load-pack", str(path)])
    assert main() == 0
    assert "p4g revision 1: validated" in capsys.readouterr().out
    monkeypatch.setattr("sys.argv", ["velvet-load-pack", str(path), "--apply"])
    assert main() == 1
    assert "VELVET_INGEST_DATABASE_URL" in capsys.readouterr().err
