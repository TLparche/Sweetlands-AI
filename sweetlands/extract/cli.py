import argparse
import sys

from sweetlands.paths import PrivateDataMissing, private_dir, private_path

from .cards import card_index
from .geometry import build_geometry
from .images import image_index, make_crops
from .inventory import (
    candidates,
    inventory,
    read_json,
    resolve_roles,
    write_json,
    write_text,
)

STEPS = (
    "inventory",
    "roles",
    "geometry",
    "cards",
    "images",
    "crops",
    "candidates",
    "all",
)


def extract(command):
    root = private_dir()
    folder = root / "inventory"
    save = read_json(private_path("source_save"))
    data = inventory(save)
    objects = data["objects"]
    if command in ("all", "inventory"):
        write_json(folder / "objects.json", data)
    if command in ("all", "roles", "geometry"):
        spec = read_json(folder / "role-rules.json")
        roles = resolve_roles(objects, spec["rules"])
        if command in ("all", "roles"):
            write_json(folder / "roles.json", roles)
        if command in ("all", "geometry"):
            write_json(
                folder / "geometry.json", build_geometry(save, roles, spec["geometry"])
            )
    if command in ("all", "cards", "crops"):
        cards = card_index(save)
        if command in ("all", "cards"):
            write_json(folder / "cards.json", cards)
    if command in ("all", "images", "crops"):
        images = image_index(objects, private_path("tts_images"))
        if command in ("all", "images"):
            write_json(folder / "images.json", images)
        if command in ("all", "crops"):
            output = root / "crops"
            write_json(
                output / "manifest.json", make_crops(output, objects, cards, images)
            )
    if command in ("all", "candidates"):
        lines = "".join(f"{count}\t{term}\n" for term, count in candidates(objects))
        folder.mkdir(parents=True, exist_ok=True)
        write_text(root / "denylist" / "candidates.txt", lines, temp_dir=folder)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sl-extract")
    parser.add_argument("command", choices=STEPS)
    args = parser.parse_args(argv)
    try:
        extract(args.command)
    except (PrivateDataMissing, OSError, ValueError, KeyError) as exc:
        print(f"sl-extract: {exc}", file=sys.stderr)
        return 1
    return 0
