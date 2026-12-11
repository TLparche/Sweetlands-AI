import math
from pathlib import PurePosixPath

from PIL import Image

from .files import checked, load


def pixel(matrix, point):
    x, z = point
    return [a * x + b * z + c for a, b, c in matrix]


def estimate(points, width, height):
    xs, zs = zip(*points)
    span = max(xs) - min(xs), max(zs) - min(zs)
    scale = (
        min((dim - 1) / extent for dim, extent in zip((width, height), span) if extent)
        if any(span)
        else 1
    )
    return [
        [scale, 0, (width - 1 - scale * (min(xs) + max(xs))) / 2],
        [0, -scale, (height - 1 + scale * (min(zs) + max(zs))) / 2],
    ]


def calibrate(matrix, local, pixels):
    p, q = (complex(*pixel(matrix, v)) for v in local)
    a, b = (complex(*v) for v in pixels)
    if p == q or a == b:
        raise ValueError("서로 다른 기준점 두 개를 선택하세요")
    ratio = (b - a) / (q - p)
    offset = a - ratio * p
    columns = [complex(x, y) * ratio for x, y in zip(*matrix)]
    columns[-1] += offset
    return [[c.real for c in columns], [c.imag for c in columns]]


def image_file(root, name):
    path = checked(root, name)
    if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
        raise ValueError("지원하지 않는 이미지 형식입니다")
    return path


def calibration_error(graph, cal, base):
    snaps = {key: int(n) - base for n, key in graph["snap_to_id"].items()}
    distances = []
    for mark in cal["check"]:
        if mark["hex"] not in snaps:
            return math.inf
        position = graph["snaps"][snaps[mark["hex"]]]["Position"]
        predicted = pixel(cal["matrix"], [position["x"], position["z"]])
        distances.append(math.dist(predicted, mark["pixel"]))
    return sum(distances)


def map_view(root, guid=None, region_image=None):
    geometry = load(checked(root, "inventory/geometry.json"), {})
    maps = geometry.get("maps", {})
    if not maps:
        return {"guids": [], "points": []}
    cal = load(checked(root, "review/map-calibration.json"), {})
    image = cal.get("image") or region_image
    image_guid = PurePosixPath(image).stem if image else None
    base = geometry.get("snap_index_base", 1)
    default_guid = cal.get("guid") or image_guid
    if default_guid not in maps:
        default_guid = (
            min(maps, key=lambda g: calibration_error(maps[g], cal, base))
            if cal.get("check")
            else next(iter(maps))
        )
    guid = guid or default_guid
    graph = maps[guid]
    if not image or guid != default_guid:
        image = f"crops/objects/{guid}.png"
    points = []
    for snap, key in graph["snap_to_id"].items():
        pos = graph["snaps"][int(snap) - base]["Position"]
        points.append(
            {
                "id": key,
                "snap": int(snap),
                "local": [pos["x"], pos["z"]],
                "axial": graph["hexes"].get(key, {}).get("axial"),
            }
        )
    path = image_file(root, image)
    size = [1000, 800]
    if path.is_file():
        with Image.open(path) as raster:
            size = list(raster.size)
    else:
        image = None
    calibrated = bool(image and image == cal.get("image") and default_guid == guid)
    matrix = (
        cal["matrix"] if calibrated else estimate([p["local"] for p in points], *size)
    )
    for point in points:
        point["pixel"] = pixel(matrix, point["local"])
    segments = [
        [pixel(matrix, graph["vertices"][v]["local_xz"]) for v in edge["vertices"]]
        for edge in graph.get("edges", {}).values()
    ]
    return {
        "guids": list(maps),
        "guid": guid,
        "points": points,
        "segments": segments,
        "size": size,
        "image": image,
        "matrix": matrix,
        "calibrated": calibrated,
    }


def new_calibration(view, marks):
    if not view.get("image") or not isinstance(marks, list) or len(marks) != 2:
        raise ValueError("두 기준점과 기준 이미지가 필요합니다")
    locations = {p["id"]: p for p in view["points"] if p["axial"] is not None}
    local, pixels = [], []
    for mark in marks:
        local.append(locations[mark["hex"]]["local"])
        coord = mark["pixel"]
        if (
            not isinstance(coord, list)
            or len(coord) != 2
            or any(
                type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v < dim
                for v, dim in zip(coord, view["size"])
            )
        ):
            raise ValueError("이미지 안의 기준점을 지정하세요")
        pixels.append(coord)
    return {
        "image": view["image"],
        "matrix": calibrate(view["matrix"], local, pixels),
        "check": marks,
    }
