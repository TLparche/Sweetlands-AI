import json
import re
from collections import defaultdict
from importlib.metadata import version
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from .save import dump_save, iter_objects, load_save, script_sha256, sha256


class HookModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Match(HookModel):
    script_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    guid: Annotated[str, Field(min_length=1)] | None = None


Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z_0-9]*$")]
Event = Annotated[str, Field(min_length=1)]
KEYWORDS = {
    "and",
    "break",
    "do",
    "else",
    "elseif",
    "end",
    "false",
    "for",
    "function",
    "goto",
    "if",
    "in",
    "local",
    "nil",
    "not",
    "or",
    "repeat",
    "return",
    "then",
    "true",
    "until",
    "while",
}


class Hook(HookModel):
    match: Match
    wrap: Annotated[dict[Identifier, Event], Field(min_length=1)]
    capture: list[Identifier] = Field(default_factory=list)
    expect_count: Annotated[int, Field(ge=0)] | None = None

    @field_validator("wrap", "capture")
    @classmethod
    def check_names(cls, value):
        if KEYWORDS.intersection(value):
            raise ValueError("Lua keyword used as an identifier")
        return value


TOKEN = re.compile(
    r"(?P<long>(?:--)?\[(?P<eq>=*)\[.*?\](?P=eq)\])|--[^\r\n]*|"
    r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|"""
    r"[A-Za-z_][A-Za-z_0-9]*|==|\S",
    re.DOTALL,
)


def global_functions(script):
    tokens = [m[0] for m in TOKEN.finditer(script) if not m[0].startswith("--")]
    tokens.extend(["", "", ""])
    names = set()
    scopes = [("chunk", set())]
    tables = 0
    for i, token in enumerate(tokens[:-3]):
        prev = tokens[i - 1] if i else ""
        following, after = tokens[i + 1 : i + 3]
        if token in ("local", "for"):
            if token == "for":
                scopes.append(("for", set()))
            j = i + (2 if token == "local" and following == "function" else 1)
            scopes[-1][1].add(tokens[j])
            while tokens[j + 1] == ",":
                j += 2
                scopes[-1][1].add(tokens[j])
        if token in ("}", "{"):
            tables += 1 if token == "{" else -1
        named = token == "function" and after == "(" and prev != "local"
        assigned = (
            following == "="
            and after == "function"
            and tokens[i + 3] == "("
            and prev not in (".", ":", ",")
        )
        if (named or assigned) and not tables:
            name = following if named else token
            if all(
                kind != "function" and name not in locals_ for kind, locals_ in scopes
            ):
                names.add(name)
        if token in ("end", "until", "else", "elseif") and len(scopes) > 1:
            scopes.pop()
        if token == "do" and scopes[-1][0] == "for":
            scopes[-1] = ("do", scopes[-1][1])
        elif token in ("do", "then", "repeat", "function", "else"):
            scopes.append((token, set()))
    return names


def plan_hooks(save, hooks):
    parsed = TypeAdapter(list[Hook]).validate_python(hooks, strict=True)
    by_hash = defaultdict(list)
    for i, hook in enumerate(parsed):
        by_hash[hook.match.script_sha256].append((i, hook))
    counts = [0] * len(parsed)
    planned = {}
    definitions = {}
    for path, obj in iter_objects(save):
        script = obj.get("LuaScript", "")
        digest = script_sha256(script)
        for index, hook in by_hash.get(digest, ()):
            if hook.match.guid is not None and hook.match.guid != obj.get("GUID"):
                continue
            counts[index] += 1
            if digest not in definitions:
                definitions[digest] = global_functions(script)
            bindings = planned.setdefault(path, {})
            for name, event in hook.wrap.items():
                if name not in definitions[digest]:
                    raise ValueError(
                        f"hook {index}: missing global function {name} at {path}"
                    )
                bindings.setdefault(name, {}).setdefault(event, set()).update(
                    hook.capture
                )
    for i, (hook, count) in enumerate(zip(parsed, counts, strict=True)):
        expected = hook.expect_count
        if (expected is None and count == 0) or (
            expected is not None and count != expected
        ):
            requirement = "at least one" if expected is None else expected
            raise ValueError(f"hook {i}: matched {count}, expected {requirement}")
    return planned


def lua_string(value):
    escaped = []
    for char in value:
        if char in ('"', "\\"):
            escaped.append("\\" + char)
        elif ord(char) < 32:
            escaped.append(f"\\{ord(char):03d}")
        else:
            escaped.append(char)
    return '"' + "".join(escaped) + '"'


WRAPPER = """do
    local function pack(...)
        return {n=select('#', ...), ...}
    end
    local unpack_values = table.unpack or unpack
    local function install(name, events)
        local original = _G[name]
        _G[name] = function(...)
            local _, color, alt = ...
            if type(color) ~= "string" then color = nil end
            if type(alt) ~= "boolean" then alt = nil end
            local function notify(phase, binding)
                local payload = {phase=phase, event=binding[1], guid=self.getGUID(),
                                 color=color, alt=alt}
                if phase == "post" then
                    payload.globals = {}
                    for _, key in ipairs(binding[2]) do
                        local value = _G[key]
                        local kind = type(value)
                        if kind == "number" or kind == "string" or kind == "boolean" then
                            payload.globals[key] = value
                        end
                    end
                end
                return Global.call("SL_hook", payload)
            end
            for _, binding in ipairs(events) do
                local ok, allow = pcall(notify, "pre", binding)
                if ok and allow == false then return end
            end
            local results = pack(original(...))
            for _, binding in ipairs(events) do
                pcall(notify, "post", binding)
            end
            return unpack_values(results, 1, results.n)
        end
    end
"""


def wrapper_script(bindings):
    lines = [WRAPPER]
    for name in sorted(bindings):
        events = []
        for event, capture in bindings[name].items():
            keys = ", ".join(lua_string(key) for key in sorted(capture))
            events.append("{" + lua_string(event) + ", {" + keys + "}}")
        lines.append(
            "    install(" + lua_string(name) + ", {" + ", ".join(events) + "})\n"
        )
    return "".join(lines) + "end\n"


HELLO = """do
    local original_load = onLoad
    local function announce(...)
        pcall(broadcastToAll, "[SL] build @BUILD_ID@ loaded")
        return ...
    end
    function onLoad(...)
        if original_load then return announce(original_load(...)) end
        return announce()
    end
end
function SL_hook(data)
    print("[SL] hook " .. data.phase .. " " .. data.event .. " " .. tostring(data.color))
    return true
end
"""


def canonical_hash(value):
    return sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    )


def build(
    source: bytes,
    *,
    expected_sha256: str,
    global_appendix: str,
    xml_appendix: str | None,
    hooks: list,
    save_name: str,
    build_info: dict,
    ui_assets: list | None = None,
):
    source_hash = sha256(source)
    if source_hash != expected_sha256:
        raise ValueError("source SHA-256 mismatch")
    save = load_save(source)
    plan = plan_hooks(save, hooks)
    hashes = {
        "source_sha256": source_hash,
        "bundle_sha256": script_sha256(global_appendix),
        "xml_sha256": script_sha256(xml_appendix) if xml_appendix is not None else None,
        "hooks_sha256": canonical_hash(hooks),
    }
    if ui_assets:
        assets = save.setdefault("CustomUIAssets", [])
        names = {asset["Name"].casefold() for asset in assets}
        for asset in ui_assets:
            key = asset["Name"].casefold()
            if key in names:
                raise ValueError("duplicate UI asset name")
            assets.append(asset)
            names.add(key)
        hashes["ui_assets_sha256"] = canonical_hash(ui_assets)
    tool = {"version": version("sweetlands"), **build_info}
    build_id = canonical_hash({**hashes, "tool": tool})[:12]
    if build_info.get("builtin_hello"):
        if global_appendix != HELLO:
            raise ValueError("invalid built-in bundle")
        global_appendix = HELLO.replace("@BUILD_ID@", build_id)
    elif build_info.get("builtin_automation"):
        header, rest = global_appendix.split("\n", 1)
        if not header.startswith("SL_BUILD = ") or header.count("@BUILD_ID@") != 1:
            raise ValueError("invalid built-in bundle header")
        global_appendix = header.replace("@BUILD_ID@", build_id) + "\n" + rest
    save["LuaScript"] = save.get("LuaScript", "") + "\n" + global_appendix
    if xml_appendix is not None:
        save["XmlUI"] = save.get("XmlUI", "") + xml_appendix
    modified = []
    for path, obj in iter_objects(save):
        if path in plan:
            obj["LuaScript"] += "\n" + wrapper_script(plan[path])
            modified.append(
                {"guid": obj.get("GUID"), "path": path, "functions": sorted(plan[path])}
            )
    save["SaveName"] = save_name
    output = dump_save(save)
    return output, {
        **hashes,
        "output_sha256": sha256(output),
        "build_id": build_id,
        "modified": modified,
    }
