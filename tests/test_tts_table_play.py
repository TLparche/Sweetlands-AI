import json
import random
import time
from collections import Counter
from xml.etree import ElementTree as ET

import pytest

from sweetlands.tts import cli
from sweetlands.tts.harness import LuaHarness
from sweetlands.tts.save import load_save

pytestmark = pytest.mark.private


def spec(obj):
    guid, transform = obj["GUID"], obj["Transform"]
    kind = obj["Name"]
    result = {
        "guid": guid,
        "type": "Card" if "CardID" in obj else kind,
        "position": {axis.lower(): transform["pos" + axis] for axis in "XYZ"},
        "locked": obj.get("Locked", False),
        "notes": obj.get("GMNotes", ""),
        "tags": obj.get("Tags", []),
        "down": 90 < transform["rotZ"] % 360 < 270,
    }
    if "Trigger" in kind:
        result["zone_size"] = {
            axis.lower(): transform["scale" + axis] for axis in "XYZ"
        }
    if kind == "HandTrigger":
        result["hand_color"] = obj["FogColor"]
    if "ContainedObjects" in obj:
        result.update(
            contents=[spec(o) for o in obj["ContainedObjects"]],
            infinite="Infinite" in kind,
        )
    if "States" in obj:
        result["states"] = {
            "1": guid,
            **{i: o["GUID"] for i, o in obj["States"].items()},
        }
    if "function SL_display" in obj.get("LuaScript", ""):
        result["script"] = obj["LuaScript"]
    return result


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("table")
    assert cli.main(["build", "--profile", "table", "--out", str(out)]) == 0
    assert cli.main(["verify", "--profile", "table", "--out", str(out)]) == 0
    save = load_save((out / "SL-Table.json").read_bytes())
    xml = ET.fromstring("<root>" + save["XmlUI"] + "</root>")
    return save["LuaScript"], [spec(o) for o in save["ObjectStates"]], xml


class Play:
    def __init__(self, built, color):
        bundle, objects, xml = built
        self.h = LuaHarness(bundle=bundle)
        self.color = color
        self.prefix = "table_" + color + "_"
        self.buttons = {
            node.get("id"): node.get("onClick") for node in xml.iter("Button")
        }
        for obj in objects:
            self.h.stub.add_object(self.h.lua.table_from(obj, recursive=True))
        self.bind()
        self.h.call("onLoad", "")
        self.h.advance(3)

    def bind(self):
        self.g = self.h.lua.globals()
        self.ui = self.g.UI
        self.g.Player[self.color].seated = True

    def click(self, button):
        id_ = self.prefix + button
        self.h.call(self.buttons[id_], self.g.Player[self.color], "-1", id_)
        self.h.advance(64)

    def pick_side(self):
        self.click(f"pick{len(self.g.SL_DATA.engine.rules.characters) + 1}")

    def saved(self):
        return json.loads(self.h.call("onSave"))

    def options(self):
        return [
            f"pick{n}"
            for n in range(1, 7)
            if self.ui.getAttribute(self.prefix + f"row{n}", "active") == "true"
        ]

    def check(self, rec):
        state = rec["snapshot"]["state"]
        data = self.g.SL_DATA
        table, rules = data.table, data.engine.rules
        seat = table.seats[self.color]
        for i, res in rules.resources.items():
            for field, key in (("resources", res.id), ("income", "income." + res.id)):
                guid = seat.counters[key]
                if guid:
                    obj = self.g.getObjectFromGUID(guid)
                    assert int(obj.getGMNotes()) == state[field][i - 1]
                    assert int(obj.getButtons()[1].label) == state[field][i - 1]
        assert (
            int(self.g.getObjectFromGUID(seat.counters[table.diamond]).getGMNotes())
            == state["diamonds"][0]
        )
        board = {}
        for obj in self.g.getObjects().values():
            if obj.memo and obj.memo.startswith("SLT/"):
                key = obj.memo[4:]
                assert key not in board
                board[key] = obj
        for i, card in rules.cards.items():
            if state["discard_pile"][i - 1]:
                obj = board["card@" + card.id]
                assert obj.getGUID() == table.cards[card.id] and not obj.is_face_down
                assert obj.getPosition().x == pytest.approx(table.discard[1])
            if state["tableau"][i - 1]:
                obj = board["card@" + card.id]
                assert obj.getGUID() == table.cards[card.id] and not obj.is_face_down
                group = state["installed"][i - 1]
                if group >= 0:
                    column = next(
                        i
                        for i in range(1, len(table.columns) + 1)
                        if table.columns[i] == data.engine.groups[group + 1]
                    )
                    zone = self.g.getObjectFromGUID(
                        table.roles[f"zone.{self.color.lower()}.tableau{column}"][1]
                    )
                    assert obj.getGUID() in {
                        piece.getGUID() for piece in zone.getObjects().values()
                    }
        cards = self.g.Player[self.color].getHandObjects()
        assert {c.getGUID() for c in cards.values()} == {
            table.cards[card.id]
            for i, card in rules.cards.items()
            if state["hand"][i - 1]
        }
        for i, edge in data.engine.edges.items():
            obj = board.get("road@" + edge)
            assert bool(obj) == state["roads"][i - 1]
            if obj:
                assert obj.getPosition().x == pytest.approx(seat.anchors[edge][1])
        for i, cell in data.engine.cells.items():
            obj = board.get("terrain@" + cell)
            assert bool(obj) == (state["face"][i - 1] >= 0)
            if obj:
                assert obj.getPosition().z == pytest.approx(seat.anchors[cell][3])
                assert obj.getStateId() == 1 + int(state["flipped"][i - 1])
            building = state["buildings"][i - 1]
            if building >= 0:
                kind = rules.buildings[building + 1].id
                candidates = (
                    [board["building@" + cell]]
                    if kind != table.lab_id
                    else [board["lab@" + guid] for guid in seat.labs.values()]
                )
                assert any(
                    abs(o.getPosition().x - seat.anchors[cell][1]) < 0.001
                    and abs(o.getPosition().z - seat.anchors[cell][3]) < 0.001
                    for o in candidates
                )
            if state["rabbits"][i - 1]:
                assert any(
                    abs(board["rabbit@" + guid].getPosition().x - seat.anchors[cell][1])
                    < 0.4
                    and abs(
                        board["rabbit@" + guid].getPosition().z - seat.anchors[cell][3]
                    )
                    < 0.01
                    for guid in seat.rabbits.values()
                )
        for row in data.engine.row_slots.values():
            kind, slot, index = row[1], row[2], row[3]
            if kind != table.lab_id:
                assert ("row@" + kind + "@" + slot in board) != state["row_taken"][
                    index
                ]
        for i, tile in rules.tech_tiles.items():
            obj = board["tech@" + tile.id]
            assert obj.is_face_down == state["flips_used"][i - 1]
            home = table.homes[table.tech_tiles[tile.id]].position
            assert (abs(obj.getPosition().x - home[1]) > 0.1) == bool(
                state["tech_tiles"][i - 1]
            )
        for i, t in rules.tracks.items():
            lane = seat.tracks[t.id]
            if lane:
                assert board["track@" + t.id].getPosition().x == pytest.approx(
                    lane.points[str(state["tracks"][i - 1])][1]
                )
            elif t.id == seat.rail_id:
                for n, field in enumerate(("tracks", "second"), 1):
                    p = board[f"train@{n}"].getPosition()
                    assert any(
                        abs(p.x - q[1]) < 0.001 and abs(p.z - q[3]) < 0.001
                        for q in seat.rail[str(state[field][i - 1])].values()
                    )
        for i, guid in enumerate(("token", "opponent")):
            column = state["tokens"][i]
            if column >= 0:
                assert board[guid].getPosition().x == pytest.approx(
                    seat.support[column + 1][1]
                )
        for i, tile in enumerate(state["support_board"], 1):
            name = rules.support_tiles[tile + 1].id
            obj = board["support@" + name]
            assert obj.getGUID() == table.support_tiles[name]
            assert obj.getPosition().z == pytest.approx(table.support_positions[i][3])
        for key in rec["keys"]:
            if key.startswith("chance_block "):
                _, deck, card = key.split()
                obj = board["reveal@" + card]
                assert (
                    obj.getGUID() == table.decks[deck].cards[card]
                    and not obj.is_face_down
                )
        assert sum(k.startswith("disc@") for k in board) == sum(
            v != -1 for v in state["occupancy"]
        )
        assert sum(k.startswith("support@") for k in board) == len(
            state["support_board"]
        )
        assert board["round"].getPosition().x == pytest.approx(
            table.round_x[state["round"]]
        )
        return board


