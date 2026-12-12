import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .dsl import Model
from .models import Ruleset


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _reject_number(value):
    raise ValueError(f"expected an integer, got {value}")


def read_json(path):
    try:
        return json.loads(
            Path(path).read_text(encoding="utf-8-sig"),
            object_pairs_hook=_object,
            parse_float=_reject_number,
            parse_constant=_reject_number,
        )
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def read_ruleset(directory):
    root = Path(directory)
    if not root.is_dir():
        raise ValueError("expected a ruleset directory")
    sections = {}
    for path in sorted(root.glob("*.json")):
        if path.name != "expect.json":
            sections[path.stem] = read_json(path)
    return Ruleset.model_validate_json(json.dumps(sections)), sections.keys()


def load_ruleset(directory):
    return read_ruleset(directory)[0]


def _compact(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _normalized(value, review):
    if isinstance(value, Model):
        result = {}
        for name, field in type(value).model_fields.items():
            item = getattr(value, name)
            if item is None or (name == "review" and not review):
                continue
            data = _normalized(item, review)
            options = field.json_schema_extra or {}
            if options.get("x-unordered-values"):
                data = {key: sorted(values) for key, values in data.items()}
            if options.get("x-unordered"):
                data.sort(
                    key=lambda v: (
                        v["id"] if isinstance(v, dict) and "id" in v else _compact(v)
                    )
                )
            result[field.alias or name] = data
        return result
    if isinstance(value, dict):
        return {str(k): _normalized(v, review) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalized(item, review) for item in value]
    return value


def canonical_json(ruleset: Ruleset) -> str:
    return _compact(_normalized(ruleset, review=False))


def ruleset_hash(ruleset: Ruleset) -> str:
    return hashlib.sha256(canonical_json(ruleset).encode("utf-8")).hexdigest()


def expected_counts(directory):
    path = Path(directory) / "expect.json"
    if not path.exists():
        return {}
    expected = read_json(path)
    if not isinstance(expected, dict):
        raise TypeError("expect.json must contain a section-to-count object")
    for name, count in expected.items():
        if name not in Ruleset.model_fields or type(count) is not int or count < 0:
            raise ValueError(f"expect.json: invalid expectation for {name}")
    return expected


def format_ruleset(directory):
    root = Path(directory)
    ruleset, names = read_ruleset(root)
    normalized = _normalized(ruleset, review=True)
    documents = {name: normalized.get(name, []) for name in names}
    if (root / "expect.json").exists():
        documents["expect"] = expected_counts(root)
    for name, value in documents.items():
        target = root / f"{name}.json"
        content = (
            json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        ).encode()
        if content == target.read_bytes():
            continue
        with NamedTemporaryFile(dir=root, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            temporary.write_bytes(content)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
