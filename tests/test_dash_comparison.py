from test_dash_summary import write_json

from sweetlands.dash.summary import SummaryStore


def test_reference_reload_and_legacy_score_coverage(tmp_path):
    store = SummaryStore(tmp_path)
    path = tmp_path / "work/r2m/benchmarks.json"
    run = tmp_path / "runs/sample/eval"
    write_json(
        run / "past.json", {"episodes": [{"score": 5, "breakdown": {"item": 3}}]}
    )
    write_json(
        run / "current.json",
        {
            "overall": {
                "games": 1,
                "mean": 4,
                "progress": {
                    "1": {"roads": {"mean": 2}},
                    "final": {"roads": {"mean": 3}},
                },
            }
        },
    )
    old = store.read()
    assert old["comparison"] is None
    ref = {
        "metrics": {"roads": "Roads"},
        "games": [{"label": "Sample", "final": {"roads": 7}}],
    }
    write_json(path, ref)
    result = store.read()
    assert result["comparison"] == ref
    means = {
        row["label"].split("/")[-1]: row["progress"] for row in result["evaluations"]
    }
    assert means["past.json"]["final"] == {"item": 3, "score": 5}
    assert means["current.json"]["1"] == {"roads": 2}
    assert means["current.json"]["final"] == {"roads": 3, "score": 4}
    write_json(path, {"games": []})
    assert store.read()["comparison"] is None and store.read()["warnings"]
    path.unlink()
    assert store.read()["comparison"] is None and not store.read()["warnings"]
