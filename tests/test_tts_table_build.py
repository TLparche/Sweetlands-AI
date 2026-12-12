import json

import pytest

from sweetlands.tts import table_build
from sweetlands.tts.save import dump_save, iter_objects, load_save, sha256


@pytest.fixture
def build_inputs(monkeypatch, tmp_path):
    source = dump_save(
        {
            "LuaScript": "original",
            "XmlUI": "old-ui",
            "ObjectStates": [
                {
                    "GUID": "one",
                    "LuaScript": "original viewer",
                    "XmlUI": "view",
                    "States": {
                        "2": {
                            "GUID": "two",
                            "LuaScript": "old controls",
                            "LuaScriptState": "old",
                        }
                    },
                },
                {"GUID": "three", "LuaScript": "manual", "XmlUI": "old-ui"},
            ],
        }
    )
    policy = {
        "version": 1,
        "layout": {},
        "objects": {
            path: {"guid": obj["GUID"], "mode": mode, "reason": "fixture"}
            for (path, obj), mode in zip(
                iter_objects(load_save(source)),
                ("keep", "strip", "replace"),
                strict=True,
            )
        },
    }
    monkeypatch.setattr(
        table_build,
        "table_data",
        lambda *args: ({"table": {"icons": {}, "seats": {}}}, []),
    )
    return source, sha256(source), tmp_path, policy


def test_repeat_build_and_policy(build_inputs):
    source, digest, root, policy = build_inputs
    raw, manifest = table_build.build_table(*build_inputs)
    after = json.loads(raw)
    assert not after["LuaScript"].startswith("original") and after["XmlUI"] == ""
    assert manifest["counts"] == {"keep": 1, "strip": 1, "replace": 1}
    table_build.verify_table(source, raw, manifest, digest, root, policy)
    for _, obj in iter_objects(after):
        script = obj["LuaScript"]
        obj["LuaScript"] = "changed"
        with pytest.raises(ValueError, match="policy violation"):
            table_build.verify_table(
                source, dump_save(after), manifest, digest, root, policy
            )
        obj["LuaScript"] = script
    with pytest.raises(ValueError, match="SHA-256"):
        table_build.build_table(source + b" ", digest, root, policy)
    del policy["objects"]["/ObjectStates/0/States/2"]
    with pytest.raises(ValueError, match="cover every object"):
        table_build.build_table(*build_inputs)
