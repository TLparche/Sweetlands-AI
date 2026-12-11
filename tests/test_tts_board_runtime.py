import json

import pytest

from sweetlands.tts.harness import LuaHarness
from sweetlands.tts.state_schema import StateDump


def cell(neighbors, edges, **extra):
    return {"neighbors": neighbors, "edges": edges, **extra}


def points(q):
    return {"op": "points", "kind": "spark", "q": q}


def condition(n, value, fallback):
    return {
        "op": "if",
        "cond": {
            "test": "compare",
            "cmp": "eq",
            "left": {"count": "settlements"},
            "right": n,
        },
        "then": points(value),
        "else": fallback,
    }


def runtime():
    graph = {
        "hexes": {
            "hub": cell(["field"], ["link"], capital=True),
            "field": cell(["hub", "end"], ["link", "next"], terrain="sand"),
            "end": cell(["field"], ["next"], terrain="clay"),
        },
        "edges": {
            "link": {"hexes": ["hub", "field"], "neighbors": ["next"]},
            "next": {"hexes": ["field", "end"], "neighbors": ["link"]},
        },
        "points": {
            "hex": {"hub": [0, 0], "field": [2, 0], "end": [4, 0]},
            "edge": {"link": [1, 0], "next": [3, 0]},
            "vertex": {"corner": [1, 1]},
        },
    }
    seat = {
        "map": "map",
        "personal": "panel",
        "supplies": [{"guid": "bag", "kind": "road"}],
        "character_zone": "zone",
        "columns": [],
        "trains": ["train"],
        "progress_guid": "progress",
        "support_marker": "flag",
        "markers": {},
        "rail": [{"x": 0, "z": 0, "position": 0}, {"x": 1, "z": 0, "position": 1}],
        "food": [],
    }
    data = {
        "roles": {"counters": {"Blue": {"points.star": "points", "r": "counter"}}},
        "labels": {},
        "events": {},
        "hand_floor": [],
        "hud_rows": 2,
        "hud_options": 2,
        "score_counters": {"spark": "star"},
        "board": {
            "graphs": {"map": graph},
            "seats": {"Blue": seat},
            "map_id": "toy",
            "side": "first",
            "tolerance": {"height": 2, "hex": 0.2, "edge": 0.15, "vertex": 0.1},
            "tokens": {},
            "assets": {},
            "tag_kinds": {
                "piece": {"kind": "terrain", "id": "sand", "reward": "gift", "back": 2},
                "path": {"kind": "road"},
                "box": {"kind": "building", "id": "house"},
            },
            "rewards": {"gift": {"op": "gain", "res": {"r": 13}}},
            "city_kinds": 2,
            "cap_city_table": True,
            "ports": [["end"]],
            "selectors": [
                {"id": "settlements", "metric": "city_components"},
                {"id": "rail_sum", "metric": "passed_industry_icons"},
            ],
            "passing": [
                {
                    "id": "town",
                    "label": "group",
                    "effect": condition(0, 0, condition(1, 11, {"op": "manual"})),
                },
                {
                    "id": "rail",
                    "label": "rail",
                    "effect": points({"count": "rail_sum"}),
                },
                {
                    "id": "support",
                    "label": "support",
                    "effect": {"op": "collect", "section": "support_tiles"},
                },
                {
                    "id": "tile",
                    "label": "tile",
                    "effect": {"op": "collect", "section": "tech_tiles"},
                },
            ],
            "abilities": {
                "support_tiles": {"s": [{"effect": points(3)}]},
                "tech_tiles": {"t": [{"effect": points(5)}]},
            },
            "tech": {"owned": "t"},
            "other_tech": {},
            "support": {"aid": "s"},
            "support_board": "support",
            "support_lane": 0.2,
            "support_extent": 1,
            "rail_tolerance": 0.2,
            "food_tolerance": 0.2,
            "thresholds": {"1": 7},
            "rail_reserve": [9, 9],
            "rail_reserve_tolerance": 0.3,
            "stage_local": [0, -3],
            "tech_tag": "tech",
            "character_tag": "person",
        },
    }
    h = LuaHarness(data)
    for guid in (
        "counter",
        "points",
        "map",
        "zone",
        "bag",
        "flag",
        "aid",
        "owned",
        "panel",
        "support",
        "train",
    ):
        h.add_object(guid, notes=0)
    h.lua.execute("""
        SL.state.round = 1
        local zone = getObjectFromGUID("zone")
        zone.getObjects = function() return {getObjectFromGUID("owned")} end
        local panel = getObjectFromGUID("panel")
        panel.positionToLocal = function(p) return p end
        getObjectFromGUID("train").getPosition = function() return {x=1,y=0,z=0} end
        getObjectFromGUID("support").getSnapPoints = function() return {{position={x=0,y=0,z=0}}} end
        local map = getObjectFromGUID("map")
        map.positionToLocal = function(p) return {x=(p.z-20)/2,y=p.y,z=(10-p.x)/2} end
        map.positionToWorld = function(p) return {x=10-2*p[3],y=p[2],z=20+2*p[1]} end
        local lines = {}
        map.getVectorLines = function() return lines end
        map.setVectorLines = function(v) lines=v end
        getObjectFromGUID("bag").takeObject = function(v) SL.fetched=v.position end
        SL.objects = {}
        getObjects = function() return SL.objects end
        function SL_move(guid,x,z)
            getObjectFromGUID(guid).getPosition = function() return {x=10-2*z,y=0.3,z=20+2*x} end
        end
        function SL_add(guid,x,z)
            local obj=getObjectFromGUID(guid)
            SL_move(guid,x,z)
            obj.resting=true
            obj.getStateId=function() return tonumber(obj.getGMNotes()) or 1 end
            obj.setState=function(n) obj.setGMNotes(n); return obj end
            table.insert(SL.objects,obj)
        end
        function SL_queue(op,n)
            local effect={op=op,max=n}
            if op=="place_terrain" then effect.types={"sand"} end
            SL.actions.apply("Blue",sl_require("core.effects").evaluate(effect,SL_DATA),"action","toy")
            sl_require("shell.hud").refresh()
        end
        SL.actions.refresh = nil
        sl_require("shell.hud").refresh()
    """)
    return h