def test_restore_inflight_scene_and_reject_foreign_seat(built):
    play = Play(built, "Brown")
    play.click("pick1")
    play.pick_side()
    button = play.prefix + "start"
    play.h.call(play.buttons[button], play.g.Player.Brown, "-1", button)
    saved = play.saved()
    play.h.save_load()
    play.bind()
    play.h.advance(64)
    play.check(saved)
    play.g.Player.Red.seated = True
    button = play.prefix + "pick1"
    play.h.call(play.buttons[button], play.g.Player.Red, "-1", button)
    assert play.saved() == saved


@pytest.mark.parametrize("character", [0, 1, 2])
@pytest.mark.parametrize("seed", [11, 23])
def test_solo_play_from_hud(built, character, seed):
    start = time.perf_counter()
    color = ["Brown", "Red", "Green", "Yellow"][(character + (seed == 23)) % 4]
    play = Play(built, color)
    load_ms = (time.perf_counter() - start) * 1000
    play.h.lua.eval("math.randomseed")(seed)
    rng = random.Random(seed)
    play.click(f"pick{character + 1}")
    play.pick_side()
    play.click("start")
    rec = play.saved()
    play.check(rec)
    play.click("auto")
    play.click("all")
    decisions = Counter()
    for step in range(500):
        if rec["snapshot"]["state"]["phase"] == "terminal":
            break
        opts = play.options()
        assert opts
        if (
            rng.random() < 0.35
            and play.ui.getAttribute(play.prefix + "next", "active") == "true"
        ):
            play.click("next")
            opts = play.options()
        key = rng.choice(opts)
        if step == 0:
            play.click(key)
            after = play.saved()
            play.click("undo")
            assert play.saved()["snapshot"] == rec["snapshot"]
            play.click(key)
            assert play.saved()["snapshot"] == after["snapshot"]
        else:
            play.click(key)
        rec = play.saved()
        play.check(rec)
        decisions[rec["snapshot"]["state"]["phase"]] += 1
        if step == 10:
            play.h.save_load()
            play.bind()
            play.h.advance(64)
            assert play.saved() == rec
            play.check(rec)
            play.click("undo")
            assert len(play.saved()["keys"]) < len(rec["keys"])
            rec = play.saved()
        if step == 12 and seed == 23:
            play.click("auto")
            rec = play.saved()
            assert rec["auto"]
    assert rec["snapshot"]["state"]["phase"] == "terminal"
    assert play.ui.getAttribute(play.prefix + "score", "active") == "true"
    assert play.ui.getValue(play.prefix + "score")
    print(
        f"HUD game character={character} seed={seed} clicks={sum(decisions.values())} load_ms={load_ms:.1f}"
    )
