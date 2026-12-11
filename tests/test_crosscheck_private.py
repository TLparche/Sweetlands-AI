import json
import re

import numpy as np
import pytest
from test_tts_board_private import inverse_transform

from sweetlands import paths
from sweetlands.crosscheck import engine_to_dump_view, from_tts_dump
from sweetlands.crosscheck.compare import compare
from sweetlands.engine.solo import SoloGame
from sweetlands.ruleset import load_ruleset
from sweetlands.ruleset.stage import effective_dir
from sweetlands.tts.harness import LuaHarness
from sweetlands.tts.save import iter_objects, load_save
from sweetlands.tts.sldata import build_sldata
from sweetlands.tts.state_schema import StateDump

pytestmark = pytest.mark.private


def native_initial_dump(save, data, color, character):
    h = LuaHarness(data, build={"ruleset_hash": data["ruleset_hash"]})
    lua, table = h.lua, h.lua.table_from
    objects = {o["GUID"]: o for _, o in iter_objects(save) if o.get("GUID")}
    roles = data["roles"]
    states = data["round_tools"]["characters"][color]
    selected = next(g for g, pair in states.items() if pair[0] == character)
    base = roles["board.character." + color.lower()][0]
    scene, hands, origins = {}, [], {}
    serial = 0

    def add(o, transform=None, guid=None):
        guid = guid or o["GUID"]
        tr = transform or o["Transform"]
        origin = np.array([tr["pos" + k] for k in "XYZ"])
        basis = inverse_transform(tr)
        obj = h.add_object(
            guid,
            notes=o.get("GMNotes", ""),
            tags=o.get("Tags", []),
            position=dict(zip("xyz", origin.tolist(), strict=True)),
            snap_points=[
                {"position": s["Position"]} for s in o.get("AttachedSnapPoints", [])
            ],
        )
        scene[guid], origins[guid] = obj, origin
        obj.getName = lambda: o.get("Nickname", "")
        obj.getStateId = lambda: 1
        obj.is_face_down = False
        obj.getCustomObject = lambda: table(
            {
                "image": o.get("CustomImage", {}).get("ImageURL"),
                "mesh": o.get("CustomMesh", {}).get("MeshURL"),
            }
        )
        obj.positionToLocal = lambda p: table(
            dict(
                zip(
                    "xyz",
                    (basis @ (np.array([p.x, p.y, p.z]) - origin)).tolist(),
                    strict=True,
                )
            )
        )

        def in_zone(*_):
            return table(
                [
                    v
                    for key, v in scene.items()
                    if key != guid
                    and np.all(np.abs(basis @ (origins[key] - origin)) <= 0.5)
                ]
            )

        obj.getObjects = in_zone
        obj.getButtons = lambda: table([])
        obj.getValue = lambda: o.get("FogColor", "")
        obj.editButton = lambda *_: None
        obj.type = "Card" if "CardID" in o else o["Name"]
        obj.getData = lambda: table({"CardID": o.get("CardID")})
        inside = list(o.get("ContainedObjects", []))

        def take(params):
            nonlocal serial
            child = inside[0] if "Infinite" in o["Name"] else inside.pop(0)
            serial += 1
            return add(
                child,
                child["Transform"]
                | {"pos" + k: params.position[i] for i, k in enumerate("XYZ", 1)},
                f"probe{serial}",
            )

        if inside:
            obj.takeObject = take
        return obj

    for o in save["ObjectStates"]:
        if o["GUID"] == base:
            add(objects[selected], o["Transform"])
        else:
            add(o)
    for field in ("deck.solo.a", "deck.solo.b"):
        for key in roles[field]:
            if key not in scene:
                add(objects[key])
    lua.globals().getObjects = lambda: table(list(scene.values()))
    lua.globals().getSeatedPlayers = lambda: table([color])
    player = lua.globals().Player[color]
    player.seated, player.steam_name = True, color
    player.getHandObjects = lambda *_: table(hands)

    def deal(n, _):
        source = objects[roles["deck.primary"][0]]["ContainedObjects"]
        hand = next(
            o
            for o in save["ObjectStates"]
            if o.get("FogColor") == color and o["GUID"] in roles["zone.hand"]
        )
        for card in source[:n]:
            hands.append(add(card, hand["Transform"]))

    native = lua.eval("function() return setmetatable({}, {__index=_G}) end")()
    run = lua.eval("function(src,env) return assert(load(src,nil,'t',env))() end")
    run(save["LuaScript"].replace("!=", "~="), native)
    native.deck = table({"deal": deal})
    native.Setupboard = table({"call": lambda *_: None, "unlock": lambda: None})
    native.FirstP = table({color: True})
    native.player_order = table([color])
    native.playercount = native.count = 1
    for name, guid in re.findall(
        r"""^\s*(\w+)\s*=\s*getObjectFromGUID\(['"]([0-9a-f]+)['"]\)""",
        save["LuaScript"],
        re.MULTILINE,
    ):
        if guid in scene:
            native[name] = scene[guid]
    native.Etc_Bag.putObject = lambda *_: None
    for guid in roles["counters"][color].values():
        env = lua.eval("function(o) return setmetatable({self=o}, {__index=_G}) end")(
            scene[guid]
        )
        run(objects[guid]["LuaScript"].replace("!=", "~="), env)
        scene[guid].start = env.start
    native.setupPlayerBoard(None, color)
    assert hands
    for deck in data["round_tools"]["decks"]:
        lua.globals()[deck["native"]] = native[deck["native"]]
    for guid in data["dump"]["actions"]:
        if guid in scene:
            panel = scene[guid]
            buttons = lua.table()
            panel.createButton = lambda button, rows=buttons: rows.__setitem__(
                len(rows) + 1, button
            )
            panel.getButtons = lambda rows=buttons: rows
            env = lua.eval(
                "function(o) return setmetatable({self=o}, {__index=_G}) end"
            )(panel)
            run(objects[guid]["LuaScript"].replace("!=", "~="), env)
            env.onLoad()
    lua.globals().Turns = table({"turn_color": color, "order": [color]}, recursive=True)
    flag = data["dump"]["setup_flag"]
    lua.globals()[flag] = native[flag]
    raw = h.call("SL_dumpState", color)
    assert raw.isascii()
    return raw


