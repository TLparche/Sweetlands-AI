import json
import shutil
from functools import partial
from pathlib import Path

import pytest

from sweetlands.engine import Game, GameSpec, Procedure
from sweetlands.eval import evaluate, summarize
from sweetlands.eval.cli import main
from sweetlands.eval.common import character_factories, check_output
from sweetlands.ruleset import load_ruleset, ruleset_hash

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"


def build_factory(ruleset, character_id):
    assert character_id in {c.id for c in ruleset.characters}
    return partial(Game, GameSpec(ruleset), procedure=Procedure(free_limit=0))


def test_summary_strict_thresholds_and_quantiles():
    rows = [{"score": x, "seconds": 1, "decisions": 3} for x in (0, 2, 2, 4)]
    result = summarize(rows, [2, 4], [0.25, 0.5])
    assert result["mean"] == 2
    assert result["std"] == pytest.approx(2**0.5)
    assert result["quantiles"] == {"0.25": 1.5, "0.5": 2}
    assert result["exceedance"] == {"2": 0.25, "4": 0}
    assert result["decisions_per_game"] == 3 and result["seconds_per_game"] == 1


@pytest.mark.parametrize("agent", ["random", "greedy", "rollout"])
def test_character_grid_and_parallel_results(tmp_path, agent):
    directory = tmp_path / "rules"
    shutil.copytree(TOY, directory)
    path = directory / "characters.json"
    (first,) = json.loads(path.read_text("utf-8"))
    second = {**first, "id": "c2", "starting_resources": {}}
    path.write_text(json.dumps([first, second]), encoding="utf-8")
    digest, factories = character_factories(directory)
    assert digest == ruleset_hash(load_ruleset(directory))
    assert factories["c1"](6).observe(0)["resources"].sum() > 0
    assert factories["c2"](6).observe(0)["resources"].sum() == 0
    seeds = [13, 29, 42]
    a, b = (
        evaluate(
            factories,
            seeds,
            ruleset_hash=digest,
            procs=n,
            thresholds=[3],
            checkpoint="test",
            agent=agent,
        )
        for n in (1, 2)
    )
    assert [r["character"] for r in a["by_character"]] == ["c1", "c2"]
    assert a["engine_configs"] == b["engine_configs"]
    assert len({config["ruleset_hash"] for config in a["engine_configs"]}) == 2
    for result in (a, b):
        assert result["overall"]["games"] == 6 and result["checkpoint"] == "test"
        assert result["games_per_second"] > 0
        assert [(r["character"], r["seed"]) for r in result["episodes"]] == [
            (c, s) for c in ("c1", "c2") for s in seeds
        ]
    for x, y in zip(a["episodes"], b["episodes"], strict=True):
        assert {k: v for k, v in x.items() if k != "seconds"} == {
            k: v for k, v in y.items() if k != "seconds"
        }


def test_cli_writes_report(tmp_path, capsys):
    output = tmp_path / "out" / "report.json"
    assert (
        main(
            [
                "--ruleset",
                str(TOY),
                "--factory",
                f"{__name__}:build_factory",
                "--seeds",
                "3",
                "8",
                "--thresholds",
                "1",
                "--output",
                str(output),
            ]
        )
        == 0
    )
    result = json.loads(output.read_text("utf-8"))
    assert result["seeds"] == [3, 8]
    assert result["overall"]["games"] == 2
    assert result["factory"] == f"{__name__}:build_factory"
    assert result["engine_configs"][0]["procedure_config"]["free_limit"] == 0
    assert "캐릭터" in capsys.readouterr().out


def test_private_output_guard(tmp_path, monkeypatch):
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="outside the repository"):
        check_output(tmp_path / "ruleset", TOY.parent / "report.json")
