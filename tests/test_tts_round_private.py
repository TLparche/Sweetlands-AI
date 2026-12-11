import json
import math

import pytest

from sweetlands import paths
from sweetlands.ruleset import load_ruleset
from sweetlands.ruleset.stage import effective_dir
from sweetlands.tts import cli
from sweetlands.tts.save import dump_save, iter_objects, load_save
from sweetlands.tts.sldata import build_sldata, generate_hooks
from sweetlands.tts.sldata_round import generate_track_map


@pytest.mark.private
def test_effective_round_bundle_physical_references_and_verify(tmp_path):
    root = paths.private_dir()
    rules = load_ruleset(effective_dir(root))
    save = load_save(paths.private_path("source_save").read_bytes())
    objects = {o.get("GUID"): o for _, o in iter_objects(save)}
    data = build_sldata(root)
    config = data["round_tools"]
    mapping = json.loads((root / "tts/track-map.json").read_bytes())
    assert mapping == config["map"] == generate_track_map(save, root, rules)
    assert (
        config["owners"]
        and config["sources"]
        and config["decks"]
        and mapping["markers"]
    )
    assert config["thresholds"] == sorted(rules.rounds.solo_thresholds_exclusive)
    for guid, marker in mapping["markers"].items():
        board = objects[marker["board"]]
        snaps = board["AttachedSnapPoints"]
        track = config["tracks"][marker["track"]]
        indices = mapping["lanes"][marker["track"]]
        assert guid in objects and set(indices.values()) == {
            l["position"] for l in track["levels"]
        }
        assert all(int(i) >= 1 and "Position" in snaps[int(i) - 1] for i in indices)
        origin, piece = board["Transform"], objects[guid]["Transform"]
        angle = math.radians(origin["rotY"])
        dx, dz = piece["posX"] - origin["posX"], piece["posZ"] - origin["posZ"]
        x = (dx * math.cos(angle) - dz * math.sin(angle)) / origin["scaleX"]
        z = (dz * math.cos(angle) + dx * math.sin(angle)) / origin["scaleZ"]
        distance, nearest = min(
            (math.hypot(x - snap["Position"]["x"], z - snap["Position"]["z"]), i)
            for i, snap in enumerate(snaps, 1)
        )
        assert distance < mapping["radius"] and indices[str(nearest)] == 0
    hooks = generate_hooks(save, root, data)
    assert set(config["owners"]) == {
        hook["match"]["guid"]
        for hook in hooks
        if "round.income" in hook["wrap"].values()
    }
    hook_file = tmp_path / "hooks.json"
    out = tmp_path / "out"
    hook_file.write_bytes(dump_save([h for h in hooks if h not in config["hooks"]]))
    assert cli.main(["build", "--out", str(out), "--hooks", str(hook_file)]) == 1
    assert not out.exists()
    hook_file.write_bytes(dump_save(hooks))
    assert cli.main(["build", "--out", str(out), "--hooks", str(hook_file)]) == 0
    assert cli.main(["verify", "--out", str(out)]) == 0
