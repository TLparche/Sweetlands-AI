import gzip
import json
from pathlib import Path

import pytest

from sweetlands.engine.solo import SoloGame, SoloSpec
from sweetlands.engine.solo.digest import digest
from sweetlands.paths import private_dir
from sweetlands.ruleset import load_ruleset
from sweetlands.tts.sldata_engine import build_engine_data

pytestmark = pytest.mark.private


@pytest.fixture(scope="module", params=("ruleset-stage", "work/t22a/ruleset-stage"))
def spec(request):
    path = private_dir() / request.param
    if not path.is_dir():
        pytest.skip("stage unavailable")
    return SoloSpec(load_ruleset(path))


def test_replay_solo_reference(spec):
    folder = private_dir() / "work" / "t22b" / "golden"
    if not folder.is_dir():
        pytest.skip("solo reference unavailable")
    expected = json.loads((folder / "engine.json").read_bytes())
    data = build_engine_data(spec)
    assert data == expected
    records = list(folder.glob("*.json.gz"))
    assert len(records) >= len(spec.rules.characters) * 2
    for path in records:
        with gzip.open(path, "rt", encoding="utf8") as stream:
            record = json.load(stream)
        game = SoloGame(spec, record["seed"], character=record["character"])
        for step in record["steps"]:
            assert digest(game) == step["digest"]
            assert [game.layout.describe(i) for i in game.legal_actions()] == step[
                "legal"
            ]
            game.apply(game.layout.parse(step["action"]))
        assert game.is_terminal() and digest(game) == record["final"]
        assert game.score_breakdown() == record["breakdown"]


def test_wire_bytes():
    root = private_dir()
    stage = root / "work/t22a/ruleset-stage"
    if not stage.is_dir():
        pytest.skip("multiplayer stage unavailable")

    def wire(path: Path):
        return json.dumps(
            build_engine_data(load_ruleset(path)),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()

    assert wire(root / "ruleset-stage") == wire(stage)
