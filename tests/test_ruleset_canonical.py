import hashlib
import json
import shutil
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from sweetlands.ruleset import canonical_json, load_ruleset, ruleset_hash
from sweetlands.ruleset.cli import main
from sweetlands.ruleset.dsl import Effect

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"


def test_normalization_and_format(tmp_path, capsys):
    root = shutil.copytree(TOY, tmp_path / "data")
    canonical = canonical_json(load_ruleset(root))
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    assert main(["hash", str(root)]) == 0
    assert capsys.readouterr().out.strip() == digest
    path = root / "cards.json"
    cards = json.loads(path.read_text(encoding="utf-8"))
    cards[0]["icons"].reverse()
    cards[0]["review"] = {
        "status": "disputed",
        "source": "example",
        "note": "retain me",
    }
    path.write_text(
        json.dumps([dict(reversed(c.items())) for c in reversed(cards)]),
        encoding="utf-8",
    )
    assert ruleset_hash(load_ruleset(root)) == digest
    assert main(["fmt", str(root)]) == 0
    first = {f: f.read_bytes() for f in root.glob("*.json")}
    assert b"retain me" in first[path]
    assert main(["fmt", str(root)]) == 0
    assert all(f.read_bytes() == content for f, content in first.items())
    assert ruleset_hash(load_ruleset(root)) == digest
    cards[0]["abilities"][0]["effect"]["effects"].reverse()
    path.write_text(json.dumps(cards), encoding="utf-8")
    assert ruleset_hash(load_ruleset(root)) != digest


@pytest.mark.parametrize(
    "effect",
    [
        {"op": "gain", "res": {"r1": {"max": [0, {"count": "u"}]}}},
        {"op": "gain_income", "res": {"r2": 1}},
        {"op": "diamond", "q": -1},
        {"op": "place_terrain", "min": 0, "max": 1, "types": ["t"]},
        {"op": "place_road", "min": 0, "max": 2},
        {"op": "build", "max": 1, "kinds": ["b"]},
        {"op": "rabbit", "n": 2},
        {"op": "track", "track": "t", "steps": {"min": [2, {"level": "t"}]}},
        {"op": "convert", "from": "a", "to": "b", "rate": [2, 1]},
        {"op": "modifier", "target": "rate", "delta": -1},
        {"op": "repeat", "times": 2, "effect": {"op": "manual", "note_ref": "n"}},
        {
            "op": "repeat",
            "per": "u",
            "effect": {
                "op": "points",
                "kind": "s",
                "q": {"floor_div": [{"mul": [2, 9]}, 4]},
            },
        },
        {
            "op": "if",
            "cond": {"test": "holding", "resource": "r", "at_least": 1},
            "then": {
                "op": "seq",
                "effects": [{"op": "pay", "res": {"r": 1}}, {"op": "draw", "n": 1}],
            },
            "else": {
                "op": "choice",
                "pick": 1,
                "options": [{"op": "discard", "n": 1}, {"op": "take_disc"}],
            },
        },
    ],
)
def test_effect_round_trip(effect):
    adapter = TypeAdapter(Effect)
    model = adapter.validate_json(json.dumps(effect))
    encoded = adapter.dump_json(model, by_alias=True, exclude_unset=True)
    assert json.loads(encoded) == effect
    assert adapter.validate_json(encoded) == model


def test_schema_export(capsys):
    assert main(["schema"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert schema["type"] == "object"
    assert "cards" in schema["properties"]
    assert schema["$defs"]["Effect"]["discriminator"]["propertyName"] == "op"
