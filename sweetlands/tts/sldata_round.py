from xml.etree import ElementTree as ET

from pydantic import TypeAdapter

from sweetlands.extract.inventory import read_json

from .build import Hook
from .save import iter_objects


def generate_track_map(save, root, rules):
    config = read_json(root / "tts/round-bindings.json")
    roles = read_json(root / "inventory/roles.json")
    objects = {obj.get("GUID"): obj for _, obj in iter_objects(save)}
    (board,) = roles[config["board_role"]]
    markers, lanes = {}, {}
    for suffix, lane in config["lanes"].items():
        track = {t.id: t for t in rules.tracks}[lane["track"]]
        positions = sorted(level.position for level in track.levels)
        indices = {}
        for level, group in zip(positions, lane["levels"], strict=True):
            if not group:
                raise ValueError("missing track snaps")
            for index in group:
                if index < 1 or str(index) in indices:
                    raise ValueError("invalid or repeated track snap")
                indices[str(index)] = level
        lanes[track.id] = indices
        owners = lane.get("markers") or {
            key.split(".")[1]: guids
            for key, guids in roles.items()
            if key.startswith("marker.") and key.endswith("." + suffix)
        }
        if not owners:
            raise ValueError("missing track markers")
        for color, guids in owners.items():
            surface = board
            if "board_prefix" in lane:
                (surface,) = roles[lane["board_prefix"] + "." + color]
            snaps = objects[surface]["AttachedSnapPoints"]
            if any(int(i) > len(snaps) for i in indices):
                raise ValueError("track snap outside board")
            for guid in guids:
                if guid in markers or guid not in objects:
                    raise ValueError("invalid track marker")
                markers[guid] = {
                    "color": color.capitalize(),
                    "track": track.id,
                    "board": surface,
                }
    return {
        "board": board,
        "radius": config["local_radius"],
        "markers": markers,
        "lanes": lanes,
        "evidence": config["notes"],
    }


def effect(obj):
    return obj.model_dump(mode="json", by_alias=True, exclude_none=True)


def check_income_hooks(data, hooks):
    available = TypeAdapter(list[Hook]).validate_python(hooks)
    for hook in data["round_tools"]["hooks"]:
        target = hook["match"]
        if not any(
            other.match.script_sha256 == target["script_sha256"]
            and other.match.guid in (None, target["guid"])
            and hook["wrap"].items() <= other.wrap.items()
            for other in available
        ):
            raise ValueError("missing income button hook; regenerate the selected hooks")


def round_data(root, rules, roles):
    path = root / "tts/round-bindings.json"
    config = read_json(path) if path.is_file() else {}
    physical = read_json(root / "tts/track-map.json") if config else {}
    inventory = read_json(root / "inventory/objects.json")["objects"] if config else []
    by_guid = {o["guid"]: o for o in inventory}
    hooks, owners, characters, unbound = [], {}, {}, {}
    for role, ids in roles.items():
        if role.startswith("board.income."):
            color = role.split(".")[-1].capitalize()
            if not config:
                unbound[color] = True
                continue
            for guid in ids:
                owners[guid] = color
                hooks.append(
                    {
                        "match": {
                            "guid": guid,
                            "script_sha256": by_guid[guid]["script_sha256"],
                        },
                        "wrap": {config["income_button"]: "round.income"},
                        "expect_count": 1,
                    }
                )
        if role.startswith("board.character.") and config:
            color = role.split(".")[-1].capitalize()
            matches = characters.setdefault(color, {})
            for guid in ids:
                base = by_guid[guid]["path"]
                for obj in inventory:
                    if obj["path"] != base and not obj["path"].startswith(
                        base + "/States/"
                    ):
                        continue
                    for char in rules.characters:
                        if obj["nickname"] and obj["nickname"] in (
                            char.label or ""
                        ).split(" / "):
                            matches[obj["guid"]] = [char.id, char.board]

    sources = []
    for section in ("support_tiles", "characters", "tech_tiles", "personal_boards"):
        for item in getattr(rules, section):
            abilities = [a for a in item.abilities if a.trigger == "income"]
            if not abilities or not getattr(item, "enabled", True):
                continue
            sources.append(
                {
                    "id": item.id,
                    "section": section,
                    "label": item.label or item.id,
                    "effects": [
                        {"op": "manual", "note_ref": item.id}
                        if a.cond or a.requires_building
                        else effect(a.effect)
                        for a in abilities
                    ],
                }
            )
    decks = []
    for deck in rules.solo_decks:
        decks.append(
            {
                "id": deck.id,
                "native": config.get("solo_notes", {}).get(deck.id),
                "cards": [
                    {
                        "id": c.id,
                        "label": c.label or c.id,
                        "blocks": [effect(b) for b in c.blocks],
                    }
                    for c in deck.cards
                ],
            }
        )
    return {
        "round_tools": {
            "income": [
                effect(row.effect)
                for row in rules.income
                if row.enabled and row.trigger == "income"
            ],
            "sources": sources,
            "characters": characters,
            "owners": owners,
            "unbound": unbound,
            "hooks": hooks,
            "selectors": {
                s.id: {"metric": s.metric, "resource": s.resource}
                for s in rules.selectors
            },
            "draw": rules.rounds.draw,
            "keep": rules.rounds.cleanup_keep,
            "native_draw": config.get("native_draw", False),
            "decks": decks,
            "thresholds": sorted(rules.rounds.solo_thresholds_exclusive),
            "solo_events": config.get("solo_events", []),
            "map": physical,
            "tracks": {
                t.id: {
                    "group": t.group,
                    "levels": [
                        {
                            "position": level.position,
                            "rewards": [effect(e) for e in level.rewards],
                        }
                        for level in sorted(t.levels, key=lambda level: level.position)
                    ],
                    "cost": [effect(e) for e in t.final_entry_cost],
                }
                for t in rules.tracks
            },
        }
    }


def round_xml(box, prefix, data):
    if "round_tools" not in data:
        return
    box.set("childForceExpandWidth", "true")
    row = ET.SubElement(box, "HorizontalLayout", preferredHeight="26")
    for key, title in (
        ("income", "수입 단계"),
        ("sources", "능력 선택"),
        ("solo", "1인 모드"),
    ):
        ET.SubElement(
            row,
            "Button",
            id=prefix + key,
            onClick="SL_hud_click",
            text=title,
            fontSize="15",
        )
    ET.SubElement(
        box,
        "Text",
        id=prefix + "roundinfo",
        preferredHeight="64",
        fontSize="14",
        alignment="MiddleLeft",
    )
    controls = ET.SubElement(
        box,
        "HorizontalLayout",
        id=prefix + "sourcebar",
        preferredHeight="26",
        active="false",
    )
    for key, title in (("browse", "다음 능력"), ("select", "적용 전환")):
        ET.SubElement(
            controls,
            "Button",
            id=prefix + key,
            text=title,
            onClick="SL_hud_click",
            fontSize="14",
        )
    row = ET.SubElement(
        box, "HorizontalLayout", id=prefix + "solobar", preferredHeight="26"
    )
    for i, _ in enumerate(data["round_tools"]["decks"], 1):
        ET.SubElement(
            row, "Button", id=prefix + f"deck{i}", onClick="SL_hud_click", fontSize="14"
        )
    ET.SubElement(
        box,
        "Text",
        id=prefix + "soloinfo",
        preferredHeight="54",
        fontSize="14",
        alignment="MiddleLeft",
    )
