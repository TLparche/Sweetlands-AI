import math

import pytest
from lupa.lua52 import LuaError, LuaRuntime

from sweetlands.tts.bundle import build_bundle
from sweetlands.tts.luadata import lua_literal


def test_literal_round_trip():
    lua = LuaRuntime()
    label = '꼬리"\\\n\t\x00\x0799\x1f\r]]🧪'
    source = lua_literal({"z": [True, False, None, 3], label: label, "a": -2.5})
    assert source.index('["a"]') < source.index('["z"]')
    data = lua.execute("return " + source)
    assert (data[label], data.a) == (label, -2.5)
    assert [data.z[i] for i in range(1, 5)] == [True, False, None, 3]
    assert lua_literal(4) == "4"
    assert lua_literal(4.0) == "4.0"
    assert lua_literal(None) == "nil"


@pytest.mark.parametrize("n", [math.inf, -math.inf, math.nan])
def test_nonfinite(n):
    with pytest.raises(ValueError, match="finite"):
        lua_literal({"bad": [n]})


def test_bundle_order_execution_and_cache(tmp_path):
    (tmp_path / "z.lua").write_text(
        'SL_v = {sl_require("a"), sl_require("a")}\n'
        'SL_nil = sl_require("b")\nSL_nil = sl_require("b")\n',
        encoding="utf-8",
    )
    (tmp_path / "b.lua").write_text("SL_count = SL_count + 1\n", encoding="utf-8")
    (tmp_path / "a.lua").write_text(
        "SL_count = (SL_count or 0) + 1\nreturn false\n", encoding="utf-8"
    )
    (tmp_path / "test").mkdir()
    (tmp_path / "test/bad.lua").write_text("!unbundled!", encoding="utf-8")
    source = build_bundle({"k2": 0, "k1": 1}, {}, tmp_path, "z")
    assert source == build_bundle({"k1": 1, "k2": 0}, {}, tmp_path, "z")
    stages = [
        "SL_BUILD =",
        "SL_DATA =",
        "SL_MOD =",
        'SL_MOD["a"]',
        'SL_MOD["b"]',
        'SL_MOD["z"]',
        "function sl_require",
    ]
    positions = [source.index(stage) for stage in stages]
    assert positions == sorted(positions)
    lua = LuaRuntime()
    lua.execute(source)
    assert lua.globals().SL_count == 2
    assert list(lua.globals().SL_v.values()) == [False, False]
    assert lua.globals().SL_nil is True
    with pytest.raises(ValueError, match="entry"):
        build_bundle({}, {}, tmp_path, "absent")
    lua.execute('SL_MOD.c = function() return sl_require("c") end')
    with pytest.raises(LuaError, match="cycle"):
        lua.eval('sl_require("c")')
    lua.execute("SL_MOD.c = function() return 10 end")
    assert lua.eval('sl_require("c")') == 10


def test_large_constant_pool(tmp_path):
    (tmp_path / "probe.lua").write_text("return SL_DATA.large", encoding="utf-8")
    data = {f"k{i}": f"v{i}" for i in range(140_000)}
    source = build_bundle({"large": data}, {}, tmp_path, "probe")
    lua = LuaRuntime()
    lua.execute(source)
    assert dict(lua.globals().SL_DATA.large.items()) == data
