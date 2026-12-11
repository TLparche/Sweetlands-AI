import math
from xml.etree import ElementTree as ET

from sweetlands.extract.inventory import read_json

from .save import iter_objects


def generate_board_map(root, save):
    seed = read_json(root / "tts" / "board-sources.json")
    roles = read_json(root / "inventory" / "roles.json")
    objects = {o["GUID"]: o for _, o in iter_objects(save) if o.get("GUID")}
    result = {**seed, "assets": {}, "tokens": {}, "seats": {}}
    result["loose"] = {
        o["GUID"]: [o["Transform"]["posX"], o["Transform"]["posZ"]]
        for o in save["ObjectStates"]
        if seed["samples"].get(o["GUID"], {}).get("kind") == "terrain"
    }
    result["other_tech"] = {
        o["GUID"]: True
        for o in save["ObjectStates"]
        if seed["tech_tag"] in o.get("Tags", []) and o["GUID"] not in seed["tech"]
    }
    for guid, piece in seed["samples"].items():
        obj = objects[guid]
        result["tokens"][guid] = piece
        if "States" in obj:
            result["tokens"][obj["States"][str(piece["back"])]["GUID"]] = piece
        for face in [obj, *obj.get("States", {}).values()]:
            key = face.get("CustomImage", {}).get("ImageURL") or face.get(
                "CustomMesh", {}
            ).get("MeshURL")
            if key:
                result["assets"][key] = piece
    main = roles["board.main"][0]
    result["calculator"] = roles["board.scoring"][0]
    calc_ids = {
        node.get("id").casefold(): node.get("id")
        for node in ET.fromstring(
            "<root>" + objects[result["calculator"]]["XmlUI"] + "</root>"
        ).iter()
        if node.get("id")
    }
    main_snaps = objects[main]["AttachedSnapPoints"]
    result["main"] = main
    result["lane_points"] = {
        lane["track"]: [
            {"position": level, **main_snaps[index - 1]["Position"]}
            for level, indices in enumerate(lane["levels"])
            for index in indices
        ]
        for lane in seed["lanes"].values()
    }
    for key, guids in roles.items():
        if not key.startswith("map.") or key.count(".") != 1 or key == "map.all":
            continue
        color = key.split(".")[1]
        personal = roles["board.personal." + color][0]
        snaps = objects[personal]["AttachedSnapPoints"]
        seat = {
            "calc_fields": {
                kind: calc_ids[(color + suffix).casefold()]
                for kind, suffix in seed["calc_suffixes"].items()
            },
            "labs": [
                {"position": rank, **snaps[index - 1]["Position"]}
                for rank, index in enumerate(seed["lab_order"])
            ],
            "markers": {
                lane["track"]: roles[f"marker.{color}.{key}"][0]
                for key, lane in seed["lanes"].items()
            },
            "map": guids[0],
            "personal": personal,
            "supplies": [],
            "character_zone": roles["zone." + color + ".character"][0],
            "columns": [
                v[0]
                for k, v in sorted(roles.items())
                if k.startswith("zone." + color + ".tableau")
            ],
            "trains": [],
            "support_marker": seed["support_markers"][color],
            "progress_guid": seed["progress_guids"][color],
        }
        for obj in save["ObjectStates"]:
            guid = obj["GUID"]
            tags = {tag.lower() for tag in obj.get("Tags", [])}
            if color in tags and seed["train_tag"].lower() in tags:
                seat["trains"].append(guid)
            inside = obj.get("ContainedObjects") or []
            if inside and (color in tags or guid in seed["shared_bags"]):
                sample = result["tokens"].get(inside[0]["GUID"])
                if sample:
                    seat["supplies"].append({"guid": guid, "bag": True, **sample})
        result["seats"][color.capitalize()] = seat
        seat["rail"] = [
            {"position": level, **snaps[index - 1]["Position"]}
            for level, indices in enumerate(seed["rail_snaps"])
            for index in indices
        ]
        seat["food"] = [
            {"position": level, **snaps[index - 1]["Position"]}
            for level, index in enumerate(seed["food_snaps"])
        ]
    return result