@pytest.fixture(scope="module")
def private_game():
    root = paths.private_dir()
    save = load_save(paths.private_path("source_save").read_bytes())
    return (
        save,
        build_sldata(root),
        load_ruleset(effective_dir(root)),
        json.loads((root / "inventory/geometry.json").read_bytes()),
    )


def test_native_character_setup_matches_engine(private_game):
    save, data, rules, geometry = private_game
    color = min(data["board"]["seats"])
    for character in rules.characters:
        raw = native_initial_dump(save, data, color, character.id)
        dump = StateDump.model_validate_json(raw)
        restored = from_tts_dump(dump, rules, geometry)
        initial = SoloGame(rules, 0, geometry=geometry, character=character.id)
        board = dump.board[color]
        assert dump.phase == "setup" and not dump.warnings
        assert not board.warnings
        assert dump.position[color].character_id == character.id
        assert dump.spaces and dump.solo.cards and dump.solo.blocked
        assert set(dump.players[color].res) == set(initial.spec.index["resources"])
        assert set(dump.players[color].income) == set(initial.spec.index["resources"])
        assert dump.players[color].diamonds is not None
        assert len(board.hexes) == len(initial.spec.hexes)
        for field in (
            "resources",
            "income",
            "diamonds",
            "terrain",
            "buildings",
            "roads",
            "rabbits",
            "row_taken",
            "tracks",
            "second",
        ):
            np.testing.assert_array_equal(
                getattr(restored.state, field), getattr(initial.state, field)
            )
        assert dump.players[color].hand.card_ids and dump.position[color].industry == [
            0,
            -1,
        ]
        report = compare(dump, restored)
        assert not report["mismatches"], report["mismatches"]
        resumed = restored.clone()
        support_action = next(
            a
            for a in resumed.legal_actions()
            if resumed.layout.decode(a)[1] == "support"
        )
        resumed.apply(support_action)
        assert resumed.state.stack[-1].kind != "BLOCK_CHANCE"
        np.testing.assert_array_equal(
            resumed.state.block_pile, restored.state.block_pile
        )
        assert (
            engine_to_dump_view(restored)["players"][color]["character_id"]
            == character.id
        )
        sections = json.loads(raw)
        print(
            character.id,
            len(raw),
            {
                k: len(
                    json.dumps(sections[k], ensure_ascii=True, separators=(",", ":"))
                )
                for k in dump.sections_present
            },
        )
