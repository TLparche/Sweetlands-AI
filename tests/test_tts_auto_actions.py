import json

import pytest

from sweetlands.tts.build import wrapper_script
from sweetlands.tts.harness import LuaHarness
from sweetlands.tts.state_schema import StateDump

EVENT = "board.square.side"
ROLES = {
    "counters": {
        "Blue": {
            "v": "cab101",
            "d": "cab102",
            "income.v": "cab103",
            "points.star": "cab104",
        }
    },
    "marker.round": ["cab105"],
    "zone.hand": ["cab106"],
    "zone.deck": ["cab107"],
}
SLOT = {"cost": [{"op": "discard", "n": 7}], "rewards": [{"op": "diamond", "q": 1}]}


def setup(rewards, *, cost=None):
    h = LuaHarness(
        {
            "roles": ROLES,
            "spaces": {
                "square": {
                    "cost": cost or [],
                    "rewards": rewards,
                    "slots": {"side": SLOT},
                }
            },
            "events": {EVENT: {"space": "square", "slot": "side"}},
            "capture": "paid",
            "labels": {"v": "Pulse"},
            "diamond": "d",
            "score_counters": {"spark": "star"},
            "hand_floor": [1, 0],
            "round_x": [13, 88],
            "round_tolerance": 0.03,
            "hud_rows": 2,
            "hud_options": 2,
        },
        {"build_id": "toy"},
    )
    for guid in ROLES["counters"]["Blue"].values():
        h.add_object(guid, notes=8)
    h.add_object("cab105", position={"x": 13, "y": 0, "z": 0})
    for guid in ("cab106", "cab107"):
        h.add_object(guid)
    h.lua.execute(
        """
        sendExternalMessage = function() end
        local zone = getObjectFromGUID("cab106")
        zone.getValue = function() return "Blue" end
        zone.getObjects = function() return {} end
        dealt = 0
        local deck = {type="Deck", getQuantity=function() return 12 end,
            deal=function(n,c) assert(c=="Blue"); dealt=dealt+n end}
        getObjectFromGUID("cab107").getObjects = function() return {deck} end
        self = {getGUID=function() return "cab201" end}
        calls, payment = 0, true
        function attempt() calls=calls+1; paid=payment end
    """
        + wrapper_script({"attempt": {EVENT: {"paid"}, "secondary": set()}})
    )
    h.call("onLoad", "")
    h.advance(3)
    assert h.broadcasts == ["[SL] build toy ruleset ? errors 0"]
    return h


def click(h):
    h.call("attempt", h.lua.globals().self, "Blue", False)


def button(h, key, color="Blue"):
    h.call("SL_hud_click", {"color": color}, "", "sl_Blue_" + key)


def dump(h):
    return StateDump.model_validate_json(h.call("SL_dumpState", "Blue"))


def pending(h):
    return dump(h).model_extra["pending"]["Blue"]


def ui(h, key, attr="text"):
    return h.lua.globals().UI.getAttribute("sl_Blue_" + key, attr)


def test_wrapper_blocks_before_original_or_post_and_requires_payment():
    h = setup([], cost=[{"op": "pay", "res": {"v": 9}}])
    h.lua.execute(f'SL.on_hook("{EVENT}", "post", function() post_seen=true end)')
    h.lua.execute('SL.on_hook("secondary", "pre", function() next_seen=true end)')
    click(h)
    assert h.lua.globals().calls == 0 and h.lua.globals().post_seen is None
    assert h.lua.globals().next_seen is None
    assert "자원 부족" in ui(h, "warning") and "Pulse" in h.broadcasts[-1]
    assert dump(h).ledger_tail == []
    h.call("getObjectFromGUID", "cab101").setGMNotes("15")
    h.lua.globals().payment = False
    click(h)
    assert h.lua.globals().calls == 1 and h.lua.globals().post_seen
    assert h.lua.globals().next_seen
    assert dump(h).ledger_tail == [] and dump(h).players["Blue"].res == {"v": 15}
    for captured in (None, False, 1, "true"):
        h.call(
            "SL_hook",
            {
                "event": EVENT,
                "phase": "post",
                "color": "Blue",
                "globals": {"paid": captured},
            },
        )
    assert dump(h).ledger_tail == []


