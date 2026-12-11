from sweetlands.tts.harness import LuaHarness


def test_boot_checks_all_role_guids_after_frames():
    h = LuaHarness(
        {
            "roles": {
                "counters": {"c1": {"r1": "aba111"}},
                "anchors": ["aba111", "aca111", "aca111"],
            },
            "labels": {"r1": "text"},
        },
        {"build_id": "b42", "ruleset_hash": "0123456789"},
    )
    h.call("onLoad", "")
    h.advance(2)
    assert not h.broadcasts
    h.add_object("aba111", notes=7)
    h.advance()
    assert h.broadcasts == ["[SL] build b42 ruleset 01234567 errors 1"]
    assert list(h.lua.globals().SL.log.errors.values()) == ["missing GUID: aca111"]
    h.lua.globals().SL.log.warn("w")
    assert len(h.lua.globals().SL.log.warnings) == 1


def test_bad_save_still_schedules_summary():
    h = LuaHarness()
    h.call("onLoad", "bad data")
    h.advance(3)
    assert h.broadcasts == ["[SL] build ? ruleset ? errors 1"]


def test_object_ui_and_scheduler():
    h = LuaHarness()
    obj = h.add_object(
        "aab123",
        tags=["tag"],
        position={"x": 1, "y": 2, "z": -1},
        snap_points=[{"x": 3}],
    )
    assert obj.getGUID() == "aab123"
    assert obj.hasTag("tag") and not obj.hasTag("other")
    assert list(obj.getTags().values()) == ["tag"]
    assert obj.getPosition().y == 2
    assert obj.positionToLocal(h.lua.table_from({"x": 0, "y": 3, "z": 0})).z == 1
    assert obj.getSnapPoints()[1].x == 3
    obj.UI.setAttribute("t", "active", "true")
    assert obj.UI.getAttribute("t", "active") == "true"
    obj.UI.setValue("t", "v")
    assert obj.UI.getValue("t") == "v"
    h.lua.execute("""
        local ready = false
        Wait.frames(function() ready = true; print("frame") end, 2)
        Wait.condition(function() printToAll("condition") end, function() return ready end)
        Wait.time(function() broadcastToAll("timer") end, 1 / 20, 2)
        Wait.condition(nil, function() return false end, 1 / 20, function() print("timeout") end)
        Wait.frames(function() Wait.frames(function() print("next") end, 1) end, 1)
    """)
    h.advance(1)
    assert len(h.stub.messages) == 0
    h.advance(5)
    assert [(m.channel, m.text) for m in h.stub.messages.values()] == [
        ("print", "frame"),
        ("printToAll", "condition"),
        ("print", "next"),
        ("broadcastToAll", "timer"),
        ("print", "timeout"),
        ("broadcastToAll", "timer"),
    ]
    assert h.lua.eval("Player.c3.color") == "c3"
    h.lua.execute("Player.c3.seated = true")
    assert h.lua.eval("Player.getPlayers()[1].color") == "c3"
