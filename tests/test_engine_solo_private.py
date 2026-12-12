import json
import random
from pathlib import Path

import numpy as np
import pytest

from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloGame
from sweetlands.engine.solo.bench import load_spec
from sweetlands.engine.solo.procedure import stage
from sweetlands.paths import PrivateDataMissing, private_dir
from sweetlands.ruleset.stage import effective_dir

pytestmark = pytest.mark.private


@pytest.fixture(scope="module")
def real_bundle():
    try:
        root = private_dir()
    except PrivateDataMissing:
        pytest.skip("private geometry unavailable")
    path = Path(effective_dir(root))
    geometry = root / "inventory" / "geometry.json"
    if not (path / "rounds.json").is_file() or not geometry.is_file():
        pytest.skip("solo stage or geometry unavailable")
    scenarios = path.parent / "scenarios"
    if not scenarios.is_dir():
        scenarios = root / "scenarios"
    return load_spec(path, geometry), scenarios


@pytest.mark.parametrize("seed", [3, 18, 54])
def test_complete_seeded_solo_games(real_bundle, seed):
    spec, _ = real_bundle
    for ch in spec.rules.characters:
        rng = random.Random(seed)
        game = SoloGame(spec, seed, character=ch.id)
        replay = SoloGame(spec, seed, character=ch.id)
        dealt = False
        for step in range(2000):
            if game.is_terminal():
                break
            mask = game.legal_mask()
            acts = np.flatnonzero(mask)
            assert len(acts)
            fork = game.clone() if step % 17 == 0 else None
            if game.current_actor == CHANCE:
                action = game.sample_chance()
                assert mask[action]
            else:
                action = int(rng.choice(acts))
                game.apply(action)
            replay.apply(action)
            if fork is not None:
                fork.apply(action)
                assert fork.state_hash() == game.state_hash()
            s = game.state
            assert (
                s.resources.min() >= 0 and s.diamonds.min() >= 0 and s.hand.min() >= 0
            )
            floor = spec.rules.rounds.hand_floor[s.round - 1]
            dealt = dealt or s.hand.sum() >= floor
            if dealt:
                assert s.hand.sum() >= floor
            assert (
                s.hand.sum()
                + s.tableau.sum()
                + s.draw_pile.sum()
                + s.discard_pile.sum()
                == len(spec.rules.cards)
            )
        else:
            pytest.fail("rollout exceeded decision bound")
        assert game.state_hash() == replay.state_hash()
        assert game.score_breakdown() == replay.score_breakdown()
        assert int(game.scores()[0]) == sum(game.score_breakdown().values())
        assert game.state.round == spec.rules.rounds.count


def test_printed_score_and_pass_scenarios(real_bundle):
    spec, folder = real_bundle
    cases = json.loads((folder / "scores.json").read_text(encoding="utf8"))
    for case in cases:
        g = SoloGame(spec, 0, character=case["character"])
        s = g.state
        s.stack.clear()
        for field in ("points", "resources", "income", "diamonds"):
            getattr(s, field).fill(0)
        for field, mapping in (
            ("points", "score_kinds"),
            ("resources", "resources"),
            ("tracks", "tracks"),
        ):
            for key, n in case.get(field, {}).items():
                getattr(s, field)[0, spec.index[mapping][key]] = n
        s.diamonds[0] = case.get("diamonds", 0)
        for key, terrain in case.get("terrain", {}).items():
            h = spec.hexes[key]
            s.terrain[0, h] = spec.index["terrain_types"][terrain]
            s.face[h] = spec.faces[terrain][0]
        for key, b in case.get("buildings", {}).items():
            s.buildings[0, spec.hexes[key]] = spec.index["buildings"][b]
        if "second" in case:
            s.second[spec.index["tracks"][spec.settings.industry]] = case["second"]
        if "pass_rules" in case:
            for key in case["pass_rules"]:
                rule = next(x for x in g.rules.passing if x.id == key)
                g.effects(0, [rule.effect])
                g._pump()
            for key, n in case["after_pass"].items():
                assert s.points[0, spec.index["score_kinds"][key]] == n
        g.schedule(stage("finish"))
        g._pump()
        actual = g.score_breakdown()
        assert actual == {k: case["items"].get(k, 0) for k in actual}
        assert int(g.scores()[0]) == case["total"]
