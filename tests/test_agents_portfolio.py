from collections import defaultdict

import numpy as np
import pytest
from test_agents_strategy import profile
from test_engine_solo_rules import synthetic

from sweetlands.agents.improvement import ImprovedAgent
from sweetlands.agents.portfolio import (
    PortfolioAgent,
    remaining_distances,
    terminal_sample,
)
from sweetlands.engine.solo import SoloGame


def config():
    return {
        "plans": {"one": profile("arch"), "two": profile("post")},
        "fixed": {"guest": "one"},
        "samples": 2,
        "hand": {
            "two": {
                "characters": {"guest": 1},
                "cards": {},
                "spaces": ["work"],
                "block_cost": 2,
            },
            "one": {"characters": {}, "cards": {}, "spaces": [], "block_cost": 0},
        },
    }


def turn():
    g = SoloGame(synthetic(), 42)
    g.apply(g.layout.encode("procedure", "support", "0"))
    g.sample_chance()
    g.state.occupancy.fill(-1)
    return g


def test_hand_and_public_sampling():
    game = turn()
    hidden = game.clone()
    hidden.state.rng.random(13)
    hidden.state.deck_top[0] = 0
    for state in (game, hidden):
        before = state.state_hash()
        agent = PortfolioAgent(7, config(), selection="simulate")
        agent.select_game_action(state)
        result = (agent.plan_id, terminal_sample(state, agent.policy(state), 123))
        if state is game:
            expected = result
        assert result == expected
        assert before == state.state_hash()
    agent = PortfolioAgent(0, config(), selection="hand")
    agent.policy(game)
    assert agent.plan_id == "two"
    game.state.occupancy.fill(-2)
    agent = PortfolioAgent(0, config(), selection="hand")
    agent.policy(game)
    assert agent.plan_id == "one"
    assert np.all(remaining_distances(game) >= 0)


def test_halving_uses_matching_terminal_samples(monkeypatch):
    game = turn()
    agent = ImprovedAgent(5, config(), seconds=100, samples=3)
    options = agent.policy(game).ranked_actions(game)[:4]
    assert len(options) >= 2
    traces = defaultdict(list)

    def score(state, policy, seed, action, deadline, stats):
        traces[action].append(seed)
        return float(action == options[-1])

    monkeypatch.setattr("sweetlands.agents.improvement.terminal_sample", score)
    assert agent.select_game_action(game) == options[-1]
    assert len({r[0] for r in traces.values()}) == 1
    assert all(r == traces[options[-1]][: len(r)] for r in traces.values())
    assert agent.stats["rollouts"] == sum(map(len, traces.values()))
    with pytest.raises(ValueError):
        ImprovedAgent(0, config(), seconds=0)


def test_incomplete_pair_keeps_base_move_and_guided_candidates(monkeypatch):
    game = turn()
    base = PortfolioAgent(0, config()).policy(game)
    first = base.select_game_action(game)
    options = base.ranked_actions(game)

    class Prior:
        def ranked_actions(self, state):
            return list(reversed(options))

    seen = []

    def limited(state, policy, seed, action, deadline, stats):
        seen.append(action)
        return 100 if len(seen) == 1 else None

    monkeypatch.setattr("sweetlands.agents.improvement.terminal_sample", limited)
    agent = ImprovedAgent(0, config(), prior=Prior(), candidates=2)
    assert agent.select_game_action(game) == first
    assert seen == [first, options[-1]]
    assert agent.stats["fallbacks"] == 1
