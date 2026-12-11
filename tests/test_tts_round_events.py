import json

import pytest

from sweetlands.tts.build import wrapper_script
from sweetlands.tts.harness import LuaHarness
from sweetlands.tts.state_schema import StateDump


def gain(n):
    return {"op": "gain", "res": {"pulse": n}}


def choose(*options):
    return {"op": "choice", "pick": 1, "options": list(options)}


def setup(*, native=False):
    option = choose({"op": "gain_income", "res": {"pulse": 3}}, gain(8))
    block = {"space": "gate", "slot": "left"}
    cards = [
        {"id": "one", "label": "Rune", "blocks": [block]},
        {"id": "two", "label": "Kite", "blocks": []},
    ]
    data = {
        "roles": {
            "counters": {"Blue": {"pulse": "cab101", "income.pulse": "cab102"}},
            "marker.round": ["cab103"],
            "zone.deck": ["cab109"],
        },
        "events": {"board.gate.left": block},
        "spaces": {
            "gate": {
                "cost": [],
                "rewards": [],
                "slots": {"left": {"cost": [], "rewards": []}},
            }
        },
        "round_x": [12, 33],
        "round_tolerance": 0.1,
        "labels": {},
        "hand_floor": [0, 0],
        "capture": "accepted",
        "hud_rows": 2,
        "hud_options": 2,
        "round_tools": {
            "selectors": {
                "stream": {"metric": "income", "resource": "pulse"},
                "refill": {"metric": "round_draw"},
            },
            "income": [
                {"op": "collect", "section": "support_tiles", "trigger": "income"},
                {"op": "collect", "section": "characters", "trigger": "income"},
                gain({"count": "stream"}),
                {"op": "draw", "n": {"count": "refill"}},
            ],
            "sources": [
                {
                    "section": "support_tiles",
                    "id": "lens",
                    "label": "Lens",
                    "effects": [option],
                },
                {
                    "section": "characters",
                    "id": "c1",
                    "label": "Owl",
                    "effects": [gain(3)],
                },
            ],
            "characters": {"Blue": {"cab105": ["c1", "plank"]}},
            "draw": [3, 2],
            "keep": 2,
            "owners": {"cab100": "Blue"},
            "native_draw": native,
            "solo_events": ["emit_cards"],
            "decks": [{"id": "pile", "native": "shown", "cards": cards}],
            "thresholds": [18, 63],
            "map": {
                "board": "cab106",
                "radius": 0.3,
                "lanes": {"path": {"1": 0, "2": 1, "3": 2}},
                "markers": {"cab107": {"color": "Blue", "track": "path"}},
            },
            "tracks": {
                "path": {
                    "levels": [
                        {"position": 0, "rewards": []},
                        {"position": 1, "rewards": [gain(4)]},
                        {"position": 2, "rewards": [choose(gain(2), gain(9))]},
                    ],
                    "cost": [{"op": "pay", "res": {"pulse": 5}}],
                }
            },
        },
    }
    h = LuaHarness(
        data,
        original="""
        function emit_cards(name) shown=name; return 'original' end
        function onObjectDrop() drop_seen=true end
        sendExternalMessage=function() end
    """,
    )
    h.add_object("cab101", notes=7)
    h.add_object("cab102", notes=6)
    for guid in ("cab105", "cab107", "cab109"):
        h.add_object(guid)
    h.add_object("cab103", position={"x": 12, "z": 0})
    h.add_object(
        "cab106", snap_points=[{"position": {"x": i, "z": 0}} for i in range(4)]
    )
    h.lua.execute(
        """
        Player.Blue.seated=true
        self={getGUID=function() return 'cab100' end}
        old_calls, clicks, dealt=0,0,0
        function collect_button() old_calls=old_calls+1 end
        function move_button() clicks=clicks+1; accepted=true end
        local deck={type='Deck', getQuantity=function() return 10 end,
            deal=function(n) dealt=dealt+n end}
        getObjectFromGUID('cab109').getObjects=function() return {deck} end
    """
        + wrapper_script(
            {
                "collect_button": {"round.income": set()},
                "move_button": {"board.gate.left": {"accepted"}},
            }
        )
    )
    h.call("onLoad", "")
    h.advance(3)
    return h


def state(h):
    return StateDump.model_validate_json(h.call("SL_dumpState"))


def hud(h, button):
    h.call("SL_hud_click", {"color": "Blue"}, "", "sl_Blue_" + button)


def resource(h):
    return int(h.call("getObjectFromGUID", "cab101").getGMNotes())


@pytest.mark.parametrize("original_first", [True, False])
def test_both_income_buttons_share_round_and_board_owner(original_first):
    h = setup(native=True)
    for use_board in (original_first, not original_first, True):
        if use_board:
            h.call("collect_button", {}, "Red")
        else:
            hud(h, "income")
    assert resource(h) == 16 and h.lua.globals().old_calls == h.lua.globals().dealt == 0
    assert "이미" in h.broadcasts[-1]
    h.save_load()
    h.advance(3)
    hud(h, "income")
    assert resource(h) == 16
    h.lua.execute(
        "getObjectFromGUID('cab103').getPosition=function() return {x=33} end"
    )
    hud(h, "income")
    assert (
        resource(h) == 25
        and len(state(h).model_extra["round_tools"]["income"]["Blue"]) == 2
    )


