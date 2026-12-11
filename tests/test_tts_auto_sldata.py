import json
import shutil
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from sweetlands import paths
from sweetlands.tts import cli
from sweetlands.tts.bundle import build_bundle
from sweetlands.tts.harness import LuaHarness
from sweetlands.tts.save import (
    dump_save,
    iter_objects,
    load_save,
    script_sha256,
    sha256,
)
from sweetlands.tts.sldata import build_sldata, generate_hooks, hud_xml
from sweetlands.tts.state_schema import StateDump


def toy(root):
    shutil.copytree(Path(__file__).parent / "fixtures/ruleset_toy", root / "ruleset")
    roles = {
        "counter.blue.r1": ["abc101"],
        "income.blue.r1": ["abc102"],
        "points.blue.zz": ["abc103"],
        "counter.blue.zz": ["abc104"],
    }
    scripts = [
        "function choose_a() end\nfunction choose_b() end",
        "function choose_c() end\nfunction choose_d() end",
    ]
    objects = [{"GUID": f"abc10{i + 5}", "LuaScript": s} for i, s in enumerate(scripts)]
    save = {
        "ObjectStates": [{"States": {"2": objects[1]}, **objects[0]}],
        "XmlUI": '<Text id="old" />',
        "LuaScript": "",
    }
    original = dump_save(save)
    (root / "source.json").write_bytes(original)
    (root / "config.toml").write_text(
        '[paths]\nsource_save = "source.json"\ntts_saves_out = "output"\n'
        f'source_save_sha256 = "{sha256(original)}"\n',
        encoding="utf-8",
    )
    bindings = [
        {"choose_a": ["s1", "base"], "choose_b": ["s2", "a"]},
        {"choose_c": ["s2", "b"], "choose_d": ["s3", "a"]},
    ]
    mapping = {
        "capture": "paid",
        "diamond": "zz",
        "score_counters": {"p1": "zz"},
        "round_x": [12.5, 13],
        "round_tolerance": 0.05,
        "objects": [
            {
                "guid": o["GUID"],
                "script_sha256": script_sha256(o["LuaScript"]),
                "bindings": b,
            }
            for o, b in zip(objects, bindings, strict=True)
        ],
    }
    for name, document in (
        ("inventory/roles.json", roles),
        ("tts/action-map.json", mapping),
    ):
        path = root / name
        path.parent.mkdir()
        path.write_bytes(dump_save(document))
    return save


def test_sldata_and_default_pipeline(tmp_path, monkeypatch):
    save = toy(tmp_path)
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path))
    data = build_sldata(tmp_path)
    roles = data["roles"]
    assert roles["counter.blue.r1"] == ["abc101"]
    assert roles["counters"]["Blue"] == {
        "r1": "abc101",
        "income.r1": "abc102",
        "points.zz": "abc103",
        "zz": "abc104",
    }
    assert data["events"]["board.s2.b"] == {"space": "s2", "slot": "b"}
    assert data["spaces"]["s2"]["slots"]["b"]["cost"][0]["op"] == "pay"
    bundle = build_bundle(data, {})
    path = tmp_path / "ruleset/spaces.json"
    rows = json.loads(path.read_bytes())
    path.write_bytes(dump_save(list(reversed(rows))))
    assert build_bundle(build_sldata(tmp_path), {}) == bundle
    ui = ET.fromstring("<root>" + hud_xml(data) + "</root>")
    assert [p.get("visibility") for p in ui] == ["Blue"]
    ids = [e.attrib["id"] for e in ui.iter() if "id" in e.attrib]
    assert all(i.startswith("sl_") for i in ids) and len(ids) == len(set(ids))
    assert cli.main(["hooks", "generate"]) == 0
    assert cli.main(["build"]) == cli.main(["verify"]) == 0
    out = tmp_path / "output"
    manifest = load_save((out / cli.MANIFEST).read_bytes())
    output = load_save((out / cli.SAVE).read_bytes())
    assert output["XmlUI"] == save["XmlUI"] + hud_xml(data)
    dump = StateDump.model_validate_json(
        LuaHarness(bundle=output["LuaScript"]).call("SL_dumpState", "Blue")
    )
    assert (
        dump.build_id == manifest["build_id"]
        and dump.ruleset_hash == data["ruleset_hash"]
    )
    assert "pending" in dump.sections_present and len(manifest["modified"]) == 2
    save["ObjectStates"][0]["States"]["2"]["LuaScript"] += "\n"
    with pytest.raises(ValueError, match="matched 0"):
        generate_hooks(save, tmp_path, data)


@pytest.mark.private
def test_private_roles_hooks_build_verify(tmp_path, monkeypatch):
    root = paths.private_dir()
    source_file = paths.private_path("source_save")
    source = source_file.read_bytes()
    save = load_save(source)
    data = build_sldata(root)
    guids = {obj.get("GUID") for _, obj in iter_objects(save)}
    assert all(
        set(ids) <= guids for key, ids in data["roles"].items() if key != "counters"
    )
    for part in ("inventory/roles.json", "tts/action-map.json"):
        path = tmp_path / part
        path.parent.mkdir()
        shutil.copyfile(root / part, path)
    shutil.copytree(root / "ruleset", tmp_path / "ruleset")
    (tmp_path / "config.toml").write_text(
        f'[paths]\nsource_save = "{source_file.as_posix()}"\ntts_saves_out = "output"\n'
        f'source_save_sha256 = "{paths.private_config()["paths"]["source_save_sha256"]}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path))
    assert cli.main(["hooks", "generate"]) == 0
    hooks = json.loads((tmp_path / "tts/hooks.json").read_bytes())
    assert {event for h in hooks for event in h["wrap"].values()} == data[
        "events"
    ].keys()
    assert cli.main(["build"]) == cli.main(["verify"]) == 0
    manifest = load_save((tmp_path / "output" / cli.MANIFEST).read_bytes())
    assert any("/States/" in obj["path"] for obj in manifest["modified"])
    assert sum(len(obj["functions"]) for obj in manifest["modified"]) == len(
        data["events"]
    )
