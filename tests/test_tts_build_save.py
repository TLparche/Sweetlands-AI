import json
import subprocess
import sys
from pathlib import Path

import pytest
from lupa.lua52 import LuaRuntime

from sweetlands import paths
from sweetlands.tts import cli
from sweetlands.tts.build import build, global_functions
from sweetlands.tts.save import (
    dump_save,
    iter_objects,
    load_save,
    script_sha256,
    sha256,
)
from sweetlands.tts.verify import verify

ORIGINAL = (
    "-- 가상 입력\r\nlocal function hidden() end\r\n"
    "function activate(obj, color, alt)\r\n"
    "    if color != nil then return color, alt end\r\nend\r\n"
    "other = function(...) return ... end"
)


@pytest.fixture
def example():
    leaf = {"GUID": "cafe00", "Name": "Block", "LuaScript": ORIGINAL}
    nested = {"GUID": "cafe01", "Name": "Bag", "ContainedObjects": [leaf]}
    state = {"GUID": "cafe02", "ChildObjects": [nested]}
    root = {
        "GUID": "cafe03",
        "States": {"a~/b": state},
        "ContainedObjects": [leaf.copy()],
    }
    source = dump_save(
        {
            "SaveName": "시작",
            "EpochTime": 6,
            "Date": "fixture",
            "LuaScript": "-- 시작\r\nif a != b then print(a) end",
            "XmlUI": "<Panel/>",
            "ObjectStates": [root],
        }
    )
    hook = {
        "match": {"script_sha256": script_sha256(ORIGINAL), "guid": "cafe00"},
        "expect_count": 2,
        "wrap": {"activate": 'sample."가"\n'},
        "capture": ["flag", "label", "counter", "missing", "opaque"],
    }
    inputs = {
        "expected_sha256": sha256(source),
        "global_appendix": "local added = '눈'\r\n",
        "xml_appendix": "\r\n<Text/>",
        "hooks": [hook],
        "save_name": "사본",
        "build_info": {},
    }
    return source, inputs


def test_paths_prefixes_and_rebuild(example):
    source, inputs = example
    before = load_save(source)
    assert load_save(dump_save(before)) == before
    assert list(load_save(dump_save(before))) == list(before)
    output, manifest = build(source, **inputs)
    after = load_save(output)
    assert after["LuaScript"] == before["LuaScript"] + "\n" + inputs["global_appendix"]
    assert after["XmlUI"] == before["XmlUI"] + inputs["xml_appendix"]
    assert after["SaveName"] == inputs["save_name"]
    assert after["Date"] == before["Date"] and after["EpochTime"] == before["EpochTime"]
    assert list(dict(iter_objects(before))) == [
        "/ObjectStates/0",
        "/ObjectStates/0/ContainedObjects/0",
        "/ObjectStates/0/States/a~0~1b",
        "/ObjectStates/0/States/a~0~1b/ChildObjects/0",
        "/ObjectStates/0/States/a~0~1b/ChildObjects/0/ContainedObjects/0",
    ]
    assert len(manifest["modified"]) == 2
    for change in manifest["modified"]:
        assert change["functions"] == ["activate"]
        assert dict(iter_objects(after))[change["path"]]["LuaScript"].startswith(
            ORIGINAL + "\n"
        )
    assert (output, manifest) == build(source, **inputs)
    assert verify(source, output, manifest, **inputs) == manifest
    assert (
        build(source, **(inputs | {"build_info": {"version": "next"}}))[1]["build_id"]
        != manifest["build_id"]
    )
    assert len(manifest["build_id"]) == 12


@pytest.mark.parametrize(
    "part", ["global", "xml", "object", "untouched", "field", "duplicate", "type"]
)
def test_diff_rejects_edits_with_updated_hash(example, part):
    source, inputs = example
    output, manifest = build(source, **inputs)
    saved = load_save(output)
    obj = saved["ObjectStates"][0]
    if part == "global":
        saved["LuaScript"] = "x" + saved["LuaScript"]
    elif part == "xml":
        saved["XmlUI"] = "<Button/>"
    elif part == "object":
        obj["ContainedObjects"][0]["LuaScript"] = "x"
    elif part == "untouched":
        obj["LuaScript"] = "unexpected"
    elif part == "field":
        del saved["Date"]
    elif part == "duplicate":
        saved["ObjectStates"].append(obj)
    else:
        saved["EpochTime"] = 6.0
    output = dump_save(saved)
    manifest["output_sha256"] = sha256(output)
    with pytest.raises(ValueError, match="at /"):
        verify(source, output, manifest, **inputs)


