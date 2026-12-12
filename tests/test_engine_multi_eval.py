import json

from test_engine_multi_rules import rules

from sweetlands.dash.sources import read_result
from sweetlands.eval.cli import main


def test_seat_evaluation_and_dashboard(tmp_path):
    directory = tmp_path / "rules"
    directory.mkdir()
    for key, data in (
        rules().model_dump(mode="json", by_alias=True, exclude_none=True).items()
    ):
        (directory / f"{key}.json").write_text(json.dumps(data), encoding="utf8")
    for agent in ("greedy", "random"):
        report = tmp_path / (agent + ".json")
        assert (
            main(
                [
                    "--players",
                    "2",
                    "--ruleset",
                    str(directory),
                    "--agent",
                    agent,
                    "--games",
                    "2",
                    "--procs",
                    "2",
                    "--output",
                    str(report),
                ]
            )
            == 0
        )
        assert read_result(report)[0] == "evaluation"
        data = json.loads(report.read_bytes())
        assert len(data["episodes"]) == 4
        assert data["games"] == data["overall"]["games"] == 2
        assert (
            data["benchmark"]["decisions_per_second"] > 0
            and data["games_per_second"] > 0
        )
        for i, seat in enumerate(data["by_seat"]):
            rows = [r for r in data["episodes"] if r["seat"] == i]
            assert seat["win_rate"] == sum(row["won"] for row in rows) / len(rows)
            assert seat["mean"] == sum(row["score"] for row in rows) / len(rows)
