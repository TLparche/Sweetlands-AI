from pathlib import Path
from xml.etree import ElementTree as ET

from sweetlands.crosscheck.bindings import dump_data
from sweetlands.extract.inventory import read_json
from sweetlands.ruleset import load_ruleset, ruleset_hash
from sweetlands.ruleset.stage import effective_dir

from .build import plan_hooks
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
    rules = load_ruleset(effective_dir(root))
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
    return hooks + data.get("round_tools", {}).get("hooks", [])


def generate_hooks(save, root, data):
    hooks = hook_specs(root, data)
    plan_hooks(save, hooks)
    return hooks


def hud_xml(data):
    def button(row, prefix, key, label, **attrs):
        ET.SubElement(
            row,
            "Button",
            id=prefix + key,
            onClick="SL_hud_click",
            fontSize="15",
            text=label,
            **attrs,
        )

    def line(box, prefix, key, height, color="White", **attrs):
        return ET.SubElement(
            box,
            "Text",
            id=prefix + key,
            preferredHeight=str(height),
            color=color,
            fontSize="15",
            alignment="MiddleLeft",
            **attrs,
        )

    panels = []
    for color in sorted(data["roles"]["counters"]):
        prefix = "sl_" + color + "_"
        panel = ET.Element(
            "Panel",
            id=prefix + "panel",
            visibility=color,
            rectAlignment="UpperRight",
            offsetXY="-12 -84",
            width="370",
            color="#14222AF2",
        )
        scroll = ET.SubElement(
            panel,
            "VerticalScrollView",
            scrollSensitivity="30",
            color="#00000000",
        )
        box = ET.SubElement(
            scroll,
            "VerticalLayout",
            padding="10 10 8 8",
            spacing="3",
            childForceExpandHeight="false",
        )
        line(box, prefix, "summary", 82)
        round_xml(box, prefix, data)
        line(box, prefix, "warning", 48, color="#FFCF82")
        line(box, prefix, "pending", 22, text="남은 배치")
        for i in range(1, data["hud_rows"] + 1):
            row = ET.SubElement(
                box,
                "HorizontalLayout",
                id=prefix + f"row{i}",
                preferredHeight="27",
                active="false",
            )
            line(row, prefix, f"item{i}", 27, preferredWidth="190")
            button(row, prefix, f"less{i}", "−1")
            button(row, prefix, f"done{i}", "완료")
        button(box, prefix, "next", "다음 배치", preferredHeight="24", active="false")
        line(box, prefix, "choice", 22, text="선택 대기")
        for i in range(1, data["hud_options"] + 1):
            button(box, prefix, f"option{i}", "", preferredHeight="27", active="false")
        button(box, prefix, "more", "다음 선택지", preferredHeight="24", active="false")
        line(box, prefix, "ledger", 104)
        button(
            box, prefix, "undo", "Undo · 마지막 카운터 변경 취소", preferredHeight="30"
        )
        line(box, prefix, "undo_note", 24, text="카드와 보드 이동은 직접 되돌려 주세요")
        board_hud(panel, box, prefix, data)
        total = 620 + 200 * ("round_tools" in data) + 190 * ("board" in data)
        box.set("height", str(total))
        panel.set("height", str(min(total, 820)))
        panels.append(ET.tostring(panel, encoding="unicode"))
    return "\n" + "\n".join(panels)
