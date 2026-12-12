from lupa.lua52 import LuaError, LuaRuntime

from .build import build
from .save import child_path, iter_objects, load_save, sha256


def check_structure(before, after, appendable, path=""):
    if path == "/SaveName":
        if not isinstance(after, str):
            raise ValueError("invalid SaveName")
    elif path in appendable:
        if path == "/CustomUIAssets":
            if not isinstance(after, list) or after[: len(before)] != before:
                raise ValueError(f"original assets changed at {path}")
        elif not isinstance(after, str) or not after.startswith(before):
            raise ValueError(f"original prefix changed at {path}")
    elif type(before) is not type(after):
        raise ValueError(f"type changed at {path}")
    elif isinstance(before, dict):
        for key in before.keys() | after.keys():
            child = child_path(path, key)
            if key not in after:
                raise ValueError(f"missing field at {child}")
            if key not in before and child not in appendable and child != "/SaveName":
                raise ValueError(f"unexpected field at {child}")
            default = [] if child == "/CustomUIAssets" else ""
            check_structure(before.get(key, default), after[key], appendable, child)
    elif isinstance(before, list):
        if len(before) != len(after):
            raise ValueError(f"array length changed at {path}")
        for index, (left, right) in enumerate(zip(before, after, strict=True)):
            check_structure(left, right, appendable, child_path(path, index))
    elif before != after:
        raise ValueError(f"value changed at {path}")


PROBE = """function(appendix, names)
    local env = setmetatable({}, {__index=_G})
    env._G = env
    env.self = {getGUID=function() return "probe" end}
    local calls = 0
    local function original(...)
        calls = calls + 1
        assert(select('#', ...) == 4)
        local obj, color, alt, tail = ...
        assert(obj == env.self and color == "Blue" and alt == false and tail == nil)
        return nil, "result", nil, false, nil
    end
    for _, name in ipairs(names) do env[name] = original end
    assert(load(appendix, "wrapper", "t", env))()
    for _, name in ipairs(names) do
        local function invoke()
            return table.pack(env[name](env.self, "Blue", false, nil))
        end
        local phases = {}
        local function record(method, payload)
            assert(method == "SL_hook" and payload.guid == "probe")
            assert(type(payload.event) == "string")
            assert(payload.color == "Blue" and payload.alt == false)
            phases[#phases+1] = payload.phase
        end
        env.Global = {call=function(method, payload)
            record(method, payload)
            return false
        end}
        calls = 0
        assert(invoke().n == 0 and calls == 0 and #phases == 1 and phases[1] == "pre")
        local function expect_original()
            local before = calls
            local result = invoke()
            assert(calls == before + 1 and result.n == 5)
            assert(result[1] == nil and result[2] == "result" and result[3] == nil)
            assert(result[4] == false and result[5] == nil)
        end
        phases = {}
        env.Global.call = record
        expect_original()
        assert(phases[1] == "pre" and phases[#phases] == "post")
        env.Global.call = function() error("unavailable") end
        expect_original()
        env.Global.call = nil
        expect_original()
    end
end"""


def verify(source: bytes, output: bytes, manifest: dict, **inputs):
    if sha256(source) != inputs["expected_sha256"]:
        raise ValueError("source SHA-256 mismatch")
    before, after = load_save(source), load_save(output)
    rebuilt, expected = build(source, **inputs)
    if manifest.get("modified") != expected["modified"]:
        raise ValueError("manifest object list differs from hook matches")
    appendable = {"/LuaScript"}
    if inputs.get("ui_assets"):
        appendable.add("/CustomUIAssets")
    if inputs["xml_appendix"] is not None:
        appendable.add("/XmlUI")
    appendable.update(item["path"] + "/LuaScript" for item in expected["modified"])
    check_structure(before, after, appendable)
    for key, value in expected.items():
        if key not in manifest or manifest[key] != value:
            raise ValueError(f"manifest mismatch for {key}")
    if rebuilt != output or sha256(output) != manifest["output_sha256"]:
        raise ValueError("output differs from the recorded deterministic build")
    repeat, repeat_manifest = build(source, **inputs)
    if repeat != rebuilt or repeat_manifest != expected:
        raise ValueError("repeat build differs")

    lua = LuaRuntime()
    probe = lua.eval(PROBE)
    location = "/LuaScript"
    try:
        lua.compile(after["LuaScript"][len(before.get("LuaScript", "")) :], mode="t")
        originals, outputs = dict(iter_objects(before)), dict(iter_objects(after))
        for item in expected["modified"]:
            path = item["path"]
            location = path + "/LuaScript"
            appendix = outputs[path]["LuaScript"][len(originals[path]["LuaScript"]) :]
            probe(appendix, lua.table_from(item["functions"]))
    except LuaError as exc:
        raise ValueError(f"Lua verification failed at {location}: {exc}") from exc
    return expected
