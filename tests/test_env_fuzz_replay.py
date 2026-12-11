import json
from functools import partial
from pathlib import Path

import pytest

from sweetlands.engine import Game, GameSpec, Procedure
from sweetlands.eval.audit import check_trace, fuzz_game, minimize
from sweetlands.eval.fuzz import main
from sweetlands.eval.replay import Replay
from sweetlands.ruleset import load_ruleset

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"


def test_golden_replay_roundtrip_and_context(tmp_path, capsys):
    spec = GameSpec(load_ruleset(TOY))
    make_game = partial(Game, spec)
    actions = [36, 35, 34, 0, 27, 29, 24, 17, 4, 11, 9, 6, 27, 35, 6]
    trace = Replay.capture(make_game(23), 23, actions)
    path = tmp_path / "golden.json"
    trace.save(path)
    replay = Replay.load(path)
    assert replay == trace
    game = replay.play(make_game)
    assert game.is_terminal()
    assert (
        game.state_hash()
        == "7a53186e464e484d191479511820bc9a56c28e5153d8bed691feba0cb4d530b7"
    )
    assert main(["--ruleset", str(TOY), "--replay", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["state_hash"] == game.state_hash()
    with pytest.raises(ValueError, match="configuration"):
        replay.play(partial(make_game, procedure=Procedure(free_limit=2)))
    replay.ruleset_hash = "different"
    with pytest.raises(ValueError, match="ruleset"):
        replay.play(make_game)


def test_nightly_and_reproducible_failure(tmp_path):
    path = tmp_path / "repro.json"
    args = [
        "--ruleset",
        str(TOY),
        "--games",
        "4",
        "--procs",
        "2",
        "--failure-file",
        str(path),
    ]
    assert main(args) == 0 and not path.exists()
    assert main([*args, "--max-steps", "1"]) == 1
    failure = json.loads(path.read_text("utf-8"))
    assert failure["reproduced"] and len(failure["actions"]) == 1
    assert failure["failure"]["message"] == "step limit reached before termination"
    assert main(["--ruleset", str(TOY), "--replay", str(path)]) == 0


def test_shrink_retains_only_required_ordered_actions():
    def reproduces(actions):
        return 2 in actions and 7 in actions[actions.index(2) + 1 :]

    assert minimize([1, 2, 3, 4, 5, 6, 7, 8], reproduces) == [2, 7]


def test_creation_failure_has_empty_reproducer():
    def unavailable(seed):
        raise ValueError("unavailable setup")

    result = fuzz_game((None, 9), {None: unavailable}, 16, "test-source")
    assert result["actions"] == [] and result["reproduced"]
    assert (
        check_trace(
            unavailable, Replay.from_dict(result), 16, source_hash="test-source"
        )
        == result["failure"]
    )
