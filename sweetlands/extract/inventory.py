import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile


def read_json(path):
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def write_text(path, value, *, temp_dir=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=temp_dir or path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(value.encode("utf-8"))
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path, value):
    write_text(
        path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    )


def walk(parent, prefix="", ancestors=()):
    for field in ("ObjectStates", "ContainedObjects", "States", "ChildObjects"):
        children = parent.get(field) or []
        entries = (
            sorted(children.items())
            if isinstance(children, dict)
            else enumerate(children)
        )
        for index, obj in entries:
            path = f"{prefix}/{field}/{index}"
            yield path, ancestors, obj
            yield from walk(obj, path, (*ancestors, obj))


def fingerprint(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def assets(obj):
    def urls(value, path):
        if isinstance(value, dict):
            for key, child in value.items():
                yield from urls(child, (*path, key))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                yield from urls(child, (*path, str(index)))
        elif value and path[-1].lower().endswith("url"):
            field = ".".join(path)
            variants = re.split(r"\{([\w-]+)\}", value)
            if len(variants) > 1 and not variants[0]:
                for locale, url in zip(variants[1::2], variants[2::2]):
                    if url.strip():
                        yield f"{field}.{locale}", url.strip()
            else:
                yield field, value

    return dict(
        pair
        for key, value in obj.items()
        if key.startswith("Custom")
        for pair in urls(value, (key,))
    )


def inventory(save):
    objects = []
    for path, ancestors, obj in walk(save):
        script = obj.get("LuaScript") or ""
        xml = obj.get("XmlUI") or ""
        refs = assets(obj)
        images = {
            key: url
            for key, url in refs.items()
            if key.startswith(("CustomImage.", "CustomDeck."))
            or key.rsplit(".", 1)[-1] in {"DiffuseURL", "NormalURL", "ImageURL"}
        }
        objects.append(
            {
                "path": path,
                "ancestors": [p.get("GUID") for p in ancestors],
                "guid": obj.get("GUID"),
                "name": obj.get("Name", ""),
                "nickname": obj.get("Nickname", ""),
                "description": obj.get("Description", ""),
                "gm_notes": obj.get("GMNotes", ""),
                "tags": obj.get("Tags") or [],
                "script_sha256": fingerprint(script),
                "script_length": len(script),
                "has_xml_ui": bool(xml),
                "transform": obj.get("Transform", {}),
                "card_id": obj.get("CardID"),
                "deck_keys": sorted(obj.get("CustomDeck") or {}),
                "asset_urls": refs,
                "image_urls": images,
                "snap_count": len(obj.get("AttachedSnapPoints") or []),
            }
        )
    return {
        "global": {
            "script_sha256": fingerprint(save.get("LuaScript") or ""),
            "xml_ui_sha256": fingerprint(save.get("XmlUI") or ""),
        },
        "objects": objects,
    }


def _predicate(field, value):
    if field in {"name", "guid", "script_sha256", "snap_count"}:
        return lambda obj: obj[field] == value
    if field in {"nickname", "gm_notes", "path"}:
        regex = re.compile(value)
        return lambda obj: regex.search(obj[field]) is not None
    if field == "tags":
        required = {tag.casefold() for tag in value}
        return lambda obj: required.issubset(tag.casefold() for tag in obj["tags"])
    if field == "ancestor":
        return lambda obj: value in obj["ancestors"]
    raise ValueError(f"unknown role condition {field!r}")


def resolve_roles(objects, rules):
    result = {}
    for role, rule in rules.items():
        checks = [_predicate(k, v) for k, v in rule["match"].items()]
        matches = [
            obj["guid"] for obj in objects if all(check(obj) for check in checks)
        ]
        if None in matches or len(set(matches)) != len(matches):
            raise ValueError(f"ambiguous or missing GUID in role {role}")
        if len(matches) != rule["expected"]:
            raise ValueError(
                f"role {role} expected {rule['expected']}, matched {len(matches)}"
            )
        result[role] = matches
    return result


def candidates(objects):
    terms = Counter()
    for obj in objects:
        for field in ("nickname", "description"):
            for line in obj[field].splitlines():
                words = re.findall(r"[^\W_]+", line, re.UNICODE)
                if len(words) > 1 or (words and len(words[0]) >= 5):
                    terms[" ".join(words).casefold()] += 1
    return sorted(terms.items(), key=lambda pair: (-pair[1], pair[0]))
