import json
from pathlib import Path

from pydantic import ValidationError

from sweetlands.ruleset.models import Ruleset
from sweetlands.ruleset.storage import canonical_json, read_ruleset
from sweetlands.ruleset.validation import validate

from .files import Conflict, checked, commit, digest, load, log_records, recover, writer
from .items import (
    check_version,
    comparisons,
    content,
    index,
    normalize_section,
    projected,
    restore_reviews,
    review,
    segment,
)
from .maps import map_view, new_calibration
from .preview import preview
from .rulings import read_rulings


class ReviewStore:
    def __init__(self, root, batch):
        self.root = Path(root).resolve()
        if not batch or any(c in batch for c in "/\\:") or batch in (".", ".."):
            raise ValueError("배치 이름을 확인하세요")
        self.batch = batch
        if self.path("review/transaction.json").exists():
            with writer(self.root):
                recover(self.root)

    def path(self, name):
        return checked(self.root, name)

    def rules_directory(self):
        directory = self.path("ruleset")
        for path in directory.glob("*.json"):
            self.path("ruleset/" + path.name)
        return directory

    def rules(self):
        return read_ruleset(self.rules_directory())

    def validation(self):
        self.path("inventory/cards.json")
        return validate(self.rules_directory(), allow_draft=True)

    def proposals(self, section, rules):
        batch = self.path(f"transcription/{self.batch}")
        result = {}
        if not batch.is_dir():
            return result
        top = getattr(rules, section)
        models = {v.id: type(v) for v in (top if isinstance(top, list) else [top])}
        for folder in sorted(batch.iterdir()):
            document = load(
                self.path(f"transcription/{self.batch}/{folder.name}/{section}.json"),
                {},
            )
            records = {}
            for key, obj in document.items():
                if key not in models:
                    continue
                try:
                    obj = models[key].model_validate_json(json.dumps(obj))
                    obj = json.loads(canonical_json(obj))
                except ValidationError:
                    pass
                if not isinstance(obj, dict) or obj.get("id") != key:
                    raise ValueError("제안 ID와 항목 ID가 일치해야 합니다")
                records.update(index(section, content(obj)))
            if records:
                result[folder.name] = records
        return result

    def listing(self):
        rules, names = self.rules()
        rows = []
        for section in names:
            proposals = self.proposals(section, rules)
            for key, node in index(section, normalize_section(rules, section)).items():
                meta = review(node)
                rows.append(
                    {
                        "key": key,
                        "section": section,
                        "label": node.get("label", ""),
                        "status": meta["status"],
                        "pending": meta.get("pending", []),
                        "different": any(
                            proposal != content(node)
                            for proposal in projected(key, proposals).values()
                        ),
                    }
                )
        return {"items": rows, "batch": self.batch, "validation": self.validation()}

    def regions(self, key):
        regions = load(self.path("review/regions.json"), {})
        while "/" in key:
            if key in regions:
                return regions[key]
            key = key.rsplit("/", 1)[0]
        return []

    def item(self, key):
        section = key.split("/")[0]
        rules, names = self.rules()
        if section not in names:
            raise KeyError(section)
        node = index(section, normalize_section(rules, section))[key]
        data = content(node)
        proposals = projected(key, self.proposals(section, rules))
        diffs, pairs = comparisons(data, proposals)
        return {
            "key": key,
            "version": digest(node),
            "data": data,
            "review": review(node),
            "regions": self.regions(key),
            "preview": preview(data),
            "proposals": proposals,
            "diffs": diffs,
            "pairs": pairs,
            "proposal_versions": {s: digest(p) for s, p in proposals.items()},
        }

    def change_item(self, body):
        key, action = body["item"], body["action"]
        note = body.get("note", "")
        if not isinstance(note, str):
            raise TypeError("메모는 문자열이어야 합니다")
        section = key.split("/")[0]
        if section not in Ruleset.model_fields:
            raise KeyError(section)
        target = f"ruleset/{section}.json"
        previous = digest(load(self.path(target)))
        rules, names = self.rules()
        if section not in names:
            raise KeyError(section)
        data = normalize_section(rules, section)
        nodes = index(section, data)
        node = nodes[key]
        check_version(body, node)
        before = dict(node)
        meta = dict(review(node))
        if action in ("edit", "adopt"):
            if action == "adopt":
                value = projected(key, self.proposals(section, rules))[body["source"]]
                if digest(value) != body["proposal_version"]:
                    raise Conflict("제안이 변경되었습니다. 다시 열어 확인하세요")
            else:
                value = body["data"]
            if (
                not isinstance(value, dict)
                or value.get("id") != node.get("id")
                or value != content(value)
            ):
                raise ValueError(
                    "기존 ID를 유지하고 검수 정보는 동작 버튼으로 변경하세요"
                )
            replacement = restore_reviews(value, node)
            node.clear()
            node.update(replacement)
            for ancestor, parent in nodes.items():
                if key.startswith(ancestor + "/"):
                    parent["review"] = dict(review(parent), status="draft")
            meta["status"] = "draft"
        elif action == "approve":
            meta["status"] = "reviewed"
        elif action == "dispute":
            if not note.strip():
                raise ValueError("이의 사유를 입력하세요")
            meta.update(status="disputed", note=note)
        elif action == "note":
            meta["note"] = note
        else:
            raise ValueError("알 수 없는 동작입니다")
        node["review"] = meta
        candidate = rules.model_dump(mode="json", exclude_none=True)
        candidate[section] = data
        parsed = Ruleset.model_validate_json(json.dumps(candidate, allow_nan=False))
        document = normalize_section(parsed, section)
        after = index(section, document)[key]
        commit(
            self.root,
            key,
            action,
            before,
            after,
            note,
            target=target,
            document=document,
            previous=previous,
            **({"source": body["source"]} if action == "adopt" else {}),
        )

    def glossary(self):
        records = load(self.path("transcription/glossary.json"), [])
        history = {
            r["item"]: r
            for r in log_records(self.path("review/decisions.jsonl"))
            if r["action"].startswith("glossary_")
        }
        rows = []
        for entry in records:
            last = history.get("glossary/" + segment(entry["id"]), {})
            approved = last.get("action") == "glossary_approve" and last.get(
                "after_hash"
            ) == digest(entry)
            rows.append(
                {"entry": entry, "version": digest(entry), "approved": approved}
            )
        return rows

    def change_glossary(self, body):
        path = "transcription/glossary.json"
        entries = load(self.path(path), [])
        previous = digest(entries)
        entry = next((v for v in entries if v["id"] == body["id"]), None)
        if entry is None:
            raise KeyError(body["id"])
        check_version(body, entry)
        before = dict(entry)
        action = body["action"]
        if action == "glossary_edit":
            meaning, dsl = body["meaning"], body["dsl"]
            if not isinstance(meaning, str) or not meaning.strip():
                raise ValueError("의미를 입력하세요")
            entry.update(meaning=meaning, dsl=dsl)
        elif action != "glossary_approve":
            raise ValueError("알 수 없는 용어집 동작입니다")
        commit(
            self.root,
            "glossary/" + segment(entry["id"]),
            action,
            before,
            entry,
            "",
            target=path if action == "glossary_edit" else None,
            document=entries if action == "glossary_edit" else None,
            previous=previous,
        )

    def rulings(self):
        choices = {
            r["item"]: r["choice"]
            for r in log_records(self.path("review/decisions.jsonl"))
            if r["action"] == "ruling"
        }
        rows = read_rulings(self.path("rulings.yaml"))
        for row in rows:
            row["choice"] = choices.get("rulings/" + segment(row["id"]))
            row["version"] = digest(row)
        return rows

    def choose_ruling(self, body):
        row = next((r for r in self.rulings() if r["id"] == body["id"]), None)
        if row is None:
            raise KeyError(body["id"])
        row.pop("version")
        check_version(body, row)
        if body["choice"] not in row["candidates"]:
            raise ValueError("판정 후보를 선택하세요")
        commit(
            self.root,
            "rulings/" + segment(row["id"]),
            "ruling",
            row,
            dict(row, choice=body["choice"]),
            "",
            choice=body["choice"],
        )

    def map(self, key, guid=None):
        if not key.startswith("maps/"):
            raise ValueError("맵을 선택하세요")
        regions = self.regions(key)
        image = next((r["image"] for r in regions if r.get("image")), None)
        return map_view(self.root, guid, image)

    def act(self, body):
        with writer(self.root):
            recover(self.root)
            action = body["action"]
            if action.startswith("glossary_"):
                self.change_glossary(body)
            elif action == "ruling":
                self.choose_ruling(body)
            elif action == "calibrate":
                path = "review/map-calibration.json"
                view = self.map(body["item"], body["guid"])
                before = load(self.path(path))
                check_version(body, view)
                data = new_calibration(view, body["marks"])
                commit(
                    self.root,
                    body["item"],
                    action,
                    before,
                    data,
                    "",
                    target=path,
                    document=data,
                    previous=digest(before),
                )
            else:
                self.change_item(body)
            return {"validation": self.validation()}
