import pytest
from lupa.lua52 import LuaError

from sweetlands.tts.harness import LuaHarness


def test_chain_order_and_exact_return_slots():
    h = LuaHarness(
        original="""
        records = {}
        function callback(...)
            table.insert(records, "original")
            return ...
        end
    """
    )
    result = h.lua.execute("""
        SL.chain("callback", function() table.insert(records, "first"); error("fault") end)
        SL.chain("callback", function() table.insert(records, "second"); return 9 end)
        local function check(...) return select("#", ...), ... end
        return check(callback(nil, false, 9, nil))
    """)
    assert result == (4, None, False, 9, None)
    assert list(h.lua.globals().records.values()) == ["original", "first", "second"]
    assert "fault" in h.lua.globals().SL.log.errors[1]


def test_chain_missing_original_and_own_errors():
    h = LuaHarness()
    h.lua.execute("""
        SL.chain("new_event", function(...) return ... end)
        SL.chain("new_event", function() error("boom") end)
        SL.chain("other", function() error(setmetatable({}, {__tostring=function() error("nested") end})) end)
    """)
    assert h.call("new_event", 3, None, False) == (3, None, False)
    assert h.lua.eval('select("#", other())') == 0
    assert len(h.lua.globals().SL.log.errors) == 2


def test_original_error_propagates():
    h = LuaHarness(original='function callback() error("original failure") end')
    h.lua.execute('SL.chain("callback", function() SL_after = true end)')
    with pytest.raises(LuaError, match="original failure"):
        h.call("callback")
    assert h.lua.globals().SL_after is None


def test_hooks_pre_and_post():
    h = LuaHarness()
    h.lua.execute("""
        SL.on_hook("e1", "pre", function(p) return p.alt end)
        SL.on_hook("e1", "pre", function() error("fault") end)
        SL.on_hook("e1", "post", function(p)
            SL_seen = {p.guid, p.color, p.globals.value}
            return false
        end)
    """)
    params = {"phase": "pre", "event": "e1", "guid": "aaa111", "color": "c9"}
    call = h.lua.globals().Global.call

    def hook(p):
        return call("SL_hook", h.lua.table_from(p, recursive=True))

    assert hook(params) is True
    assert hook(params | {"alt": False}) is False
    assert hook(params | {"alt": True}) is True
    assert hook(params | {"event": "unknown"}) is True
    assert hook(params | {"phase": "post", "globals": {"value": 42}}) is True
    assert list(h.lua.globals().SL_seen.values()) == ["aaa111", "c9", 42]
    assert len(h.lua.globals().SL.log.errors) == 3


def test_global_namespace_and_existing_handlers():
    original = """
        a_marker = {}
        foreign = function() return a_marker end
        function onLoad(v) seen = v; return nil, 17, nil end
        function onSave() return "retained" end
        function onPlayerTurn() return 19 end
        original_globals = {}
        for k, v in pairs(_G) do original_globals[k] = v end
    """
    h = LuaHarness(original=original)
    h.lua.execute("""
        for k, v in pairs(_G) do
            if not original_globals[k] then
                assert(k == "SL" or k:match("^SL_") or k:match("^sl_"), k)
            elseif k ~= "onLoad" and k ~= "onSave" then
                assert(v == original_globals[k], k)
            end
        end
    """)
    assert h.call("onLoad", "retained") == (None, 17, None)
    assert h.lua.globals().seen == "retained"
    assert h.call("onSave") == "retained"
    assert h.call("onPlayerTurn") == 19
    h.advance(3)
    assert len(h.broadcasts) == 1
    assert not h.lua.globals().SL.log.errors[1]
