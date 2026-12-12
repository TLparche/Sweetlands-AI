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
    assets = bind_hud({"icons": hud["icons"]}, save, base, [])
    labels = dict(base["labels"])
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
        labels.update({r.id: r.label or r.id for r in getattr(rules, group)})
    physical = {
        "roles": roles,
        "seats": {},
        "labels": labels,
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
        "card_icons": {
            ids[0]: name for name, ids in rules.meta.icon_tags.items() if len(ids) == 1
        },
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
    for deck in rules.solo_decks:
        row = physical["decks"][deck.id]
        notes = {
            c["GMNotes"]: c["GUID"] for c in objects[row["guid"]]["ContainedObjects"]
        }
        row["cards"] = {c.id: notes[c.label] for c in deck.cards}
    for space, slots in layout["slots"].items():
        physical["slots"][space] = {
            slot: anchor(objects[v["board"]], v["local"]) for slot, v in slots.items()
        }
    for color, seat in board["seats"].items():
        natives = layout["seats"][color]
        character = roles["board.character." + color.lower()][0]
        states = {int(i): o for i, o in objects[character].get("States", {}).items()}
        states[1] = objects[character]
        characters = {
            board["characters"][o["Nickname"]]: {"state": i, "guid": o["GUID"]}
            for i, o in states.items()
            if o["Nickname"] in board["characters"]
        }
        mat, estate = objects[seat["personal"]], objects[seat["map"]]
        graph = geo[seat["map"]]
        points = {}
        for index, key in graph["snap_to_id"].items():
            snap = graph["snaps"][int(index) - 1]
            points[key] = anchor(estate, snap["Position"])
            points[key].append(
                estate["Transform"]["rotY"] + snap.get("Rotation", {}).get("y", 0)
            )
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
        physical["seats"][color] = {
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
            "columns": [home(g) for g in seat["columns"]],
        }
    return {"engine": engine, "table": physical}, assets
