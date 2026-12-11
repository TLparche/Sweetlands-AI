from functools import partial
from pathlib import Path

import numpy as np
import pytest
from gymnasium.error import ResetNeeded

from sweetlands.engine import CHANCE, Game, GameSpec
from sweetlands.env import SoloEnv
from sweetlands.paths import private_dir
from sweetlands.ruleset import load_ruleset
from sweetlands.ruleset.stage import effective_dir

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"


@pytest.fixture(scope="module")
def factory():
    return partial(Game, GameSpec(load_ruleset(TOY)))


@pytest.mark.parametrize("flat", [False, True])
@pytest.mark.parametrize("mode", ["terminal", "delta"])
def test_masked_episode_matches_engine(factory, mode, flat):
    env = SoloEnv(factory, flat=flat, reward_mode=mode)
    game = factory(47)
    obs, info = env.reset(seed=47)
    for action in info["chance_actions"]:
        assert action == game.sample_chance()
    with pytest.raises(ValueError):
        env.step(-1)
    for _ in range(128):
        assert env.observation_space.contains(obs)
        assert np.array_equal(info["action_mask"], game.legal_mask())
        if not flat:
            public = game.observe(0)
            for i, key in enumerate(env.encoder.cell_fields):
                np.testing.assert_array_equal(obs["cells"][:, i], public[key])
            np.testing.assert_array_equal(obs["edges"][:, 0], public["roads"])
        if game.is_terminal():
            break
        action = game.legal_actions()[0]
        previous = float(game.scores()[0])
        obs, reward, terminated, truncated, info = env.step(action)
        game.apply(action)
        for event in info["chance_actions"]:
            assert event == game.sample_chance()
        assert terminated == game.is_terminal() and not truncated
        score = float(game.scores()[0])
        assert reward == (
            score - previous if mode == "delta" else (score if terminated else 0)
        )
    else:
        pytest.fail("episode exceeded bound")
    with pytest.raises(ResetNeeded):
        env.step(0)


def test_explicit_chance_and_search_isolation(factory):
    env = SoloEnv(factory, expose_chance=True)
    with pytest.raises(ResetNeeded):
        env.search_state()
    obs, info = env.reset(seed=2)
    root = env.search_state()
    assert root.current_actor == info["current_actor"] == CHANCE
    assert info["chance_actions"] == ()
    outcomes = root.chance_outcomes()
    assert sum(p for _, p in outcomes) == pytest.approx(1)
    legal = np.flatnonzero(info["action_mask"]).tolist()
    assert legal == root.legal_actions() == sorted(a for a, _ in outcomes)
    branch = root.clone()
    action = legal[0]
    branch.apply(action)
    assert root.legal_actions() == legal == env.search_state().legal_actions()
    env.step(action)
    assert env.search_state().legal_actions() == branch.legal_actions()
    obs_again, _ = env.reset(seed=2)
    for key in obs:
        np.testing.assert_array_equal(obs[key], obs_again[key])


@pytest.mark.private
@pytest.mark.parametrize("expose_chance", [True, False])
def test_effective_rules_environment(expose_chance):
    spec = GameSpec(load_ruleset(effective_dir(private_dir())))
    try:
        env = SoloEnv(partial(Game, spec), expose_chance=expose_chance)
        obs, info = env.reset(seed=0)
        assert env.observation_space.contains(obs)
        assert info["action_mask"].any()
        obs, _, _, _, info = env.step(int(np.flatnonzero(info["action_mask"])[0]))
    except NotImplementedError:
        pytest.skip("effective rules require additional procedure handlers")
    assert env.observation_space.contains(obs)