def add(h, guid, tag, x, z=0):
    h.add_object(guid, notes=1, tags=[tag])
    h.call("SL_add", guid, x, z)


def snapshot(h):
    return json.loads(h.call("SL_dumpState", "Blue"))


def drop(h, guid):
    h.call("onObjectDrop", "Blue", h.call("getObjectFromGUID", guid))
    h.advance(1)


def button(h, command):
    h.call("SL_hud_click", {"color": "Blue"}, "", "sl_Blue_" + command)


def test_rotated_map_tolerance_and_vertices():
    h = runtime()
    add(h, "first", "piece", 2.19)
    add(h, "miss", "box", 4.21)
    add(h, "r", "path", 1.14)
    dump = StateDump.model_validate(snapshot(h))
    board = dump.board["Blue"].model_dump(exclude_none=True)
    cells = {c["id"]: c for c in board["hexes"]}
    assert cells["field"]["terrain"] == "sand" and "building" not in cells["end"]
    assert board["roads"] == [{"id": "link", "guid": "r"}]
    assert (
        h.lua.eval('sl_require("shell.board").locate')(
            "Blue", h.call("getObjectFromGUID", "first"), "vertex"
        )
        is None
    )
    h.call("SL_move", "first", 1, 1)
    assert (
        h.lua.eval('sl_require("shell.board").locate')(
            "Blue", h.call("getObjectFromGUID", "first"), "vertex"
        )
        == "corner"
    )


@pytest.mark.parametrize("road_first", [False, True])
def test_flip_only_once_across_drop_undo_and_reload(road_first):
    h = runtime()
    add(h, "r", "path", 8)
    add(h, "tile", "piece", 9)
    h.call("SL_queue", "place_road", 2)
    h.call("SL_queue", "place_terrain", 1)
    for guid, x in [("r", 1), ("tile", 2)] if road_first else [("tile", 2), ("r", 1)]:
        h.call("SL_move", guid, x, 0)
        drop(h, guid)
    drop(h, "r")
    dump = snapshot(h)
    assert dump["board"]["Blue"]["flipped"] == ["field"]
    assert [r["kind"] for r in dump["ledger_tail"]] == ["action", "action", "tile"]
    assert dump["players"]["Blue"]["res"]["r"] == 13
    assert [i["remaining"] for i in dump["pending"]["Blue"]["items"]] == [1]
    button(h, "undo")
    saved = h.call("onSave")
    assert json.loads(saved)["board"]["tiles"]["paid"]["tile"]
    restored = runtime()
    add(restored, "r", "path", 1)
    add(restored, "tile", "piece", 2)
    restored.call("onLoad", saved)
    drop(restored, "r")
    assert snapshot(restored)["players"]["Blue"]["res"]["r"] == 0
    assert len(snapshot(restored)["ledger_tail"]) == 2


