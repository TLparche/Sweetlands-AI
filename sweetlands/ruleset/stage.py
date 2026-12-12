import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from .storage import format_ruleset, load_ruleset, read_json, ruleset_hash

INFO = Path("_stage") / "provenance.json"
LOG = Path("review") / "decisions.jsonl"


class StaleStage(RuntimeError):
    pass


def segment(value):
    return str(value).replace("~", "~0").replace("/", "~1")


def touched_items(log):
    keys = set()
    if log.is_file():
        for line in log.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line).get("item")
            if isinstance(item, str) and "/" in item:
                keys.add("/".join(item.split("/")[:2]))
    return keys


def proposal_files(root, batches):
    for batch in batches:
        folder = Path(root) / "transcription" / batch
        if not folder.is_dir():
            raise ValueError(f"missing proposal batch {batch}")
        for source in sorted(p for p in folder.iterdir() if p.is_dir()):
            for path in sorted(source.glob("*.json")):
                yield f"{batch}/{source.name}", path


def input_files(root, batches):
    root = Path(root)
    files = sorted((root / "ruleset").glob("*.json"))
    files += [path for _, path in proposal_files(root, batches)]
    if (root / LOG).is_file():
        files.append(root / LOG)
    return files


def input_digest(root, batches):
    root = Path(root)
    digest = hashlib.sha256()
    for path in input_files(root, batches):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _content(node, *, drafts=False):
    if isinstance(node, dict):
        result = {
            k: _content(v, drafts=drafts) for k, v in node.items() if k != "review"
        }
        review = node.get("review")
        if drafts and isinstance(review, dict) and review.get("status") == "draft":
            result["review"] = dict(review)
        return result
    if isinstance(node, list):
        return [_content(v, drafts=drafts) for v in node]
    return node


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def overlay(root, batches):
    root = Path(root)
    base = root / "ruleset"
    sections = {
        path.stem: read_json(path)
        for path in sorted(base.glob("*.json"))
        if path.stem != "expect"
    }
    touched = touched_items(root / LOG)
    offers = {}
    for source, path in proposal_files(root, batches):
        if path.stem not in sections:
            continue
        document = read_json(path)
        if not isinstance(document, dict):
            raise TypeError(f"{source}/{path.name}: expected an id-to-item object")
        for key, value in document.items():
            if not isinstance(value, dict) or value.get("id") != key:
                raise ValueError(f"{source}/{path.name}: item id mismatch for {key}")
            offers.setdefault((path.stem, key), []).append((source, value))
    report = {"applied": [], "kept": [], "conflicts": [], "unknown": []}
    for (section, key), options in sorted(offers.items()):
        name = f"{section}/{segment(key)}"
        top = sections[section]
        rows = [row for row in (top if isinstance(top, list) else [top])]
        match = [row for row in rows if row.get("id") == key]
        if not match:
            report["unknown"].append(name)
            continue
        if name in touched:
            report["kept"].append(name)
            continue
        if len({_canonical(_content(value)) for _, value in options}) > 1:
            report["conflicts"].append(
                {"item": name, "sources": [source for source, _ in options]}
            )
            continue
        source, value = options[0]
        row = match[0]
        meta = dict(
            row.get("review")
            or {"status": "draft", "source": "local", "pending": [], "note": ""}
        )
        meta["source"] = f"proposal:{source}"
        replacement = _content(value, drafts=True)
        draft = replacement.pop("review", {})
        if meta["status"] == "draft" and draft:
            pending = sorted(
                set(meta.get("pending", [])) | set(draft.get("pending", []))
            )
            meta.update(draft, pending=pending)
        replacement["review"] = meta
        row.clear()
        row.update(replacement)
        report["applied"].append({"item": name, "source": source})
    return sections, report


def build_stage(root, batches, out=None):
    root = Path(root)
    out = Path(out) if out else root / "ruleset-stage"
    digest = input_digest(root, batches)
    sections, report = overlay(root, batches)
    parent = out.parent
    parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=parent, prefix=".stage-"))
    try:
        for name, value in sections.items():
            (work / f"{name}.json").write_text(
                _canonical(value) + "\n", encoding="utf-8"
            )
        expect = root / "ruleset" / "expect.json"
        if expect.is_file():
            shutil.copyfile(expect, work / "expect.json")
        format_ruleset(work)
        rules = load_ruleset(work)
        info = {
            "batches": list(batches),
            "input_digest": digest,
            "ruleset_hash": ruleset_hash(rules),
            "report": report,
        }
        (work / INFO).parent.mkdir()
        (work / INFO).write_text(
            json.dumps(info, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        if out.exists():
            shutil.rmtree(out)
        os.replace(work, out)
    finally:
        if work.exists():
            shutil.rmtree(work)
    return info


def stage_info(stage):
    path = Path(stage) / INFO
    return read_json(path) if path.is_file() else None


def check_stage(root, stage=None):
    root = Path(root)
    stage = Path(stage) if stage else root / "ruleset-stage"
    info = stage_info(stage)
    if info is None:
        raise StaleStage(f"{stage.name} has no provenance; run sl-data stage")
    if input_digest(root, info["batches"]) != info["input_digest"]:
        raise StaleStage(f"{stage.name} is stale; run sl-data stage")
    return info


def effective_dir(root):
    override = os.environ.get("SWEETLANDS_RULESET")
    if override:
        return Path(override)
    root = Path(root)
    stage = root / "ruleset-stage"
    if stage.is_dir():
        check_stage(root, stage)
        return stage
    return root / "ruleset"
