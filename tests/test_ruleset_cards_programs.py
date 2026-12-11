import json
import shutil

import pytest
from test_ruleset_validation import TOY, result, write

from sweetlands.tts.harness import LuaHarness


@pytest.mark.parametrize(
    ("node", "error"),
    [
        ({"op": "pay", "res": {"r1": {"sub": [2, 9]}}}, None),
        ({"op": "pay", "res": {"r1": {"sub": [2]}}}, "Field required"),
        ({"op": "pay_income", "res": {"bad": 1}}, "unknown resources"),
        (
            {"op": "build_on", "kinds": ["bad"], "max": 1, "terrain": "bad"},
            "unknown terrain_types",
        ),
        ({"op": "optional_repeat", "max": 0, "effect": {"op": "take_disc"}}, None),
        (
            {"op": "optional_repeat", "max": -1, "effect": {"op": "take_disc"}},
            "greater than or equal",
        ),
        ({"op": "search_cards", "n": 1}, "requires a color or icon"),
        ({"op": "search_cards", "n": 1, "color": "bad"}, "unknown selector color"),
        ({"op": "search_cards", "n": 1, "icon": "bad"}, "unknown selector icon"),
    ],
)
def test_validate_card_program(tmp_path, monkeypatch, capsys, node, error):
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path))
    toy = shutil.copytree(TOY, tmp_path / "data")
    write(toy, "income", [{"id": "x", "trigger": "income", "effect": node}])
    report = result(toy, capsys)
    if error:
        assert any(error in entry for entry in report["errors"])
    else:
        assert report["valid"], report["errors"]


def test_lua_reports_unimplemented_card_operations():
    harness = LuaHarness()
    evaluate = harness.lua.eval(
        'function(e) return SL.json.encode(sl_require("core.effects").evaluate(e, {})) end'
    )
    for node in (
        {"op": "pay", "res": {"r1": {"sub": [7, 2]}}},
        {"op": "pay_income", "res": {"r1": 1}},
        {"op": "search_cards", "n": 2, "color": "dye"},
        {"op": "optional_repeat", "max": 2, "effect": {"op": "draw", "n": 1}},
        {"op": "build_on", "terrain": "plain", "kinds": ["post"], "max": 1},
    ):
        output = json.loads(evaluate(harness.lua.table_from(node, recursive=True)))
        assert output["unsupported"] == [node["op"]]
        assert not any(output[k] for k in ("deltas", "draws", "pending", "choices"))
