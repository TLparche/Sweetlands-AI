import json

import pytest
from lupa.lua52 import LuaError

from sweetlands.tts.harness import LuaHarness


def board():
    h = LuaHarness(
        data={"roles": {"counters": {"c4": {"r1": "aaa111", "r2": "bbb222"}}}},
        build={"build_id": "b1", "ruleset_hash": "0123456789abcdef"},
    )
    h.add_object("aaa111", notes=9)
    h.add_object("bbb222", notes=2)
    return h


def test_apply_manual_change_undo_and_save_reload():
    h = board()
    h.call("onLoad", "")
    h.advance(3)
    assert h.broadcasts == ["[SL] build b1 ruleset 01234567 errors 0"]
    row = h.lua.execute(
        'return SL.counters.apply_deltas("c4", {r1=-3,r2=2}, 2, "k1", "memo")'
    )
    assert (row.seq, row.round, row.color, row.kind, row.note) == (
        1,
        2,
        "c4",
        "k1",
        "memo",
    )
    assert (row.deltas.r1, row.deltas.r2) == (-3, 2)
    row.deltas.r1 = 99
    h.lua.execute('SL.counters.apply_deltas("c4", {r1=4})')
    h.call("getObjectFromGUID", "aaa111").setGMNotes("11")
    saved = h.save_load()
    assert json.loads(saved)["seq"] == 2
    assert h.lua.eval("SL.ledger.tail(1)[1].seq") == 2
    inverse = h.lua.eval("SL.counters.undo(2)")
    assert [(r.seq, r.deltas.r1) for r in inverse.values()] == [(2, -4), (1, 3)]
    assert h.lua.eval('SL.counters.read("c4", "r1")') == 10
    assert h.lua.eval('SL.counters.read("c4", "r2")') == 2
    assert len(h.lua.eval("SL.ledger.tail()")) == 0
    h.save_load()
    assert h.lua.eval('SL.counters.apply_deltas("c4", {r2=1}).seq') == 3


def test_failures_leave_board_and_history_consistent():
    h = board()
    can = h.lua.globals().SL.counters.can_apply
    for deltas in [{"r1": 1, "r2": -3}, {"r3": 5}]:
        ok, reason = can("c4", h.lua.table_from(deltas))
        assert ok is False and reason
        with pytest.raises(LuaError):
            h.lua.globals().SL.counters.apply_deltas("c4", h.lua.table_from(deltas))
    assert can("c4", h.lua.table_from({"r2": -2}))[0] is True
    h.lua.execute("""
        local obj = getObjectFromGUID("bbb222")
        local before = obj.call
        obj.call = function(fn, n)
            before(fn, n)
            if n == 3 then error("injected") end
        end
    """)
    with pytest.raises(LuaError, match="injected"):
        h.lua.eval('SL.counters.apply_deltas("c4", {r1=8, r2=1})')
    with pytest.raises(LuaError):
        h.lua.eval('SL.counters.apply_deltas("c4", {r1=8}, -1)')
    assert len(h.lua.eval("SL.ledger.tail()")) == 0
    assert h.lua.eval('SL.counters.read("c4", "r1")') == 9
    assert h.lua.eval('SL.counters.read("c4", "r2")') == 2
    h.lua.eval('SL.counters.apply_deltas("c4", {r1=2})')
    h.call("getObjectFromGUID", "aaa111").setGMNotes("1")
    with pytest.raises(LuaError):
        h.lua.eval("SL.counters.undo()")
    assert len(h.lua.eval("SL.ledger.tail()")) == 1
    assert h.lua.eval('SL.counters.read("c4", "r1")') == 1
    h.call("getObjectFromGUID", "aaa111").setGMNotes("?")
    assert can("c4", h.lua.table_from({"r1": 0}))[0] is False


def test_bounded_tail_restore_and_pure_undo():
    h = LuaHarness()
    h.lua.execute("""
        for i = 1, 300 do SL.ledger.record({color="c4",deltas={r3=i}}) end
        SL.ledger.tail(1)[1].deltas.r3 = 20
    """)
    saved = h.lua.eval("SL.ledger.serialize()")
    original = json.loads(saved)
    tail = original["entries"]
    assert 1 < len(tail) < 300
    assert [r["seq"] for r in tail] == list(range(301 - len(tail), 301))
    bad = {**original, "entries": [tail[0], tail[0]]}
    with pytest.raises(LuaError):
        h.lua.globals().SL.ledger.restore(json.dumps(bad))
    assert h.lua.eval("SL.ledger.serialize()") == saved
    h.save_load()
    inverse = h.lua.eval("SL.ledger.undo(1)")
    assert inverse[1].deltas.r3 == -300
    assert h.lua.eval("SL.ledger.tail(1)[1].seq") == 299
