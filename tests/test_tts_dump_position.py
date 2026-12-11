import json

from test_tts_board_runtime import runtime

from sweetlands.tts.state_schema import StateDump


def scene():
    h = runtime()
    for name in ("column", "chip", "sheet", "stack", "button", "handarea"):
        h.add_object(name, tags=["chip"] if name == "chip" else [])
    h.lua.execute("""
        Player.Blue.seated = true
        SL_DATA.dump = {card_ids={["77"]="slip"},card_guids={inner="fold"},
            columns={"east"}, support_snaps={1},disc_tag="chip",action_radius=0.2,
            trains={Blue={"train","missing"}},actions={button={push={"plot","left"}}}}
        SL_DATA.roles["zone.hand"]={"handarea"}
        SL_DATA.board.seats.Blue.columns={"column"}
        local function obj(key) return getObjectFromGUID(key) end
        obj("owned").is_face_down=true
        obj("sheet").type="Card"
        obj("sheet").getData=function() return {CardID=77} end
        obj("stack").type="Deck"
        obj("stack").getObjects=function() return {{guid="inner"}} end
        obj("stack").getQuantity=function() return 1 end
        obj("column").getObjects=function() return {obj("sheet")} end
        obj("handarea").getValue=function() return "Blue" end
        obj("handarea").getObjects=function() return {obj("stack")} end
        obj("zone").getObjects=function() return {obj("owned"),obj("stack"),obj("sheet")} end
        Player.Blue.getHandObjects=function() return {obj("stack")} end
        obj("button").getButtons=function() return {{click_function="push",position={0,0,0}}} end
        getObjects=function() return {obj("chip")} end
        sl_require("shell.state_position")
        SL.ledger.record({round=1,color="Blue",kind="action",note="한글 🌱",deltas={}})
    """)
    return h


def test_native_zone_cards_markers_and_registered_sections():
    h = scene()
    raw = h.call("SL_dumpState", "blue")
    assert raw.isascii()
    d = StateDump.model_validate_json(raw)
    assert not d.warnings
    assert d.ledger_tail[0].note == "한글 🌱"
    assert d.seated == ["Blue"] and d.phase == "action"
    assert d.players["Blue"].hand.card_ids == ["fold"]
    pos = d.position["Blue"]
    assert pos.tableau == ["fold", "slip"] and pos.installed == {"east": ["slip"]}
    assert pos.industry == [1, None]
    assert pos.tech_tiles[0].id == "t" and pos.tech_tiles[0].flipped
    assert not pos.passed
    assert d.support.tiles == [["s"]] and d.support.tokens == {"Blue": 0}
    assert d.spaces[0].slots == {"left": "occupied"}
    assert d.pass_score["Blue"].rows[0].id == "town"
    assert d.bindings.points == {"spark": "star"}
    assert d.seq == json.loads(h.call("SL_dumpState"))["seq"]


def test_counts_only_for_other_and_anonymous_viewers():
    h = scene()
    for viewer in ("Red", None):
        hand = (
            StateDump.model_validate_json(h.call("SL_dumpState", viewer))
            .players["Blue"]
            .hand
        )
        assert hand.card_ids is None and hand.count == 1
    h.lua.execute("SL_DATA.dump.card_guids.inner=nil")
    unknown = StateDump.model_validate_json(h.call("SL_dumpState", "Blue"))
    assert unknown.players["Blue"].hand.card_ids is None
    assert unknown.players["Blue"].hand.count == 1
    assert unknown.warnings
