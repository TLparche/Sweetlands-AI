from copy import deepcopy
from itertools import combinations

from sweetlands.ruleset.storage import _normalized

from .files import Conflict, digest


def segment(value):
    return str(value).replace("~", "~0").replace("/", "~1")


def walk(node, key):
    yield key, node
    for field, values in node.items():
        if not isinstance(values, list):
            continue
        for i, child in enumerate(values):
            if isinstance(child, dict) and (
                "id" in child or {"effect", "trigger"} <= child.keys()
            ):
                yield from walk(child, (*key, field, segment(child.get("id", i))))


def index(section, data):
    result = {}
    for top in data if isinstance(data, list) else [data]:
        for key, node in walk(top, (section, segment(top["id"]))):
            name = "/".join(key)
            if name in result:
                raise ValueError(f"중복 항목 경로 {name}")
            result[name] = node
    return result


def content(node):
    result = deepcopy(node)
    for _, child in walk(result, ()):
        child.pop("review", None)
    return result


def restore_reviews(new, old):
    result = deepcopy(new)
    previous = dict(walk(old, ()))
    for key, child in walk(result, ()):
        prior = previous.get(key, {})
        meta = review(prior).copy()
        if child != content(prior):
            meta["status"] = "draft"
        child["review"] = meta
    return result


def difference(left, right, path=""):
    if type(left) is type(right) and left == right:
        return []
    if isinstance(left, list) and isinstance(right, list):

        def mapping(values):
            if all(isinstance(v, dict) and "id" in v for v in values):
                return {v["id"]: v for v in values}
            return dict(enumerate(values))

        changes = difference(mapping(left), mapping(right), path)
        return changes or [
            {"path": path or "/", "kind": "order", "before": left, "after": right}
        ]
    if isinstance(left, dict) and isinstance(right, dict):
        result = []
        for key in sorted(left.keys() | right.keys(), key=str):
            field = f"{path}/{segment(key)}"
            if key not in left:
                result.append({"path": field, "kind": "add", "after": right[key]})
            elif key not in right:
                result.append({"path": field, "kind": "remove", "before": left[key]})
            else:
                result.extend(difference(left[key], right[key], field))
        return result
    return [{"path": path or "/", "kind": "change", "before": left, "after": right}]


def review(node):
    return node.get("review") or {
        "status": "draft",
        "source": "local",
        "pending": [],
        "note": "",
    }


def check_version(body, current):
    if body.get("version") != digest(current):
        raise Conflict("항목이 변경되었습니다. 다시 열어 확인하세요")


def normalize_section(ruleset, name):
    return _normalized(getattr(ruleset, name), review=True)


def projected(key, proposals):
    top = "/".join(key.split("/")[:2])
    return {
        source: records.get(key)
        for source, records in proposals.items()
        if top in records
    }


def comparisons(data, proposals):
    current = {s: difference(data, p) for s, p in proposals.items()}
    pairs = [
        {"left": a, "right": b, "diff": difference(proposals[a], proposals[b])}
        for a, b in combinations(proposals, 2)
    ]
    return current, pairs
