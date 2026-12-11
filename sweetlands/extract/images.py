import hashlib
import re
import shutil
from collections import defaultdict
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image


def cache_key(url):
    return re.sub(r"[^a-zA-Z0-9]", "", url).casefold()


def image_index(objects, cache):
    extensions = Image.registered_extensions()
    files = defaultdict(list)
    for path in sorted(cache.iterdir()):
        if path.suffix.lower() in extensions and path.is_file():
            files[path.stem.casefold()].append(path)
    urls = sorted({url for obj in objects for url in obj["image_urls"].values()})
    images, missing = {}, []
    for url in urls:
        matches = files[cache_key(url)]
        if len(matches) > 1:
            raise ValueError(f"ambiguous cache filename for {url}")
        if not matches:
            missing.append(url)
            continue
        path = matches[0]
        with Image.open(path) as image:
            images[url] = {"path": str(path.resolve()), "size": list(image.size)}
    return {"images": images, "missing": missing}


def _box(card, size):
    x, y = card["column"], card["row"]
    w, h = size
    cols, rows = card["num_width"], card["num_height"]
    if cols > w or rows > h:
        raise ValueError("sheet has more cells than pixels")
    return (x * w // cols, y * h // rows, (x + 1) * w // cols, (y + 1) * h // rows)


def _object_faces(obj, available):
    refs = obj["image_urls"]
    seen = set()
    for field, suffix in (("ImageURL", ""), ("ImageSecondaryURL", ".back")):
        prefix = f"CustomImage.{field}"
        variants = [
            (key.removeprefix(prefix), url)
            for key, url in refs.items()
            if (key == prefix or key.startswith(prefix + ".")) and url not in seen
        ]
        if not variants:
            continue
        guid = obj["guid"]
        if not guid or not re.fullmatch(r"[a-zA-Z0-9_-]+", guid):
            raise ValueError(f"invalid image object GUID at {obj['path']}")
        base = f"objects/{guid}{suffix}"
        for locale, url in variants:
            seen.add(url)
            yield url, f"{base}{locale}.png"
        if all(locale for locale, _ in variants):
            primary = next((url for _, url in variants if url in available), None)
            if primary:
                yield primary, f"{base}.png"


def _store(path, writer):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        writer(temp)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def make_crops(root, objects, card_data, image_data):
    plans = defaultdict(list)
    for card_id, card in card_data["by_id"].items():
        plans[card["face_url"]].append((f"cards/{card_id}.png", card_id, card))
        if card["back_url"]:
            plans[card["back_url"]].append(
                (None, card_id, card if card["unique_back"] else None)
            )
    for obj in objects:
        for url, name in _object_faces(obj, image_data["images"]):
            plans[url].append((name, obj["guid"], None))
    manifest = {}
    missing = []
    for url, jobs in sorted(plans.items()):
        source = image_data["images"].get(url)
        if source is None:
            missing.extend(
                {
                    "url": url,
                    "target_id": target,
                    "file": name,
                    "side": "back" if name is None or ".back." in name else "face",
                }
                for name, target, _ in jobs
            )
            continue
        path = Path(source["path"])
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        with Image.open(path) as image:
            full = (0, 0, *image.size)
            first_by_box = {}
            back_by_box = {}
            for name, target, card in jobs:
                box = _box(card, image.size) if card else full
                is_back = name is None
                if is_back:
                    if box not in back_by_box:
                        with image.crop(box).convert("RGBA") as pixels:
                            key = hashlib.sha256(
                                str(pixels.size).encode() + pixels.tobytes()
                            )
                        back_by_box[box] = f"backs/{key.hexdigest()}.png"
                    name = back_by_box[box]
                ref = {"url": url, "source_sha256": digest, "box": list(box)}
                if name in manifest:
                    entry = manifest[name]
                    if ref not in entry["sources"]:
                        if not is_back:
                            raise ValueError(f"conflicting crop sources for {name}")
                        entry["sources"].append(ref)
                    if target not in entry["target_ids"]:
                        entry["target_ids"].append(target)
                    continue
                dest = root / name
                if box in first_by_box:
                    _store(dest, partial(shutil.copyfile, first_by_box[box]))
                elif box == full and image.format == "PNG":
                    _store(dest, partial(shutil.copyfile, path))
                else:
                    with image.crop(box) as crop:
                        _store(dest, partial(crop.save, format="PNG"))
                first_by_box[box] = dest
                manifest[name] = {"target_ids": [target], "sources": [ref]}
    return {"files": manifest, "missing": missing}
