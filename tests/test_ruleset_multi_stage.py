import json
import shutil
from pathlib import Path

from sweetlands.ruleset.stage import build_stage, effective_dir
from sweetlands.ruleset.storage import read_json


def test_stage_keeps_explicit_draft_evidence(tmp_path, monkeypatch):
    monkeypatch.delenv("SWEETLANDS_RULESET", raising=False)
    source = Path(__file__).parent / "fixtures" / "ruleset_toy"
    base = shutil.copytree(source, tmp_path / "ruleset")
    batch = tmp_path / "transcription" / "batch" / "a"
    batch.mkdir(parents=True)
    row = read_json(base / "spaces.json")[0]
    review = {"status": "draft", "source": "crop:toy", "note": "checked", "pending": []}
    row["review"] = review
    row["slots"][0]["review"] = review
    proposal = json.dumps({row["id"]: row})
    (batch / "spaces.json").write_text(proposal, encoding="utf-8")
    build_stage(tmp_path, ["batch"])
    stage = effective_dir(tmp_path)
    result = next(s for s in read_json(stage / "spaces.json") if s["id"] == row["id"])
    assert result["review"] == result["slots"][0]["review"] == review
