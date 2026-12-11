import json

import pytest
from pydantic import ValidationError

from sweetlands.tts.harness import LuaHarness
from sweetlands.tts.state_schema import StateDump


def snapshot(harness, viewer=None):
    return StateDump.model_validate_json(harness.call("SL_dumpState", viewer))


def test_state_header_and_sections():
    h = LuaHarness(build={"build_id": "b9", "ruleset_hash": "hash9"})
    h.lua.execute("""
        sl_require("shell.state")
        Turns = {turn_color="Blue", getTurnOrder=function() return {"Blue", "Red"} end}
        SL.state.round = 7
        SL.state.phase = "p8"
        SL.state.register("spaces", function()
            return {{id="s8", slots={a="Blue", b=SL.json.null}}}
        end)
        SL.state.register("extra", function(viewer) return {color=viewer} end)
        SL.state.register("broken", function() error("offline") end)
        SL.state.register("cycle", function() local t = {}; t.ref = t; return t end)
    """)
    state = snapshot(h, "Red")
    assert state.schema_id == "sl.tts.state/1"
    assert (state.build_id, state.ruleset_hash, state.seq) == ("b9", "hash9", 0)
    assert (state.round, state.phase) == (7, "p8")
    assert (state.turn_color, state.turn_order) == ("Blue", ["Blue", "Red"])
    assert state.sections_present == ["extra", "spaces"]
    assert state.spaces[0].slots == {"a": "Blue", "b": None}
    assert state.model_extra["extra"] == {"color": "Red"}
    assert [w.split(":")[0] for w in state.warnings] == ["broken", "cycle"]
    assert "players" not in state.model_dump(exclude_unset=True)


def test_viewer_masks_hand_ids_without_mutating_provider():
    h = LuaHarness()
    h.lua.execute("""
        local state = sl_require("shell.state")
        local rows = {Blue={hand={count=1, card_ids={"k8"}}},
                      Red={hand={count=2, card_ids={"k2","k4"}}}}
        state.register("players", function() return rows end)
    """)
    restricted = snapshot(h, "red")
    assert restricted.players["Blue"].hand.card_ids is None
    assert restricted.players["Blue"].hand.count == 1
    assert restricted.players["Red"].hand.card_ids == ["k2", "k4"]
    assert snapshot(h).players["Blue"].hand.card_ids == ["k8"]
    assert all(
        row.hand.card_ids is None for row in snapshot(h, "White").players.values()
    )


def test_basic_roles_hands_and_ledger():
    roles = {
        "counters": {"blue": {"r8": "aaa118"}},
        "counter.blue.r8": ["aaa118"],
        "counter.red.r9": ["aaa119"],
        "income.blue.r8": ["aaa128"],
        "points.blue.vp": ["aaa138"],
        "income.red.r9": ["aaa149"],
        "zone.hand": ["aaa157", "aaa158", "aaa159"],
    }
    h = LuaHarness({"roles": roles})
    for guid, notes in (("aaa118", 8), ("aaa119", 4), ("aaa128", 2), ("aaa138", 0)):
        h.add_object(guid, notes=notes)
    for guid in roles["zone.hand"]:
        h.add_object(guid)
    h.lua.execute("""
        sl_require("shell.state_basic")
        for _, guid in ipairs(SL_DATA.roles["zone.hand"]) do
            local obj = getObjectFromGUID(guid)
            obj.getValue = function() return "Blue" end
            obj.getObjects = function() return {{type="Card"}, {type="Tile"}} end
        end
        local other = getObjectFromGUID("aaa159")
        other.getValue = function() return "Red" end
        other.getObjects = function()
            return {{type="Deck", getQuantity=function() return 4 end}}
        end
        Player.Green.seated = true
        SL.ledger.record({color="Blue", deltas={r8=-2}})
    """)
    state = snapshot(h)
    assert state.sections_present == ["ledger_tail", "players"]
    blue, red = state.players["Blue"], state.players["Red"]
    assert blue.res == {"r8": 8} and red.res == {"r9": 4}
    assert blue.income == {"r8": 2} and blue.points == {"vp": 0}
    assert blue.hand.count == 2 and red.hand.count == 4
    assert red.hand.card_ids is None and red.income is None
    assert state.players["Green"].hand is None
    assert state.ledger_tail[0].deltas == {"r8": -2}
    assert len(state.warnings) == 1 and "income.r9" in state.warnings[0]
    assert state.round is None and state.turn_order == []


def test_notify_debounce_and_chained_ping():
    h = LuaHarness(
        original="""
        sent = {}
        function sendExternalMessage(message) table.insert(sent, message) end
        function onExternalMessage(message) return message.type end
    """
    )
    h.lua.execute('sl_require("shell.notify"); SL.notify.changed("first")')
    h.advance(18)
    h.lua.execute('SL.notify.changed("second")')
    h.advance(29)
    sent = h.lua.globals().sent
    assert len(sent) == 0
    h.advance()
    assert dict(sent[1]) == {"type": "state_changed", "seq": 2, "reason": "second"}
    assert snapshot(h).seq == 2
    h.lua.execute('SL.notify.changed("third")')
    h.advance(60)
    assert len(sent) == 2 and sent[2].seq == 3
    assert h.call("onExternalMessage", {"type": "other"}) == "other"
    assert h.call("onExternalMessage", {"type": "ping"}) == "ping"
    assert len(sent) == 3 and dict(sent[3]) == {"type": "pong"}


@pytest.mark.parametrize(
    "change",
    [
        {"schema": "other"},
        {"seq": -1},
        {"sections_present": ["spaces"]},
        {"spaces": [{"id": 8, "slots": {}}], "sections_present": ["spaces"]},
    ],
)
def test_schema_rejects_invalid_dump(change):
    h = LuaHarness()
    h.lua.execute('sl_require("shell.state")')
    data = json.loads(h.call("SL_dumpState")) | change
    with pytest.raises(ValidationError):
        StateDump.model_validate(data)
