import json
from copy import deepcopy
from math import cos, radians, sin

import numpy as np
import pytest

from sweetlands import paths
from sweetlands.extract.inventory import read_json
from sweetlands.ruleset.stage import effective_dir
from sweetlands.tts import cli
from sweetlands.tts.harness import LuaHarness
from sweetlands.tts.save import iter_objects, load_save
from sweetlands.tts.sldata import build_sldata
from sweetlands.tts.sldata_board import generate_board_map
from sweetlands.tts.state_schema import StateDump

pytestmark = pytest.mark.private


@pytest.fixture(scope="module")
def game():
    root = paths.private_dir()
    save = load_save(paths.private_path("source_save").read_bytes())
    return root, save, build_sldata(root)


def test_mapping_and_topology(game):
    root, save, data = game
    mapping = read_json(root / "tts/board-map.json")
    assert generate_board_map(root, save) == mapping
    guids = {o["GUID"] for _, o in iter_objects(save) if "GUID" in o}
    for field in ("samples", "tokens", "loose", "tech", "support", "other_tech"):
        assert set(mapping[field]) <= guids
    for seat in mapping["seats"].values():
        for field in (
            "map",
            "personal",
            "character_zone",
            "progress_guid",
            "support_marker",
        ):
            assert seat[field] in guids
        assert {*seat["trains"], *seat["columns"], *seat["markers"].values()} <= guids
        assert all(s["guid"] in guids for s in seat["supplies"])
    assert {mapping["support_board"], mapping["disc_bag"], mapping["main"]} <= guids
    expected = read_json(root / "inventory/role-rules.json")["geometry"]["expected"]
    original = read_json(root / "inventory/geometry.json")["maps"]
    for guid, graph in data["board"]["graphs"].items():
        snaps = original[guid]["snap_to_id"]
        for group, field in (("hex", "hexes"), ("edge", "edges")):
            expected_ids = {k for k in snaps.values() if k.startswith(group + ":")}
            actual = {k for k in graph["points"][group] if k.startswith(group + ":")}
            assert actual == expected_ids and len(actual) == expected[field]
        assert set(graph["points"]["vertex"]) == set(original[guid]["vertices"])
        for capital in mapping["capitals"]:
            assert (
                graph["hexes"][capital]["edges"]
                and graph["hexes"][capital]["neighbors"]
            )
    rules = read_json(effective_dir(root) / "terrain_types.json")
    assert {s["id"] for s in mapping["samples"].values() if s["kind"] == "terrain"} == {
        r["id"] for r in rules
    }


def inverse_transform(transform):
    x, y, z = (radians(transform["rot" + k]) for k in "XYZ")
    mx = np.array([[1, 0, 0], [0, cos(x), -sin(x)], [0, sin(x), cos(x)]])
    my = np.array([[cos(y), 0, sin(y)], [0, 1, 0], [-sin(y), 0, cos(y)]])
    mz = np.array([[cos(z), -sin(z), 0], [sin(z), cos(z), 0], [0, 0, 1]])
    scale = np.diag([transform["scale" + k] for k in "XYZ"])
    return np.linalg.inv(my @ mx @ mz @ scale)


def initial_state(save, data):
    h = LuaHarness(data)
    objects = save["ObjectStates"]
    positions = {
        o["GUID"]: np.array([o["Transform"]["pos" + k] for k in "XYZ"]) for o in objects
    }
    h.lua.globals().SL_live = h.lua.table()
    for index, o in enumerate(objects, 1):
        guid = o["GUID"]
        pos = positions[guid].tolist()
        obj = h.add_object(
            guid,
            notes=o["GMNotes"],
            tags=o.get("Tags", []),
            position=dict(zip("xyz", pos)),
        )
        h.lua.globals().SL_live[index] = obj
        obj.getStateId = lambda: 1
        obj.getCustomObject = lambda o=o: h.lua.table_from(
            {
                "image": o.get("CustomImage", {}).get("ImageURL"),
                "mesh": o.get("CustomMesh", {}).get("MeshURL"),
            }
        )
    h.lua.execute("getObjects = function() return SL_live end")
    for seat in data["board"]["seats"].values():
        guid = seat["map"]
        o = next(o for o in objects if o["GUID"] == guid)
        transform = inverse_transform(o["Transform"])

        def local_position(p, matrix=transform, origin=positions[guid]):
            local = matrix @ (np.array([p.x, p.y, p.z]) - origin)
            return h.lua.table_from(dict(zip("xyz", local.tolist())))

        h.call("getObjectFromGUID", guid).positionToLocal = local_position
    return StateDump.model_validate_json(h.call("SL_dumpState", None))


