from lupa.lua52 import LuaRuntime

from .build import canonical_hash
from .bundle import LUA_ROOT, build_bundle
from .save import dump_save, iter_objects, load_save, sha256
from .table_data import table_data
from .table_hud import table_xml

NAME = "SL-Table"
FIELDS = ("LuaScript", "XmlUI", "LuaScriptState")


def policy_rows(save, policy):
    rows = dict(iter_objects(save))
    entries = policy["objects"]
    if policy["version"] != 1 or rows.keys() != entries.keys():
        raise ValueError("policy must cover every object path")
    for path, obj in rows.items():
        entry = entries[path]
        if (
            entry["guid"] != obj["GUID"]
            or not entry["reason"].strip()
            or entry["mode"] not in {"keep", "strip", "replace"}
        ):
            raise ValueError(f"invalid object policy at {path}")
        yield path, obj, entry["mode"]


def build_table(source, expected_hash, root, policy):
    if sha256(source) != expected_hash:
        raise ValueError("source SHA-256 mismatch")
    save = load_save(source)
    data, assets = table_data(root, save, policy["layout"])
    script = (LUA_ROOT / "table/counter.lua").read_text("utf-8")
    counts = {"keep": 0, "strip": 0, "replace": 0}
    for _, obj, mode in policy_rows(save, policy):
        counts[mode] += 1
        if mode != "keep":
            obj.update(
                LuaScript=script if mode == "replace" else "",
                LuaScriptState="",
                XmlUI="",
            )
    for obj in save["ObjectStates"]:
        obj["Locked"] = True
    for color, seat in data["table"]["seats"].items():
        zones = {obj["GUID"]: obj for obj in save["ObjectStates"]}
        for i, position in enumerate(seat["columns"], 1):
            role = f"zone.{color.lower()}.tableau{i}"
            zone = zones[data["table"]["roles"][role][0]]["Transform"]
            depth = max(zone["scaleZ"], data["table"]["card_height"] * 2)
            zone["posZ"] = position[2] - depth/2 + data["table"]["strip"]
            zone["scaleZ"], zone["scaleY"] = depth, max(1, zone["scaleY"])
    existing = save.get("CustomUIAssets", [])
    names = [a["Name"].casefold() for a in [*existing, *assets]]
    if len(names) != len(set(names)):
        raise ValueError("duplicate UI asset name")
    save.update(
        SaveName=NAME,
        XmlUI=table_xml(data["table"]),
        LuaScriptState="",
        CustomUIAssets=existing + assets,
        LuaScript=build_bundle(data, {"profile": "table"}, entry="table.boot"),
    )
    output = dump_save(save)
    return output, {
        "profile": "table",
        "source_sha256": expected_hash,
        "policy": canonical_hash(policy),
        "counts": counts,
        "output_sha256": sha256(output),
        "build_id": sha256(output)[:12],
    }


def verify_table(source, output, manifest, expected_hash, root, policy):
    if sha256(source) != expected_hash:
        raise ValueError("source SHA-256 mismatch")
    after = dict(iter_objects(load_save(output)))
    script = (LUA_ROOT / "table/counter.lua").read_text("utf-8")
    for path, before, mode in policy_rows(load_save(source), policy):
        target = after[path]
        expected = (
            tuple(before.get(k) for k in FIELDS)
            if mode == "keep"
            else (script if mode == "replace" else "", "", "")
        )
        if tuple(target.get(k) for k in FIELDS) != expected:
            raise ValueError(f"object policy violation at {path}")
    for _ in range(2):
        rebuilt, record = build_table(source, expected_hash, root, policy)
        if rebuilt != output or manifest != record:
            raise ValueError("table output differs from deterministic build")
    lua = LuaRuntime()
    lua.compile(load_save(output)["LuaScript"], mode="t")
    lua.compile(script, mode="t")
