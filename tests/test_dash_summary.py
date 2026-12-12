import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from sweetlands.dash.metrics import MetricsWriter
from sweetlands.dash.summary import SummaryStore
from sweetlands.paths import private_dir


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def evaluation(scores):
    return {
        "agent": "fixture",
        "checkpoint": "sample",
        "episodes": [
            {"score": value, "character": "c1" if i % 2 == 0 else "c2"}
            for i, value in enumerate(scores)
        ],
        "overall": {"exceedance": {}},
    }


def test_summary_groups_scores_thresholds_and_runs(tmp_path):
    run = tmp_path / "runs" / "sample"
    path = run / "eval" / "result.json"
    write_json(path, evaluation([-10, 250, 300, 304]))
    bench = tmp_path / "work/t18/eval/sample-bench.json"
    write_json(
        bench,
        {
            "decisions_per_second": 42,
            "games_per_second": 5,
            "clone_microseconds": 11,
            "scores": {"c1": {"mean": 9}},
        },
    )
    write_json(
        tmp_path / "ruleset/characters.json", [{"id": "c1", "label": "시험 항목"}]
    )
    writer = MetricsWriter(run)
    row = {
        "games": 4,
        "p10": -10,
        "p50": 40,
        "p90": 180,
        "gt250": 0.25,
        "gt300": 0,
        "by_character": {"c1": {"mean": 42}},
        "loss": 0.2,
    }
    writer.write(step=20, mean=100, **row)
    writer.write(step=10, mean=230, **row)
    writer.write(step=20, mean=120, **row)

    summary = SummaryStore(tmp_path).read()
    (result,) = summary["evaluations"]
    assert result["agent"] == "fixture"
    assert result["checkpoint"] == "sample"
    assert result["run"] == "sample"
    assert result["overall"] == pytest.approx(
        {
            "games": 4,
            "mean": 211,
            "std": (sum((v - 211) ** 2 for v in [-10, 250, 300, 304]) / 4) ** 0.5,
            "p10": 68,
            "p50": 275,
            "p90": 302.8,
            "gt250": 0.5,
            "gt300": 0.25,
        }
    )
    first, second = result["by_character"]
    assert (first["character"], first["gt250"], first["gt300"], first["games"]) == (
        "c1",
        0.5,
        0,
        2,
    )
    assert (second["character"], second["mean"], second["gt300"]) == ("c2", 277, 0.5)
    assert summary["character_names"] == {"c1": "시험 항목"}
    (group,) = summary["runs"]
    assert group["name"] == "sample"
    assert group["evaluations"] == [result["label"]]
    assert [p["step"] for p in group["points"]] == [10, 20]
    point = group["points"][-1]
    assert (point["mean"], point["loss"], point["by_character"]) == (
        120,
        0.2,
        row["by_character"],
    )
    assert point["time"].endswith("+00:00")
    assert summary["best"] == {
        "label": result["label"],
        "mean": 211,
        "gt250": 0.5,
        "gt300": 0.25,
    }
    assert summary["benchmarks"][0]["decisions_per_second"] == 42
    assert summary["warnings"] == []


def test_config_cache_updates_and_removals(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text(
        '[dash]\nsources=["custom/*.json","custom/result.json"]\n'
        '[dash.character_names]\nc1="A"\n',
        encoding="utf-8",
    )
    path = tmp_path / "custom/result.json"
    doc = evaluation([251, 303])
    doc["overall"]["exceedance"] = {"250.0": 0.75}
    write_json(path, doc)
    write_json(tmp_path / "runs/hidden/eval/another.json", evaluation([500]))
    store = SummaryStore(tmp_path)
    summary = store.read()
    assert summary["character_names"] == {"c1": "A"}
    assert len(summary["evaluations"]) == 1
    assert summary["best"]["gt250"] == 0.75
    assert summary["best"]["gt300"] == 0.5
    with monkeypatch.context() as patch:

        def unexpected(*_):
            pytest.fail("unchanged result read from disk")

        patch.setattr("sweetlands.dash.summary._checked_result", unexpected)
        with ThreadPoolExecutor(max_workers=3) as pool:
            assert all(s == summary for s in pool.map(lambda _: store.read(), range(6)))

    old = path.stat()
    write_json(path, evaluation([17]))
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns + 2_000_000_000))
    assert store.read()["best"]["mean"] == 17
    path.unlink()
    assert store.read()["best"] is None
    config.write_text('[dash]\nsources=["runs/*/eval/*.json"]', encoding="utf-8")
    changed = store.read()
    assert changed["best"]["mean"] == 500
    assert changed["runs"][0]["name"] == "hidden"
    assert changed["runs"][0]["points"] == []


def test_live_records_and_incomplete_writes(tmp_path):
    writer = MetricsWriter(tmp_path / "runs/test")
    row = {
        "step": 1,
        "games": 1,
        "mean": -4,
        "p10": -4,
        "p50": -4,
        "p90": -4,
        "gt250": 0,
        "gt300": 0,
    }
    writer.write(**row)
    prior = writer.path.read_bytes()
    with pytest.raises(ValueError):
        writer.write(**row, loss=float("nan"))
    assert writer.path.read_bytes() == prior
    with writer.path.open("ab") as stream:
        stream.write(b'{"step":')
    bad = tmp_path / "work/t13/eval/invalid.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{")
    store = SummaryStore(tmp_path)
    result = store.read()
    assert result["best"]["mean"] == -4
    assert len(result["warnings"]) == 2
    writer.path.write_bytes(prior)
    writer.write(**(row | {"step": 2, "mean": 8}))
    bad.unlink()
    updated = store.read()
    assert updated["warnings"] == []
    assert updated["best"]["mean"] == 8
    assert len(updated["runs"][0]["points"]) == 2


@pytest.mark.private
def test_private_dashboard_summary():
    summary = SummaryStore(private_dir()).read()
    assert summary["evaluations"]
    assert summary["best"]
    assert summary["warnings"] == []
    json.dumps(summary, allow_nan=False)
