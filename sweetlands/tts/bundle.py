from pathlib import Path

from .luadata import lua_literal, quote

LUA_ROOT = Path(__file__).with_name("lua")

_LOADER = """SL = SL or {}
do
    local cache = {}
    local loading = {}
    function sl_require(name)
        if cache[name] ~= nil then return cache[name] end
        local factory = assert(SL_MOD[name], "unknown module: " .. name)
        assert(not loading[name], "module cycle: " .. name)
        loading[name] = true
        local ok, value = pcall(factory)
        loading[name] = nil
        if not ok then error(value, 0) end
        if value == nil then value = true end
        cache[name] = value
        return value
    end
end"""


def build_bundle(
    data: dict, build: dict, modules_root: Path | None = None, entry: str = "shell.boot"
) -> str:
    root = LUA_ROOT if modules_root is None else Path(modules_root)
    modules = {}
    for path in root.rglob("*.lua"):
        relative = path.relative_to(root)
        if relative.parts[0] == "test":
            continue
        if relative.parts[0] == "table" and not entry.startswith("table."):
            continue
        if entry.startswith("table.") and relative.parts[0] == "shell":
            continue
        name = ".".join(relative.with_suffix("").parts)
        if name in modules:
            raise ValueError(f"duplicate module: {name}")
        modules[name] = path
    if entry not in modules:
        raise ValueError(f"missing entry module: {entry}")

    parts = [
        "SL_BUILD = " + lua_literal(build),
        "SL_DATA = " + lua_literal(data),
        "SL_MOD = SL_MOD or {}",
    ]
    for name, path in sorted(modules.items()):
        parts.extend(
            [
                f"SL_MOD[{quote(name)}] = function()",
                path.read_text(encoding="utf-8").rstrip("\n"),
                "end",
            ]
        )
    parts.extend([_LOADER, f"sl_require({quote(entry)})", ""])
    return "\n".join(parts)
