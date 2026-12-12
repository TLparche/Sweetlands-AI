import json
from xml.etree import ElementTree as ET

import pytest
from test_tts_auto_sldata import toy

from sweetlands.tts import cli
from sweetlands.tts.harness import LuaHarness
from sweetlands.tts.save import dump_save, sha256


@pytest.mark.parametrize("existing", [False, True])
def test_asset_append_build_verify_and_original_prefix(tmp_path, monkeypatch, existing):
    source = toy(tmp_path)
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path))
    old_hash = sha256(dump_save(source))
    if existing:
        source["CustomUIAssets"] = [{"Name": "old", "URL": "old-image", "metadata": 7}]
    source["ObjectStates"][0]["CustomImage"] = {"ImageURL": "tile-image"}
    raw = dump_save(source)
    (tmp_path / "source.json").write_bytes(raw)
    cfg = tmp_path / "config.toml"
    cfg.write_text(cfg.read_text().replace(old_hash, sha256(raw)))
    profile = tmp_path / "tts/hud.json"
    profile.write_bytes(
        dump_save(
            {"icons": {"tile": {"guid": "abc105", "path": ["CustomImage", "ImageURL"]}}}
        )
    )
    out = tmp_path / "output"
    for face in ("down", "up", "keep"):
        args = ["build"] if face == "down" else ["build", "--discard-face", face]
        assert cli.main(args) == cli.main(["verify"]) == 0
        save = json.loads((out / cli.SAVE).read_bytes())
        assert save["CustomUIAssets"] == source.get("CustomUIAssets", []) + [
            {"Name": "sl_icon_tile", "URL": "tile-image", "Type": 0}
        ]
        xml = ET.fromstring("<root>" + save["XmlUI"] + "</root>")
        assert xml.find(".//Image").get("image") == "sl_icon_tile"
        lua = LuaHarness(bundle=save["LuaScript"]).lua
        assert lua.globals().SL_DATA.discard_face == face
        assert lua.globals().SL_DATA.hud_icons.tile == "sl_icon_tile"
    if existing:
        save["CustomUIAssets"][0]["metadata"] = 8
    else:
        save["CustomUIAssets"].append({"Name": "unplanned", "URL": "extra"})
    (out / cli.SAVE).write_bytes(dump_save(save))
    assert cli.main(["verify"]) == 1
