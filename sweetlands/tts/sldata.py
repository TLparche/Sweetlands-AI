from pathlib import Path
from xml.etree import ElementTree as ET

from sweetlands.crosscheck.bindings import dump_data
from sweetlands.engine.components import for_players
from sweetlands.extract.inventory import read_json
from sweetlands.ruleset import load_ruleset, ruleset_hash
from sweetlands.ruleset.stage import effective_dir

from .build import plan_hooks
from .hud_layout import button, icon, line, row
from .sldata_board import board_data, board_hud
from .sldata_round import round_data, round_xml


def action_map(root):
    return read_json(Path(root) / "tts" / "action-map.json")


def event_id(space, slot):
    return f"board.{space}.{slot}"


def lua_effects(value):
    if isinstance(value, list):
        return [lua_effects(v) for v in value]
    if not isinstance(value, dict):
        return value
    if value.get("op") == "mixed_placement":
        parts = [value[k] for k in ("terrain", "road") if k in value]
        return {"op": "seq", "effects": lua_effects(parts)}
    return {k: lua_effects(v) for k, v in value.items()}


def build_sldata(root):
    root = Path(root)
    rules = for_players(load_ruleset(effective_dir(root)), 1)
    mapping = action_map(root)
    roles = read_json(root / "inventory" / "roles.json")
    counters = {}
    for key, guids in sorted(roles.items()):
        parts = key.split(".")
        if parts[0] not in {"counter", "income", "points"}:
            continue
        group, color, name = parts
        if len(guids) != 1:
            raise ValueError(f"expected one counter for {key}")
        field = name if group == "counter" else f"{group}.{name}"
        counters.setdefault(color.capitalize(), {})[field] = guids[0]
    roles["counters"] = counters
    spaces = {}
    events = {}
    for space in rules.spaces:
        row = space.model_dump(mode="json", exclude_none=True, by_alias=True)
        slots = {
            s["id"]: {"cost": s["cost"], "rewards": s["rewards"]} for s in row["slots"]
        }
        cost = list(row["cost"])
        if row.get("build_surcharge"):
            cost.append({"op": "pay", "res": row["build_surcharge"]})
        spaces[space.id] = {
            "cost": cost,
            "rewards": lua_effects(row["rewards"]),
            "slots": slots,
        }
        for slot in slots:
            events[event_id(space.id, slot)] = {"space": space.id, "slot": slot}
    labels = {
        item.id: item.label or item.id
        for section in (
            rules.spaces,
            rules.resources,
            rules.tracks,
            rules.score_kinds,
            rules.terrain_types,
            rules.buildings,
        )
        for item in section
    }
    labels.update(mapping.get("labels", {}))
    for kind, name in mapping["score_counters"].items():
        labels["points." + name] = labels.get(kind, kind)
    return {
        **dump_data(root, rules, mapping),
        **round_data(root, rules, roles),
        **board_data(root, rules),
        "roles": roles,
        "spaces": spaces,
        "events": events,
        "labels": labels,
        "ruleset_hash": ruleset_hash(rules),
        "capture": mapping["capture"],
        "diamond": mapping["diamond"],
        "score_counters": mapping["score_counters"],
        "hand_floor": rules.rounds.hand_floor,
        "round_x": mapping["round_x"],
        "round_tolerance": mapping["round_tolerance"],
        "hud_rows": 3,
        "hud_options": 4,
    }


def hook_specs(root, data):
    mapping = action_map(root)
    hooks = []
    covered = set()
    for obj in mapping["objects"]:
        bindings = {}
        for function, pair in sorted(obj["bindings"].items()):
            event = event_id(*pair)
            if event not in data["events"] or event in covered:
                raise ValueError(f"invalid or duplicate binding for {event}")
            covered.add(event)
            bindings[function] = event
        hooks.append(
            {
                "match": {"guid": obj["guid"], "script_sha256": obj["script_sha256"]},
                "wrap": bindings,
                "capture": [mapping["capture"]],
                "expect_count": 1,
            }
        )
    if covered != set(data["events"]):
        raise ValueError("missing action slot binding")
    return hooks + data.get("round_tools", {}).get("hooks", []) + profile_hooks(root)


def profile_hooks(root):
    path = Path(root) / "tts" / "hud.json"
    if not path.is_file():
        return []
    return read_json(path).get("discard", {}).get("hooks", [])


def generate_hooks(save, root, data):
    hooks = hook_specs(root, data)
    plan_hooks(save, hooks)
    return hooks


def hud_xml(data):
    panels = []
    options = data["hud_options"]
    initial = next(iter(data.get("hud_icons", {}).values()), None)
    for color in sorted(data["roles"]["counters"]):
        prefix = "sl_" + color + "_"
        panel = ET.Element(
            "Panel", id=prefix + "panel", visibility=color, rectAlignment="UpperRight",
            offsetXY="-12 -84", width="420", height="76", color="#13272CF4",
        )
        scroll = ET.SubElement(
            panel, "VerticalScrollView", id=prefix + "scroll", vertical="false",
            verticalScrollbarVisibility="AutoHide", scrollSensitivity="30", color="#00000000",
        )
        box = ET.SubElement(
            scroll, "VerticalLayout", id=prefix + "content", height="76",
            padding="8 8 6 6", spacing="2", childForceExpandHeight="false",
        )
        line(box, prefix, "header", text="대기 중", preferredHeight="32")
        for i in range(1, data["hud_rows"] + 1):
            step = row(box, prefix, f"row{i}", active="false")
            line(step, prefix, f"number{i}", preferredWidth="22", fontStyle="Bold")
            icon(step, prefix, f"icon{i}", initial)
            if "board" in data:
                button(step, prefix, f"item{i}", flexibleWidth="1")
            else:
                line(step, prefix, f"item{i}", flexibleWidth="1")
            line(step, prefix, f"count{i}", preferredWidth="42", fontStyle="Bold")
            button(step, prefix, f"less{i}", "−1", preferredWidth="34")
            button(step, prefix, f"done{i}", "완료", preferredWidth="40")
            if "board" in data:
                button(step, prefix, f"fetch{i}", "가져오기", preferredWidth="62")
                button(step, prefix, f"marks{i}", "강조", preferredWidth="40")
            for j in range(1, options + 1):
                n = (i - 1) * options + j
                opt = row(box, prefix, f"optrow{n}", active="false", padding="28 0 0 0")
                icon(opt, prefix, f"opticon{n}", initial)
                button(opt, prefix, f"option{n}", flexibleWidth="1")
            button(box, prefix, f"more{i}", "다음 선택지", active="false")
        button(box, prefix, "next", "다음 순서", active="false")
        line(box, prefix, "warning", active="false").set("color", "#FFE09E")
        toolbar = row(box, prefix, "tools", preferredHeight="28")
        button(toolbar, prefix, "undo", "Undo", flexibleWidth="1")
        round_xml(toolbar, box, prefix, data)
        board_hud(toolbar, box, prefix, data)
        button(toolbar, prefix, "history", "원장", flexibleWidth="1")
        line(box, prefix, "ledger", active="false")
        panels.append(ET.tostring(panel, encoding="unicode"))
    return "\n" + "\n".join(panels)
