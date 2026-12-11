import json

from sweetlands.tts.harness import LuaHarness


def test_pure_effect_results_and_optional_draw():
    h = LuaHarness()
    h.lua.execute("""
        SL_effects = sl_require("core.effects")
        SL_effect = {op="seq", effects={
            {op="pay", res={a={mul={{count="units"},2}}, b={level="tier"}}},
            {op="gain", res={a=1}},
            {op="draw", n={floor_div={{max={1,6}},2}}, up_to=true},
            {op="repeat", times=2, effect={op="take_disc"}},
            {op="repeat", per="units", effect={op="draw", n=1}},
            {op="gain", res={missing={count="absent"}, a=90}}
        }}
        SL_context = {counts={units=3}, levels={tier=1}}
    """)
    before = h.lua.eval("SL.json.encode({SL_effect, SL_context})")
    result = json.loads(
        h.lua.eval("SL.json.encode(SL_effects.evaluate(SL_effect, SL_context))")
    )
    assert result["deltas"] == {"a": -5, "b": -1}
    assert result["unsupported"] == ["repeat", "gain"]
    assert result["draws"] == 0 and [i["remaining"] for i in result["pending"]] == [
        1,
        1,
    ]
    assert [e["n"] for e in result["choices"][0]["options"]] == [0, 1, 2, 3]
    assert h.lua.eval("SL.json.encode({SL_effect, SL_context})") == before