def test_income_choice_checkpoint_order_and_reversible_counter():
    h = setup()
    hud(h, "sources")
    hud(h, "select")
    hud(h, "income")
    assert resource(h) == 7 and len(state(h).ledger_tail) == 1
    hud(h, "income")
    assert len(state(h).ledger_tail) == 1
    h.save_load()
    h.advance(3)
    hud(h, "option1")
    assert state(h).players["Blue"].income == {"pulse": 9}
    assert resource(h) == 19
    assert [row.kind for row in state(h).ledger_tail] == [
        "income",
        "choice",
        "income",
        "income",
        "income",
    ]
    for _ in range(5):
        hud(h, "undo")
    assert resource(h) == 7 and state(h).players["Blue"].income == {"pulse": 6}
    hud(h, "income")
    assert len(state(h).model_extra["pending"]["Blue"]["choices"]) == 1


def test_default_draw_and_missing_round():
    h = setup()
    hud(h, "income")
    assert h.lua.globals().dealt == 3
    h.lua.execute(
        "getObjectFromGUID('cab103').getPosition=function() return {x=90} end"
    )
    hud(h, "income")
    assert resource(h) == 16 and "라운드" in h.broadcasts[-1]


def test_native_solo_reveal_stops_original_action_and_survives_reload():
    h = setup()
    assert h.call("emit_cards", "Rune") == "original"
    h.call("move_button", {}, "Blue")
    assert h.lua.globals().clicks == 0 and "봉쇄" in h.broadcasts[-1]
    snapshot = state(h).solo
    assert snapshot.cards == ["one"] and snapshot.blocked[0].slot == "left"
    assert "63" in h.lua.globals().UI.getAttribute("sl_Blue_soloinfo", "text")
    h.save_load()
    h.lua.execute("Player.Blue.seated=true")
    h.advance(3)
    assert state(h).solo == snapshot
    h.lua.execute(
        "getObjectFromGUID('cab103').getPosition=function() return {x=33} end"
    )
    assert not state(h).solo.blocked
    hud(h, "deck1")
    assert state(h).solo.blocked
    hud(h, "deck1")
    assert not state(h).solo.blocked
    h.lua.execute("Player.Blue.seated=false")
    assert not state(h).solo.enabled
    hud(h, "solo")
    assert state(h).solo.enabled


def drop(h, index):
    h.lua.globals().position_index = index
    h.lua.execute("""
        local piece=getObjectFromGUID('cab107')
        piece.resting=true
        piece.getPosition=function() return {x=position_index,y=0,z=0} end
        onObjectDrop('Red',piece)
    """)
    h.advance()


def test_only_tied_lowest_groups_are_offered_and_steps_may_split():
    h = setup(native=True)
    tools = h.lua.globals().SL_DATA.round_tools
    ids = ["ash_l", "ash_r", "teal_l", "teal_r", "rose_l", "rose_r"]
    for index, track in enumerate(ids):
        guid = f"caa10{index}"
        h.add_object(
            guid, position={"x": int(track.startswith("rose")), "y": 0, "z": 0}
        )
        tools.map.markers[guid] = h.lua.table_from({"color": "Blue", "track": track})
        tools.map.lanes[track] = h.lua.table_from({"1": 0, "2": 1})
        tools.tracks[track] = h.lua.table_from({"group": track.split("_")[0]})
    tools.sources[2].effects[1] = h.lua.table_from(
        {
            "op": "allocate_steps",
            "group": {"lowest_total": True},
            "tracks": ids,
            "steps": 2,
            "unresolved": {"op": "manual", "note_ref": "position"},
        },
        recursive=True,
    )
    hud(h, "income")
    pending = state(h).model_extra["pending"]["Blue"]["choices"]
    assert [o["hud_label"] for o in pending[0]["options"]] == ["ash", "teal"]
    hud(h, "option2")
    assert len(state(h).model_extra["pending"]["Blue"]["choices"]) == 2
    hud(h, "option1")
    hud(h, "option2")
    pending = state(h).model_extra["pending"]["Blue"]
    assert [item["effect"]["track"] for item in pending["items"]] == [
        "teal_l",
        "teal_r",
    ]
    assert not pending["choices"] and resource(h) == 13


def test_track_jump_cost_undo_reload_and_repeat():
    h = setup()
    drop(h, 3)
    assert h.lua.globals().drop_seen and not state(h).ledger_tail
    h.call("getObjectFromGUID", "cab101").setGMNotes("3")
    drop(h, 2)
    assert not state(h).ledger_tail and "비용" in h.broadcasts[-1]
    h.call("getObjectFromGUID", "cab101").setGMNotes("7")
    drop(h, 2)
    assert resource(h) == 6 and [row.deltas for row in state(h).ledger_tail] == [
        {"pulse": 4},
        {"pulse": -5},
    ]
    drop(h, 0)
    drop(h, 2)
    assert resource(h) == 6
    saved = json.loads(h.save_load())
    assert saved["round_tools"]["paid"]["Blue"]["path"] == 2
    h.advance(3)
    drop(h, 2)
    assert len(state(h).ledger_tail) == 2
    hud(h, "undo")
    assert state(h).model_extra["round_tools"]["paid"]["Blue"]["path"] == 1
    assert not state(h).model_extra["pending"]["Blue"]["choices"] and resource(h) == 11
    drop(h, 2)
    hud(h, "option2")
    assert resource(h) == 15