def test_initial_save_reading(game):
    _, save, data = game
    dump = initial_state(save, data)
    assert set(dump.board) == set(data["board"]["seats"])
    counts = {}
    for color, board in dump.board.items():
        assert not board.warnings
        counts[color] = [
            sum(h.terrain is not None for h in board.hexes),
            sum(h.building is not None for h in board.hexes),
            sum(h.rabbit is True for h in board.hexes),
            len(board.roads),
        ]
        assert not any(counts[color])
    print("Initial board occupancy", json.dumps(counts, sort_keys=True))


def test_source_prototypes_in_board_space(game):
    _, source, data = game
    save = deepcopy(source)
    mapping = data["board"]
    color, seat = next(iter(mapping["seats"].items()))
    graph = mapping["graphs"][seat["map"]]
    templates = {o["GUID"]: o for _, o in iter_objects(source) if "GUID" in o}
    transform = templates[seat["map"]]["Transform"]
    basis = np.linalg.inv(inverse_transform(transform))
    origin = np.array([transform["pos" + k] for k in "XYZ"])
    target = next(k for k, cell in graph["hexes"].items() if not cell.get("capital"))
    edge = graph["hexes"][target]["edges"][0]
    for serial, kind in enumerate(("terrain", "road", "rabbit", "building")):
        guid = next(g for g, s in mapping["samples"].items() if s["kind"] == kind)
        obj = deepcopy(templates[guid])
        obj["GUID"] = f"ace{serial:03d}"
        point = (
            graph["points"]["edge"][edge]
            if kind == "road"
            else graph["points"]["hex"][target]
        )
        world = origin + basis @ [point[0], 0.25, point[1]]
        obj["Transform"].update(
            {"pos" + k: float(n) for k, n in zip("XYZ", world, strict=True)}
        )
        save["ObjectStates"].append(obj)
    dump = initial_state(save, data)
    board = dump.board[color]
    cell = next(h for h in board.hexes if h.id == target)
    assert cell.terrain and cell.building and cell.rabbit and not cell.flipped
    assert [r.id for r in board.roads] == [edge]
    assert not board.warnings


def test_automation_build_verify(tmp_path):
    argv = ["--out", str(tmp_path)]
    assert cli.main(["build", *argv, "--name", "board-test"]) == 0
    assert cli.main(["verify", *argv]) == 0


def test_city_overflow_uses_effective_table(game):
    _, _, data = game
    cfg = data["board"]
    selector = next(
        s["id"] for s in cfg["selectors"] if s["metric"] == "city_components"
    )
    rule = next(
        r
        for r in cfg["passing"]
        if r["effect"].get("cond", {}).get("left") == {"count": selector}
    )
    thresholds = {}
    effect = rule["effect"]
    while effect.get("op") == "if" and effect["cond"]["cmp"] == "eq":
        thresholds[effect["cond"]["right"]] = effect["then"]
        effect = effect.get("else", {})
    maximum = max(thresholds)
    expected = thresholds[maximum]
    graph = {"hexes": {}}
    snapshot = {"hexes": [], "roads": []}
    for i in range(maximum + 1):
        group = [f"toy-{i}-{j}" for j in range(cfg["city_kinds"])]
        for j, key in enumerate(group):
            snapshot["hexes"].append({"id": key, "building": str(j)})
            graph["hexes"][key] = {"neighbors": [k for k in group if k != key]}
    h = LuaHarness(data)
    calculate = h.lua.eval('sl_require("shell.passing").calculate')
    rows = calculate(
        h.lua.table_from(snapshot, recursive=True),
        h.lua.table_from(graph, recursive=True),
        h.lua.table_from({"owned": {}}, recursive=True),
        h.lua.globals().SL_DATA.board,
        h.lua.globals().SL_DATA.score_counters,
    )
    row = next(r for r in rows.values() if r.id == rule["id"])
    assert not row.manual
    assert (
        row.deltas["points." + data["score_counters"][expected["kind"]]]
        == expected["q"]
    )
