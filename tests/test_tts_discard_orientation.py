import pytest

from sweetlands.tts.build import wrapper_script
from sweetlands.tts.harness import LuaHarness


def table(face):
    data = {
        "roles": {"counters": {}},
        "events": {},
        "capture": "paid",
        "discard": {
            "min": {"x": 8, "y": 0, "z": 6},
            "max": {"x": 12, "y": 4, "z": 10},
            "events": {"pile.test": 2},
        },
    }
    if face:
        data["discard_face"] = face
    h = LuaHarness(data)
    h.lua.execute(
        """
        self = {getGUID=function() return "board" end}
        scans, calls, allow, payment = 0, 0, true, true
        function piece(id, kind, x, down, quantity)
            local obj = {type=kind, x=x, is_face_down=down, resting=true, flips=0}
            obj.getGUID=function() return id end
            obj.getPosition=function() return {x=obj.x,y=2,z=8} end
            obj.getQuantity=function() return quantity end
            obj.flip=function() obj.flips=obj.flips+1; obj.is_face_down=not obj.is_face_down end
            return obj
        end
        old = piece("old","Deck",10,false,3)
        outside = piece("away","Card",14,false)
        held = piece("held","Card",10,false)
        held.held_by_color="Blue"
        token = piece("token","Token",10,false)
        a,b = piece("a","Card",20,true),piece("b","Card",21,true)
        stay = piece("stay","Card",9,true)
        world = {old, stay, outside, held, token, a, b}
        function getObjects() scans=scans+1; return world end
        function move()
            calls=calls+1; paid=payment
            if not paid then return end
            Wait.frames(function()
                a.x,b.x=10,10
                a.is_face_down,b.is_face_down=false,false
                a.resting,b.resting=false,false
            end,16)
            Wait.frames(function()
                joined = piece("new", "Deck", 10, false, 5)
                loose = piece("loose", "Card", 11, false)
                world = {joined, loose, stay, outside, held, token}
            end,24)
        end
        function press() move() end
        SL.on_hook("payment.test", "pre", function() return allow end)
        """
        + wrapper_script(
            {"move": {"pile.test": {"paid"}}, "press": {"payment.test": set()}}
        )
    )
    return h


@pytest.mark.parametrize("face", [None, "down", "up", "keep"])
def test_waits_for_arrival_and_merge_then_orients_only_discards(face):
    h = table(face)
    g = h.lua.globals()
    h.call("press")
    h.advance(14)
    assert g.old.flips == g.stay.flips == 0
    h.advance(7)
    assert g.a.flips == g.b.flips == 0
    h.advance(30)
    down = face in (None, "down")
    assert g.joined.is_face_down == g.loose.is_face_down == down
    assert g.joined.flips == g.loose.flips == int(down)
    assert g.stay.flips == int(face == "up")
    assert g.outside.flips == g.held.flips == g.token.flips == g.old.flips == 0
    assert (g.scans == 0) == (face == "keep")


def test_blocked_or_declined_payment_does_not_orient():
    h = table("down")
    g = h.lua.globals()
    g.allow = False
    h.call("press")
    h.advance(360)
    assert g.scans == g.calls == g.old.flips == 0
    g.allow, g.payment = True, False
    h.call("press")
    h.advance(360)
    assert g.calls == g.scans == 1 and g.old.flips == 0


def test_timeout_rechecks_positions_before_orienting_the_remaining_pile():
    h = table("down")
    h.call("press")
    h.advance(24)
    g = h.lua.globals()
    g.joined.resting = False
    g.loose.x = 17
    h.advance(320)
    assert g.joined.flips == 1 and g.loose.flips == 0
    scans = g.scans
    h.advance(60)
    assert g.scans == scans
