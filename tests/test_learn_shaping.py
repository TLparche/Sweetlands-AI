from collections import Counter

import numpy as np
from test_engine_solo_rules import synthetic

from sweetlands.engine.solo import SoloGame
from sweetlands.learn.rollout import Episode
from sweetlands.learn.search import gumbel_search
from sweetlands.learn.updates import _advantages, score_targets


def test_shaped_rewards_telescope_at_every_decision():
    ep = Episode("x", 1, rows=[{}, {}, {}], potentials=[9, 7, 13], score=17)
    rewards, returns = score_targets(ep, 3, 2)
    np.testing.assert_allclose(rewards, [-1, 3, 2])
    np.testing.assert_allclose(returns, [4, 5, 2])
    np.testing.assert_allclose(returns, _advantages([0, 0, 0], rewards, lam=1))
    ep.potentials = []
    rewards, returns = score_targets(ep, 3, 2)
    np.testing.assert_allclose(rewards, [0, 0, 7])
    np.testing.assert_allclose(returns, [7, 7, 7])


def test_search_restores_residual_predictions_to_common_score():
    game = SoloGame(synthetic(), 7)
    center, scale = 2.0, 3.0

    def encode(game):
        return {
            "actions": np.array(game.legal_actions()),
            "score": float(game.scores()[0]),
        }

    def search(shaping):
        def predict(rows):
            return [
                (
                    np.zeros(len(row["actions"])),
                    (row["score"] - center) / scale if not shaping else 0.0,
                )
                for row in rows
            ]

        row = encode(game)
        return gumbel_search(
            game,
            row,
            predict([row])[0],
            encode,
            predict,
            np.random.default_rng(1),
            Counter(),
            center,
            scale,
            simulations=12,
            candidates=3,
            potential=row["score"] if shaping else None,
        )

    actual, target = search(True)
    expected, reference = search(False)
    assert actual == expected
    np.testing.assert_allclose(target, reference)
