import hashlib
import json
from collections.abc import Iterator


def load_save(data: bytes) -> dict:
    result = json.loads(data)
    if not isinstance(result, dict):
        raise TypeError("save must be a JSON object")
    return result


def dump_save(save: dict) -> bytes:
    return (
        json.dumps(save, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def script_sha256(script: str) -> str:
    if not isinstance(script, str):
        raise TypeError("script must be a string")
    return sha256(script.encode("utf-8"))


def child_path(path: str, key: str | int) -> str:
    return path + "/" + str(key).replace("~", "~0").replace("/", "~1")


def iter_objects(save: dict, path: str = "") -> Iterator[tuple[str, dict]]:
    for key in ("ObjectStates", "ContainedObjects", "States", "ChildObjects"):
        if key not in save:
            continue
        group = save[key]
        expected = dict if key == "States" else list
        group_path = child_path(path, key)
        if not isinstance(group, expected):
            raise TypeError(f"invalid object collection at {group_path}")
        entries = group.items() if key == "States" else enumerate(group)
        for index, obj in entries:
            obj_path = child_path(group_path, index)
            if not isinstance(obj, dict):
                raise TypeError(f"invalid object at {obj_path}")
            yield obj_path, obj
            yield from iter_objects(obj, obj_path)