def test_fixed_effects_draw_round_warning_and_counter_only_undo():
    rewards = [
        {
            "op": "seq",
            "effects": [
                {"op": "gain_income", "res": {"v": 4}},
                {"op": "points", "kind": "spark", "q": 6},
                {"op": "repeat", "times": 2, "effect": {"op": "draw", "n": 2}},
                {"op": "gain", "res": {"v": 3}},
                {"op": "rabbit", "n": 3},
            ],
        }
    ]
    h = setup(
        rewards, cost=[{"op": "diamond", "q": -3}, {"op": "pay", "res": {"v": 5}}]
    )
    click(h)
    h.advance(30)
    state = dump(h)
    assert len(state.ledger_tail) == 1
    assert state.ledger_tail[0].deltas == {
        "d": -2,
        "v": -2,
        "income.v": 4,
        "points.star": 6,
    }
    assert state.round == state.ledger_tail[0].round == 1
    blue = state.players["Blue"]
    assert blue.res == {"v": 6} and blue.income == {"v": 12}
    assert blue.points == {"star": 14} and blue.diamonds == 6
    assert h.lua.globals().dealt == 4 and "손패 0장" in ui(h, "warning")
    button(h, "undo", "Red")
    assert len(dump(h).ledger_tail) == 1
    h.call("getObjectFromGUID", "cab101").setGMNotes("7")
    button(h, "undo")
    assert dump(h).players["Blue"].res == {"v": 9}
    assert dump(h).players["Blue"].diamonds == 8 and not pending(h)["items"]
    assert h.lua.globals().dealt == 4 and dump(h).ledger_tail == []
    h.lua.execute(
        'getObjectFromGUID("cab105").getPosition=function() return {x=88} end'
    )
    click(h)
    h.advance(60)
    assert dump(h).round == 2 and "손패" not in ui(h, "warning")
    h.call("getObjectFromGUID", "cab101").setGMNotes("23")
    h.advance(60)
    assert ui(h, "summary") is None and dump(h).players["Blue"].res == {"v": 23}


def test_choice_pagination_placement_persistence_and_undo():
    h = setup(
        [
            {
                "op": "choice",
                "pick": 2,
                "options": [
                    {"op": "draw", "n": 1},
                    {"op": "track", "steps": 4, "track": "lane"},
                    {
                        "op": "seq",
                        "effects": [
                            {"op": "place_terrain", "max": 3},
                            {"op": "place_road", "max": 4},
                            {"op": "build", "max": 2},
                        ],
                    },
                ],
            }
        ]
    )
    click(h)
    button(h, "more1")
    assert "place_terrain" in ui(h, "option1") and ui(h, "optrow2", "active") == "false"
    button(h, "option1")
    assert [i["remaining"] for i in pending(h)["items"]] == [3, 4, 2]
    assert pending(h)["choices"][0]["pick"] == 1
    button(h, "less2")
    button(h, "next")
    assert ui(h, "item2") == "build" and ui(h, "count2") == "×2"
    button(h, "done2")
    assert [i["remaining"] for i in pending(h)["items"]] == [2, 4]
    before = dump(h)
    saved = json.loads(h.save_load())
    assert saved["actions"]["pending"] == before.model_extra["pending"]
    assert dump(h).model_extra["pending"] == before.model_extra["pending"]
    assert dump(h).ledger_tail == before.ledger_tail
    h.advance(3)
    assert ui(h, "count2") == "×2"
    button(h, "undo")
    assert not pending(h)["items"] and pending(h)["choices"][0]["pick"] == 2
    button(h, "option2")
    assert pending(h)["items"][0]["effect"]["track"] == "lane"
    button(h, "option2")
    assert not pending(h)["choices"]
    button(h, "undo")
    assert pending(h)["choices"][0]["pick"] == 1


def test_manual_effects_and_unavailable_draw_keep_one_entry():
    h = setup(
        [
            {"op": "manual", "note_ref": "toy"},
            {"op": "draw", "n": 13},
            {"op": "gain", "res": {"v": 2}},
            {"op": "take_disc"},
        ]
    )
    click(h)
    assert h.lua.globals().dealt == 0
    assert "수동 드로우" in ui(h, "warning") and "manual" in ui(h, "warning")
    assert len(dump(h).ledger_tail) == 1
    assert ui(h, "item1") == "draw" and ui(h, "count1") == "×13"
    button(h, "less1")
    assert ui(h, "count1") == "×12"
    button(h, "done1")
    button(h, "less1")
    assert not pending(h)["items"]


def test_known_short_hand_blocks_and_uncertain_hand_uses_original():
    h = setup([])
    h.lua.execute("Player.Blue.getHandObjects=function() return {} end")
    click(h)
    assert h.lua.globals().calls == 0 and "손패 부족" in ui(h, "warning")
    h.lua.execute('Player.Blue.getHandObjects=function() error("unavailable") end')
    click(h)
    assert h.lua.globals().calls == 1 and len(dump(h).ledger_tail) == 1


@pytest.mark.parametrize(
    "obj",
    [
        {"op": "repeat", "per": "selector", "effect": {"op": "take_disc"}},
        {"op": "draw", "n": {"count": "missing"}},
    ],
)
def test_unresolved_expression_is_manual(obj):
    h = setup([obj])
    click(h)
    assert obj["op"] in ui(h, "warning")