def test_source_pin_and_manifest(example):
    source, inputs = example
    output, manifest = build(source, **inputs)
    for operation, args in [(build, (source,)), (verify, (source, output, manifest))]:
        with pytest.raises(ValueError, match="source SHA-256"):
            operation(*args, **(inputs | {"expected_sha256": "0" * 64}))
    for key in manifest:
        with pytest.raises(ValueError, match="manifest"):
            verify(
                source,
                output,
                manifest | {key: None if manifest[key] is not None else "x"},
                **inputs,
            )
    with pytest.raises(ValueError, match="output differs"):
        verify(source, output + b" ", manifest, **inputs)


def test_global_declaration_detection():
    script = """
    -- function fake1() end
    --[==[ function fake2() end ]==]
    msg = "function fake3()"
    text = [=[fake4 = function()]=]
    local function private_name() end
    local one, alias
    alias = function() end
    for temp in pairs({}) do temp = function() end end
    first, second = function() end, false
    obj.field = function() end
    function obj:method() end
    tab = {entry = function() end}
    function available()
        function nested() end
    end
    available_too = function() end"""
    assert global_functions(script) == {"available", "available_too"}


def test_hook_schema_and_counts(example):
    source, inputs = example
    (hook,) = inputs["hooks"]
    for invalid in [
        hook | {"expect_count": 1},
        hook | {"expect_count": True},
        hook | {"match": hook["match"] | {"guid": "absent"}},
        hook | {"match": {"script_sha256": "bad"}},
        hook | {"wrap": {"hidden": "e"}},
        hook | {"wrap": {"other();": "e"}},
        hook | {"capture": ["end"]},
        hook | {"capture": "one"},
        hook | {"wrap": {}},
        hook | {"typo": True},
    ]:
        with pytest.raises(ValueError):
            build(source, **(inputs | {"hooks": [invalid]}))
    unspecified = {k: v for k, v in hook.items() if k != "expect_count"}
    assert len(build(source, **(inputs | {"hooks": [unspecified]}))[1]["modified"]) == 2
    unspecified["match"] = {"script_sha256": "0" * 64}
    with pytest.raises(ValueError, match="at least one"):
        build(source, **(inputs | {"hooks": [unspecified]}))


def test_overlapping_events_capture_and_varargs(example):
    source, inputs = example
    (hook,) = inputs["hooks"]
    event = hook["wrap"]["activate"]
    inputs["hooks"].append(hook | {"wrap": {"activate": "second", "other": "third"}})
    output, manifest = build(source, **inputs)
    verify(source, output, manifest, **inputs)
    assert manifest["modified"][0]["functions"] == ["activate", "other"]
    wrapped = next(
        o["LuaScript"] for _, o in iter_objects(load_save(output)) if o.get("LuaScript")
    )
    lua = LuaRuntime()
    lua.execute("""
        records = {}
        self = {getGUID=function() return "test-guid" end}
        Global = {call=function(k, p)
            assert(k == "SL_hook")
            records[#records+1] = p
            if p.event == blocked then return false end
            if p.phase == "post" and failpost then error("post") end
            return 0
        end}
        ran = 0
        function activate(...)
            ran = ran + 1
            flag, label, counter, opaque = false, "ok", 0, {}
            return ...
        end
        function other() error("original failure") end
    """)
    lua.execute(wrapped[len(ORIGINAL) :])
    lua.execute("""
        blocked = "second"
        assert(table.pack(activate(self, "Blue", true)).n == 0 and ran == 0)
        blocked, failpost, records = nil, true, {}
        local result = table.pack(activate(self, "Blue", true, nil, 0, nil))
        assert(ran == 1 and result.n == 6 and result[1] == self and result[5] == 0)
        assert(result[2] == "Blue" and result[3] == true and result[4] == nil and result[6] == nil)
        assert(#records == 4 and records[1].globals == nil)
        local post = records[3]
        assert(post.phase == "post" and post.guid == "test-guid" and post.alt == true)
        assert(post.globals.flag == false and post.globals.label == "ok" and post.globals.counter == 0)
        assert(post.globals.opaque == nil and post.globals.missing == nil)
        local ok, message = pcall(other)
        assert(not ok and string.find(message, "original failure"))
        records = {}
        activate(self, {}, {})
        assert(records[1].color == nil and records[1].alt == nil)
    """)
    assert lua.globals().records[1].event == event


def test_appendix_compilation_and_absent_xml(example):
    source, inputs = example
    saved = load_save(source)
    del saved["XmlUI"]
    source = dump_save(saved)
    inputs.update(
        expected_sha256=sha256(source),
        global_appendix="function broken(",
        xml_appendix=None,
    )
    output, manifest = build(source, **inputs)
    assert "XmlUI" not in load_save(output)
    with pytest.raises(ValueError, match="Lua verification failed at /LuaScript"):
        verify(source, output, manifest, **inputs)


