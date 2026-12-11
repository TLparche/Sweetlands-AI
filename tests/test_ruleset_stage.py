import json
import shutil
from pathlib import Path

import pytest

from sweetlands.ruleset import load_ruleset
from sweetlands.ruleset.cli import main
from sweetlands.ruleset.stage import (
    StaleStage,
    build_stage,
    check_stage,
    effective_dir,
    stage_info,
)

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"

PROPOSAL = {
    "s1": {
        "id": "s1",
        "slots": [{"id": "base", "cost": []}],
        "rewards": [{"op": "gain", "res": {"r2": 3}}],
    }
}


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("SWEETLANDS_RULESET", raising=False)
    shutil.copytree(TOY, tmp_path / "ruleset")
    folder = tmp_path / "transcription" / "b1" / "a"
    folder.mkdir(parents=True)
    write(folder / "spaces.json", PROPOSAL)
    write(folder / "notes.json", {"s1": "free text"})
    return tmp_path


def write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def space(directory, key):
    return next(s for s in load_ruleset(directory).spaces if s.id == key)


def test_overlay_applies_untouched_items(root):
    info = build_stage(root, ["b1"])
    stage = root / "ruleset-stage"
    assert [a["item"] for a in info["report"]["applied"]] == ["spaces/s1"]
    rewards = space(stage, "s1").model_dump(mode="json", exclude_none=True)["rewards"]
    assert rewards == [{"op": "gain", "res": {"r2": 3}}]
    assert space(stage, "s1").review.source == "proposal:b1/a"
    assert space(stage, "s2") == space(root / "ruleset", "s2")
    assert json.loads((stage / "expect.json").read_text("utf-8")) == json.loads(
        (root / "ruleset" / "expect.json").read_text("utf-8")
    )
    assert stage_info(stage)["ruleset_hash"] == info["ruleset_hash"]


def test_reviewed_items_win(root):
    log = root / "review" / "decisions.jsonl"
    log.parent.mkdir()
    log.write_text(json.dumps({"item": "spaces/s1/slots/base"}) + "\n", "utf-8")
    info = build_stage(root, ["b1"])
    assert info["report"]["kept"] == ["spaces/s1"]
    assert space(root / "ruleset-stage", "s1") == space(root / "ruleset", "s1")


def test_conflicting_sources_keep_base(root):
    other = root / "transcription" / "b2" / "a"
    other.mkdir(parents=True)
    changed = json.loads(json.dumps(PROPOSAL))
    changed["s1"]["rewards"][0]["res"]["r2"] = 4
    write(other / "spaces.json", changed)
    info = build_stage(root, ["b1", "b2"])
    assert info["report"]["conflicts"] == [
        {"item": "spaces/s1", "sources": ["b1/a", "b2/a"]}
    ]
    assert space(root / "ruleset-stage", "s1") == space(root / "ruleset", "s1")


def test_unknown_and_mismatched_ids(root):
    folder = root / "transcription" / "b1" / "a"
    write(folder / "spaces.json", {"zz": {"id": "zz"}})
    assert build_stage(root, ["b1"])["report"]["unknown"] == ["spaces/zz"]
    write(folder / "spaces.json", {"s1": {"id": "s2"}})
    with pytest.raises(ValueError):
        build_stage(root, ["b1"])


def test_stale_detection_and_effective_dir(root, monkeypatch):
    assert effective_dir(root) == root / "ruleset"
    build_stage(root, ["b1"])
    assert effective_dir(root) == root / "ruleset-stage"
    check_stage(root)
    write(root / "transcription" / "b1" / "a" / "extra.json", {})
    with pytest.raises(StaleStage):
        effective_dir(root)
    monkeypatch.setenv("SWEETLANDS_RULESET", str(root / "ruleset"))
    assert effective_dir(root) == root / "ruleset"


def test_rebuild_is_deterministic(root):
    first = build_stage(root, ["b1"])
    files = {p.name: p.read_bytes() for p in (root / "ruleset-stage").glob("*.json")}
    second = build_stage(root, ["b1"])
    assert first == second
    assert files == {
        p.name: p.read_bytes() for p in (root / "ruleset-stage").glob("*.json")
    }


def test_cli(root, capsys):
    assert main(["stage", "--root", str(root), "--batch", "b1", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["report"]["applied"]) == 1
    assert main(["stage", "--root", str(root)]) == 1
    assert main(["stage", "--root", str(root), "--batch", "nope"]) == 1