def graph_for(graph, mapping, cells):
    hexes = {k: {**v, **cells[k]} for k, v in graph["hexes"].items()}
    edges = {
        k: {
            "neighbors": v["neighbors"],
            "vertices": v["vertices"],
            "hexes": [h for h in v["hexes"] if h],
        }
        for k, v in graph["edges"].items()
    }
    points = {"hex": {}, "edge": {}, "vertex": {}}
    for index, key in graph["snap_to_id"].items():
        pos = graph["snaps"][int(index) - 1]["Position"]
        points[key.split(":")[0]][key] = [pos["x"], pos["z"]]
    for key, vertex in graph["vertices"].items():
        points["vertex"][key] = vertex["local_xz"]
    frame = graph["axial_frame_xz"]
    for key, (q, r) in mapping["capitals"].items():
        points["hex"][key] = [
            frame["origin"][i] + q * frame["q"][i] + r * frame["r"][i] for i in range(2)
        ]
        incident = [
            k for k, e in graph["edges"].items() if [q, r] in e["virtual_sides"]
        ]
        hexes[key] = {"capital": True, "edges": incident, "neighbors": []}
        for edge in incident:
            for other in edges[edge]["hexes"]:
                hexes[key]["neighbors"].append(other)
                hexes[other]["neighbors"].append(key)
            edges[edge]["hexes"].append(key)
    return {"hexes": hexes, "edges": edges, "points": points}


def board_data(root, rules):
    source = root / "tts" / "board-map.json"
    if not source.exists():
        if (root / "tts" / "board-sources.json").exists():
            raise ValueError(
                "generate the private object mapping with sl-tts board-map"
            )
        return {}
    mapping = read_json(source)
    geometry = read_json(root / "inventory" / "geometry.json")
    map_rule = next(m for m in rules.maps if m.id == mapping["map_id"])
    side = next(s for s in map_rule.sides if s.id == mapping["side"])
    cells = {h.id: {"terrain": h.terrain} for h in side.hexes}
    graphs = {
        s["map"]: graph_for(geometry["maps"][s["map"]], mapping, cells)
        for s in mapping["seats"].values()
    }
    cal = read_json(root / "review" / "map-calibration.json")
    ref = mapping["reference"]
    for mark in cal["check"]:
        x, z = graphs[ref]["points"]["hex"][mark["hex"]]
        projected = [a * x + b * z + c for a, b, c in cal["matrix"]]
        if math.dist(projected, mark["pixel"]) > mapping["pixel_tolerance"]:
            raise ValueError("board calibration mismatch")

    def row(model):
        return model.model_dump(mode="json", by_alias=True, exclude_none=True)

    sections = {}
    for section in ("tech_tiles", "support_tiles", "characters"):
        sections[section] = {
            x.id: [row(a) for a in x.abilities if a.trigger == "pass"]
            for x in getattr(rules, section)
            if getattr(x, "enabled", True)
        }
    return {
        "board": {
            **mapping,
            "graphs": graphs,
            "abilities": sections,
            "selectors": [row(s) for s in rules.selectors],
            "passing": [
                row(p)
                for p in (*rules.passing, *rules.scoring)
                if p.enabled and p.trigger == "pass"
            ],
        }
    }


def board_hud(panel, box, prefix, data):
    if "board" not in data:
        return
    panel.set("height", "790")
    box.find(f".//*[@id='{prefix}undo_note']").set(
        "text", "Undo는 카운터를 되돌립니다. 뒤집힌 타일은 그대로 둡니다."
    )
    for i in range(1, data["hud_rows"] + 1):
        row = box.find(f".//*[@id='{prefix}row{i}']")
        row[0].set("preferredWidth", "90")
        row[0].tag = "Button"
        row[0].set("onClick", "SL_hud_click")
        for key, title in (("fetch", "가져오기"), ("marks", "강조")):
            ET.SubElement(
                row,
                "Button",
                id=f"{prefix}{key}{i}",
                text=title,
                onClick="SL_hud_click",
                fontSize="13",
            )
    row = ET.SubElement(box, "HorizontalLayout", preferredHeight="28")
    for key, title in (("pass", "패스 내역"), ("confirm", "자동 점수 반영")):
        ET.SubElement(
            row,
            "Button",
            id=prefix + key,
            text=title,
            onClick="SL_hud_click",
            fontSize="15",
        )
    ET.SubElement(
        box,
        "Text",
        id=prefix + "breakdown",
        alignment="UpperLeft",
        color="White",
        fontSize="14",
        preferredHeight="145",
    )
