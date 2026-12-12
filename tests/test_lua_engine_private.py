import os
from pathlib import Path

import pytest
from test_lua_engine_lockstep import Pair

from sweetlands.engine.solo import SoloSpec
from sweetlands.paths import private_dir
from sweetlands.ruleset import load_ruleset

pytestmark = pytest.mark.private


@pytest.fixture(scope="module")
def pair():
    stage = Path(os.environ.get("SWEETLANDS_RULESET", private_dir() / "ruleset-stage"))
    return Pair(SoloSpec(load_ruleset(stage)))


@pytest.mark.parametrize("mode", ["choose", "reveal"])
@pytest.mark.parametrize("policy", ["apply", "skip"])
@pytest.mark.parametrize("edges", ["spokes", "all"])
def test_stage_games(pair, mode, policy, edges):
    steps = games = 0
    for ch in pair.spec.rules.characters:
        config = {
            "character": ch.id,
            "card_effects": policy,
            "card_search": mode,
            "capital_edges": edges,
        }
        for seed in range(12):
            steps += pair.rollout(seed, config, replay=(seed == 0))
            games += 1
    print(f"lockstep stage {mode} {policy} {edges} games={games} decisions={steps}")
