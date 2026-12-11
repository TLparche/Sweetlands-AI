from pathlib import Path

import pytest

from sweetlands.agents import GreedyAgent, RandomAgent, RolloutAgent
from sweetlands.engine import CHANCE, Game, GameSpec
from sweetlands.env import SearchState
from sweetlands.ruleset import load_ruleset

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"


@pytest.mark.parametrize("agent", [RandomAgent, GreedyAgent, RolloutAgent])
def test_seeded_legal_policy_leaves_root_untouched(agent):
    spec = GameSpec(load_ruleset(TOY))

    def play():
        policy = agent(11)
        game = Game(spec, 3)
        history = []
        while not game.is_terminal():
            if game.current_actor == CHANCE:
                history.append(game.sample_chance())
                continue
            before = game.state_hash()
            action = policy.select_action(SearchState(game))
            assert action in game.legal_actions() and game.state_hash() == before
            if agent == GreedyAgent:
                scores = {}
                for candidate in game.legal_actions():
                    child = game.clone()
                    child.apply(candidate)
                    scores[candidate] = child.scores()[0]
                assert scores[action] == max(scores.values())
            game.apply(action)
            history.append(action)
        return history, game.state_hash()

    assert play() == play()
