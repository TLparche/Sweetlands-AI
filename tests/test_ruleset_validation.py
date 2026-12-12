import json
import shutil
from pathlib import Path

import pytest

from sweetlands.paths import private_dir
from sweetlands.ruleset.cli import main
from sweetlands.ruleset.stage import effective_dir
from sweetlands.ruleset.validation import validate

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"


@pytest.fixture
def toy(tmp_path, monkeypatch):
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path))
    return shutil.copytree(TOY, tmp_path / "data")


def write(directory, section, value):
    (directory / f"{section}.json").write_text(json.dumps(value), encoding="utf-8")


def result(directory, capsys, *options):
    code = main(["validate", str(directory), "--json", *options])
    data = json.loads(capsys.readouterr().out)
    assert code == int(not data["valid"])
    return data


def test_valid_and_missing_inventory(toy, capsys):
    report = result(toy, capsys)
    assert report["valid"] and report["warnings"]
    assert report["sections"]["cards"] == 2
    assert len(report["ruleset_hash"]) == 64


@pytest.mark.parametrize(
    ("section", "value", "message"),
    [
        ("expect", {"cards": 91}, "expected 91"),
        ("expect", {"unknown": 0}, "invalid expectation"),
        ("expect", [], "section-to-count"),
        ("resources", [{"id": "r1"}, {"id": "r1"}], "duplicate id"),
        ("cards", [{"id": "x", "CardID": 123}], "CardID"),
        (
            "selectors",
            [{"id": "ref", "metric": "held", "card": "absent"}],
            "unknown cards",
        ),
        (
            "solo_decks",
            [
                {
                    "id": "d",
                    "cards": [
                        {"id": "a", "blocks": [{"space": "s2", "slot": "absent"}]}
                    ],
                }
            ],
            "unknown slot",
        ),
    ],
)
def test_invalid_section(toy, capsys, section, value, message):
    write(toy, section, value)
    assert any(message in error for error in result(toy, capsys)["errors"])


@pytest.mark.parametrize(
    ("effect", "message"),
    [
        ({"op": "build", "max": 1, "kinds": ["no"]}, "unknown buildings"),
        ({"op": "track", "steps": 1, "track": "no"}, "unknown tracks"),
        ({"op": "gain", "res": {"no": {"count": "units"}}}, "unknown resources"),
        ({"op": "draw", "n": {"count": "no"}}, "unknown selectors"),
        ({"op": "points", "kind": "no", "q": 0}, "unknown score_kinds"),
        ({"op": "pay", "res": {"r1": -1}}, "greater than or equal to 0"),
        ({"op": "draw", "n": 1.5}, "expected an integer"),
        ({"op": "draw", "n": {"mul": [-1, 2]}}, "below zero"),
        ({"op": "draw", "n": True}, "integer"),
        ({"op": "draw", "n": {"floor_div": [8, 0]}}, "greater than 0"),
        ({"op": "place_road", "min": 2, "max": 1}, "min exceeds max"),
        (
            {"op": "repeat", "times": 1, "per": "units", "effect": {"op": "take_disc"}},
            "exactly one",
        ),
        ({"op": "choice", "options": [{"op": "take_disc"}], "pick": 2}, "pick exceeds"),
    ],
)
def test_nested_effect_validation(toy, capsys, effect, message):
    write(toy, "income", [{"id": "x", "trigger": "income", "effect": effect}])
    assert any(message in e for e in result(toy, capsys)["errors"])


def test_draft_and_manual_measurement(toy, capsys):
    write(
        toy,
        "income",
        [
            {
                "id": "x",
                "trigger": "income",
                "review": {"status": "draft", "source": "local"},
                "effect": {"op": "seq", "effects": [{"op": "manual", "note_ref": "n"}]},
            }
        ],
    )
    assert not result(toy, capsys)["valid"]
    data = result(toy, capsys, "--allow-draft")
    assert data["valid"] and data["review"] == {"draft": 1}
    assert data["manual"]["count"] == 1
    assert data["manual"]["ratio"] == 1 / data["manual"]["total_effects"]


def test_inventory_colors_and_icon_multiplicity(toy, capsys):
    inventory = toy.parent / "inventory"
    inventory.mkdir()
    index = {
        "card-x": {"Tags": ["family", "HueZ", "DoubleQ", "MarkP"]},
        "card-y": {"Tags": ["HueY"]},
    }
    write(inventory, "cards", index)
    assert result(toy, capsys)["valid"]
    records = [{"card_id": key, "tags": row["Tags"]} for key, row in index.items()]
    write(inventory, "cards", {"by_id": {}, "cards": records, "decks": []})
    assert result(toy, capsys)["valid"]
    index["card-x"]["Tags"] = ["HueY", "MarkP", "MarkQ"]
    write(inventory, "cards", index)
    errors = result(toy, capsys)["errors"]
    assert any("color mismatch" in e for e in errors)
    assert any("icons mismatch" in e for e in errors)
    del index["card-y"]
    write(inventory, "cards", index)
    assert any("CardID or Tags missing" in e for e in result(toy, capsys)["errors"])


def test_duplicate_json_key(toy, capsys):
    (toy / "expect.json").write_text('{"cards":4,"cards":2}', encoding="utf-8")
    assert "duplicate JSON key" in result(toy, capsys)["errors"][0]


@pytest.mark.private
def test_private_ruleset():
    directory = effective_dir(private_dir())
    sources = directory.parent / "ruleset"
    paths = {directory}
    if sources.is_dir():
        paths.add(sources)
    for path in paths:
        report = validate(path, allow_draft=True)
        assert report["valid"], report["errors"]