def test_placement_controls_and_illegal_drop():
    h = runtime()
    add(h, "road", "path", 9)
    h.call("SL_queue", "place_road", 2)
    button(h, "marks1")
    assert len(h.call("getObjectFromGUID", "map").getVectorLines()) == 1
    button(h, "fetch1")
    assert h.lua.eval("SL.fetched.x") == 16
    h.call("SL_move", "road", 3, 0)
    drop(h, "road")
    assert snapshot(h)["pending"]["Blue"]["items"][0]["remaining"] == 2
    h.call("SL_move", "road", 1, 0)
    drop(h, "road")
    drop(h, "road")
    assert snapshot(h)["pending"]["Blue"]["items"][0]["remaining"] == 1
    button(h, "done1")
    assert snapshot(h)["pending"]["Blue"]["items"] == []


def test_pure_breakdown_caps_city_table_only():
    h = runtime()
    result = h.lua.execute("""
        local p=sl_require("shell.passing")
        local cfg=SL_DATA.board
        local snap={hexes={},roads={}}
        local graph={hexes={}}
        for i=1,2 do
            local a,b="a"..i,"b"..i
            table.insert(snap.hexes,{id=a,building="a"})
            table.insert(snap.hexes,{id=b,building="b"})
            graph.hexes[a]={neighbors={b}}
            graph.hexes[b]={neighbors={a}}
        end
        local facts={metrics={passed_industry_icons=9},owned={tech_tiles={"t"},support_tiles={"s"}}}
        return p.calculate(snap,graph,facts,cfg,SL_DATA.score_counters)
    """)
    assert [r.deltas["points.star"] for r in result.values()] == [11, 9, 3, 5]
    assert not result[1].manual


def test_build_start_and_rabbit_eligibility():
    h = runtime()
    results = h.lua.execute("""
        local cfg=SL_DATA.board
        local graph=cfg.graphs.map
        local legal=sl_require("shell.placement").legal
        local s={roads={},hexes={{id="hub",capital=true},{id="field",terrain="sand",flipped=true},
            {id="end",terrain="clay",flipped=true,building="house"}}}
        return legal(graph,s,{effect={op="build"},ready={}}),
            legal(graph,s,{effect={op="build"},ready={field=true}}),
            legal(graph,s,{effect={op="rabbit"}})
    """)
    assert [set(v) for v in results] == [{"hub"}, {"hub", "field"}, {"end"}]


def test_unmapped_reward_counter_can_retry():
    h = runtime()
    add(h, "tile", "piece", 2)
    add(h, "r", "path", 1)
    h.lua.execute("SL_DATA.roles.counters.Blue.r = nil")
    drop(h, "r")
    assert not snapshot(h)["board"]["Blue"]["flipped"]
    assert not snapshot(h)["ledger_tail"]
    h.lua.execute('SL_DATA.roles.counters.Blue.r = "counter"')
    drop(h, "r")
    assert snapshot(h)["ledger_tail"][0]["deltas"] == {"r": 13}


def test_hud_confirm_revalidates_duplicate_save_and_undo():
    h = runtime()
    button(h, "pass")
    text = h.lua.globals().UI.getAttribute("sl_Blue_breakdown", "text")
    assert "rail · points.star 7" in text
    h.lua.execute(
        'getObjectFromGUID("train").getPosition=function() return {x=0,y=0,z=0} end'
    )
    button(h, "confirm")
    assert not snapshot(h)["ledger_tail"]
    button(h, "confirm")
    assert snapshot(h)["ledger_tail"][0]["deltas"] == {"points.star": 8}
    button(h, "pass")
    button(h, "confirm")
    assert len(snapshot(h)["ledger_tail"]) == 1
    saved = h.call("onSave")
    other = runtime()
    other.call("onLoad", saved)
    button(other, "pass")
    button(other, "confirm")
    assert len(snapshot(other)["ledger_tail"]) == 1
    button(h, "undo")
    assert snapshot(h)["players"]["Blue"]["points"]["star"] == 0
    button(h, "pass")
    button(h, "confirm")
    assert len(snapshot(h)["ledger_tail"]) == 1
