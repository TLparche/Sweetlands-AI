import math

from sweetlands.extract.inventory import read_json
from sweetlands.ruleset import load_ruleset
from sweetlands.ruleset.stage import effective_dir

from .hud_assets import bind_hud
from .save import iter_objects
from .sldata import build_sldata
from .sldata_engine import build_engine_data


def xyz(transform, prefix):
    return [transform[prefix + axis] for axis in "XYZ"]


def anchor(board, point):
    t = board["Transform"]
    x, y, z = (point[k] for k in "xyz") if isinstance(point, dict) else point
    x, z = x * t["scaleX"], z * t["scaleZ"]
    a = math.radians(t["rotY"])
    return [
        round(t["posX"] + x * math.cos(a) + z * math.sin(a), 5),
        round(t["posY"] + y * t["scaleY"], 5),
        round(t["posZ"] - x * math.sin(a) + z * math.cos(a), 5),
    ]


def outlines(graph, capitals):
    points = {
        k: [x, 0.28, z]
        for k, v in graph["vertices"].items()
        for x, z in [v["local_xz"]]
    }
    lines = {k: [points[v] for v in e["vertices"]] for k, e in graph["edges"].items()}
    cells = {k: v["edges"] for k, v in graph["hexes"].items()}
    cells.update(
        {
            k: [i for i, e in graph["edges"].items() if xy in e["virtual_sides"]]
            for k, xy in capitals.items()
        }
    )
    for key, edges in cells.items():
        vertices = {tuple(p) for e in edges for p in lines[e]}
        x = sum(p[0] for p in vertices) / len(vertices)
        z = sum(p[2] for p in vertices) / len(vertices)
        ring = sorted(vertices, key=lambda p: math.atan2(p[2] - z, p[0] - x))
        lines[key] = ring + ring[:1]
    return lines


