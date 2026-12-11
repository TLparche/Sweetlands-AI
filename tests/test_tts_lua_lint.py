import pytest

from sweetlands.tts.bundle import LUA_ROOT, build_bundle
from sweetlands.tts.lualint import lint_source, main


@pytest.mark.parametrize(
    "text, part",
    [
        ("goto x", "goto"),
        ("::again::", "::"),
        ("local x = 4 // 2", "//"),
        *((f"local x = 4 {op} 2", op) for op in ("&", "|", "~", "<<", ">>", "!=")),
        *(
            (f"local x = {fn}('a')", fn)
            for fn in (
                "utf8.len",
                "string.pack",
                "string.unpack",
                "math.tointeger",
                "table.move",
                "require",
            )
        ),
        ("local x = 1\nbad = 1", "bad"),
        ("local function f() inside = 1 end", "inside"),
        ("function onLoad() end", "onLoad"),
        ("function _G.onLoad() end", "onLoad"),
        ("local a, b; a, b, stray = 1, 2, 3", "stray"),
        ('_G["stray"] = 1', "stray"),
        ("_ENV.stray = 1", "stray"),
        ("for i=1,3 do i=2 end; i=0", "i"),
        ("if true then local x end; x=3", "x"),
        ("local x = function() x=1 end", "x"),
    ],
)
def test_lint_errors(text, part):
    assert any(i.level == "error" and part in i.message for i in lint_source(text))


def test_scopes_table_fields_and_opaque_strings():
    source = """--[=[ function not_allowed() goto here end ]=]
        local s = [==[ require() & utf8.len != // ]==]
        local t = {field = 123, [s] = "'string.pack' ::label::"}
        local a, b = 1, 2
        if a ~= b then
            local inner = a; inner, b = 3, 2
        elseif b then
            t.field = 5
        end
        function SL_outer(x)
            for i, v in ipairs(t) do x[i], a = v, 0 end
            repeat local z = a; z = 2 until z == a
            function x:method(n) self.value, n = 0, 1 end
            return function() x, a = {}, 1 end
        end
        sl_ok = s -- forbidden = true
    """
    assert lint_source(source) == []


def test_lint_warnings():
    source = """
        local function f() end
        local d = 1
        string.format("%%d %s %03d", "a", d)
        string.format("%d %d", math.floor(d), math.floor(d + 2))
        string.format("%d", math.floor(d) + 0.5)
        obj.call("e", f)
        Global.call("e", {target=self})
        Global.call("e", {target=obj.getGUID()})
        local marker = getObjectFromGUID("aaa111")
        t.other.call("e", marker)
        Global.call("e", f())
    """
    assert [i.level for i in lint_source(source)] == ["warning"] * 5


def test_lint_all_sources_bundle_and_cli(tmp_path, capsys):
    paths = sorted(LUA_ROOT.rglob("*.lua"))
    assert paths and main([str(p) for p in paths]) == 0
    assert lint_source(build_bundle({}, {})) == []
    bad = tmp_path / "bad.lua"
    bad.write_text("local ok\nunscoped = true\n", encoding="utf-8")
    assert main([str(bad)]) == 1
    assert ":2: error: global assignment to unscoped" in capsys.readouterr().out
