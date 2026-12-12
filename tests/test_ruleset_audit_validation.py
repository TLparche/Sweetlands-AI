import json
import shutil

import pytest
from test_engine_solo_rules import synthetic
from test_ruleset_validation import TOY, write

from sweetlands.ruleset.validation import validate


def read(directory, section):
    return json.loads((directory / f"{section}.json").read_text("utf8"))


@pytest.fixture
def toy(tmp_path, monkeypatch):
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path))
    return shutil.copytree(TOY, tmp_path / "data")


def test_board_effects_require_industry_group_but_cards_allow_choice(toy):
    data = synthetic().model_dump(mode="json", by_alias=True, exclude_none=True)
    choice = {"op": "choice", "pick": 1, "options": [{"op": "industry"}]}
    data["maps"][0]["sides"][0]["hexes"][0]["bonus"] = [choice]
    data["tracks"][0]["levels"][0]["rewards"] = [choice]
    data["personal_boards"][0]["rows"][0]["slots"][0]["rewards"] = [choice]
    data["rounds"]["solo"]["rabbits"][0]["rewards"] = [choice]
    data["cards"][0]["abilities"][0]["effect"] = choice
    for name, doc in data.items():
        write(toy, name, doc)
    (toy / "expect.json").unlink()
    errors = validate(toy)["errors"]
    assert len(errors) == 4
    assert all("industry effect requires a group" in error for error in errors)
    choice["options"][0]["group"] = "left"
    data["cards"][0]["abilities"][0]["effect"] = {"op": "industry"}
    for name, doc in data.items():
        write(toy, name, doc)
    assert validate(toy)["valid"]


@pytest.mark.parametrize(
    "reveals,opens,valid",
    [
        ({}, None, True),
        ({"2": 1}, 2, True),
        ({"2": 1}, None, False),
        ({}, 2, False),
        ({"2": 2}, 2, False),
    ],
)
def test_reveals_match_opening_spaces(toy, reveals, opens, valid):
    rounds = read(toy, "rounds")
    rounds["reveals"] = reveals
    write(toy, "rounds", rounds)
    spaces = read(toy, "spaces")
    if opens is not None:
        spaces[0]["opens_round"] = opens
    write(toy, "spaces", spaces)
    result = validate(toy)
    assert result["valid"] is valid
    if not valid:
        assert any("reveals" in e and "opens_round" in e for e in result["errors"])


def test_correction_requires_exact_inventory_and_printed_icons(toy):
    inventory = toy.parent / "inventory"
    inventory.mkdir()
    records = {"card-x": {"Tags": ["HueZ", "MarkP"]}, "card-y": {"Tags": ["HueY"]}}
    write(inventory, "cards", records)
    assert not validate(toy)["valid"]
    meta = read(toy, "meta")
    correction = {"inventory": ["p"], "printed": ["q", "q", "p"]}
    meta["icon_corrections"] = {"card-x": correction}
    write(toy, "meta", meta)
    result = validate(toy)
    assert result["valid"] and result["inventory_icon_corrections"] == {
        "card-x": correction
    }
    records["card-x"]["Tags"].append("MarkQ")
    write(inventory, "cards", records)
    assert not validate(toy)["valid"]
    records["card-x"]["Tags"] = ["HueY", "MarkP"]
    write(inventory, "cards", records)
    assert any("color mismatch" in e for e in validate(toy)["errors"])
    cards = read(toy, "cards")
    cards[0]["icons"] = ["p"]
    write(toy, "cards", cards)
    assert any("icons mismatch" in e for e in validate(toy)["errors"])
