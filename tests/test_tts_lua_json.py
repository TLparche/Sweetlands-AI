import json

import pytest
from lupa.lua52 import LuaError

from sweetlands.tts.harness import LuaHarness


@pytest.fixture
def codec():
    return LuaHarness().lua.globals().SL.json


@pytest.mark.parametrize(
    "text",
    [
        "[]",
        "{}",
        "true",
        "false",
        "null",
        '[{},[],{"p":null},null]',
        r'{"word":"\uD55C\uAE00 \uD83E\uDDEA","\u0078":"\n\r\t\\\/\b\f\""}',
        "[-13, 0.125, 12e-4, 0.00000012345678901234]",
    ],
)
def test_round_trip(codec, text):
    encoded = codec.encode(codec.decode(text))
    assert json.loads(encoded) == json.loads(text)
    assert codec.encode(codec.decode(encoded)) == encoded


def test_stable_encoding(codec):
    assert codec.encode(codec.decode('{"z":1, "a":7.0}')) == '{"a":7,"z":1}'
    assert codec.encode(codec.decode('{"a":7, "z":1}')) == '{"a":7,"z":1}'
    assert codec.encode(codec.array()) == "[]"
    assert codec.encode("꼬리\x00\x01\x1e") == '"꼬리\\u0000\\u0001\\u001E"'
    assert codec.encode(1 / 7) == "0.14285714285714"
    assert codec.encode(-0.0) == "0"


@pytest.mark.parametrize(
    "text",
    [
        "01",
        "4.",
        "-.1",
        "1e+",
        "NaN",
        "1e999",
        "[]x",
        "[] []",
        "[,]",
        "[1,]",
        '{"a":0,}',
        '{"a" 4}',
        r'"\udc00"',
        r'"\ud800\ud812"',
        r'"\ud800"',
        r'"\u0xyz"',
        r'"\e"',
        '"\n"',
        '"oops',
    ],
)
def test_invalid_json(codec, text):
    with pytest.raises(LuaError):
        codec.decode(text)


@pytest.mark.parametrize(
    "value", ["0/0", "1/0", "-1/0", "{[2]=1}", '{1, x="y"}', "function() end"]
)
def test_invalid_lua_value(value):
    with pytest.raises(LuaError):
        LuaHarness().lua.eval(f"SL.json.encode({value})")


def test_cycles_rejected_shared_tables_allowed():
    lua = LuaHarness().lua
    assert lua.execute("local t = {}; return SL.json.encode({t,t})") == "[{},{}]"
    with pytest.raises(LuaError):
        lua.execute("local t = {}; t[1] = t; return SL.json.encode(t)")


UNITS = "string.unicode = function(s, i) return string.byte(s, i) end"


@pytest.fixture
def unit_lua():
    return LuaHarness(original=UNITS).lua


@pytest.fixture
def unit_codec(unit_lua):
    return unit_lua.globals().SL.json


def test_unit_strings_encode_ascii_only(unit_lua, unit_codec):
    text = "\uc2dc\ud5d8 \"q\" \\ \n\x01 end"
    encoded = unit_codec.encode(unit_lua.table(text))
    assert encoded.isascii()
    assert "\\u0001" in encoded and '\\"q\\"' in encoded and "\\\\" in encoded
    assert unit_codec.decode(encoded)[1] == text


def test_unit_strings_decode_escapes(unit_codec):
    decoded = unit_codec.decode('{"k":"a\\u0041\\n\\"","raw":"\uc2dc"}')
    assert decoded["k"] == 'aA\n"'
    assert decoded["raw"] == "\uc2dc"