def test_cli_round_trip(tmp_path, monkeypatch, capsys, example):
    source, inputs = example
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path))
    (tmp_path / "config.toml").write_text(
        '[paths]\nsource_save = "original.json"\ntts_saves_out = "default"\n'
        f'source_save_sha256 = "{sha256(source)}"\n',
        encoding="utf-8",
    )
    (tmp_path / "original.json").write_bytes(source)
    (tmp_path / "original.png").write_bytes(b"thumbnail fixture")
    (tmp_path / "tts").mkdir()
    default_hooks = tmp_path / "tts" / "hooks.json"
    default_hooks.write_bytes(dump_save(inputs["hooks"]))
    installed = Path(sys.executable).parent / (
        "sl-tts.exe" if sys.platform == "win32" else "sl-tts"
    )
    result = subprocess.run([installed, "build", "--hello"], capture_output=True, check=True)
    assert b"modified=2" in result.stdout
    assert cli.main(["verify"]) == 0
    manifest = load_save((tmp_path / "default" / cli.MANIFEST).read_bytes())
    cooked = load_save((tmp_path / "default" / cli.SAVE).read_bytes())
    lua = LuaRuntime()
    lua.execute("""
        broadcastToAll = function(s) assert(old_value == "saved"); message = s end
        print = function(s) log = s end
        onLoad = function(v) old_value = v; return nil, v, nil end
    """)
    lua.execute(cooked["LuaScript"][len(load_save(source)["LuaScript"]) :])
    lua.execute(
        'local result = table.pack(onLoad("saved")); assert(result.n == 3 and result[2] == "saved");'
        'assert(SL_hook({phase="pre", event="x", color="Blue"}))'
    )
    assert lua.globals().message == f"[SL] build {manifest['build_id']} loaded"
    assert (
        lua.globals().old_value == "saved"
        and lua.globals().log == "[SL] hook pre x Blue"
    )
    capsys.readouterr()
    assert cli.main(["inspect", "--scripts", "--guid", "cafe00"]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(rows) == 2
    assert (
        rows[0]["length"] == len(ORIGINAL)
        and rows[0]["script_sha256"] == script_sha256(ORIGINAL)[:12]
    )
    assert rows[0]["type"] == "Block" and rows[0]["xml"] is False

    other = tmp_path / "custom dir"
    bundle = tmp_path / "bundle.lua"
    xml = tmp_path / "ui.xml"
    hooks = tmp_path / "custom.json"
    bundle.write_bytes(b'local marker = "@BUILD_ID@"\r\n')
    xml.write_bytes(b"\r\n<Text/>")
    hooks.write_bytes(b"[]")
    args = [
        "build",
        "--out",
        str(other),
        "--name",
        "편집",
        "--bundle",
        str(bundle),
        "--xml",
        str(xml),
        "--hooks",
        str(hooks),
    ]
    assert cli.main(args) == 0
    saved = (other / cli.SAVE).read_bytes()
    assert load_save(saved)["LuaScript"].endswith(bundle.read_bytes().decode())
    assert load_save(saved)["XmlUI"].endswith(xml.read_bytes().decode())
    assert (other / cli.THUMBNAIL).read_bytes() == b"thumbnail fixture"
    assert cli.main(["verify", "--out", str(other)]) == 0
    assert cli.main(args) == 0 and (other / cli.SAVE).read_bytes() == saved
    bundle.write_bytes(b"local changed = true")
    assert cli.main(["verify", "--out", str(other)]) == 1
    assert (tmp_path / "original.json").read_bytes() == source


def test_interrupted_publish_can_be_retried(tmp_path, monkeypatch):
    original = {cli.SAVE: b"first", cli.MANIFEST: b"first manifest"}
    updated = {
        cli.SAVE: b"second",
        cli.THUMBNAIL: b"image",
        cli.MANIFEST: b"second manifest",
    }
    cli.publish(tmp_path, original)
    with cli.publish_lock(tmp_path), pytest.raises(OSError):
        cli.publish(tmp_path, updated)
    replace = Path.replace

    def deny_manifest(path, destination):
        if path.name == cli.MANIFEST:
            raise PermissionError("fixture lock")
        return replace(path, destination)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", deny_manifest)
        with pytest.raises(PermissionError):
            cli.publish(tmp_path, updated)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == original
    cli.publish(tmp_path, updated)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == updated


@pytest.mark.private
def test_private_save_build_and_verify():
    source = paths.private_path("source_save").read_bytes()
    inputs, _ = cli.read_inputs(paths.private_path("tts_saves_out"), {"mode": "hello"})
    assert inputs["hooks"] and inputs["build_info"]["builtin_hello"]
    output, manifest = build(source, **inputs)
    assert manifest["modified"]
    assert verify(source, output, manifest, **inputs) == manifest