def table_data(root, save, layout):
    rules = load_ruleset(effective_dir(root))
    engine = build_engine_data(rules)
    base = build_sldata(root)
    board, dump, roles = (base[k] for k in ("board", "dump", "roles"))
    geo = read_json(root / "inventory/geometry.json")["maps"]
    objects = {o["GUID"]: o for _, o in iter_objects(save)}
    parents = {
        child["GUID"]: guid
        for guid, o in objects.items()
        for child in o.get("ContainedObjects", [])
    }
    homes = {}

    def home(guid):
        t = objects[guid]["Transform"]
        homes[guid] = {"position": xyz(t, "pos"), "rotation": xyz(t, "rot")}
        return homes[guid]["position"]

    def snaps(guid):
        return objects[guid]["AttachedSnapPoints"]

    hud = read_json(root / "tts/hud.json")
    icons = dict(hud["icons"])
    for group in ("tech_tiles", "support_tiles"):
        for key, guid in layout[group].items():
            icons[key] = {"guid": guid, "path": ["CustomImage", "ImageURL"]}
    assets = bind_hud({"icons": icons}, save, base, [])
    labels = {**base["labels"], **layout["interface"]["labels"]}
    for group in (
        "cards",
        "characters",
        "scoring",
        "support_tiles",
        "tech_tiles",
        "conversions",
        "spaces",
        "buildings",
        "tracks",
    ):
        for row in getattr(rules, group):
            if row.label:
                labels[row.id] = row.label.split(" / ")[0]
    for ch in rules.characters:
        for rule in rules.conversions:
            if rule.label:
                labels[rule.id] = labels[rule.id].replace(ch.id, labels[ch.id])
    geometry = layout["geometry"]
    primary = objects[roles["deck.primary"][0]]
    card_width, card_height = (
        size * primary["Transform"]["scale" + axis]
        for size, axis in zip(geometry["card_size"], "XZ", strict=True)
    )
    main = objects[board["main"]]
    width, height = geometry["texture"]
    unit = geometry["pixels_per_local_unit"]
    scores = []
    for start, end, left, right, pixel_y in geometry["score_rows"]:
        for n in range(start, end + 1):
            x = left + (right - left) * (n - start) / max(1, end - start)
            scores.append(
                anchor(
                    main, [(width / 2 - x) / unit, 0.16, (pixel_y - height / 2) / unit]
                )
            )
    bounds = {}
    for guid, (w, h) in geometry["footprints"].items():
        corners = [
            anchor(objects[guid], [w * x / 2, 0, h * z / 2])
            for x in (-1, 1)
            for z in (-1, 1)
        ]
        bounds[guid] = [
            min(p[0] for p in corners),
            max(p[0] for p in corners),
            min(p[2] for p in corners),
            max(p[2] for p in corners),
        ]
    physical = {
        "board_bounds": bounds,
        "inactive": layout["inactive"],
        "roles": roles,
        "seats": {},
        "labels": labels,
        "site_labels": {},
        "icons": base["hud_icons"],
        "side": board["side"],
        "side_label": rules.maps[0].sides[0].label,
        "parents": parents,
        "homes": homes,
        "support_positions": layout["support_tiles_at"],
        "support_tiles": layout["support_tiles"],
        "tech_tiles": layout["tech_tiles"],
        "disc_bag": board["disc_bag"],
        "opponent": layout["opponent"],
        "opponent_home": layout["opponent_home"],
        "decks": {key: dict(value) for key, value in layout["decks"].items()},
        "round_x": base["round_x"],
        "round_marker": roles["marker.round"][0],
        "cards": {v: k for k, v in dump["card_guids"].items()},
        "diamond": base["diamond"],
        "points": base["score_counters"],
        "panels": layout["panels"],
        "terrain_faces": {},
        "slots": {},
        "discard": [
            (hud["discard"]["min"][k] + hud["discard"]["max"][k]) / 2
            if k != "y"
            else hud["discard"]["min"][k] + 0.2
            for k in "xyz"
        ],
        "columns": dump["columns"],
        "lab_id": board["lab_id"],
        "lab_slots": dump["lab_slots"],
        "outlines": outlines(
            geo[board["reference"]],
            {dump["capitals"][k]: xy for k, xy in board["capitals"].items()},
        ),
        "prompts": layout["interface"]["prompts"],
        "card_icons": layout["interface"]["glyphs"],
        "card_width": card_width,
        "card_height": card_height,
        "strip": card_height * geometry["strip_fraction"],
        "fan_count": geometry["fan_count"],
        "score_track": scores,
        "geometry_evidence": geometry["evidence"],
    }
    for guid in [
        *layout["tech_tiles"].values(),
        roles["deck.primary"][0],
        physical["round_marker"],
    ]:
        home(guid)
    for guid in board["loose"]:
        face = dump["faces"][board["tokens"][guid]["reward"]]
        physical["terrain_faces"][str(face)] = guid
    support_board = objects[board["support_board"]]
    for i, deck in enumerate(rules.solo_decks):
        row = physical["decks"][deck.id]
        step = support_board["Transform"]["scaleX"] * geometry["deck_gap"]
        x = (i - (len(rules.solo_decks) - 1) / 2) * step
        tf = support_board["Transform"]
        row["position"] = [tf["posX"] + x, tf["posY"] + 0.12, tf["posZ"] + step * 1.6]
        row["reveal"] = [
            row["position"][0],
            tf["posY"] + 0.12,
            row["position"][2] + step,
        ]
        notes = {
            c["GMNotes"]: c["GUID"] for c in objects[row["guid"]]["ContainedObjects"]
        }
        row["cards"] = {c.id: notes[c.label] for c in deck.cards}
    for space, slots in layout["slots"].items():
        physical["slots"][space] = {
            slot: anchor(
                objects[v["board"]], snaps(v["board"])[v["snap"] - 1]["Position"]
            )
            for slot, v in slots.items()
        }
    for color, seat in board["seats"].items():
        natives = layout["seats"][color]
        character = roles["board.character." + color.lower()][0]
        states = {int(i): o for i, o in objects[character].get("States", {}).items()}
        states[1] = objects[character]
        by_name = {o["Nickname"]: (i, o["GUID"]) for i, o in states.items()}
        characters = {}
        for ch in rules.characters:
            names = [n for n, key in board["characters"].items() if key == ch.id]
            names.extend((ch.label or "").split(" / "))
            matches = {by_name[n] for n in names if n in by_name}
            if len(matches) != 1:
                raise ValueError(
                    f"missing or ambiguous character board for {color}/{ch.id}"
                )
            index, guid = matches.pop()
            characters[ch.id] = {"state": index, "guid": guid, "board": ch.board}
        mat, estate = objects[seat["personal"]], objects[seat["map"]]
        graph = geo[seat["map"]]
        points = {}
        for index, key in graph["snap_to_id"].items():
            snap = graph["snaps"][int(index) - 1]
            points[key] = anchor(estate, snap["Position"])
            points[key].append(
                estate["Transform"]["rotY"] + snap.get("Rotation", {}).get("y", 0)
            )
        for edge, definition in graph["edges"].items():
            endpoints = [
                graph["vertices"][v]["local_xz"] for v in definition["vertices"]
            ]
            start, end = [anchor(estate, [x, 0, z]) for x, z in endpoints]
            p = points[edge]
            p[0], p[2] = (start[0] + end[0]) / 2, (start[2] + end[2]) / 2
            p[3] = math.degrees(math.atan2(start[2] - end[2], end[0] - start[0])) % 180
        for physical_id, engine_id in dump["capitals"].items():
            x, z = board["graphs"][seat["map"]]["points"]["hex"][physical_id]
            points[engine_id] = anchor(estate, [x, 0.1, z])
        tracks = {}
        for track, guid in {
            **seat["markers"],
            board["food_track"]: seat["progress_guid"],
        }.items():
            lane = board["lane_points"].get(track, seat["food"])
            surface = mat if track == board["food_track"] else objects[board["main"]]
            track_points = {}
            origin = home(guid)
            for entry in lane:
                p = anchor(surface, entry)
                track_points.setdefault(str(entry["position"]), []).append(p)
            tracks[track] = {
                "guid": guid,
                "points": {
                    level: min(candidates, key=lambda p: abs(p[0] - origin[0]))
                    for level, candidates in track_points.items()
                },
            }
            marker_roles = [
                k.split(".")[-1]
                for k, v in roles.items()
                if k.startswith("marker." + color.lower() + ".") and guid in v
            ]
            if marker_roles:
                zones = [
                    objects[ids[0]]
                    for k, ids in roles.items()
                    if k.startswith("zone.track." + marker_roles[0] + ".")
                ]
                tracks[track]["notes"] = {
                    level: next(
                        (
                            z["GMNotes"]
                            for z in zones
                            if all(
                                abs(p[i] - z["Transform"]["pos" + a])
                                <= z["Transform"]["scale" + a] / 2
                                for i, a in ((0, "X"), (2, "Z"))
                            )
                        ),
                        "0",
                    )
                    for level, p in tracks[track]["points"].items()
                }
        rail = {}
        for entry in seat["rail"]:
            rail.setdefault(str(entry["position"]), []).append(anchor(mat, entry))
        rail["-1"] = [
            anchor(mat, [board["rail_reserve"][0], 0.1, board["rail_reserve"][1]])
        ]
        labs = [anchor(mat, p) for p in seat["labs"]]
        lab_guids = [
            min(natives["labs"], key=lambda g: math.dist(home(g), p)) for p in labs
        ]
        if len(set(lab_guids)) != len(labs):
            raise ValueError("ambiguous laboratory anchors")
        for guid in [*natives["rabbits"], seat["support_marker"], *seat["columns"]]:
            home(guid)
        support = [
            anchor(
                objects[board["support_board"]],
                snaps(board["support_board"])[i - 1]["Position"],
            )
            for i in dump["support_snaps"]
        ]
        row_points = {}
        for kind, indices in dump["row_snaps"].items():
            row_points[kind] = {
                k: anchor(objects[character], snaps(character)[i - 1]["Position"])
                for k, i in indices.items()
            }
        tf = objects[character]["Transform"]
        half_width, half_depth = (
            s * tf["scale" + a] / 2
            for s, a in zip(geometry["mat_size"], "XZ", strict=True)
        )
        edge = tf["posZ"] - half_depth
        floor = geometry["table_height"]
        columns = [
            [home(g)[0], floor, edge + card_height / 2 - physical["strip"]]
            for g in seat["columns"]
        ]
        sign = 1 if tf["posX"] > estate["Transform"]["posX"] else -1
        outer = abs(tf["posX"]) + half_width + card_width
        count = int((geometry["table_limit"] - outer) / (card_width * 1.15)) + 1
        fan_depth = card_height + geometry["fan_count"] * physical["strip"]
        used = [
            [sign * (outer + j * card_width * 1.15), floor, tf["posZ"] + dz * fan_depth]
            for dz in (0, 1, -1, 2, -2, 3, -3)
            if abs(tf["posZ"] + dz * fan_depth) + fan_depth
            < geometry["table_limit"] * 0.65
            for j in range(count)
        ]
        used = [
            p
            for p in used
            if all(
                p[0] + card_width / 2 < left
                or p[0] - card_width / 2 > right
                or p[2] + fan_depth - card_height / 2 < bottom
                or p[2] - card_height / 2 > top
                for left, right, bottom, top in bounds.values()
            )
        ]
        if not used:
            raise ValueError(f"no clear space for played cards at {color}")
        for guid in physical["terrain_faces"].values():
            home(guid)
        physical["seats"][color] = {
            "used": used,
            "edge": edge,
            "mat_bounds": [
                tf["posX"] - half_width,
                tf["posX"] + half_width,
                edge,
                edge + 2 * half_depth,
            ],
            "bags": {
                p["guid"]: p.get("id", p["kind"])
                for p in seat["supplies"]
                if p["kind"] in ("terrain", "road")
            },
            "radius": min(
                math.dist(points[a][:3], points[b][:3])
                for a, b in zip(engine["cells"], engine["cells"][1:])
                if a in points and b in points
            )
            * 0.42,
            "character": character,
            "characters": characters,
            "map": seat["map"],
            "anchors": points,
            "counters": roles["counters"][color],
            "tracks": tracks,
            "rail": rail,
            "rail_id": board["rail_track"],
            "trains": dump["trains"][color],
            "support": support,
            "token": seat["support_marker"],
            "rows": row_points,
            "supplies": {p.get("id", p["kind"]): p["guid"] for p in seat["supplies"]},
            "rabbits": natives["rabbits"],
            "labs": lab_guids,
            "lab_points": labs,
            "columns": columns,
        }
    ref = next(iter(physical["seats"].values()))
    for group, name in ((engine["cells"], "칸"), (engine["edges"], "변")):
        for band, keys in enumerate(
            _bands(group, ref["anchors"], ref["radius"] / 2), 1
        ):
            for i, key in enumerate(keys, 1):
                physical["site_labels"][key] = f"{band}행 {i}번째 {name}"
    for space in rules.spaces:
        for i, slot in enumerate(space.slots, 1):
            labels[slot.id] = f"{i}번째 원"
    for board_rule in rules.personal_boards:
        for line in board_rule.rows:
            for i, slot in enumerate(line.slots, 1):
                labels[slot.id] = f"{i}번째 자리"
    for group, color_id in rules.rounds.solo.columns.items():
        labels[color_id] = labels[group]
        track = next((t for t in rules.tracks if t.group == group), None)
        if track and track.id in physical["icons"]:
            physical["icons"][color_id] = physical["icons"][track.id]
    return {"engine": engine, "table": physical}, assets


def _bands(ids, points, tolerance):
    rows = []
    for key in sorted(ids, key=lambda k: -points[k][2]):
        if not rows or abs(points[rows[-1][0]][2] - points[key][2]) > tolerance:
            rows.append([])
        rows[-1].append(key)
    return [sorted(row, key=lambda k: points[k][0]) for row in rows]
